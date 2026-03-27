"""
Audio → Emotion → LLM Analysis Pipeline
=========================================
Full pipeline for AI-powered call audit system.

Flow:
    Soniox transcript segments + audio file
        → emotion endpoint  →  {start, end, emotion} per chunk
        → align emotions to transcript segments by timestamp overlap
        → stage tagging (start / mid / close thirds)
        → OpenAI structured analysis
        → agent score + concise report

Entry point:
    run_full_pipeline(segments, audio_path) -> Dict

──────────────────────────────────────────────────────────────────────────────
EMOTION ENDPOINT — HOW TO SWITCH
──────────────────────────────────────────────────────────────────────────────
Set env var EMOTION_MODE to control how emotions are fetched:

    EMOTION_MODE=http          (default) POST audio file to EMOTION_ENDPOINT_URL
    EMOTION_MODE=integration   import and call analyze_audio_emotions() from integration.py

No other code changes needed when integration.py is ready.
──────────────────────────────────────────────────────────────────────────────
"""

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
load_dotenv(override=True)

import requests
from openai import OpenAI

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Config
# ─────────────────────────────────────────────────────────────────────────────

# "http"        → POST audio to REST endpoint
# "integration" → call integration.analyze_audio_emotions() directly
EMOTION_MODE: str = os.getenv("EMOTION_MODE", "http")

EMOTION_ENDPOINT_URL: str = os.getenv(
    "EMOTION_ENDPOINT_URL", "http://localhost:8001/analyze-emotion"
)

OPENAI_API_KEY: str  = os.getenv("AZURE_KEY") or os.getenv("OPENAI_API_KEY", "")
OPENAI_BASE_URL: str = os.getenv("AZURE_ENDPOINT", "https://api.openai.com/v1")
OPENAI_MODEL: str    = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

# Emotion labels from the Whisper-based SER model (firdhokk)
VALID_EMOTIONS: List[str]    = ["happy", "sad", "angry", "neutral", "disgust", "fearful", "surprised"]
NEGATIVE_EMOTIONS: List[str] = ["angry", "sad", "fearful", "disgust"]

# Soft skill weights for overall agent score (must sum to 1.0)
SKILL_WEIGHTS: Dict[str, float] = {
    "empathy":          0.25,
    "tone":             0.25,
    "modulation":       0.15,
    "professionalism":  0.20,
    "active_listening": 0.15,
}

# Points awarded per rating level
RATING_POINTS: Dict[str, int] = {
    "good":              100,
    "needs_improvement":  50,
    "poor":                0,
}


# ─────────────────────────────────────────────────────────────────────────────
# Service 1 — Emotion endpoint abstraction
# ─────────────────────────────────────────────────────────────────────────────

def _parse_emotion_response(data: Any) -> Dict[str, Any]:
    """
    Parse the confirmed emotion endpoint response schema into a normalised dict.

    Confirmed endpoint output shape:
    {
        "summary":              str,
        "dominant_emotion":     str,
        "emotion_distribution": { "happy": float, "sad": float, ... },   # percentages
        "emotion_durations":    { "happy": float, ... },                  # seconds
        "transitions":          [ {"from": str, "to": str, "timestamp": float} ],
        "segments":             [ {"text": str, "emotion": str, "start": float,
                                   "end": float, "duration": float} ]
    }

    Returns a normalised dict:
    {
        "chunks":              List[Dict]   — the segments list, ready for alignment
        "dominant_emotion":    str
        "emotion_distribution": Dict
        "emotion_durations":   Dict
        "transitions":         List[Dict]
        "summary":             str
    }
    """
    empty: Dict[str, Any] = {
        "chunks": [], "dominant_emotion": "neutral",
        "emotion_distribution": {}, "emotion_durations": {},
        "transitions": [], "summary": "",
    }

    if not isinstance(data, dict):
        logger.warning("Emotion endpoint returned unexpected type: %s", type(data))
        return empty

    chunks = data.get("segments") or []
    if not isinstance(chunks, list):
        chunks = []

    return {
        "chunks":               chunks,
        "dominant_emotion":     (data.get("dominant_emotion") or "neutral").lower().strip(),
        "emotion_distribution": data.get("emotion_distribution") or {},
        "emotion_durations":    data.get("emotion_durations")    or {},
        "transitions":          data.get("transitions")          or [],
        "summary":              data.get("summary")              or "",
    }


def _fetch_via_http(audio_path: Path) -> Dict[str, Any]:
    """POST the audio file to the REST emotion endpoint and return parsed response."""
    with open(audio_path, "rb") as f:
        response = requests.post(
            EMOTION_ENDPOINT_URL,
            files={"file": (audio_path.name, f, "audio/mpeg")},
            timeout=120,
        )
    response.raise_for_status()
    return _parse_emotion_response(response.json())


def _fetch_via_integration(
    audio_path: Path,
    segments: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Call integration.py directly — passes speaker segments for per-dialogue splitting.
    """
    from .integration import analyze_audio_emotions  # noqa: PLC0415
    return _parse_emotion_response(analyze_audio_emotions(str(audio_path), segments))


def _get_emotions_from_endpoint(
    audio_path: Path,
    segments: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Route to the correct emotion source based on EMOTION_MODE.

    Always returns the full parsed emotion response dict:
    {
        "chunks":               List[Dict]   — segments for timestamp alignment
        "dominant_emotion":     str
        "emotion_distribution": Dict         — percentage per emotion
        "emotion_durations":    Dict         — total seconds per emotion
        "transitions":          List[Dict]   — emotional shift events
        "summary":              str          — endpoint-generated summary
    }
    Returns an empty-safe dict on any failure so the pipeline always continues.
    """
    _empty: Dict[str, Any] = {
        "chunks": [], "dominant_emotion": "neutral",
        "emotion_distribution": {}, "emotion_durations": {},
        "transitions": [], "summary": "",
    }

    if not audio_path.exists():
        logger.error("Audio file not found: %s", audio_path)
        return _empty

    try:
        if EMOTION_MODE == "integration":
            logger.info("Emotion mode: integration.py direct call")
            result = _fetch_via_integration(audio_path, segments)
        else:
            logger.info("Emotion mode: HTTP → %s", EMOTION_ENDPOINT_URL)
            result = _fetch_via_http(audio_path)

        logger.info(
            "Emotion endpoint — %d chunks | dominant: %s | transitions: %d",
            len(result["chunks"]),
            result["dominant_emotion"],
            len(result["transitions"]),
        )
        return result

    except requests.exceptions.ConnectionError:
        logger.warning("Emotion endpoint unreachable at %s.", EMOTION_ENDPOINT_URL)
        return _empty
    except requests.exceptions.Timeout:
        logger.warning("Emotion endpoint timed out.")
        return _empty
    except ImportError:
        logger.warning("integration.py not yet available — emotions will be skipped.")
        return _empty
    except Exception as exc:
        logger.warning("Emotion endpoint error: %s", exc)
        return _empty


# ─────────────────────────────────────────────────────────────────────────────
# Service 2 — Timestamp alignment
# ─────────────────────────────────────────────────────────────────────────────

def _normalise_time(value: Any) -> float:
    """
    Convert a time value to seconds.
    Handles both milliseconds (4200 → 4.2) and seconds (4.2) automatically.
    Heuristic: value >= 1000 is treated as milliseconds.
    """
    v = float(value or 0.0)
    return v / 1000.0 if v >= 1000.0 else v


def _find_dominant_emotion(
    seg_start: float,
    seg_end: float,
    emotion_chunks: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Find the emotion chunk with the longest overlap with a transcript segment.

    overlap = min(seg_end, chunk_end) - max(seg_start, chunk_start)
    Winner  = chunk with greatest positive overlap.

    Returns:
        {"emotion": str, "emotion_source": "aligned" | "fallback"}
    """
    best_emotion: Optional[str] = None
    best_overlap: float = 0.0

    for chunk in emotion_chunks:
        chunk_start = _normalise_time(chunk.get("start") or chunk.get("start_time") or 0)
        chunk_end   = _normalise_time(chunk.get("end")   or chunk.get("end_time")   or 0)
        emotion_raw = (chunk.get("emotion") or chunk.get("label") or "neutral").lower().strip()
        emotion     = emotion_raw if emotion_raw in VALID_EMOTIONS else "neutral"

        overlap = min(seg_end, chunk_end) - max(seg_start, chunk_start)
        if overlap > best_overlap:
            best_overlap = overlap
            best_emotion = emotion

    if best_emotion:
        return {"emotion": best_emotion, "emotion_source": "aligned"}
    return {"emotion": "neutral", "emotion_source": "fallback"}


def align_emotions_to_segments(
    segments: List[Dict[str, Any]],
    emotion_response: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """
    Attach emotion data to each Soniox segment by time-range overlap.

    Args:
        segments:         Soniox transcript segments.
        emotion_response: Full parsed emotion response from _get_emotions_from_endpoint().
                          Uses emotion_response["chunks"] for alignment.

    Adds to each segment:
        emotion        — dominant emotion for that segment's time window
        emotion_source — "aligned" (audio-matched) | "fallback" (no overlap found)
    """
    if not segments:
        logger.warning("align_emotions_to_segments: empty segment list.")
        return []

    emotion_chunks = emotion_response.get("chunks", [])

    if not emotion_chunks:
        logger.warning("No emotion chunks available — all segments default to neutral.")
        return [
            {**seg, "emotion": "neutral", "emotion_source": "fallback"}
            for seg in segments
        ]

    enriched: List[Dict[str, Any]] = []
    aligned_count = 0

    for seg in segments:
        start = float(seg.get("start_time", 0.0))
        end   = float(seg.get("end_time",   0.0))
        emotion_data = _find_dominant_emotion(start, end, emotion_chunks)
        if emotion_data["emotion_source"] == "aligned":
            aligned_count += 1
        enriched.append({**seg, **emotion_data})

    logger.info(
        "Emotion alignment — %d/%d segments matched.", aligned_count, len(segments)
    )
    return enriched


# ─────────────────────────────────────────────────────────────────────────────
# Service 3 — Stage tagging
# ─────────────────────────────────────────────────────────────────────────────

def _get_stage(start_time: float, total_duration: float) -> str:
    """0-33% → start | 34-66% → mid | 67-100% → close"""
    if total_duration <= 0:
        return "start"
    ratio = start_time / total_duration
    if ratio <= 0.33:
        return "start"
    elif ratio <= 0.66:
        return "mid"
    else:
        return "close"


def tag_stages(enriched_segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Add a stage field (start / mid / close) to every enriched segment."""
    if not enriched_segments:
        return []

    total_duration: float = max(
        (s.get("end_time", 0.0) for s in enriched_segments), default=0.0
    )
    logger.info("Stage tagging — total duration: %.2fs", total_duration)

    staged = []
    counts: Dict[str, int] = {"start": 0, "mid": 0, "close": 0}
    for seg in enriched_segments:
        stage = _get_stage(seg.get("start_time", 0.0), total_duration)
        counts[stage] += 1
        staged.append({**seg, "stage": stage})

    logger.info("Stage distribution: %s", counts)
    return staged


# ─────────────────────────────────────────────────────────────────────────────
# Service 4 — OpenAI analysis
# ─────────────────────────────────────────────────────────────────────────────

def _build_openai_prompt(
    staged_segments: List[Dict[str, Any]],
    emotion_response: Dict[str, Any],
) -> str:
    """
    Build the enriched transcript block + instructions sent to OpenAI.
    Injects pre-computed emotion context (dominant emotion, distribution,
    transitions) from the emotion endpoint to give OpenAI richer signal.

    Line format:
        [start-end s] [STAGE]  Speaker | emotion | "text"
    """
    lines: List[str] = []
    for seg in staged_segments:
        start   = seg.get("start_time", 0.0)
        end     = seg.get("end_time",   0.0)
        stage   = seg.get("stage",    "unknown").upper()
        speaker = seg.get("speaker",  "Unknown")
        text    = seg.get("text",     "")
        emotion = seg.get("emotion",  "neutral")
        tag     = "" if seg.get("emotion_source") == "aligned" else " [inferred]"
        lines.append(
            f"[{start:.1f}s-{end:.1f}s] [{stage}] "
            f"{speaker} | emotion: {emotion}{tag} | \"{text}\""
        )

    transcript_block = "\n".join(lines)

    # Pre-computed context from the emotion endpoint
    dominant     = emotion_response.get("dominant_emotion", "neutral")
    distribution = emotion_response.get("emotion_distribution", {})
    transitions  = emotion_response.get("transitions", [])

    dist_lines = "\n".join(
        f"  {emotion}: {pct:.1f}%"
        for emotion, pct in sorted(distribution.items(), key=lambda x: -x[1])
    ) or "  Not available"

    transition_lines = "\n".join(
        f"  {t.get('from')} → {t.get('to')} at {t.get('timestamp', 0.0):.1f}s"
        for t in transitions[:20]  # cap to keep prompt size reasonable
    ) or "  None detected"

    prompt = f"""You are an expert QA coach for a real estate pre-sales call audit system.

You will receive:
1. An enriched call transcript (text + speaker + detected emotion per segment)
2. Pre-computed emotion analytics from the audio analysis system

Use BOTH sources together. The emotion analytics give you the overall picture;
the transcript gives you the exact evidence for each finding.

═══════════════════════════════════════
EMOTION ANALYTICS (pre-computed)
═══════════════════════════════════════
Dominant emotion across call : {dominant}

Emotion distribution:
{dist_lines}

Emotional transitions (shifts detected in audio):
{transition_lines}
═══════════════════════════════════════
ENRICHED TRANSCRIPT
═══════════════════════════════════════
Each line: [timestamp] [STAGE] Speaker | emotion | "text"
Stages: START = first 33%, MID = 34-66%, CLOSE = final 67-100%
Emotions from audio analysis. Lines marked [inferred] had no audio match.

{transcript_block}
═══════════════════════════════════════

YOUR TASK — return a JSON object with exactly five keys:

━━━ 1. stage_analysis ━━━
For each stage (start, mid, close) write 2-4 sentences covering:
  • Dominant emotional tone of that stage (reference the distribution where relevant)
  • How the agent handled the interaction
  • Notable shifts, wins, or concerns (reference transitions where relevant)

━━━ 2. soft_skill_issues ━━━
Evaluate the AGENT on these 5 skills using both the transcript text and the emotion data:
  • empathy          — did the agent acknowledge the customer's feelings/concerns?
  • tone             — was the agent's tone warm, professional, and appropriate?
  • modulation       — did the agent vary pace and energy to maintain engagement?
  • professionalism  — did the agent stay composed, respectful, on-topic?
  • active_listening — did the agent respond to what the customer actually said?

Rules:
  - Include at least one finding per skill (positive or negative).
  - rating must be exactly: "good" | "needs_improvement" | "poor"
  - evidence must be an exact quote from the transcript.
  - timestamp should be the start time (float) of the quoted segment.

━━━ 3. failure_moments ━━━
Identify 2-5 specific moments where the agent clearly failed or missed an opportunity.
These must be distinct from soft_skill_issues — focus on concrete missed actions,
wrong information given, or critical drop-offs in the conversation.
Reference exact timestamps and transcript quotes.

━━━ 4. emotional_insights ━━━
Identify 2-5 moments where the emotion data reveals something significant —
e.g. customer became frustrated, agent tone shifted unexpectedly, a notably
positive or negative emotional peak. Reference the transitions and segment emotions.

━━━ 5. overall_assessment ━━━
2-3 sentences summarising the agent's overall performance.
Reference the dominant emotion and any notable transition patterns.

STRICT OUTPUT — valid JSON only, no markdown, no preamble:

{{
  "stage_analysis": {{
    "start": "string",
    "mid":   "string",
    "close": "string"
  }},
  "soft_skill_issues": [
    {{
      "skill":       "empathy | tone | modulation | professionalism | active_listening",
      "rating":      "good | needs_improvement | poor",
      "timestamp":   float,
      "stage":       "start | mid | close",
      "evidence":    "exact quote from transcript",
      "explanation": "why this is a strength or concern"
    }}
  ],
  "failure_moments": [
    {{
      "timestamp":          float,
      "stage":              "start | mid | close",
      "transcript_snippet": "exact quote from transcript",
      "explanation":        "why this was a failure or missed opportunity"
    }}
  ],
  "emotional_insights": [
    {{
      "timestamp":   float,
      "stage":       "start | mid | close",
      "speaker":     "Speaker 1 | Speaker 2",
      "observation": "what the emotion data reveals about this moment"
    }}
  ],
  "overall_assessment": "string"
}}"""

    return prompt


def _call_openai_analysis(
    staged_segments: List[Dict[str, Any]],
    emotion_response: Dict[str, Any],
) -> Dict[str, Any]:
    """Send the enriched transcript + emotion context to OpenAI."""
    if not OPENAI_API_KEY:
        raise ValueError("OPENAI_API_KEY / AZURE_KEY is not set.")

    client = OpenAI(api_key=OPENAI_API_KEY, base_url=OPENAI_BASE_URL)
    prompt = _build_openai_prompt(staged_segments, emotion_response)

    logger.info("Sending %d segments to OpenAI (%s).", len(staged_segments), OPENAI_MODEL)

    try:
        response = client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are an expert QA coach for a real estate sales call audit "
                        "system. Return structured JSON only. "
                        "No markdown, no explanation, no preamble."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
            response_format={"type": "json_object"},
        )
        raw: str = response.choices[0].message.content or "{}"
        logger.info("OpenAI response received (%d chars).", len(raw))
        return json.loads(raw)

    except json.JSONDecodeError as exc:
        logger.error("OpenAI returned invalid JSON: %s", exc)
        return _build_fallback_analysis()
    except Exception as exc:
        logger.error("OpenAI analysis failed: %s", exc)
        return _build_fallback_analysis()


def _build_fallback_analysis() -> Dict[str, Any]:
    return {
        "stage_analysis":     {"start": "Unavailable.", "mid": "Unavailable.", "close": "Unavailable."},
        "soft_skill_issues":  [],
        "failure_moments":    [],
        "emotional_insights": [],
        "overall_assessment": "Analysis could not be completed.",
        "error":              "OpenAI call failed.",
    }


# ─────────────────────────────────────────────────────────────────────────────
# Service 5 — Agent scoring
# ─────────────────────────────────────────────────────────────────────────────

def compute_agent_score(soft_skill_issues: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Derive a per-skill score and weighted overall score (0-100) from OpenAI findings.

    Scoring rules:
      - good = 100 pts, needs_improvement = 50 pts, poor = 0 pts
      - Per-skill score = average of all finding points for that skill
      - If a skill has no findings it scores 100 (benefit of the doubt)
      - Overall = weighted sum across skills using SKILL_WEIGHTS

    Returns:
    {
        "per_skill": {
            "empathy":   {"score": int, "rating_summary": "good|mixed|poor"},
            ...
        },
        "overall_score":   int,        # 0-100
        "overall_grade":   str,        # A / B / C / D / F
        "score_breakdown": str         # e.g. "Empathy 75/100 | Tone 50/100 | ..."
    }
    """
    by_skill: Dict[str, List[int]] = {skill: [] for skill in SKILL_WEIGHTS}

    for issue in soft_skill_issues:
        skill  = issue.get("skill", "")
        rating = issue.get("rating", "good")
        if skill in by_skill:
            by_skill[skill].append(RATING_POINTS.get(rating, 100))

    per_skill: Dict[str, Any] = {}
    weighted_total = 0.0

    for skill, weight in SKILL_WEIGHTS.items():
        points_list = by_skill[skill]
        skill_score = round(sum(points_list) / len(points_list)) if points_list else 100

        if skill_score >= 80:
            rating_summary = "good"
        elif skill_score >= 40:
            rating_summary = "mixed"
        else:
            rating_summary = "poor"

        per_skill[skill] = {"score": skill_score, "rating_summary": rating_summary}
        weighted_total += skill_score * weight

    overall = round(weighted_total)
    grade   = "A" if overall >= 90 else "B" if overall >= 75 else "C" if overall >= 60 else "D" if overall >= 45 else "F"

    score_breakdown = " | ".join(
        f"{skill.replace('_', ' ').title()} {data['score']}/100"
        for skill, data in per_skill.items()
    )

    logger.info("Agent score: %d/100 (%s)", overall, grade)
    return {
        "per_skill":       per_skill,
        "overall_score":   overall,
        "overall_grade":   grade,
        "score_breakdown": score_breakdown,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Service 6 — Report builder
# ─────────────────────────────────────────────────────────────────────────────

def build_report(
    staged_segments: List[Dict[str, Any]],
    llm_analysis: Dict[str, Any],
    emotion_response: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Assemble the final concise report.
    """
    emotion_response = emotion_response or {}

    total    = len(staged_segments)
    aligned  = sum(1 for s in staged_segments if s.get("emotion_source") == "aligned")
    coverage = f"{round(aligned / total * 100)}% audio-aligned" if total else "0%"
    duration = max((s.get("end_time", 0.0) for s in staged_segments), default=0.0)

    by_skill: Dict[str, List[Dict]] = {
        "empathy": [], "tone": [], "modulation": [],
        "professionalism": [], "active_listening": [],
    }
    flagged: List[Dict] = []
    for issue in llm_analysis.get("soft_skill_issues", []):
        skill = issue.get("skill", "")
        if skill in by_skill:
            by_skill[skill].append(issue)
        if issue.get("rating") in ("needs_improvement", "poor"):
            flagged.append(issue)

    agent_score = compute_agent_score(llm_analysis.get("soft_skill_issues", []))

    return {
        "stage_summaries": llm_analysis.get("stage_analysis", {}),
        "soft_skills": {
            "by_skill": by_skill,
            "flagged":  flagged,
        },
        "agent_score":        agent_score,
        "overall_assessment": llm_analysis.get("overall_assessment", ""),
        "emotion_analytics": {
            "dominant_emotion":     emotion_response.get("dominant_emotion", "neutral"),
            "emotion_distribution": emotion_response.get("emotion_distribution", {}),
            "emotion_durations":    emotion_response.get("emotion_durations",    {}),
            "transitions":          emotion_response.get("transitions",          []),
            "summary":              emotion_response.get("summary",              ""),  # ← fixed
        },
        "meta": {
            "total_segments":     total,
            "duration_seconds":   round(duration, 2),
            "alignment_coverage": coverage,
        },
    }


# ─────────────────────────────────────────────────────────────────────────────
# Service 6b — Engagement emotion payload builder
# ─────────────────────────────────────────────────────────────────────────────

def build_engagement_emotion_payload(
    staged_segments: List[Dict[str, Any]],
    emotion_response: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Package the emotion-enriched, stage-tagged segments into a serialisable
    dict that the dashboard's OpenAI engagement-drop analyser can consume.

    This is called at the end of run_full_pipeline() and its output is stored
    alongside the pipeline result so the dashboard can read it without re-running
    the audio analysis.

    Returns:
    {
        "segments": [
            {
                "speaker":    str,           # "Speaker 1" / "Speaker 2"
                "start_time": float,         # seconds
                "end_time":   float,
                "stage":      str,           # "start" | "mid" | "close"
                "emotion":    str,           # e.g. "happy", "angry", "neutral"
                "text":       str,           # transcript line
            },
            ...
        ],
        "emotion_summary": {
            "dominant_emotion":     str,
            "emotion_distribution": Dict,    # { "happy": float%, ... }
            "emotion_durations":    Dict,    # { "happy": float_seconds, ... }
            "transitions":          List,    # [ {"from": str, "to": str, "timestamp": float} ]
            "summary":              str,
        }
    }
    """
    emotion_response = emotion_response or {}

    segments_out = []
    for seg in staged_segments:
        segments_out.append({
            "speaker":    seg.get("speaker",    "Unknown"),
            "start_time": float(seg.get("start_time", 0.0)),
            "end_time":   float(seg.get("end_time",   0.0)),
            "stage":      seg.get("stage",      "unknown"),
            "emotion":    seg.get("emotion",    "neutral"),
            "text":       seg.get("text",       ""),
        })

    return {
        "segments": segments_out,
        "emotion_summary": {
            "dominant_emotion":     emotion_response.get("dominant_emotion",     "neutral"),
            "emotion_distribution": emotion_response.get("emotion_distribution", {}),
            "emotion_durations":    emotion_response.get("emotion_durations",    {}),
            "transitions":          emotion_response.get("transitions",          []),
            "summary":              emotion_response.get("summary",              ""),
        },
    }


# ─────────────────────────────────────────────────────────────────────────────
# Pipeline Orchestrator — Entry Point
# ─────────────────────────────────────────────────────────────────────────────

def run_full_pipeline(
    segments: List[Dict[str, Any]],
    audio_path: Path,
) -> Dict[str, Any]:
    """
    Main entry point. Runs all 6 steps in sequence.

        Step 1 — Fetch emotions (HTTP or integration.py, controlled by EMOTION_MODE)
        Step 2 — Align emotion chunks to Soniox segments by timestamp overlap
        Step 3 — Tag each segment with call stage (start / mid / close)
        Step 4 — OpenAI structured analysis (soft skills + stage summaries)
        Step 5 — Score agent (per-skill + weighted overall out of 100)
        Step 6 — Build and return the final report

    Args:
        segments:   Soniox transcript segments.
                    Required per segment: speaker, start_time, end_time, text
        audio_path: Original audio file forwarded to the emotion endpoint.

    Returns:
        {
            "enriched_segments": List[Dict],   segments with emotion + stage
            "llm_analysis":      Dict,         raw OpenAI output
            "report":            Dict          final structured report
        }
    """
    if not segments:
        logger.error("run_full_pipeline: empty segment list.")
        fallback = _build_fallback_analysis()
        return {
            "enriched_segments": [],
            "llm_analysis":      fallback,
            "report":            build_report([], fallback),
        }

    logger.info("=" * 65)
    logger.info("CALL ANALYSIS PIPELINE — %d segments | %s", len(segments), audio_path.name)
    logger.info("=" * 65)

    logger.info("[1/6] Fetching emotions (mode: %s)", EMOTION_MODE)
    emotion_response = _get_emotions_from_endpoint(audio_path, segments)  # ← segments passed

    logger.info("[2/6] Aligning emotions to transcript segments")
    enriched = align_emotions_to_segments(segments, emotion_response)

    logger.info("[3/6] Stage tagging")
    staged = tag_stages(enriched)

    logger.info("[4/6] OpenAI analysis")
    llm_analysis = _call_openai_analysis(staged, emotion_response)

    logger.info("[5/6] Scoring agent  [6/6] Building report")
    report = build_report(staged, llm_analysis, emotion_response)

    logger.info("[+] Building engagement emotion payload for dashboard")
    engagement_emotion_payload = build_engagement_emotion_payload(staged, emotion_response)

    logger.info("=" * 65)
    logger.info(
        "Done — score: %d/100 (%s) | flagged: %d | coverage: %s",
        report["agent_score"]["overall_score"],
        report["agent_score"]["overall_grade"],
        len(report["soft_skills"]["flagged"]),
        report["meta"]["alignment_coverage"],
    )
    logger.info("=" * 65)

    return {
        "enriched_segments":        staged,
        "llm_analysis":             llm_analysis,
        "report":                   report,
        "engagement_emotion_payload": engagement_emotion_payload,
    }