"""
Database Module — Supabase Integration
=======================================
Handles all database operations for the call audit system.

Tables written to:
    agents              → one row per unique agent (looked up or created by name)
    calls               → one row per audio file processed
    call_segments       → one row per transcript segment
    call_analysis       → one row per pipeline result
    soft_skill_scores   → one row per soft skill finding
    failure_moments     → one row per failure moment
    emotional_insights  → one row per emotional insight
    emotion_analytics   → one row per call (emotion distribution summary)
    rubric_scores       → one row per rubric parameter (full scoring detail)

Entry points:
    extract_agent_name(transcription)                    → extracts name from transcript
    get_or_create_agent(name)                            → returns agent UUID
    save_full_pipeline_result(filename, duration, ...)   → saves everything to Supabase

.env required:
    SUPABASE_URL=https://your-project.supabase.co
    SUPABASE_SERVICE_KEY=your_service_role_key
"""

import json
import logging
import os
import re
from typing import Any, Dict, List, Optional

from supabase import Client, create_client

logger = logging.getLogger(__name__)

from dotenv import load_dotenv
load_dotenv(override=True)


# ─────────────────────────────────────────────────────────────────────────────
# Config
# ─────────────────────────────────────────────────────────────────────────────

SUPABASE_URL: str = os.getenv("SUPABASE_URL", "")
SUPABASE_KEY: str = os.getenv("SUPABASE_SERVICE_KEY", "")


# ─────────────────────────────────────────────────────────────────────────────
# Connection
# ─────────────────────────────────────────────────────────────────────────────

_client: Optional[Client] = None


def get_supabase() -> Client:
    """
    Returns a singleton Supabase client.
    Initialised once on first call, reused after that.
    """
    global _client
    if _client is None:
        url = os.getenv("SUPABASE_URL", "")
        key = os.getenv("SUPABASE_SERVICE_KEY", "")
        if not url or not key:
            raise ValueError(
                "SUPABASE_URL and SUPABASE_SERVICE_KEY must be set in .env"
            )
        print("SUPABASE_URL:", url)
        print("SUPABASE_KEY START:", key[:15])
        _client = create_client(url, key)
        logger.info("Supabase client initialised.")
    return _client


# ─────────────────────────────────────────────────────────────────────────────
# Agent name extraction
# ─────────────────────────────────────────────────────────────────────────────

# Broadened regex patterns — case-insensitive, handles lowercase transcripts,
# Tamil-English mixing, and common Indian English greeting variations
_GREETING_PATTERNS = [
    # "this is Uma from..." / "this is Uma here from..."
    r"this\s+is\s+([A-Za-z]{3,20})\s+(?:here\s+)?from",
    # "Uma here from..."
    r"([A-Za-z]{3,20})\s+here\s+from",
    # "Uma speaking from..." / "Uma calling from..."
    r"([A-Za-z]{3,20})\s+(?:speaking|calling)\s+from",
    # "my name is Priya" / "name is Ravi"
    r"(?:my\s+)?name\s+is\s+([A-Za-z]{3,20})",
    # "I am Ravi from..." / "I'm Uma calling..."
    r"i\s+am\s+([A-Za-z]{3,20})\s+(?:from|calling)",
    r"i'm\s+([A-Za-z]{3,20})\s+(?:from|calling)",
    # "this is Karthik," or "this is Karthik."
    r"this\s+is\s+([A-Za-z]{3,20})[,.\s]",
    # "(Uma) from..." — parenthesised name as in calling script
    r"\(([A-Za-z]{3,20})\)\s+from",
    # "myself Lakshmi from..." — very common in Indian English
    r"myself\s+([A-Za-z]{3,20})\s+(?:from|calling|here)",
    # "am Uma from adityaram" / "is Priya from aditya"
    r"(?:am|is)\s+([A-Za-z]{3,20})\s+from\s+aditya",
    r"(?:am|is)\s+([A-Za-z]{3,20})\s+from\s+adityaram",
]

# False positive words that regex might accidentally capture
_FALSE_POSITIVES = {
    "sir", "madam", "mam", "from", "the", "our", "you", "your",
    "this", "here", "calling", "speaking", "property", "real",
    "good", "morning", "afternoon", "evening", "hello", "hi",
}

# Known agent names — fallback if regex fails entirely
# Add your full team roster here
_KNOWN_AGENT_NAMES = [
    "Uma", "Lakshmi", "Priya", "Ravi", "Karthik", "Loshini",
    "Johara", "Hemachandhana", "Divya", "Deepa", "Kavitha",
    "Santhosh", "Rajesh", "Anitha", "Meena", "Pooja", "Sudha",
    "Ramya", "Nithya", "Sowmya", "Harini", "Pavithra", "Vignesh",
]


def extract_agent_name(transcription: str) -> Optional[str]:
    """
    Extract the agent's name from the call transcript using OpenAI.
    Falls back to regex if OpenAI is unavailable.
    """
    if not transcription or not transcription.strip():
        logger.warning("extract_agent_name: empty transcription provided.")
        return None

    opening = transcription[:600]

    # ── Strategy 1: OpenAI extraction ─────────────────────────────────────
    try:
        from openai import OpenAI
        import os
        api_key = os.getenv("AZURE_KEY") or os.getenv("OPENAI_API_KEY")
        endpoint = os.getenv("AZURE_ENDPOINT")
        model    = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

        if api_key:
            client = OpenAI(api_key=api_key, base_url=endpoint)
            response = client.chat.completions.create(
                model=model,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You extract the sales agent's first name from the opening of a call transcript. "
                            "The agent always introduces themselves at the start. "
                            "Return ONLY the agent's first name as a single word with no punctuation. "
                            "If the name is in Tamil or another language, transliterate it to English letters. "
                            "If you cannot find a name, return exactly: UNKNOWN"
                        ),
                    },
                    {
                        "role": "user",
                        "content": f"Extract the agent's name from this call opening:\n\n{opening}",
                    },
                ],
                temperature=0.0,
                max_tokens=2048,
            )
            name = response.choices[0].message.content.strip().strip(".")
            if name and name.upper() != "UNKNOWN" and len(name) >= 2:
                logger.info("Extracted agent name via OpenAI: '%s'", name)
                return name.title()
    except Exception as e:
        logger.warning("OpenAI agent name extraction failed, falling back to regex: %s", e)

    # ── Strategy 2: Regex fallback ─────────────────────────────────────────
    for pattern in _GREETING_PATTERNS:
        match = re.search(pattern, opening, re.IGNORECASE)
        if match:
            name = match.group(1).strip().title()
            if name.lower() not in _FALSE_POSITIVES and len(name) >= 3:
                logger.info("Extracted agent name via regex: '%s'", name)
                return name

    logger.info("Could not extract agent name from transcript opening.")
    return None


# ─────────────────────────────────────────────────────────────────────────────
# Agent helpers
# ─────────────────────────────────────────────────────────────────────────────

def get_or_create_agent(name: str) -> str:
    """
    Look up an agent by name. If they don't exist yet, create a new row.
    Returns the agent's UUID either way.
    """
    if not name or not name.strip():
        raise ValueError("Agent name cannot be empty.")

    db   = get_supabase()
    name = name.strip()

    existing = (
        db.table("agents")
        .select("id")
        .eq("name", name)
        .execute()
    )

    if existing.data:
        agent_id: str = existing.data[0]["id"]
        logger.info("Found existing agent '%s' → id: %s", name, agent_id)
        return agent_id

    new      = db.table("agents").insert({"name": name}).execute()
    agent_id = new.data[0]["id"]
    logger.info("Created new agent '%s' → id: %s", name, agent_id)
    return agent_id


# ─────────────────────────────────────────────────────────────────────────────
# Save functions — one per table
# ─────────────────────────────────────────────────────────────────────────────

def save_call(
    audio_filename: str,
    duration_seconds: float,
    transcription: str,
    agent_id: Optional[str] = None,
    rubric_version: str = "v1",
    lead_classification: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Insert one row into the calls table.

    Args:
        audio_filename:      Original audio file name.
        duration_seconds:    Total call duration in seconds.
        transcription:       Full transcript text.
        agent_id:            UUID of the agent (optional).
        rubric_version:      Which rubric version was used for scoring.
        lead_classification: Lead heat classification dict (optional).

    Returns:
        UUID of the newly created call row.
    """
    db = get_supabase()

    row: Dict[str, Any] = {
        "audio_filename":   audio_filename,
        "duration_seconds": round(duration_seconds, 2),
        "transcription":    transcription,
        "rubric_version":   rubric_version,
        "status":           "processed",
    }

    if agent_id:
        row["agent_id"] = agent_id

    if lead_classification:
        row["lead_classification"] = lead_classification.get("classification")
        row["lead_score"]          = lead_classification.get("score")
        row["lead_confidence"]     = lead_classification.get("confidence")
        row["lead_reasoning"]      = lead_classification.get("reasoning")

    response = db.table("calls").insert(row).execute()
    call_id: str = response.data[0]["id"]
    logger.info("Saved call → calls.id = %s", call_id)
    return call_id


def save_segments(
    call_id: str,
    enriched_segments: List[Dict[str, Any]],
) -> None:
    """
    Insert all enriched transcript segments into call_segments table.
    One row per segment.
    """
    if not enriched_segments:
        logger.warning("save_segments: no segments to save for call %s", call_id)
        return

    db = get_supabase()

    rows = [
        {
            "call_id":        call_id,
            "speaker":        seg.get("speaker", "Unknown"),
            "start_time":     seg.get("start_time", 0.0),
            "end_time":       seg.get("end_time", 0.0),
            "duration":       seg.get("duration", 0.0),
            "text":           seg.get("text", ""),
            "emotion":        seg.get("emotion", "neutral"),
            "emotion_source": seg.get("emotion_source", "fallback"),
            "stage":          seg.get("stage", "start"),
        }
        for seg in enriched_segments
    ]

    db.table("call_segments").insert(rows).execute()
    logger.info("Saved %d segments → call_segments (call_id: %s)", len(rows), call_id)


def save_analysis(
    call_id: str,
    report: Dict[str, Any],
) -> str:
    """
    Insert one row into call_analysis table.
    Includes qualitative summaries from reporting.py if available.
    """
    db = get_supabase()

    agent_score     = report.get("agent_score", {})
    emotion         = report.get("emotion_analytics", {})
    meta            = report.get("meta", {})
    stage_summaries = report.get("stage_summaries", {})

    # Qualitative summaries from generate_report() in reporting.py
    qualitative   = report.get("qualitative_report") or {}
    summaries     = qualitative.get("summaries") or {}
    agent_summary = summaries.get("agent_summary") or {}

    row = {
        "call_id":               call_id,
        "overall_score":         agent_score.get("overall_score"),
        "overall_grade":         agent_score.get("overall_grade"),
        "score_breakdown":       agent_score.get("score_breakdown"),
        "overall_assessment":    report.get("overall_assessment", ""),
        "dominant_emotion":      emotion.get("dominant_emotion", "neutral"),
        "alignment_coverage":    meta.get("alignment_coverage", ""),
        "stage_summaries":       json.dumps(stage_summaries),
        # ── qualitative report fields ──────────────────────────────────────
        "overall_summary":       summaries.get("overall_summary", ""),
        "agent_overview":        agent_summary.get("overview", ""),
        "client_summary":        summaries.get("client_summary", ""),
        "well_performed":        json.dumps(agent_summary.get("well_performed", [])),
        "areas_of_improvement":  json.dumps(agent_summary.get("areas_of_improvement", [])),
    }

    response         = db.table("call_analysis").insert(row).execute()
    analysis_id: str = response.data[0]["id"]
    logger.info("Saved analysis → call_analysis.id = %s", analysis_id)
    return analysis_id


def save_soft_skills(
    call_analysis_id: str,
    soft_skill_issues: List[Dict[str, Any]],
    per_skill_scores: Dict[str, Any],
) -> None:
    """
    Insert soft skill findings into soft_skill_scores table.
    """
    if not soft_skill_issues:
        logger.info("No soft skill issues to save for analysis %s", call_analysis_id)
        return

    db   = get_supabase()
    rows = []

    for issue in soft_skill_issues:
        skill      = issue.get("skill", "")
        skill_data = per_skill_scores.get(skill, {})
        rows.append({
            "call_analysis_id": call_analysis_id,
            "skill":            skill,
            "score":            skill_data.get("score"),
            "rating_summary":   skill_data.get("rating_summary"),
            "rating":           issue.get("rating"),
            "evidence":         issue.get("evidence", ""),
            "explanation":      issue.get("explanation", ""),
            "timestamp":        issue.get("timestamp"),
            "stage":            issue.get("stage"),
        })

    db.table("soft_skill_scores").insert(rows).execute()
    logger.info(
        "Saved %d soft skill rows → soft_skill_scores (analysis_id: %s)",
        len(rows), call_analysis_id,
    )


def save_failure_moments(
    call_analysis_id: str,
    failure_moments: List[Dict[str, Any]],
) -> None:
    """
    Insert failure moments from OpenAI into failure_moments table.
    """
    if not failure_moments:
        logger.info("No failure moments to save for analysis %s", call_analysis_id)
        return

    db = get_supabase()

    rows = [
        {
            "call_analysis_id":   call_analysis_id,
            "timestamp":          fm.get("timestamp"),
            "stage":              fm.get("stage"),
            "transcript_snippet": fm.get("transcript_snippet", ""),
            "explanation":        fm.get("explanation", ""),
        }
        for fm in failure_moments
    ]

    db.table("failure_moments").insert(rows).execute()
    logger.info(
        "Saved %d failure moments → failure_moments (analysis_id: %s)",
        len(rows), call_analysis_id,
    )


def save_emotional_insights(
    call_analysis_id: str,
    emotional_insights: List[Dict[str, Any]],
) -> None:
    """
    Insert emotional insights from OpenAI into emotional_insights table.
    """
    if not emotional_insights:
        logger.info("No emotional insights to save for analysis %s", call_analysis_id)
        return

    db = get_supabase()

    rows = [
        {
            "call_analysis_id": call_analysis_id,
            "timestamp":        ei.get("timestamp"),
            "stage":            ei.get("stage"),
            "speaker":          ei.get("speaker", ""),
            "observation":      ei.get("observation", ""),
        }
        for ei in emotional_insights
    ]

    db.table("emotional_insights").insert(rows).execute()
    logger.info(
        "Saved %d emotional insights → emotional_insights (analysis_id: %s)",
        len(rows), call_analysis_id,
    )


def save_emotion_analytics(
    call_analysis_id: str,
    emotion_analytics: Dict[str, Any],
) -> None:
    """
    Insert emotion distribution summary into emotion_analytics table.
    """
    db = get_supabase()

    row = {
        "call_analysis_id":     call_analysis_id,
        "emotion_distribution": json.dumps(
            emotion_analytics.get("emotion_distribution", {})
        ),
        "emotion_durations":    json.dumps(
            emotion_analytics.get("emotion_durations", {})
        ),
        "transitions":          json.dumps(
            emotion_analytics.get("transitions", [])
        ),
        "summary":              emotion_analytics.get("summary", ""),
    }

    db.table("emotion_analytics").insert(row).execute()
    logger.info(
        "Saved emotion analytics → emotion_analytics (analysis_id: %s)",
        call_analysis_id,
    )


def save_rubric_scores(
    call_analysis_id: str,
    score_data: Optional[Dict[str, Any]],
) -> None:
    """
    Insert full per-parameter rubric scoring detail into rubric_scores table.
    This preserves the complete rationale, evidence, and validation notes
    from scoring_v2.py for use in reports and dispute resolution.

    Args:
        call_analysis_id: UUID from call_analysis table.
        score_data:       Output from score_transcript_main() in scoring_v2.py.
    """
    if not score_data:
        logger.info("No rubric score data to save for analysis %s", call_analysis_id)
        return

    db   = get_supabase()
    rows = []

    for criterion in score_data.get("criteria_scores", []):
        rows.append({
            "call_analysis_id": call_analysis_id,
            "parameter_id":     criterion.get("id", ""),
            "parameter_name":   criterion.get("name", ""),
            "score":            criterion.get("score", 0),
            "max_points":       criterion.get("max_points", 0),
            "percentage":       criterion.get("percentage", 0.0),
            "rationale":        criterion.get("rationale", ""),
            "evidence":         json.dumps(criterion.get("evidence", [])),
            "validation_notes": criterion.get("validation_notes", ""),
            "is_na":            criterion.get("is_na", False),
        })

    if rows:
        db.table("rubric_scores").insert(rows).execute()
        logger.info(
            "Saved %d rubric score rows → rubric_scores (analysis_id: %s)",
            len(rows), call_analysis_id,
        )


# ─────────────────────────────────────────────────────────────────────────────
# Main entry point — called from main.py after pipeline runs
# ─────────────────────────────────────────────────────────────────────────────

def save_full_pipeline_result(
    audio_filename: str,
    duration_seconds: float,
    transcription: str,
    result: Dict[str, Any],
    agent_name: Optional[str] = None,
    rubric_version: str = "v1",
) -> str:
    """
    Save the complete pipeline result to Supabase in the correct order.

    Insert order (foreign key dependencies require this sequence):
        1. agents             → get or create agent, returns agent_id
        2. calls              → linked to agent_id, returns call_id
        3. call_segments      → linked to call_id
        4. call_analysis      → linked to call_id, returns call_analysis_id
        5. soft_skill_scores  → linked to call_analysis_id
        6. failure_moments    → linked to call_analysis_id
        7. emotional_insights → linked to call_analysis_id
        8. emotion_analytics  → linked to call_analysis_id
        9. rubric_scores      → linked to call_analysis_id

    Args:
        audio_filename:   Original audio file name.
        duration_seconds: Total call duration in seconds.
        transcription:    Full transcript text.
        result:           Output dict from run_full_pipeline() + main.py additions.
        agent_name:       Agent name (optional — auto-extracted if not provided).
        rubric_version:   Rubric version used for scoring.

    Returns:
        call_id — UUID of the saved call row.
    """
    logger.info("Saving full pipeline result for: %s", audio_filename)

    enriched_segments = result.get("enriched_segments", [])
    llm_analysis      = result.get("llm_analysis", {})
    report            = result.get("report", {})

    try:
        # 1 — Resolve agent name
        resolved_name = agent_name
        if not resolved_name:
            resolved_name = extract_agent_name(transcription)

        agent_id: Optional[str] = None
        if resolved_name:
            agent_id = get_or_create_agent(resolved_name)
        else:
            logger.warning(
                "Could not determine agent name for %s — "
                "call will be saved without agent link.",
                audio_filename,
            )

        # 2 — Save call record (includes lead classification)
        call_id = save_call(
            audio_filename=audio_filename,
            duration_seconds=duration_seconds,
            transcription=transcription,
            agent_id=agent_id,
            rubric_version=rubric_version,
            lead_classification=result.get("lead_classification"),
        )

        # 3 — Save transcript segments with emotion + stage
        save_segments(call_id, enriched_segments)

        # 4 — Save analysis summary (with qualitative report attached)
        report["qualitative_report"] = result.get("qualitative_report")
        call_analysis_id = save_analysis(call_id, report)

        # 5 — Save soft skill findings
        save_soft_skills(
            call_analysis_id=call_analysis_id,
            soft_skill_issues=llm_analysis.get("soft_skill_issues", []),
            per_skill_scores=report.get("agent_score", {}).get("per_skill", {}),
        )

        # 6 — Save failure moments
        save_failure_moments(
            call_analysis_id=call_analysis_id,
            failure_moments=llm_analysis.get("failure_moments", []),
        )

        # 7 — Save emotional insights
        save_emotional_insights(
            call_analysis_id=call_analysis_id,
            emotional_insights=llm_analysis.get("emotional_insights", []),
        )

        # 8 — Save emotion analytics
        save_emotion_analytics(
            call_analysis_id=call_analysis_id,
            emotion_analytics=report.get("emotion_analytics", {}),
        )

        # 9 — Save full rubric scoring detail
        save_rubric_scores(
            call_analysis_id=call_analysis_id,
            score_data=result.get("score_data"),
        )

        logger.info(
            "All data saved — call_id: %s | analysis_id: %s | agent: %s | lead: %s",
            call_id,
            call_analysis_id,
            resolved_name or "unknown",
            (result.get("lead_classification") or {}).get("classification", "unknown"),
        )
        return call_id

    except Exception as exc:
        logger.error(
            "Failed to save pipeline result for %s: %s",
            audio_filename, exc,
        )
        raise
