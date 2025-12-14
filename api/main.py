from __future__ import annotations

import logging
from pathlib import Path
import math
from typing import Dict, List, Optional
from datetime import datetime
import sqlite3
import json
import yaml

from fastapi import FastAPI, UploadFile, File, HTTPException, Form
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .config import get_default_config
from .schemas import Rubric, EvaluationResult
from .grader import TranscriptGrader
from .asr_client import transcribe_audio_file, segments_to_transcript_text, ASRClientError
from .openai_client import OpenAIClient
from .bedrock_client import BedrockClient
# SER (Speech Emotion Recognition) using AWS SageMaker endpoints - COMMENTED OUT
# from .ser_hf_audio import predict_emotion_hf_audio, predict_emotion_distribution
from .prompting import try_load_json
from functools import lru_cache
import hashlib

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[logging.StreamHandler()]
)

logger = logging.getLogger(__name__)

app = FastAPI(title="Empire Deal Review API")


# Database path helper
def get_db_path():
    """Get the absolute path to the database file in project root"""
    import os
    # Get project root (parent of api directory)
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(project_root, 'deal_reviews.db')


# Utilities
def _to_json_safe(obj):
    """Recursively convert values to JSON-safe ones.

    - Replace NaN/Infinity with 0.0
    - Convert tuples to lists
    - Leave other types unchanged
    """
    try:
        # Handle numpy scalar types without importing numpy explicitly
        if hasattr(obj, "item") and obj.__class__.__module__.startswith("numpy"):
            obj = obj.item()
    except Exception:
        pass

    if isinstance(obj, float):
        if not math.isfinite(obj):
            return 0.0
        return obj
    if isinstance(obj, (int, str, type(None), bool)):
        return obj
    if isinstance(obj, dict):
        return {k: _to_json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_to_json_safe(v) for v in obj]
    # Fallback: try to use Pydantic model_dump if present
    if hasattr(obj, "model_dump"):
        try:
            return _to_json_safe(obj.model_dump())
        except Exception:
            pass
    return obj

# Enable CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Database initialization
def init_db():
    """Initialize SQLite database for deal reviews - creates empty database if not present"""
    # If database exists, we'll use it; if not, sqlite3.connect will create an empty one
    db_path = get_db_path()
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    try:
        # Enable foreign keys
        cursor.execute('PRAGMA foreign_keys = ON')
        
        # Create all tables - these will only be created if they don't exist
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS deal_reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            deal_id TEXT UNIQUE,
            client_name TEXT,
            sales_rep TEXT,
            call_date TIMESTAMP,
            transcript TEXT,
            deal_outcome TEXT CHECK(deal_outcome IN ('closed', 'not_closed', 'pending')),
            overall_score REAL,
            max_score REAL,
            failure_reasons TEXT, -- JSON array
            rep_mistakes TEXT,    -- JSON array
            improvement_suggestions TEXT, -- JSON array
            key_insights TEXT,
            next_steps TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS deal_criteria_scores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            deal_id TEXT,
            criteria_name TEXT,
            score REAL,
            max_score REAL,
            rationale TEXT,
            FOREIGN KEY (deal_id) REFERENCES deal_reviews (deal_id)
        )
    ''')
    
        # Cache tables for transcription and analysis
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS transcription_cache (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_hash TEXT UNIQUE,
            filename TEXT,
            transcript TEXT,
            language_code TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS analysis_cache (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            content_hash TEXT UNIQUE,
            deal_id TEXT,
            analysis_type TEXT, -- 'deal_review' or 'final_report'
            result_data TEXT, -- JSON data
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

        # Comments for deals
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS deal_comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            deal_id TEXT,
            comment TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (deal_id) REFERENCES deal_reviews (deal_id)
        )
    ''')
    
        # New comprehensive call records table
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS call_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            deal_id TEXT UNIQUE,
            client_name TEXT,
            sales_rep TEXT,
            call_date TIMESTAMP,
            transcript TEXT,
            audio_file_path TEXT,
            -- Scoring data
            rubric_score INTEGER,
            rubric_max_score INTEGER,
            rubric_percentage REAL,
            overall_score INTEGER,
            -- Report data (JSON)
            report_data TEXT,
            -- Criteria scores (JSON array)
            criteria_scores TEXT,
            -- Metadata
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
        # Index for faster queries
        cursor.execute('''
        CREATE INDEX IF NOT EXISTS idx_call_records_sales_rep 
        ON call_records(sales_rep)
    ''')
    
        cursor.execute('''
        CREATE INDEX IF NOT EXISTS idx_call_records_call_date 
        ON call_records(call_date)
    ''')
    
        conn.commit()
        logger.info(f"Database initialized at: {db_path}")
    except Exception as e:
        conn.rollback()
        logger.error(f"Error initializing database: {e}")
        raise
    finally:
        conn.close()

# Initialize database on startup - creates empty database if not present
init_db()

# Cache utility functions
def _get_file_hash(file_content: bytes) -> str:
    """Generate hash for file content"""
    return hashlib.sha256(file_content).hexdigest()

def _get_content_hash(content: str) -> str:
    """Generate hash for text content"""
    return hashlib.sha256(content.encode('utf-8')).hexdigest()

def _hash_for_analysis(text: str, rubric: Rubric | None, schema_version: str = "v2-points-bucket") -> str:
    """Stable hash for analysis cache that includes rubric + schema version to avoid stale caches."""
    h = hashlib.sha256()
    h.update(text.encode('utf-8'))
    h.update(b"|")
    if rubric is not None:
        try:
            h.update(rubric.model_dump_json().encode('utf-8'))
        except Exception:
            # minimal fallback
            h.update(str(rubric.total_points if hasattr(rubric, 'total_points') else '').encode('utf-8'))
    h.update(b"|")
    h.update(schema_version.encode('utf-8'))
    return h.hexdigest()

def _get_cached_transcription(file_hash: str) -> Optional[Dict]:
    """Get cached transcription result"""
    conn = sqlite3.connect(get_db_path())
    cursor = conn.cursor()
    try:
        cursor.execute('SELECT transcript, language_code FROM transcription_cache WHERE file_hash = ?', (file_hash,))
        row = cursor.fetchone()
        if row:
            return {"transcript": row[0], "language_code": row[1]}
        return None
    finally:
        conn.close()

def _cache_transcription(file_hash: str, filename: str, transcript: str, language_code: str):
    """Cache transcription result"""
    conn = sqlite3.connect(get_db_path())
    cursor = conn.cursor()
    try:
        cursor.execute('''
            INSERT OR REPLACE INTO transcription_cache (file_hash, filename, transcript, language_code)
            VALUES (?, ?, ?, ?)
        ''', (file_hash, filename, transcript, language_code))
        conn.commit()
    finally:
        conn.close()

def _get_cached_analysis(content_hash: str, analysis_type: str, deal_id: str = None) -> Optional[Dict]:
    """Get cached analysis result"""
    conn = sqlite3.connect(get_db_path())
    cursor = conn.cursor()
    try:
        if deal_id:
            cursor.execute('SELECT result_data FROM analysis_cache WHERE content_hash = ? AND analysis_type = ? AND deal_id = ?', 
                          (content_hash, analysis_type, deal_id))
        else:
            cursor.execute('SELECT result_data FROM analysis_cache WHERE content_hash = ? AND analysis_type = ?', 
                          (content_hash, analysis_type))
        row = cursor.fetchone()
        if row:
            return json.loads(row[0])
        return None
    finally:
        conn.close()

def _cache_analysis(content_hash: str, deal_id: str, analysis_type: str, result_data: Dict):
    """Cache analysis result"""
    conn = sqlite3.connect(get_db_path())
    cursor = conn.cursor()
    try:
        cursor.execute('''
            INSERT OR REPLACE INTO analysis_cache (content_hash, deal_id, analysis_type, result_data)
            VALUES (?, ?, ?, ?)
        ''', (content_hash, deal_id, analysis_type, json.dumps(result_data)))
        conn.commit()
    finally:
        conn.close()

# Enhanced Models
class DealInfo(BaseModel):
    deal_id: str = Field(..., description="Unique deal identifier")
    client_name: str = Field(..., description="Client company name")
    sales_rep: str = Field(..., description="Sales representative name")
    call_date: Optional[str] = Field(None, description="Call date (YYYY-MM-DD)")
    expected_outcome: Optional[str] = Field("pending", description="Expected deal outcome")

class DealReviewRequest(BaseModel):
    text: str
    deal_info: DealInfo

class ValidationInfo(BaseModel):
    score_percent: int
    quality: str
    issues: List[str] = []


class DealReviewResult(BaseModel):
    deal_id: str
    overall_score: float
    max_score: float
    percentage: float
    deal_outcome: str  # closed, not_closed, pending
    failure_reasons: List[str]
    rep_mistakes: List[str]
    improvement_suggestions: List[str]
    key_insights: str
    next_steps: str
    criteria_scores: List[Dict]
    metadata: Dict
    validation: Optional[ValidationInfo] = None


# Final Report schemas
class EmotionAnalysis(BaseModel):
    label: str
    confidence: float = 0.0
    score: int = 0  # 0-100, higher is more positive/constructive
    evidence: str = ""


class AgentServiceReport(BaseModel):
    score: int = 0  # 0-100
    summary: str = ""
    strengths: List[str] = []
    weaknesses: List[str] = []


class ClientReport(BaseModel):
    summary: str = ""
    emotion_label: str = "Neutral"
    emotion_confidence: float = 0.0
    needs: List[str] = []
    objections: List[str] = []
    satisfaction_score: int = 70  # 0-100
    intent: str = "Unknown"  # e.g., Proceeding, Undecided, Not Interested
    recommended_actions: List[str] = []


class FinalReport(BaseModel):
    deal_id: str
    overall_summary: str
    overall_score: int
    agent_summary: str
    well_performed_areas: List[str] = Field(default_factory=list)
    areas_for_improvement: List[str] = Field(default_factory=list)
    client_summary: str
    call_emotion: str = ""
    emotion_explanation: str = ""


def _compute_audio_metrics(segments: List["Segment"]) -> Dict:
    """Compute simple audio-level metrics from diarized segments.

    Returns:
        {
          total_duration, speakers: {id: {duration, words, wpm, avg_seg_dur, segments}},
          talk_time_share: {id: pct},
          long_pauses: {count, max_gap}
        }
    """
    if not segments:
        return {"total_duration": 0, "speakers": {}, "talk_time_share": {}, "long_pauses": {"count": 0, "max_gap": 0}}

    start_all = float(segments[0].start)
    end_all = float(segments[-1].end)
    total_duration = max(0.0, end_all - start_all)

    speakers: Dict[str, Dict] = {}
    gaps: List[float] = []
    prev_end = start_all

    for seg in segments:
        sid = seg.speaker_id
        dur = max(0.0, float(seg.end) - float(seg.start))
        wc = len((seg.text or "").split())
        entry = speakers.setdefault(sid, {"duration": 0.0, "words": 0, "segments": 0, "wpm": 0.0, "avg_seg_dur": 0.0})
        entry["duration"] += dur
        entry["words"] += wc
        entry["segments"] += 1
        # gap from previous end to this start
        gap = max(0.0, float(seg.start) - float(prev_end))
        if gap > 0:
            gaps.append(gap)
        prev_end = float(seg.end)

    for sid, entry in speakers.items():
        minutes = max(1e-6, entry["duration"] / 60.0)
        entry["wpm"] = round(entry["words"] / minutes, 1)
        entry["avg_seg_dur"] = round(entry["duration"] / max(1, entry["segments"]), 2)

    total_talk = sum(v["duration"] for v in speakers.values()) or 1e-6
    talk_share = {sid: round((v["duration"] / total_talk) * 100, 1) for sid, v in speakers.items()}

    long_pauses = {"count": len([g for g in gaps if g >= 2.0]), "max_gap": round(max(gaps) if gaps else 0.0, 2)}

    return {
        "total_duration": round(total_duration, 2),
        "speakers": speakers,
        "talk_time_share": talk_share,
        "long_pauses": long_pauses,
    }


def _choose_agent_speaker_id(metrics: Dict) -> Optional[str]:
    # Heuristic: assume agent is the speaker with higher talk-time share
    shares = metrics.get("talk_time_share", {})
    if not shares:
        return None
    return max(shares.items(), key=lambda kv: kv[1])[0]


def _choose_client_speaker_id(metrics: Dict, agent_id: Optional[str]) -> Optional[str]:
    shares = metrics.get("talk_time_share", {})
    if not shares:
        return None
    candidates = {k: v for k, v in shares.items() if k != agent_id}
    if not candidates:
        return None
    return min(candidates.items(), key=lambda kv: kv[1])[0]


def _identify_poor_segments(segments: List["Segment"], agent_speaker_id: Optional[str]) -> List[Dict]:
    """Flag agent segments that likely represent poor performance using simple heuristics.

    Heuristics:
      - Very fast (>180 WPM) or very slow (<90 WPM)
      - Long monologue (> 30s)
      - Filler-heavy content (um/uh repeated)
    """
    bad: List[Dict] = []
    if not segments or not agent_speaker_id:
        return bad
    for seg in segments:
        if seg.speaker_id != agent_speaker_id:
            continue
        dur = max(0.0, float(seg.end) - float(seg.start))
        words = len((seg.text or "").split())
        wpm = (words / max(1e-6, dur / 60.0)) if dur > 0 else 0.0
        reasons = []
        if wpm > 180:
            reasons.append(f"Fast delivery ({int(wpm)} WPM) > 180")
        if wpm < 90 and words > 0:
            reasons.append(f"Slow delivery ({int(wpm)} WPM) < 90")
        if dur >= 30:
            reasons.append(f"Long monologue ({int(dur)}s) >= 30s")
        txt = (seg.text or "").lower()
        filler = txt.count(" um ") + txt.count(" uh ") + txt.count(" hmm ")
        if filler >= 3:
            reasons.append("Filler-heavy speech (um/uh)")
        if reasons:
            bad.append({"start": float(seg.start), "end": float(seg.end), "reasons": reasons, "wpm": int(wpm), "duration": round(dur, 2)})
    return bad

class DealListItem(BaseModel):
    deal_id: str
    client_name: str
    sales_rep: str
    call_date: str
    deal_outcome: str
    overall_score: float
    percentage: float
    created_at: str

def _load_rubric(path: Path) -> Rubric:
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) if path.suffix.lower() in {".yaml", ".yml"} else json.load(f)
    return Rubric.model_validate(data)

def _create_deal_review_prompt(transcript: str, deal_info: DealInfo) -> str:
    """Create enhanced prompt for deal review analysis"""
    return f"""
Analyze this sales call transcript and provide a comprehensive deal review.

DEAL CONTEXT:
- Deal ID: {deal_info.deal_id}
- Client: {deal_info.client_name}
- Sales Rep: {deal_info.sales_rep}
- Call Date: {deal_info.call_date or 'Not specified'}

TRANSCRIPT:
{transcript}

Please provide a detailed analysis covering:

1. DEAL OUTCOME PREDICTION:
   - Based on the conversation, predict if this deal will be: CLOSED, NOT_CLOSED, or PENDING
   - Provide confidence level and reasoning

2. FAILURE ANALYSIS (if deal likely won't close):
   - List specific reasons why the deal may fail
   - Identify missed opportunities
   - Note client objections that weren't properly addressed

3. SALES REP PERFORMANCE:
   - Highlight specific mistakes made by the sales representative
   - Note areas where the rep performed well
   - Identify missed qualification questions

4. IMPROVEMENT RECOMMENDATIONS:
   - Specific suggestions for how this call should have been handled differently
   - Better responses to client objections
   - Additional questions that should have been asked

5. KEY INSIGHTS:
   - Client's main pain points and motivations
   - Budget and decision-making process insights
   - Timeline and next steps

6. ACTIONABLE NEXT STEPS:
   - Concrete actions the sales rep should take
   - Follow-up recommendations
   - Internal team notifications needed

Format your response as structured analysis with clear sections.
"""

def _analyze_deal_transcript(transcript: str, deal_info: DealInfo, rubric: Rubric, grader: TranscriptGrader) -> DealReviewResult:
    """Analyze transcript for deal review insights"""
    
    # Get basic scoring
    basic_result: EvaluationResult = grader.grade_transcript(
        transcript, rubric, 
        metadata={"deal_id": deal_info.deal_id, "transcript": transcript}
    )
    
    # Enhanced prompt not used anymore; basic_result is the primary signal
    
    # Determine deal outcome based on score
    percentage = (basic_result.total_score / basic_result.total_points) * 100 if basic_result.total_points > 0 else 0
    
    if percentage >= 80:
        deal_outcome = "closed"
    elif percentage >= 60:
        deal_outcome = "pending"
    else:
        deal_outcome = "not_closed"
    
    # Generate insights based on scoring
    failure_reasons = []
    rep_mistakes = []
    improvement_suggestions = []
    
    for criteria in basic_result.criteria:
        if criteria.points_awarded < criteria.max_points * 0.7:  # Less than 70%
            failure_reasons.append(f"Poor performance in {criteria.name}: {criteria.rationale}")
            rep_mistakes.append(f"Failed to adequately address {criteria.name}")
            improvement_suggestions.append(f"Focus on improving {criteria.name} - ensure proper {criteria.description}")
    
    key_insights = f"Overall call performance: {percentage:.1f}%. "
    if deal_outcome == "closed":
        key_insights += "Strong performance across key areas. Deal likely to close."
    elif deal_outcome == "pending":
        key_insights += "Mixed performance. Deal requires follow-up and addressing weak areas."
    else:
        key_insights += "Significant issues identified. Deal at risk of not closing."
    
    next_steps = "1. Review failed criteria areas\n2. Prepare follow-up addressing client concerns\n3. Schedule next call within 3-5 business days"
    
    # Build validation summary merged into review
    pct_int = int(round(percentage))
    issues: List[str] = []
    for c in basic_result.criteria:
        if c.points_awarded < max(1, int(c.max_points * 0.5)):
            issues.append(f"Weak '{c.name}': {c.rationale or 'Insufficient evidence'}")
    quality = "good" if pct_int >= 70 else ("fair" if pct_int >= 50 else "poor")

    return DealReviewResult(
        deal_id=deal_info.deal_id,
        overall_score=basic_result.total_score,
        max_score=basic_result.total_points,
        percentage=percentage,
        deal_outcome=deal_outcome,
        failure_reasons=failure_reasons,
        rep_mistakes=rep_mistakes,
        improvement_suggestions=improvement_suggestions,
        key_insights=key_insights,
        next_steps=next_steps,
        criteria_scores=[{
            "name": c.name,
            "score": c.points_awarded,
            "max_score": c.max_points,
            "rationale": c.rationale
        } for c in basic_result.criteria],
        metadata=basic_result.metadata or {},
        validation=ValidationInfo(score_percent=pct_int, quality=quality, issues=issues),
    )


def _make_llm_client(provider: str, region: Optional[str], model_id: str, temperature: float, max_tokens: int):
    if provider == "openai":
        return OpenAIClient(model=model_id, temperature=temperature, max_tokens=max_tokens)
    elif provider == "bedrock":
        if not region:
            raise ValueError("Region required for bedrock provider")
        return BedrockClient(region=region, model_id=model_id, temperature=temperature, max_tokens=max_tokens)
    else:
        raise ValueError("Unsupported provider")


def _build_emotion_prompt(transcript: str) -> str:
    return (
        "Analyze the client's emotional state in the following conversation.\n"
        "Return ONLY strict JSON with fields: label (one of: Happy, Neutral, Frustrated, Confused, Sad, Angry, Excited, Mixed),\n"
        "confidence (0-1), score (0-100; higher=more positive/engaged), evidence (short quotes).\n\n"
        "Transcript:\n" + transcript
    )


def _build_agent_report_prompt(transcript: str) -> str:
    return (
        "Evaluate the service agent's performance in this sales/client call.\n"
        "Provide detailed analysis including:\n"
        "- Specific techniques used and their effectiveness\n"
        "- How well the agent addressed client needs\n"
        "- Communication style and professionalism\n"
        "- Handling of objections and concerns\n"
        "- Specific strengths and areas for improvement\n"
        "- Mention any specific tools, processes, or locations referenced\n\n"
        "Return ONLY strict JSON with fields: score (0-100), summary (4-5 lines with specific details), strengths (string[]), weaknesses (string[]).\n\n"
        "Transcript:\n" + transcript
    )


def _build_summary_prompt(transcript: str) -> str:
    return (
        "Write a comprehensive 4-5 line summary of this client interaction.\n"
        "Include specific details about:\n"
        "- Meeting purpose and objectives\n"
        "- Key discussion points and topics covered\n"
        "- Client's business context and location if mentioned\n"
        "- Specific pain points or requirements discussed\n"
        "- Meeting tone and client engagement level\n"
        "- Concrete next steps and timeline mentioned\n"
        "- Any specific places, locations, or business details referenced\n\n"
        "Transcript:\n" + transcript
    )


def _build_client_report_prompt(transcript: str) -> str:
    return (
        "Act as a client insights analyst. Using the transcript, produce a detailed client report.\n"
        "Include specific information about:\n"
        "- Client's business context, industry, and location if mentioned\n"
        "- Specific pain points, needs, and requirements discussed\n"
        "- Budget, timeline, and decision-making process details\n"
        "- Objections raised and how they were addressed\n"
        "- Client's engagement level and satisfaction indicators\n"
        "- Specific next steps, meetings, or follow-ups planned\n"
        "- Any references to competitors, partners, or specific locations\n\n"
        "Return ONLY strict JSON with fields: {summary (4-5 lines with specific details), needs: string[], objections: string[], satisfaction_score: 0-100, intent: string, recommended_actions: string[]}.\n\n"
        "Transcript:\n" + transcript
    )


def _generate_emotion_explanation(emotion: str, audio_confidence: float, text_confidence: float, 
                                 audio_emotion: str, text_emotion: str, audio_weight: float, text_weight: float) -> str:
    """Generate explanation for emotion conclusion"""
    explanations = []
    
    # Primary emotion source
    if audio_weight > text_weight:
        explanations.append(f"Audio analysis indicated {audio_emotion} emotion with {audio_confidence:.1%} confidence")
        if text_confidence > 0.3:
            explanations.append(f"Text analysis supported this with {text_emotion} emotion ({text_confidence:.1%} confidence)")
    else:
        explanations.append(f"Text analysis indicated {text_emotion} emotion with {text_confidence:.1%} confidence")
        if audio_confidence > 0.3:
            explanations.append(f"Audio analysis supported this with {audio_emotion} emotion ({audio_confidence:.1%} confidence)")
    
    # Weight explanation
    if abs(audio_weight - text_weight) > 0.3:
        primary_source = "audio" if audio_weight > text_weight else "text"
        explanations.append(f"Primary analysis relied on {primary_source} cues ({audio_weight:.1%} vs {text_weight:.1%})")
    else:
        explanations.append(f"Balanced analysis from both audio ({audio_weight:.1%}) and text ({text_weight:.1%}) sources")
    
    # Emotion-specific context
    emotion_contexts = {
        "Distressed": "Combined frustration in language with fearful vocal tone",
        "Enthusiastic": "Positive language combined with energetic vocal delivery",
        "Concerned": "Worried language patterns with anxious vocal characteristics",
        "Professional": "Formal language with calm, measured vocal tone",
        "Uncertain": "Confused language with neutral vocal delivery",
        "Dissatisfied": "Disappointed language with sad vocal undertones",
        "Surprised": "Surprised language patterns with surprised vocal tone"
    }
    
    if emotion in emotion_contexts:
        explanations.append(emotion_contexts[emotion])
    
    return " ".join(explanations) + "."


def _make_grader():
    cfg = get_default_config()
    return TranscriptGrader(
        provider=cfg.provider,
        region=cfg.region,
        model_id=cfg.model_id,
        temperature=cfg.temperature,
        max_tokens=cfg.max_tokens,
        debug=True,
        consensus_attempts=cfg.consensus_attempts,
    )


def _audio_features_summary_str(audio_features: Dict, audio_metrics: Optional[Dict] = None) -> str:
    parts = []
    if audio_features:
        parts.append(f"rms_mean={audio_features.get('rms_mean')} rms_std={audio_features.get('rms_std')}")
        parts.append(f"zcr_mean={audio_features.get('zcr_mean')} centroid_mean={audio_features.get('centroid_mean')}")
    if audio_metrics:
        share = audio_metrics.get('talk_time_share', {})
        pauses = audio_metrics.get('long_pauses', {})
        parts.append(f"talk_share={share}")
        parts.append(f"long_pauses={pauses}")
    return "; ".join(parts)



def _summarize_audio_features(audio_path: Path) -> Dict:
    """Summarize basic audio features and wav2vec2 embedding norm.

    Returns small numeric summary to be used as auxiliary evidence; avoids large vectors.
    """
    try:
        import librosa  # type: ignore
        import numpy as np  # type: ignore
    except Exception:
        return {}


def _summarize_audio_features(audio_path: Path) -> Dict:
    """Summarize basic audio features used for context: RMS, ZCR, Spectral Centroid."""
    try:
        import numpy as np  # type: ignore
        y, sr = librosa.load(str(audio_path), sr=22050, mono=True)
        if y.size == 0:
            return {}
        rms = librosa.feature.rms(y=y)
        zcr = librosa.feature.zero_crossing_rate(y)
        centroid = librosa.feature.spectral_centroid(y=y, sr=sr)
        return {
            "rms_mean": float(np.mean(rms)),
            "rms_std": float(np.std(rms)),
            "zcr_mean": float(np.mean(zcr)),
            "centroid_mean": float(np.mean(centroid)),
        }
    except Exception:
        return {}

    try:
        y, sr = librosa.load(str(audio_path), sr=16000, mono=True)
        if y.size == 0:
            return {}
        # Basic features
        rms = librosa.feature.rms(y=y)
        zcr = librosa.feature.zero_crossing_rate(y)
        centroid = librosa.feature.spectral_centroid(y=y, sr=sr)
        feats = {
            "rms_mean": float(np.mean(rms)),
            "rms_std": float(np.std(rms)),
            "zcr_mean": float(np.mean(zcr)),
            "centroid_mean": float(np.mean(centroid)),
        }
        # Wav2Vec2 embedding norm
        processor, model = _get_wav2vec_model()
        if processor is not None and model is not None and torch is not None:
            with torch.no_grad():
                inputs = processor(y, sampling_rate=sr, return_tensors="pt", padding=True)
                out = model(**inputs)
                hidden = out.last_hidden_state  # [1, T, D]
                emb = hidden.mean(dim=1)  # [1, D]
                norm = float(torch.norm(emb, p=2).item())
                feats["embedding_norm"] = norm
        return feats
    except Exception:
        return {}


def _generate_unified_report(transcript: str, deal_info: DealInfo, grader: TranscriptGrader) -> Dict:
    """Generate complete report with all analyses in a single optimized flow."""
    cfg = get_default_config()
    rubric = _load_rubric(cfg.rubric_path)
    client = _make_llm_client(cfg.provider, cfg.region, cfg.model_id, cfg.temperature, cfg.max_tokens)
    
    # Step 1: Rubric scoring
    basic_result: EvaluationResult = grader.grade_transcript(
        transcript, rubric, metadata={"deal_id": deal_info.deal_id, "transcript": transcript}
    )
    
    # Step 2: Combined analysis prompt - get all analyses in one call
    combined_prompt = f"""Analyze this sales call transcript and provide a comprehensive evaluation.

Transcript:
{transcript}

Provide a complete analysis in JSON format with the following structure:
{{
  "emotion": {{
    "label": "one of: Happy, Neutral, Frustrated, Confused, Sad, Angry, Excited, Mixed",
    "confidence": 0.0-1.0,
    "score": 0-100,
    "evidence": "short quotes from transcript"
  }},
  "agent": {{
    "score": 0-100,
    "summary": "4-5 lines with specific details",
    "strengths": ["strength1", "strength2", ...],
    "weaknesses": ["weakness1", "weakness2", ...]
  }},
  "summary": "4-5 line comprehensive summary of the call",
  "client": {{
    "summary": "client perspective summary",
    "needs": ["need1", "need2", ...],
    "objections": ["objection1", "objection2", ...],
    "satisfaction_score": 0-100,
    "intent": "Proceeding, Undecided, Not Interested, or Unknown",
    "recommended_actions": ["action1", "action2", ...]
  }}
}}

Return ONLY valid JSON, no other text."""
    
    # Single LLM call for all analyses
    combined_raw = client.generate(
        system="You are a comprehensive call quality analyst. Analyze all aspects of the call in one response.",
        user=combined_prompt
    )
    
    combined_json = {}
    try:
        combined_json = try_load_json(combined_raw)
    except Exception as e:
        logger.warning(f"Failed to parse combined analysis: {str(e)}")
        combined_json = {}
    
    # Extract data with fallbacks
    emotion_data = combined_json.get("emotion", {})
    agent_data = combined_json.get("agent", {})
    client_data = combined_json.get("client", {})
    
    emotion = EmotionAnalysis(
        label=str(emotion_data.get("label", "Neutral")),
        confidence=float(emotion_data.get("confidence", 0.5)),
        score=int(float(emotion_data.get("score", 60))),
        evidence=str(emotion_data.get("evidence", ""))[:400]
    )
    
    agent = AgentServiceReport(
        score=int(float(agent_data.get("score", 0))),
        summary=str(agent_data.get("summary", "")).strip()[:800],
        strengths=[str(s) for s in (agent_data.get("strengths") or [])][:6],
        weaknesses=[str(s) for s in (agent_data.get("weaknesses") or [])][:6],
    )
    
    summary_text = str(combined_json.get("summary", "")).strip()
    if len(summary_text.splitlines()) > 6:
        summary_text = "\n".join(summary_text.splitlines()[:6])
    
    client_report = ClientReport(
        summary=str(client_data.get("summary", "")).strip()[:800] or f"Client appears {emotion.label.lower()} with key needs and objections noted.",
        emotion_label=emotion.label,
        emotion_confidence=emotion.confidence,
        needs=[str(x) for x in (client_data.get("needs") or [])][:6],
        objections=[str(x) for x in (client_data.get("objections") or [])][:6],
        satisfaction_score=int(float(client_data.get("satisfaction_score", max(50, emotion.score)))) if str(client_data.get("satisfaction_score", "")).strip() else max(50, emotion.score),
        intent=str(client_data.get("intent", "Undecided")),
        recommended_actions=[str(x) for x in (client_data.get("recommended_actions") or [])][:6],
    )
    
    # Calculate scores
    rubric_pct = int(round((basic_result.total_score / basic_result.total_points) * 100)) if basic_result.total_points else 0
    overall = int(round(rubric_pct * 0.6 + agent.score * 0.3 + emotion.score * 0.1))
    
    emotion_explanation = _generate_emotion_explanation(
        emotion.label, emotion.confidence, 0.7,
        emotion.label, emotion.label, 0.5, 0.5
    )
    
    final_report = FinalReport(
        deal_id=deal_info.deal_id,
        overall_summary=summary_text,
        overall_score=overall,
        agent_summary=agent.summary,
        well_performed_areas=list(agent.strengths or []),
        areas_for_improvement=list(agent.weaknesses or []),
        client_summary=client_report.summary,
        call_emotion=emotion.label,
        emotion_explanation=emotion_explanation,
    )
    
    # Prepare criteria scores for storage
    criteria_scores_data = [
        {
            "id": c.id,
            "name": c.name,
            "points_awarded": c.points_awarded,
            "max_points": c.max_points
        }
        for c in basic_result.criteria
    ]
    
    return {
        "rubric_result": basic_result.model_dump(),
        "final_report": final_report.model_dump(),
        "criteria_scores": criteria_scores_data,
        "rubric_percentage": rubric_pct,
        "overall_score": overall
    }


def _generate_final_report(transcript: str, deal_info: DealInfo, grader: TranscriptGrader) -> FinalReport:
    # Reuse rubric scoring
    cfg = get_default_config()
    rubric = _load_rubric(cfg.rubric_path)
    basic_result: EvaluationResult = grader.grade_transcript(
        transcript, rubric, metadata={"deal_id": deal_info.deal_id, "transcript": transcript}
    )

    client = _make_llm_client(cfg.provider, cfg.region, cfg.model_id, cfg.temperature, cfg.max_tokens)

    # Emotion analysis
    emo_raw = client.generate(system="You are a precise conversation analyst.", user=_build_emotion_prompt(transcript))
    emo_json = {}
    try:
        emo_json = try_load_json(emo_raw)
    except Exception:
        emo_json = {}
    emotion = EmotionAnalysis(
        label=str(emo_json.get("label", "Neutral")),
        confidence=float(emo_json.get("confidence", 0.5)),
        score=int(float(emo_json.get("score", 60))),
        evidence=str(emo_json.get("evidence", ""))[:400]
    )

    # Agent handling capacity
    agent_raw = client.generate(system="You are a rigorous QA evaluator for support/sales calls.", user=_build_agent_report_prompt(transcript))
    agent_json = {}
    try:
        agent_json = try_load_json(agent_raw)
    except Exception:
        agent_json = {}
    agent = AgentServiceReport(
        score=int(float(agent_json.get("score", 0))),
        summary=str(agent_json.get("summary", "")).strip()[:800],
        strengths=[str(s) for s in (agent_json.get("strengths") or [])][:6],
        weaknesses=[str(s) for s in (agent_json.get("weaknesses") or [])][:6],
    )

    # Short summary paragraph
    summary_text = client.generate(
        system="You are a concise call summarizer.",
        user=_build_summary_prompt(transcript)
    )
    summary_text = (summary_text or "").strip()
    if len(summary_text.splitlines()) > 6:
        summary_text = "\n".join(summary_text.splitlines()[:6])

    # Client report via LLM
    client_raw = client.generate(
        system="You are a precise client report generator.",
        user=_build_client_report_prompt(transcript)
    )
    client_json = {}
    try:
        client_json = try_load_json(client_raw)
    except Exception:
        client_json = {}
    client_report = ClientReport(
        summary=str(client_json.get("summary", "")).strip()[:800] or f"Client appears {emotion.label.lower()} with key needs and objections noted.",
        emotion_label=emotion.label,
        emotion_confidence=emotion.confidence,
        needs=[str(x) for x in (client_json.get("needs") or [])][:6],
        objections=[str(x) for x in (client_json.get("objections") or [])][:6],
        satisfaction_score=int(float(client_json.get("satisfaction_score", max(50, emotion.score)))) if str(client_json.get("satisfaction_score", "")).strip() else max(50, emotion.score),
        intent=str(client_json.get("intent", "Undecided")),
        recommended_actions=[str(x) for x in (client_json.get("recommended_actions") or [])][:6],
    )

    # Overall score: blend rubric % (60%), agent (30%), emotion (10%)
    rubric_pct = int(round((basic_result.total_score / basic_result.total_points) * 100)) if basic_result.total_points else 0
    overall = int(round(rubric_pct * 0.6 + agent.score * 0.3 + emotion.score * 0.1))

    # Generate emotion explanation
    emotion_explanation = _generate_emotion_explanation(
        emotion.label, emotion.confidence, 0.7,  # Using emotion confidence as text confidence approximation
        emotion.label, emotion.label, 0.5, 0.5   # Simplified for text-only reports
    )

    return FinalReport(
        deal_id=deal_info.deal_id,
        overall_summary=summary_text,
        overall_score=overall,
        agent_summary=agent.summary,
        well_performed_areas=list(agent.strengths or []),
        areas_for_improvement=list(agent.weaknesses or []),
        client_summary=client_report.summary,
        call_emotion=emotion.label,
        emotion_explanation=emotion_explanation,
    )


def _generate_audio_only_report(segments: List["Segment"], deal_info: DealInfo) -> FinalReport:
    """Build a final report using only audio-derived metrics (no transcript semantics)."""
    metrics = _compute_audio_metrics(segments)
    agent_id = _choose_agent_speaker_id(metrics)
    client_id = _choose_client_speaker_id(metrics, agent_id)

    # Derive agent score from talk-time balance, monologues and pace
    agent_perf = 100
    if agent_id and agent_id in metrics.get("speakers", {}):
        share = metrics["talk_time_share"].get(agent_id, 0)
        # Ideal ~55% agent share
        agent_perf -= min(30, abs(share - 55) * 0.7)
        awpm = metrics["speakers"][agent_id].get("wpm", 0)
        if awpm < 110:
            agent_perf -= min(20, (110 - awpm) * 0.2)
        elif awpm > 170:
            agent_perf -= min(20, (awpm - 170) * 0.2)
        avg_seg = metrics["speakers"][agent_id].get("avg_seg_dur", 0)
        if avg_seg >= 25:
            agent_perf -= 10
    pauses = metrics.get("long_pauses", {}).get("count", 0)
    if pauses >= 6:
        agent_perf -= 10
    agent_perf = max(0, min(100, int(round(agent_perf))))

    # Client emotion from pace + pauses
    label = "Neutral"
    conf = 0.55
    emo_score = 70
    if client_id and client_id in metrics.get("speakers", {}):
        cwpm = metrics["speakers"][client_id].get("wpm", 0)
        if cwpm > 170:
            label, emo_score = "Agitated/Excited", 60
            conf = 0.65
        elif cwpm < 95 and pauses >= 3:
            label, emo_score = "Hesitant/Reserved", 55
            conf = 0.65
        else:
            label, emo_score = "Neutral", 70
            conf = 0.6

    agent_summary_lines = []
    if agent_id:
        agent_summary_lines.append(f"Agent talk share: {metrics['talk_time_share'].get(agent_id, 0)}%.")
        agent_summary_lines.append(f"Agent pace: {metrics['speakers'].get(agent_id, {}).get('wpm', 0)} WPM; avg segment {metrics['speakers'].get(agent_id, {}).get('avg_seg_dur', 0)}s.")
        agent_summary_lines.append(f"Long pauses: {pauses}.")
    agent_report = AgentServiceReport(
        score=agent_perf,
        summary=" ".join(agent_summary_lines)[:800] or "Audio reveals balanced participation and acceptable pace.",
        strengths=[s for s in [
            "Balanced talk-time" if agent_perf >= 75 else None,
            "Acceptable speaking pace" if agent_id and 110 <= metrics['speakers'][agent_id].get('wpm', 0) <= 170 else None,
        ] if s],
        weaknesses=[w for w in [
            "Dominates conversation" if agent_id and metrics['talk_time_share'].get(agent_id, 0) > 70 else None,
            "Long monologues" if agent_id and metrics['speakers'][agent_id].get('avg_seg_dur', 0) >= 25 else None,
            "Frequent long pauses" if pauses >= 6 else None,
            "Speaking too fast" if agent_id and metrics['speakers'][agent_id].get('wpm', 0) > 170 else None,
            "Speaking too slow" if agent_id and metrics['speakers'][agent_id].get('wpm', 0) < 110 else None,
        ] if w]
    )

    client_emotion = EmotionAnalysis(label=label, confidence=conf, score=emo_score, evidence="Audio-driven (pace/pauses)")

    # Minimal client report (audio-only)
    client_report = ClientReport(
        summary=f"Audio suggests the client is {label.lower()}.",
        emotion_label=label,
        emotion_confidence=conf,
        needs=[],
        objections=[],
        satisfaction_score=emo_score,
        intent="Undecided",
        recommended_actions=["Confirm key needs and objections on next call", "Gauge satisfaction and intent explicitly"],
    )

    # Summary: 3–4 lines from metrics
    dur = metrics.get("total_duration", 0)
    nsp = len(metrics.get("speakers", {}))
    agent_share = metrics.get("talk_time_share", {}).get(agent_id or "", 0)
    summary_lines = [
        f"Audio-only review for Deal {deal_info.deal_id}: duration {dur}s with {nsp} speakers.",
        f"Agent share {agent_share}% and pace {metrics['speakers'].get(agent_id, {}).get('wpm', 0)} WPM; long pauses {pauses}.",
        f"Client appears {label.lower()}.",
    ]
    summary_text = "\n".join(summary_lines)

    overall = int(round(agent_perf * 0.7 + emo_score * 0.3))
    
    # Generate emotion explanation for audio-only report
    emotion_explanation = f"Audio analysis detected {label.lower()} emotion with {conf:.1%} confidence based on vocal characteristics, speech patterns, and audio metrics."
    
    return FinalReport(
        deal_id=deal_info.deal_id,
        overall_summary=summary_text,
        overall_score=overall,
        agent_summary=agent_report.summary,
        well_performed_areas=list(agent_report.strengths or []),
        areas_for_improvement=list(agent_report.weaknesses or []),
        client_summary=client_report.summary,
        call_emotion=label,
        emotion_explanation=emotion_explanation,
    )

def _save_call_record(deal_info: DealInfo, transcript: str, unified_result: Dict, audio_file_path: Optional[str] = None):
    """Save complete call record to database"""
    conn = sqlite3.connect(get_db_path())
    cursor = conn.cursor()
    
    try:
        rubric_result = unified_result.get("rubric_result", {})
        final_report = unified_result.get("final_report", {})
        criteria_scores = unified_result.get("criteria_scores", [])
        
        cursor.execute('''
            INSERT OR REPLACE INTO call_records 
            (deal_id, client_name, sales_rep, call_date, transcript, audio_file_path,
             rubric_score, rubric_max_score, rubric_percentage, overall_score,
             report_data, criteria_scores, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ''', (
            deal_info.deal_id,
            deal_info.client_name,
            deal_info.sales_rep,
            deal_info.call_date,
            transcript,
            audio_file_path,
            rubric_result.get("total_score", 0),
            rubric_result.get("total_points", 100),
            unified_result.get("rubric_percentage", 0),
            unified_result.get("overall_score", 0),
            json.dumps(final_report),
            json.dumps(criteria_scores)
        ))
        
        conn.commit()
        logger.info(f"Saved call record for deal_id: {deal_info.deal_id}")
    except Exception as e:
        conn.rollback()
        logger.error(f"Error saving call record: {str(e)}")
        raise
    finally:
        conn.close()


def _save_deal_review(review: DealReviewResult, deal_info: DealInfo):
    """Save deal review to database"""
    conn = sqlite3.connect(get_db_path())
    cursor = conn.cursor()
    
    try:
        cursor.execute('''
            INSERT OR REPLACE INTO deal_reviews 
            (deal_id, client_name, sales_rep, call_date, transcript, deal_outcome, 
             overall_score, max_score, failure_reasons, rep_mistakes, improvement_suggestions, 
             key_insights, next_steps, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ''', (
            review.deal_id,
            deal_info.client_name,
            deal_info.sales_rep,
            deal_info.call_date,
            review.metadata.get('transcript', ''),
            review.deal_outcome,
            review.overall_score,
            review.max_score,
            json.dumps(review.failure_reasons),
            json.dumps(review.rep_mistakes),
            json.dumps(review.improvement_suggestions),
            review.key_insights,
            review.next_steps
        ))
        
        # Save criteria scores
        cursor.execute('DELETE FROM deal_criteria_scores WHERE deal_id = ?', (review.deal_id,))
        for criteria in review.criteria_scores:
            cursor.execute('''
                INSERT INTO deal_criteria_scores (deal_id, criteria_name, score, max_score, rationale)
                VALUES (?, ?, ?, ?, ?)
            ''', (
                review.deal_id,
                criteria['name'],
                criteria['score'],
                criteria['max_score'],
                criteria['rationale']
            ))
        
        conn.commit()
    finally:
        conn.close()

# API Endpoints

@app.post("/review-deal")
async def review_deal(req: DealReviewRequest):
    """Analyze a deal transcript and provide comprehensive review with caching"""
    logger.info(f"Processing deal review for deal_id: {req.deal_info.deal_id}")
    
    try:
        # Generate content hash for caching
        cfg = get_default_config()
        rubric = _load_rubric(cfg.rubric_path)
        content_hash = _hash_for_analysis(req.text, rubric)
        
        # Check cache first
        cached_result = _get_cached_analysis(content_hash, "deal_review", req.deal_info.deal_id)
        if cached_result:
            logger.info(f"Using cached deal review for deal_id: {req.deal_info.deal_id}")
            cached_result["cached"] = True
            return JSONResponse(cached_result)
        
        grader = _make_grader()
        review = _analyze_deal_transcript(req.text, req.deal_info, rubric, grader)
        _save_deal_review(review, req.deal_info)
        
        # Cache the result
        result_data = review.model_dump()
        _cache_analysis(content_hash, req.deal_info.deal_id, "deal_review", result_data)
        
        logger.info(f"Deal review completed and cached for deal_id: {req.deal_info.deal_id}")
        result_data["cached"] = False
        return JSONResponse(result_data)
        
    except Exception as e:
        logger.error(f"Deal review failed for deal_id {req.deal_info.deal_id}: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/generate-complete-report")
async def generate_complete_report(req: DealReviewRequest):
    """Generate complete report with all analyses in a single call and save to database."""
    logger.info(f"Generating complete report for deal_id: {req.deal_info.deal_id}")
    try:
        # Check if record already exists
        conn = sqlite3.connect(get_db_path())
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM call_records WHERE deal_id = ?', (req.deal_info.deal_id,))
        existing = cursor.fetchone()
        conn.close()
        
        if existing:
            # Return existing record
            columns = ['id', 'deal_id', 'client_name', 'sales_rep', 'call_date', 'transcript', 
                       'audio_file_path', 'rubric_score', 'rubric_max_score', 'rubric_percentage', 
                       'overall_score', 'report_data', 'criteria_scores', 'created_at', 'updated_at']
            record = dict(zip(columns, existing))
            criteria_data = json.loads(record.get("criteria_scores", "[]"))
            return JSONResponse({
                "deal_id": record.get("deal_id"),
                "transcript": record.get("transcript"),
                "rubric_result": {
                    "total_score": record.get("rubric_score", 0),
                    "total_points": record.get("rubric_max_score", 100),
                    "criteria": criteria_data
                },
                "final_report": json.loads(record.get("report_data", "{}")),
                "rubric_percentage": record.get("rubric_percentage", 0),
                "overall_score": record.get("overall_score", 0),
                "criteria_scores": criteria_data,
                "cached": True
            })
        
        # Generate new report
        grader = _make_grader()
        unified_result = _generate_unified_report(req.text, req.deal_info, grader)
        
        # Save to database
        _save_call_record(req.deal_info, req.text, unified_result)
        
        # Return complete result
        result = {
            "deal_id": req.deal_info.deal_id,
            "transcript": req.text,
            **unified_result,
            "cached": False
        }
        
        logger.info(f"Complete report generated and saved for deal_id: {req.deal_info.deal_id}")
        return JSONResponse(result)
    except Exception as e:
        logger.error(f"Complete report generation failed for deal_id {req.deal_info.deal_id}: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/call-records")
async def get_call_records(
    sales_rep: Optional[str] = None,
    limit: int = 100,
    offset: int = 0
):
    """Retrieve call records from database"""
    try:
        conn = sqlite3.connect(get_db_path())
        cursor = conn.cursor()
        
        if sales_rep:
            cursor.execute('''
                SELECT * FROM call_records 
                WHERE sales_rep = ? 
                ORDER BY created_at DESC 
                LIMIT ? OFFSET ?
            ''', (sales_rep, limit, offset))
        else:
            cursor.execute('''
                SELECT * FROM call_records 
                ORDER BY created_at DESC 
                LIMIT ? OFFSET ?
            ''', (limit, offset))
        
        records = cursor.fetchall()
        columns = ['id', 'deal_id', 'client_name', 'sales_rep', 'call_date', 'transcript', 
                   'audio_file_path', 'rubric_score', 'rubric_max_score', 'rubric_percentage', 
                   'overall_score', 'report_data', 'criteria_scores', 'created_at', 'updated_at']
        
        result = []
        for record in records:
            record_dict = dict(zip(columns, record))
            result.append({
                "id": record_dict["id"],
                "deal_id": record_dict["deal_id"],
                "client_name": record_dict["client_name"],
                "sales_rep": record_dict["sales_rep"],
                "call_date": record_dict["call_date"],
                "transcript": record_dict["transcript"],
                "rubric_score": record_dict["rubric_score"],
                "rubric_max_score": record_dict["rubric_max_score"],
                "rubric_percentage": record_dict["rubric_percentage"],
                "overall_score": record_dict["overall_score"],
                "final_report": json.loads(record_dict["report_data"] or "{}"),
                "criteria_scores": json.loads(record_dict["criteria_scores"] or "[]"),
                "created_at": record_dict["created_at"],
                "updated_at": record_dict["updated_at"]
            })
        
        # Get total count
        if sales_rep:
            cursor.execute('SELECT COUNT(*) FROM call_records WHERE sales_rep = ?', (sales_rep,))
        else:
            cursor.execute('SELECT COUNT(*) FROM call_records')
        total = cursor.fetchone()[0]
        
        conn.close()
        
        return JSONResponse({
            "records": result,
            "total": total,
            "limit": limit,
            "offset": offset
        })
    except Exception as e:
        logger.error(f"Error retrieving call records: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/call-records/{deal_id}")
async def get_call_record(deal_id: str):
	"""Get a specific call record by deal_id"""
	try:
		conn = sqlite3.connect(get_db_path())
		cursor = conn.cursor()
		cursor.execute('SELECT * FROM call_records WHERE deal_id = ?', (deal_id,))
		record = cursor.fetchone()
		conn.close()
		
		if not record:
			raise HTTPException(status_code=404, detail="Call record not found")
		
		columns = ['id', 'deal_id', 'client_name', 'sales_rep', 'call_date', 'transcript', 
		           'audio_file_path', 'rubric_score', 'rubric_max_score', 'rubric_percentage', 
		           'overall_score', 'report_data', 'criteria_scores', 'created_at', 'updated_at']
		record_dict = dict(zip(columns, record))
		
		return JSONResponse({
			"id": record_dict["id"],
			"deal_id": record_dict["deal_id"],
			"client_name": record_dict["client_name"],
			"sales_rep": record_dict["sales_rep"],
			"call_date": record_dict["call_date"],
			"transcript": record_dict["transcript"],
			"rubric_score": record_dict["rubric_score"],
			"rubric_max_score": record_dict["rubric_max_score"],
			"rubric_percentage": record_dict["rubric_percentage"],
			"overall_score": record_dict["overall_score"],
			"final_report": json.loads(record_dict["report_data"] or "{}"),
			"criteria_scores": json.loads(record_dict["criteria_scores"] or "[]"),
			"created_at": record_dict["created_at"],
			"updated_at": record_dict["updated_at"]
		})
	except HTTPException:
		raise
	except Exception as e:
		logger.error(f"Error retrieving call record: {str(e)}")
		raise HTTPException(status_code=500, detail=str(e))


@app.get("/call-records/stats/averages")
async def get_average_stats(sales_rep: Optional[str] = None):
    """Get average statistics for call records"""
    try:
        conn = sqlite3.connect(get_db_path())
        cursor = conn.cursor()
        
        if sales_rep:
            cursor.execute('''
                SELECT 
                    AVG(rubric_percentage) as avg_rubric_percentage,
                    AVG(overall_score) as avg_overall_score,
                    COUNT(*) as total_calls,
                    AVG(rubric_score) as avg_rubric_score
                FROM call_records 
                WHERE sales_rep = ?
            ''', (sales_rep,))
        else:
            cursor.execute('''
                SELECT 
                    AVG(rubric_percentage) as avg_rubric_percentage,
                    AVG(overall_score) as avg_overall_score,
                    COUNT(*) as total_calls,
                    AVG(rubric_score) as avg_rubric_score
                FROM call_records
            ''')
        
        result = cursor.fetchone()
        conn.close()
        
        return JSONResponse({
            "avg_rubric_percentage": round(result[0] or 0, 2),
            "avg_overall_score": round(result[1] or 0, 2),
            "total_calls": result[2] or 0,
            "avg_rubric_score": round(result[3] or 0, 2)
        })
    except Exception as e:
        logger.error(f"Error calculating averages: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/final-report")
async def final_report(req: DealReviewRequest):
    """Generate a concise final report: summary + aspect scores (emotion, agent) with caching."""
    logger.info(f"Generating final report for deal_id: {req.deal_info.deal_id}")
    try:
        # Generate content hash for caching
        cfg = get_default_config()
        rubric = _load_rubric(cfg.rubric_path)
        content_hash = _hash_for_analysis(req.text, rubric)
        
        # Check cache first
        cached_result = _get_cached_analysis(content_hash, "final_report", req.deal_info.deal_id)
        if cached_result:
            logger.info(f"Using cached final report for deal_id: {req.deal_info.deal_id}")
            cached_result["cached"] = True
            return JSONResponse(cached_result)
        
        grader = _make_grader()
        report = _generate_final_report(req.text, req.deal_info, grader)
        
        # Cache the result
        result_data = report.model_dump()
        _cache_analysis(content_hash, req.deal_info.deal_id, "final_report", result_data)
        
        logger.info(f"Final report generated and cached for deal_id: {req.deal_info.deal_id}")
        result_data["cached"] = False
        return JSONResponse(result_data)
    except Exception as e:
        logger.error(f"Final report generation failed for deal_id {req.deal_info.deal_id}: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

# Removed /review-deal-audio (not used by UI)


@app.post("/final-report-audio")
async def final_report_audio(
    deal_id: str,
    client_name: str,
    sales_rep: str,
    call_date: Optional[str] = None,
    file: UploadFile = File(...),
    agent_speaker_id: Optional[str] = None,
    transcript: Optional[str] = Form(None),
):
    """Generate final report directly from audio file."""
    logger.info(f"Generating final report (audio) for deal_id: {deal_id}")
    try:
        tmp_dir = Path(".tmp_audio")
        tmp_dir.mkdir(parents=True, exist_ok=True)
        audio_path = tmp_dir / file.filename

        # Read file once and compute hash for caching
        file_content = await file.read()
        file_hash = _get_file_hash(file_content)

        # Write to disk for downstream audio processing
        with audio_path.open("wb") as f_out:
            f_out.write(file_content)

        # Transcription: use cache if available
        cached_tx = _get_cached_transcription(file_hash)
        if cached_tx:
            transcript_text = cached_tx.get("transcript", "")
            language_code = cached_tx.get("language_code", "")
            # We still need diarized segments for metrics/stripping; run ASR but skip text assembly cost by reusing transcript_text
            asr = transcribe_audio_file(audio_path)
        else:
            asr = transcribe_audio_file(audio_path)
            transcript_text = segments_to_transcript_text(asr.segments)
            language_code = asr.language_code
            _cache_transcription(file_hash, file.filename, transcript_text, language_code)

        deal_info = DealInfo(
            deal_id=deal_id,
            client_name=client_name,
            sales_rep=sales_rep,
            call_date=call_date
        )
        # Use transcript from form if provided, otherwise use transcribed text
        final_transcript = transcript.strip() if transcript and transcript.strip() else transcript_text
        
        # Always score transcript if we have meaningful content (from form or transcription)
        unified_result = None
        if final_transcript and len(final_transcript) > 50:  # Has meaningful transcript
            cfg = get_default_config()
            grader = _make_grader()
            # Use unified report generation and save to database
            unified_result = _generate_unified_report(final_transcript, deal_info, grader)
            report_payload = unified_result.get("final_report", {})
            # Save to database
            _save_call_record(deal_info, final_transcript, unified_result, str(audio_path))
        else:
            # Audio-only report: cache by audio file hash to avoid recompute for same upload
            content_hash = f"audio-only|{file_hash}"
            cached = _get_cached_analysis(content_hash, "final_report_audio", deal_info.deal_id)
            if cached:
                report_payload = cached
            else:
                report = _generate_audio_only_report(asr.segments if 'asr' in locals() else [], deal_info)
                report_payload = report.model_dump()
                _cache_analysis(content_hash, deal_info.deal_id, "final_report_audio", report_payload)
        # Compute audio metrics and identify poor segments for stripping
        metrics = _compute_audio_metrics(asr.segments)
        agent_id = agent_speaker_id or _choose_agent_speaker_id(metrics)
        poor_segments = _identify_poor_segments(asr.segments, agent_id)
        # Debug metrics
        try:
            logger.info(f"Audio metrics: duration={metrics.get('total_duration')} share={metrics.get('talk_time_share')} pauses={metrics.get('long_pauses')}")
            print("[debug] audio_metrics:", metrics)
            print("[debug] agent_speaker_id:", agent_id)
        except Exception:
            pass

        # Build retained segments by excluding poor ones (agent only)
        retained = []
        for seg in asr.segments:
            if agent_id and seg.speaker_id == agent_id:
                # skip if marked poor
                if any(ps["start"] == float(seg.start) and ps["end"] == float(seg.end) for ps in poor_segments):
                    continue
            retained.append({"start": float(seg.start), "end": float(seg.end), "speaker_id": seg.speaker_id})

        # SER (Speech Emotion Recognition) using AWS SageMaker endpoints - COMMENTED OUT
        # Predict audio sentiment via SageMaker SER endpoint (replaces local HF model)
        # client_id = _choose_client_speaker_id(metrics, agent_id)
        # cfg = get_default_config()
        # # Full distribution for fusion
        # ser_dist = predict_emotion_distribution(audio_path)
        # if ser_dist:
        #     top = ser_dist[0]
        #     ser_label = str(top.get("label", "Neutral"))
        #     ser_conf = float(top.get("score", 0.5))
        # else:
        #     ser_label, ser_conf = ("Neutral", 0.5)
        # audio_sentiment = ser_label or "Neutral"
        # try:
        #     logger.info(f"SER base sentiment (SageMaker): {audio_sentiment} (p={ser_conf})")
        #     print("[debug] SER base (sagemaker):", {"label": ser_label, "confidence": ser_conf})
        # except Exception:
        #     pass

        # Wav2Vec2-based features (small summary)
        audio_feats = _summarize_audio_features(audio_path)

        # Compute text-based emotion from transcript (ASR transcript if none provided)
        text_src = transcript if (transcript and transcript.strip()) else transcript_text
        text_emotion_label = "Neutral"
        text_emotion_conf = 0.5
        try:
            cfg = get_default_config()
            client_llm = _make_llm_client(cfg.provider, cfg.region, cfg.model_id, cfg.temperature, cfg.max_tokens)
            emo_raw = client_llm.generate(system="You are a precise conversation analyst.", user=_build_emotion_prompt(text_src))
            emo_json = try_load_json(emo_raw)
            text_emotion_label = str(emo_json.get("label", "Neutral"))
            text_emotion_conf = float(emo_json.get("confidence", 0.5))
        except Exception:
            pass

        # SER emotion fusion - COMMENTED OUT (was combining SageMaker SER with text analysis)
        # Enhanced emotion fusion: Combine SageMaker SER with text analysis
        # def _map_text_label(lab: str) -> str:
        #     l = (lab or "").strip().lower()
        #     mapping = {
        #         "happy": "happy", "joy": "happy", "excited": "happy", "pleased": "happy",
        #         "neutral": "neutral", "calm": "neutral", "content": "neutral",
        #         "angry": "angry", "frustrated": "angry", "annoyed": "angry", "irritated": "angry",
        #         "sad": "sad", "sadness": "sad", "disappointed": "sad", "upset": "sad",
        #         "disgust": "disgust", "disgusted": "disgust",
        #         "fear": "fearful", "fearful": "fearful", "anxious": "fearful", "worried": "fearful", "confused": "fearful",
        #         "surprised": "surprised", "shock": "surprised", "amazed": "surprised",
        #         "mixed": "neutral", "uncertain": "neutral"
        #     }
        #     return mapping.get(l, "neutral")

        # # Build comprehensive audio probabilities from SageMaker SER
        # audio_probs: Dict[str, float] = {k: 0.0 for k in [
        #     "angry", "fearful", "happy", "neutral", "surprised", "sad", "disgust"
        # ]}
        # for it in (ser_dist or []):
        #     lab = str(it.get("label", "")).lower()
        #     if lab in audio_probs:
        #         try:
        #             audio_probs[lab] = float(it.get("score", 0.0))
        #         except Exception:
        #             pass

        # # Enhanced text emotion distribution with confidence scaling
        # mapped_text = _map_text_label(text_emotion_label)
        # text_probs = {k: 0.0 for k in audio_probs.keys()}
        # 
        # # Distribute text confidence more intelligently
        # primary_confidence = max(0.0, min(1.0, text_emotion_conf))
        # text_probs[mapped_text] = primary_confidence
        # 
        # # Add some probability to related emotions based on confidence
        # if primary_confidence > 0.3:
        #     related_emotions = {
        #         "happy": ["neutral"],
        #         "angry": ["fearful"],
        #         "sad": ["neutral", "fearful"],
        #         "fearful": ["neutral", "sad"],
        #         "surprised": ["happy", "neutral"],
        #         "neutral": [],
        #         "disgust": ["angry"]
        #     }
        #     for related in related_emotions.get(mapped_text, []):
        #         text_probs[related] = max(text_probs[related], primary_confidence * 0.3)

        # # Dynamic weighting based on confidence and content quality
        # audio_confidence = max(0.3, min(0.9, float(ser_conf or 0.5)))
        # text_confidence = max(0.3, min(0.9, float(text_emotion_conf or 0.5)))
        # 
        # # Boost audio weight if we have good audio data and text is uncertain
        # if audio_confidence > 0.7 and text_confidence < 0.6:
        #     audio_weight = 0.8
        #     text_weight = 0.2
        # # Boost text weight if audio is uncertain but text is confident
        # elif text_confidence > 0.7 and audio_confidence < 0.6:
        #     audio_weight = 0.2
        #     text_weight = 0.8
        # # Balanced approach for moderate confidences
        # else:
        #     w_sum = audio_confidence + text_confidence
        #     audio_weight = audio_confidence / w_sum if w_sum > 0 else 0.5
        #     text_weight = text_confidence / w_sum if w_sum > 0 else 0.5

        # # Fuse probabilities with dynamic weights
        # fused = {
        #     k: audio_weight * audio_probs.get(k, 0.0) + text_weight * text_probs.get(k, 0.0) 
        #     for k in audio_probs.keys()
        # }
        # 
        # # Find the dominant emotion
        # fused_label = max(fused.items(), key=lambda kv: kv[1])[0]
        # fused_conf = float(fused[fused_label])
        # 
        # # Ensure minimum confidence threshold
        # fused_conf = max(fused_conf, 0.3)

        # # Enhanced consolidation for more nuanced overall call emotion
        # def _consolidate_label(audio_top: str, text_raw: str, text_map: str, fused_lab: str) -> str:
        #     a = (audio_top or "").lower()
        #     t = (text_raw or "").lower()
        #     tm = (text_map or "").lower()
        #     
        #     # Complex emotion combinations
        #     if ("frustrat" in t or tm == "angry") and (a in ("fear", "fearful") or audio_probs.get("fearful", 0.0) >= 0.2):
        #         return "Distressed"
        #     elif ("confus" in t or "uncertain" in t) and (a == "neutral" or audio_probs.get("neutral", 0.0) >= 0.4):
        #         return "Uncertain"
        #     elif ("excit" in t or "pleased" in t) and (a == "happy" or audio_probs.get("happy", 0.0) >= 0.3):
        #         return "Enthusiastic"
        #     elif ("worried" in t or "anxious" in t) and (a in ("fearful", "neutral") or audio_probs.get("fearful", 0.0) >= 0.3):
        #         return "Concerned"
        #     elif ("disappoint" in t or "upset" in t) and (a in ("sad", "neutral") or audio_probs.get("sad", 0.0) >= 0.3):
        #         return "Dissatisfied"
        #     elif ("surpris" in t or "shock" in t) and (a == "surprised" or audio_probs.get("surprised", 0.0) >= 0.3):
        #         return "Surprised"
        #     
        #     # Single emotion mapping with context
        #     synonyms = {
        #         "fearful": "Anxious" if ("worri" in t or "concern" in t) else "Apprehensive",
        #         "angry": "Frustrated" if ("frustrat" in t) else "Irritated" if ("annoy" in t) else "Angry",
        #         "sad": "Disappointed" if ("disappoint" in t) else "Concerned" if ("concern" in t) else "Saddened",
        #         "disgust": "Displeased" if ("displeas" in t) else "Averse",
        #         "surprised": "Pleasantly Surprised" if ("pleas" in t) else "Surprised",
        #         "happy": "Pleased" if ("pleas" in t) else "Satisfied" if ("satisfi" in t) else "Happy",
        #         "neutral": "Professional" if ("thank" in t or "appreciat" in t) else "Neutral",
        #     }
        #     return synonyms.get(fused_lab, fused_lab.title())

        # consolidated_label = _consolidate_label(audio_sentiment, text_emotion_label, mapped_text, fused_label)

        # Use text-based emotion only (SER disabled)
        consolidated_label = text_emotion_label.title() if text_emotion_label else "Neutral"
        client_id = _choose_client_speaker_id(metrics, agent_id)

        # Generate detailed emotion explanation for text-only reports
        emotion_explanation = _generate_emotion_explanation(
            consolidated_label, 0.0, text_emotion_conf,
            "N/A", text_emotion_label, 0.0, 1.0
        )

        # Start with report payload (from cache or fresh)
        payload = report_payload.copy()
        payload.update({
            "call_emotion": consolidated_label,
            "emotion_explanation": emotion_explanation,
        })
        
        # Add scoring data if unified_result exists (transcript was scored)
        if unified_result:
            payload.update({
                "rubric_result": unified_result.get("rubric_result", {}),
                "criteria_scores": unified_result.get("criteria_scores", []),
                "rubric_percentage": unified_result.get("rubric_percentage", 0),
                "overall_score": unified_result.get("overall_score", 0),
            })
        
        payload.update({
            "audio_analysis": {
                "audio_metrics": metrics,
                "agent_speaker_id": agent_id,
                "client_speaker_id": client_id,
                "poor_segments": poor_segments,
                "retained_segments": retained,
                "audio_sentiment": consolidated_label,
                # SER prediction - COMMENTED OUT (was using AWS SageMaker endpoints)
                # "ser_prediction": {
                #     "label": consolidated_label,
                #     "confidence": fused_conf,
                #     "model": "sagemaker-ser",
                #     "raw_fused_label": fused_label.title(),
                #     "audio_top": {"label": audio_sentiment.title(), "confidence": ser_conf},
                #     "text_emotion": {"label": text_emotion_label, "confidence": text_emotion_conf, "mapped": mapped_text},
                #     "weights": {"audio": audio_weight, "text": text_weight},
                #     "distribution": ser_dist,
                # },
                "text_emotion": {"label": text_emotion_label, "confidence": text_emotion_conf},
                "audio_features": audio_feats,
            }
        })
        # Ensure JSON compliance (no NaN/Infinity etc.)
        return JSONResponse(_to_json_safe(payload))
    except Exception as e:
        logger.error(f"Final report (audio) failed for deal_id {deal_id}: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        try:
            if 'audio_path' in locals() and audio_path.exists():
                audio_path.unlink()
        except Exception:
            pass

@app.get("/deals")
async def list_deals():
    """Get list of all deal reviews"""
    conn = sqlite3.connect(get_db_path())
    cursor = conn.cursor()
    
    try:
        cursor.execute('''
            SELECT deal_id, client_name, sales_rep, call_date, deal_outcome, 
                   overall_score, max_score, created_at
            FROM deal_reviews 
            ORDER BY created_at DESC
        ''')
        
        deals = []
        for row in cursor.fetchall():
            percentage = (row[5] / row[6] * 100) if row[6] > 0 else 0
            deals.append(DealListItem(
                deal_id=row[0],
                client_name=row[1],
                sales_rep=row[2],
                call_date=row[3] or 'Not specified',
                deal_outcome=row[4],
                overall_score=row[5],
                percentage=round(percentage, 1),
                created_at=row[7]
            ).model_dump())
        
        return JSONResponse(deals)
    finally:
        conn.close()

@app.get("/deals/{deal_id}")
async def get_deal(deal_id: str):
    """Get specific deal review details"""
    conn = sqlite3.connect(get_db_path())
    cursor = conn.cursor()
    
    try:
        cursor.execute('SELECT * FROM deal_reviews WHERE deal_id = ?', (deal_id,))
        row = cursor.fetchone()
        
        if not row:
            raise HTTPException(status_code=404, detail="Deal not found")
        
        # Get criteria scores
        cursor.execute('SELECT * FROM deal_criteria_scores WHERE deal_id = ?', (deal_id,))
        criteria_rows = cursor.fetchall()
        
        criteria_scores = [{
            "name": cr[2],
            "score": cr[3],
            "max_score": cr[4],
            "rationale": cr[5]
        } for cr in criteria_rows]
        
        percentage = (row[7] / row[8] * 100) if row[8] > 0 else 0
        
        deal_review = DealReviewResult(
            deal_id=row[1],
            overall_score=row[7],
            max_score=row[8],
            percentage=round(percentage, 1),
            deal_outcome=row[6],
            failure_reasons=json.loads(row[9]) if row[9] else [],
            rep_mistakes=json.loads(row[10]) if row[10] else [],
            improvement_suggestions=json.loads(row[11]) if row[11] else [],
            key_insights=row[12] or '',
            next_steps=row[13] or '',
            criteria_scores=criteria_scores,
            metadata={"transcript": row[5]}
        )
        
        return JSONResponse(deal_review.model_dump())
    finally:
        conn.close()


@app.get("/deals/{deal_id}/comments")
async def get_deal_comments(deal_id: str):
    conn = sqlite3.connect(get_db_path())
    cursor = conn.cursor()
    try:
        cursor.execute('SELECT id, comment, created_at FROM deal_comments WHERE deal_id = ? ORDER BY created_at DESC', (deal_id,))
        rows = cursor.fetchall()
        return JSONResponse([{"id": r[0], "comment": r[1], "created_at": r[2]} for r in rows])
    finally:
        conn.close()


class NewComment(BaseModel):
    comment: str


@app.post("/deals/{deal_id}/comments")
async def add_deal_comment(deal_id: str, payload: NewComment):
    if not payload.comment or not payload.comment.strip():
        raise HTTPException(status_code=400, detail="Comment cannot be empty")
    conn = sqlite3.connect(get_db_path())
    cursor = conn.cursor()
    try:
        cursor.execute('INSERT INTO deal_comments (deal_id, comment) VALUES (?, ?)', (deal_id, payload.comment.strip()))
        conn.commit()
        return JSONResponse({"status": "ok"})
    finally:
        conn.close()

# Keep original endpoints for backward compatibility
@app.post("/score")
async def score_text(req: dict):
    """Original text scoring endpoint"""
    logger.info("Processing score request for text")
    cfg = get_default_config()
    rubric = _load_rubric(cfg.rubric_path)
    grader = _make_grader()
    result: EvaluationResult = grader.grade_transcript(
        req['text'],
        rubric,
        metadata={"file": "uploaded", "transcript": req['text']},
    )
    logger.info("Score request completed successfully")
    return JSONResponse(result.model_dump(mode="json"))

@app.post("/transcribe-audio")
async def transcribe_audio(file: UploadFile = File(...)):
    """Transcribe audio file to text with caching"""
    logger.info(f"Transcribing audio file: {file.filename}")
    try:
        # Read file content and generate hash
        file_content = await file.read()
        file_hash = _get_file_hash(file_content)
        
        # Check cache first
        cached_result = _get_cached_transcription(file_hash)
        if cached_result:
            logger.info(f"Using cached transcription for file: {file.filename}")
            payload = {
                "transcript": cached_result["transcript"],
                "language_code": cached_result["language_code"],
                "file": file.filename,
                "cached": True
            }
            return JSONResponse(payload)
        
        # Process file if not in cache
        tmp_dir = Path(".tmp_audio")
        tmp_dir.mkdir(parents=True, exist_ok=True)
        audio_path = tmp_dir / file.filename
        with audio_path.open("wb") as f_out:
            f_out.write(file_content)

        asr = transcribe_audio_file(audio_path)
        transcript_text = segments_to_transcript_text(asr.segments)
        
        # Cache the result
        _cache_transcription(file_hash, file.filename, transcript_text, asr.language_code)
        
        payload = {
            "transcript": transcript_text,
            "language_code": asr.language_code,
            "file": file.filename,
            "cached": False
        }
        logger.info(f"Transcription completed and cached for file: {file.filename}")
        return JSONResponse(payload)
    except ASRClientError as e:
        logger.error(f"ASR error for {file.filename}: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))
    except Exception as e:
        logger.error(f"Transcription failed for {file.filename}: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        try:
            if 'audio_path' in locals() and audio_path.exists():
                audio_path.unlink()
        except Exception:
            pass


"""Validation is merged into review responses. No separate endpoint needed."""

# Dashboard endpoints
@app.get("/dashboard/stats")
async def get_dashboard_stats():
    """Get dashboard statistics: total calls, average score, pass percentage"""
    conn = sqlite3.connect(get_db_path())
    cursor = conn.cursor()
    
    try:
        cursor.execute('''
            SELECT 
                COUNT(*) as total_calls,
                AVG(rubric_percentage) as avg_score,
                COUNT(CASE WHEN rubric_percentage >= 60 THEN 1 END) as passed_calls
            FROM call_records
        ''')
        
        row = cursor.fetchone()
        total_calls = row[0] or 0
        avg_score = round(row[1] or 0, 1)
        passed_calls = row[2] or 0
        pass_percentage = round((passed_calls / total_calls * 100) if total_calls > 0 else 0, 1)
        
        return JSONResponse({
            "total_calls": total_calls,
            "average_score": avg_score,
            "pass_percentage": pass_percentage
        })
    finally:
        conn.close()

@app.get("/dashboard/performance")
async def get_dashboard_performance():
    """Get monthly performance data for chart - average scores of all calls in each month"""
    conn = sqlite3.connect(get_db_path())
    cursor = conn.cursor()
    
    try:
        # Get last 5 months of data - calculate average scores of all calls in each month
        # Use rubric_percentage if available, otherwise calculate from rubric_score/rubric_max_score
        cursor.execute('''
            SELECT 
                strftime('%Y-%m', call_date) as month,
                AVG(
                    CASE 
                        WHEN rubric_percentage IS NOT NULL AND rubric_percentage > 0 
                        THEN rubric_percentage
                        WHEN rubric_score IS NOT NULL AND rubric_max_score IS NOT NULL AND rubric_max_score > 0
                        THEN (CAST(rubric_score AS REAL) / CAST(rubric_max_score AS REAL)) * 100
                        ELSE NULL
                    END
                ) as avg_score,
                COUNT(*) as call_count
            FROM call_records
            WHERE call_date IS NOT NULL
                AND (
                    (rubric_percentage IS NOT NULL AND rubric_percentage > 0)
                    OR (rubric_score IS NOT NULL AND rubric_max_score IS NOT NULL AND rubric_max_score > 0)
                )
            GROUP BY strftime('%Y-%m', call_date)
            HAVING call_count > 0
            ORDER BY month DESC
            LIMIT 5
        ''')
        
        rows = cursor.fetchall()
        
        # Map to month names and reverse to show oldest first
        month_names = ['Jan', 'Feb', 'March', 'April', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
        data = []
        
        for row in reversed(rows):
            month_str = row[0]  # YYYY-MM format
            avg_score = row[1] if row[1] is not None else 0
            call_count = row[2] if len(row) > 2 else 0
            
            try:
                year, month = month_str.split('-')
                month_idx = int(month) - 1
                month_name = month_names[month_idx] if 0 <= month_idx < 12 else month_str
            except:
                month_name = month_str
            data.append({
                "month": month_name,
                "score": round(avg_score, 1)
            })
        
        # If we have less than 5 months, pad with zeros or use default months
        if len(data) < 5:
            default_months = ['Jan', 'Feb', 'March', 'April', 'May']
            existing_months = [d['month'] for d in data]
            for i, month in enumerate(default_months[-5:]):
                if month not in existing_months:
                    data.insert(i, {"month": month, "score": 0})
            data = data[-5:]
        
        return JSONResponse(data)
    finally:
        conn.close()

@app.get("/dashboard/executives")
async def get_executive_scoreboard():
    """Get executive scoreboard ranked by average score"""
    conn = sqlite3.connect(get_db_path())
    cursor = conn.cursor()
    
    try:
        cursor.execute('''
            SELECT 
                sales_rep as name,
                AVG(rubric_percentage) as avg_score,
                COUNT(*) as call_count
            FROM call_records
            WHERE sales_rep IS NOT NULL AND sales_rep != ''
            GROUP BY sales_rep
            HAVING call_count > 0
            ORDER BY avg_score DESC
            LIMIT 10
        ''')
        
        rows = cursor.fetchall()
        executives = []
        
        for idx, row in enumerate(rows, 1):
            executives.append({
                "name": row[0] or "Unknown",
                "rank": idx,
                "score": round(row[1] or 0, 1)
            })
        
        return JSONResponse(executives)
    finally:
        conn.close()

@app.get("/dashboard/call-recordings")
async def get_latest_call_recordings(limit: int = 10):
    """Get latest call recordings from call_records table"""
    conn = sqlite3.connect(get_db_path())
    cursor = conn.cursor()
    
    try:
        cursor.execute('''
            SELECT 
                deal_id,
                sales_rep,
                call_date,
                transcript,
                overall_score,
                created_at
            FROM call_records
            WHERE sales_rep IS NOT NULL AND sales_rep != ''
            ORDER BY created_at DESC
            LIMIT ?
        ''', (limit,))
        
        rows = cursor.fetchall()
        recordings = []
        
        for row in rows:
            # Calculate duration from transcript (rough estimate: ~150 words per minute)
            transcript_text = row[3] or ""
            word_count = len(transcript_text.split())
            estimated_minutes = max(1, round(word_count / 150))
            
            # Format date
            call_date = row[2]  # Use call_date
            if call_date:
                try:
                    if isinstance(call_date, str):
                        # Try parsing different date formats
                        for fmt in ['%Y-%m-%d', '%Y-%m-%d %H:%M:%S', '%Y-%m-%dT%H:%M:%S']:
                            try:
                                dt = datetime.strptime(call_date.split()[0], fmt)
                                break
                            except:
                                continue
                        else:
                            dt = None
                    else:
                        dt = call_date
                    
                    if dt:
                        # Format as "December 4th" style
                        day = dt.day
                        month_name = dt.strftime('%B')
                        suffix = "th"
                        if day % 10 == 1 and day != 11:
                            suffix = "st"
                        elif day % 10 == 2 and day != 12:
                            suffix = "nd"
                        elif day % 10 == 3 and day != 13:
                            suffix = "rd"
                        date_str = f"{month_name} {day}{suffix}"
                    else:
                        date_str = str(call_date)
                except Exception as e:
                    date_str = str(call_date) if call_date else "Not specified"
            else:
                date_str = "Not specified"
            
            # Use deal_id as call record identifier
            call_record = row[0] or "Unknown"
            
            recordings.append({
                "executive_name": row[1] or "Unknown",
                "call_record": call_record,
                "date": date_str,
                "duration": f"{estimated_minutes}min"
            })
        
        return JSONResponse(recordings)
    finally:
        conn.close()

@app.get("/dashboard/charts/pie")
async def get_pie_chart_data():
    """Get pie chart data for executive board - uses same logic as filtered but without filters"""
    # Use the filtered endpoint logic with no filters (All agents)
    return await get_filtered_pie_chart_data(agent=None, team=None)

@app.get("/dashboard/charts/bar")
async def get_bar_chart_data():
    """Get bar chart data for executive board - uses same logic as filtered but without filters"""
    # Use the filtered endpoint logic with no filters (All agents)
    return await get_filtered_bar_chart_data(agent=None, team=None)

@app.get("/dashboard/call-recordings/all")
async def get_all_call_recordings(agent: str = None):
    """Get all call recordings for Executive Board history, optionally filtered by agent"""
    conn = sqlite3.connect(get_db_path())
    cursor = conn.cursor()
    
    try:
        # Build query with optional agent filter
        query = '''
            SELECT 
                deal_id,
                sales_rep,
                call_date,
                transcript,
                overall_score,
                rubric_max_score,
                created_at
            FROM call_records
            WHERE sales_rep IS NOT NULL AND sales_rep != ''
        '''
        params = []
        
        if agent and agent != 'All':
            query += ' AND sales_rep = ?'
            params.append(agent)
        
        query += ' ORDER BY created_at DESC'
        
        cursor.execute(query, params)
        
        rows = cursor.fetchall()
        recordings = []
        
        for row in rows:
            # Calculate duration from transcript (rough estimate: ~150 words per minute)
            transcript_text = row[3] or ""
            word_count = len(transcript_text.split())
            estimated_minutes = max(1, round(word_count / 150))
            
            # Format date
            call_date = row[2]
            if call_date:
                try:
                    if isinstance(call_date, str):
                        for fmt in ['%Y-%m-%d', '%Y-%m-%d %H:%M:%S', '%Y-%m-%dT%H:%M:%S']:
                            try:
                                dt = datetime.strptime(call_date.split()[0], fmt)
                                break
                            except:
                                continue
                        else:
                            dt = None
                    else:
                        dt = call_date
                    
                    if dt:
                        day = dt.day
                        month_name = dt.strftime('%B')
                        suffix = "th"
                        if day % 10 == 1 and day != 11:
                            suffix = "st"
                        elif day % 10 == 2 and day != 12:
                            suffix = "nd"
                        elif day % 10 == 3 and day != 13:
                            suffix = "rd"
                        date_str = f"{month_name} {day}{suffix}"
                    else:
                        date_str = str(call_date)
                except Exception as e:
                    date_str = str(call_date) if call_date else "Not specified"
            else:
                date_str = "Not specified"
            
            call_record = row[0] or "Unknown"
            
            recordings.append({
                "executive_name": row[1] or "Unknown",
                "call_record": call_record,
                "date": date_str,
                "duration": f"{estimated_minutes}min",
                "deal_id": call_record,
                "sales_rep": row[1] or "Unknown"
            })
        
        return JSONResponse(recordings)
    finally:
        conn.close()

@app.get("/dashboard/filters/agents")
async def get_agents_list():
    """Get list of all agents for filter dropdown"""
    conn = sqlite3.connect(get_db_path())
    cursor = conn.cursor()
    
    try:
        cursor.execute('''
            SELECT DISTINCT sales_rep
            FROM call_records
            WHERE sales_rep IS NOT NULL AND sales_rep != ''
            ORDER BY sales_rep
        ''')
        
        agents = [row[0] for row in cursor.fetchall()]
        return JSONResponse(agents)
    finally:
        conn.close()

@app.get("/dashboard/filters/teams")
async def get_teams_list():
    """Get list of all teams for filter dropdown"""
    # For now, return empty list since team field doesn't exist in schema
    # This can be extended later when team field is added
    return JSONResponse([])

@app.get("/dashboard/charts/pie/filtered")
async def get_filtered_pie_chart_data(agent: Optional[str] = None, team: Optional[str] = None):
    """Get pie chart data (main categories average) with filters"""
    conn = sqlite3.connect(get_db_path())
    cursor = conn.cursor()
    
    try:
        # Category mapping
        category_map = {
            'Greetings': ['Greeting & Introduced Self', 'Brand Intro', 'Purpose of Call', 'Reaching Decision Maker/RPC'],
            'Project Knowledge': ['Effective Probing', 'Project Knowledge', 'Objection Handling', 'Follow Up'],
            'Process Knowledge': ['Call Control', 'Disposition'],
            'Soft Skills': ['Enthusiasm', 'Active Listening', 'Confidence', 'Professional', 'Language and Grammar', 'Clarity of Speech', 'Tone and Voice Modulation'],
            'Closing': ['Thanking Customer', 'Closing Script']
        }
        
        # Build WHERE clause for filters - use call_records table
        where_clauses = []
        params = []
        
        if agent and agent != 'All':
            where_clauses.append("cr.sales_rep = ?")
            params.append(agent)
        
        # Team filter would go here when team field is added
        # if team:
        #     where_clauses.append("cr.team = ?")
        #     params.append(team)
        
        where_sql = " AND ".join(where_clauses) if where_clauses else "1=1"
        
        # Get all deal_ids matching filters from call_records
        cursor.execute(f'''
            SELECT DISTINCT cr.deal_id, cr.criteria_scores
            FROM call_records cr
            WHERE {where_sql} AND cr.criteria_scores IS NOT NULL AND cr.criteria_scores != ''
        ''', params)
        
        rows = cursor.fetchall()
        
        if not rows:
            return JSONResponse([])
        
        # Parse criteria_scores JSON from call_records and also check deal_criteria_scores as fallback
        all_criteria_data = []
        deal_ids = []
        
        for row in rows:
            deal_id = row[0]
            criteria_json = row[1]
            deal_ids.append(deal_id)
            
            # Try to parse JSON from call_records
            if criteria_json:
                try:
                    criteria_list = json.loads(criteria_json)
                    for crit in criteria_list:
                        # Use points_awarded and max_points (as stored in JSON)
                        # points_awarded is the actual numeric score (0 to max_points)
                        points = crit.get('points_awarded', 0)
                        max_points = crit.get('max_points', 0)
                        all_criteria_data.append({
                            'deal_id': deal_id,
                            'criteria_name': crit.get('name', ''),
                            'score': int(points) if points is not None else 0,
                            'max_score': int(max_points) if max_points is not None else 0
                        })
                except:
                    pass
        
        # Also get from deal_criteria_scores for deals not in call_records or as supplement
        if deal_ids:
            placeholders = ','.join(['?'] * len(deal_ids))
            cursor.execute(f'''
                SELECT deal_id, criteria_name, score, max_score
                FROM deal_criteria_scores
                WHERE deal_id IN ({placeholders})
            ''', deal_ids)
            
            for row in cursor.fetchall():
                # Only add if not already in all_criteria_data
                if not any(d['deal_id'] == row[0] and d['criteria_name'] == row[1] for d in all_criteria_data):
                    all_criteria_data.append({
                        'deal_id': row[0],
                        'criteria_name': row[1],
                        'score': row[2] or 0,
                        'max_score': row[3] or 0
                    })
        
        if not all_criteria_data:
            return JSONResponse([])
        
        # Group by deal_id first, then calculate category points per call
        deals_data = {}
        for crit_data in all_criteria_data:
            deal_id = crit_data['deal_id']
            criteria_name = crit_data['criteria_name']
            score = crit_data['score']
            max_score = crit_data['max_score']
            
            if deal_id not in deals_data:
                deals_data[deal_id] = {cat: {'score': 0, 'max_score': 0} for cat in category_map.keys()}
            
            # Find which category this criteria belongs to
            for category, criteria_list in category_map.items():
                if any(crit in criteria_name for crit in criteria_list):
                    deals_data[deal_id][category]['score'] += score
                    deals_data[deal_id][category]['max_score'] += max_score
                    break
        
        # Calculate average points for each category across all filtered calls
        # For each category:
        #   1. For each call, sum all subcategory scores within that category
        #   2. Then average across all calls: (sum1 + sum2 + ...) / number_of_calls
        # Example: If Lakshmi has 1 call with Greetings subcategories totaling 5 points,
        #          average = 5 / 1 = 5 points
        #          If Lakshmi has 2 calls with Greetings totals [5, 3],
        #          average = (5 + 3) / 2 = 4 points
        category_points = {cat: {'total_score': 0, 'count': 0} for cat in category_map.keys()}
        for deal_id, categories in deals_data.items():
            for category, totals in categories.items():
                if totals['max_score'] > 0:  # Only count if category has criteria
                    # Sum the category points from this call (already summed subcategories)
                    category_points[category]['total_score'] += totals['score']
                    # Count how many calls have this category
                    category_points[category]['count'] += 1
        
        # Calculate averages and format data - return points, not percentages
        data = []
        colors = {
            'Greetings': '#ff6b9d',
            'Project Knowledge': '#4ecdc4',
            'Process Knowledge': '#95e1d3',
            'Soft Skills': '#f38181',
            'Closing': '#aa96da'
        }
        
        for category, points_data in category_points.items():
            if points_data['count'] > 0:
                # Average points = sum of all category points from filtered calls / number of calls
                avg_points = points_data['total_score'] / points_data['count']
                data.append({
                    "label": category,
                    "value": round(avg_points, 1),
                    "color": colors.get(category, '#999999')
                })
        
        return JSONResponse(data)
    finally:
        conn.close()

@app.get("/dashboard/charts/bar/filtered")
async def get_filtered_bar_chart_data(agent: Optional[str] = None, team: Optional[str] = None):
    """Get bar chart data (subcategories average) with filters"""
    conn = sqlite3.connect(get_db_path())
    cursor = conn.cursor()
    
    try:
        # Build WHERE clause for filters - use call_records table
        where_clauses = []
        params = []
        
        if agent and agent != 'All':
            where_clauses.append("cr.sales_rep = ?")
            params.append(agent)
        
        # Team filter would go here when team field is added
        # if team:
        #     where_clauses.append("cr.team = ?")
        #     params.append(team)
        
        where_sql = " AND ".join(where_clauses) if where_clauses else "1=1"
        
        # Get all deal_ids and criteria_scores matching filters from call_records
        cursor.execute(f'''
            SELECT DISTINCT cr.deal_id, cr.criteria_scores
            FROM call_records cr
            WHERE {where_sql} AND cr.criteria_scores IS NOT NULL AND cr.criteria_scores != ''
        ''', params)
        
        rows = cursor.fetchall()
        
        if not rows:
            return JSONResponse([])
        
        # Parse criteria_scores JSON from call_records
        all_criteria_data = []
        deal_ids = []
        
        for row in rows:
            deal_id = row[0]
            criteria_json = row[1]
            deal_ids.append(deal_id)
            
            # Try to parse JSON from call_records
            if criteria_json:
                try:
                    criteria_list = json.loads(criteria_json)
                    for crit in criteria_list:
                        # Use points_awarded and max_points (as stored in JSON)
                        # points_awarded is the actual numeric score (0 to max_points)
                        points = crit.get('points_awarded', 0)
                        max_points = crit.get('max_points', 0)
                        all_criteria_data.append({
                            'criteria_name': crit.get('name', ''),
                            'score': int(points) if points is not None else 0,
                            'max_score': int(max_points) if max_points is not None else 0
                        })
                except:
                    pass
        
        # Also get from deal_criteria_scores as fallback
        if deal_ids:
            placeholders = ','.join(['?'] * len(deal_ids))
            cursor.execute(f'''
                SELECT criteria_name, score, max_score
                FROM deal_criteria_scores
                WHERE deal_id IN ({placeholders})
            ''', deal_ids)
            
            for row in cursor.fetchall():
                all_criteria_data.append({
                    'criteria_name': row[0],
                    'score': row[1] or 0,
                    'max_score': row[2] or 0
                })
        
        if not all_criteria_data:
            return JSONResponse([])
        
        # Group by criteria_name and calculate average points (not percentages)
        # For each subcategory (criteria):
        #   1. Collect all scores for that criteria from filtered calls
        #   2. Average: (score1 + score2 + ...) / number_of_calls
        # Example: If Lakshmi has 1 call with "Brand Intro" score 3,
        #          average = 3 / 1 = 3 points
        #          If Lakshmi has 3 calls with "Brand Intro" scores [3, 2, 3],
        #          average = (3 + 2 + 3) / 3 = 2.67 points
        criteria_data = {}
        for crit_data in all_criteria_data:
            criteria_name = crit_data['criteria_name']
            score = crit_data['score']
            
            if criteria_name and criteria_name not in criteria_data:
                criteria_data[criteria_name] = {'scores': [], 'count': 0}
            
            if criteria_name:
                # Store actual points from each call for this criteria
                criteria_data[criteria_name]['scores'].append(score)
                criteria_data[criteria_name]['count'] += 1
        
        # Calculate averages - return points, not percentages
        # Average = sum of all scores for this criteria across all filtered calls / number of calls
        data = []
        colors = ['#ff6b9d', '#4ecdc4', '#95e1d3', '#f38181', '#aa96da', '#c7ceea', '#ffd3a5', '#fd9853']
        
        for idx, (criteria_name, values) in enumerate(criteria_data.items()):
            if values['scores']:
                # Average points across all filtered calls for this subcategory
                avg_points = sum(values['scores']) / len(values['scores'])
                data.append({
                    "index": idx,
                    "name": criteria_name,
                    "score": round(avg_points, 1),
                    "color": colors[idx % len(colors)]
                })
        
        # Sort by score descending
        data.sort(key=lambda x: x['score'], reverse=True)
        
        return JSONResponse(data)
    finally:
        conn.close()

@app.post("/admin/cleanup-database")
async def cleanup_database_endpoint():
    """Admin endpoint to clean up database - remove all calls except Lakshmi's"""
    try:
        cleanup_non_lakshmi_calls()
        return JSONResponse({"status": "success", "message": "Database cleaned up - only Lakshmi's calls remain"})
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Cleanup failed: {str(e)}")
