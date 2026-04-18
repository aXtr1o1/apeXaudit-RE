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
    rubric_scores       → one row per rubric parameter (empire scoring detail)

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
import uuid
from supabase import Client, create_client
from .config import SUPABASE_URL, SUPABASE_KEY, AZURE_KEY, AZURE_ENDPOINT, OPENAI_MODEL
logger = logging.getLogger(__name__)
from openai import OpenAI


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
        url = SUPABASE_URL
        key = SUPABASE_KEY
        if not url or not key:
            raise ValueError(
                "SUPABASE_URL and SUPABASE_SERVICE_KEY must be set in .env"
            )
        print("SUPABASE_URL:", url)
        print("SUPABASE_KEY START:", key[:15])
        _client = create_client(url, key)
        logger.info("Supabase client initialised.")
    return _client




def extract_agent_name(transcription: str, audio_filename: str = "") -> Dict[str, str]:
    """
    Extract the agent's name from the call transcript.

    Strategy 1: OpenAI reads the opening and returns the name in English.
    Strategy 2: Regex patterns against first 600 chars.
    Strategy 3: Known agent names list.
    """
    
    logger.info("extract_agent_name: audio_filename: %s", audio_filename)
    if not transcription or not transcription.strip():
        logger.warning("extract_agent_name: empty transcription provided.")
        return {"agent_name": f"Agent_{uuid.uuid4().hex[:8]}", "client_name": f"Client_{uuid.uuid4().hex[:8]}"}

    opening = transcription

    # ── Strategy 1: OpenAI ────────────────────────────────────────────────
    try:
        
        
        logger.info("AZURE_KEY: %s", AZURE_KEY)
        if AZURE_KEY:
            client = OpenAI(api_key=AZURE_KEY, base_url=AZURE_ENDPOINT)
            response = client.chat.completions.create(
                model=OPENAI_MODEL,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are an information extraction engine for call transcripts.\n"
                            "Task: extract exactly two first names: one for the sales agent and one for the client.\n"
                            "Infer roles from speech cues (agent usually greets, introduces company/project, asks qualification questions).\n"
                            "Either speaker may introduce first; do not assume speaker order.\n"
                            "If the audio filename is provided then it may be name of the agent if it makes meaningful sense to the transcript.\n"
                            "Use transcript evidence first. Use audio filename only as a weak hint if transcript is ambiguous.\n"
                            "Normalize output to English letters (transliterate Tamil names when needed).\n"
                            "The conversation may be in Tamil or English or a mix of both. Analyze the conversation and extract the names.\n"
                            "If the conversation is in Tamil, then the names should be in English. If the conversation is in English, then the names should be in English.\n"
                            "If the conversation is a mix of both, then the names should be in English.\n"
                            "Return strict JSON only, with no markdown and no extra text.\n"
                            "Output schema must be exactly: {\"Agent Name\":\"<name-agent>\",\"Client Name\":\"<name-client>\"}"
                        ),
                    },
                    {
                        "role": "user",
                        "content": f"""
                            Extract both speaker names from this call opening:
                            ---
                            {opening}
                            ---
                            Audio filename hint: {audio_filename}

                            Rules:
                            1) Return ONLY valid JSON object with keys exactly "Agent Name" and "Client Name".
                            2) Values must be single first names in English letters.
                            3) Do not add labels, explanation, backticks, or markdown.
                            4) If uncertain between two names, choose the most likely one from introduction lines.

                            Example valid output:
                            {{"Agent Name":"Ravi","Client Name":"Kumar"}}
                        """
                    },
                ],
                temperature=0.0,
                max_tokens=80,
            )
            response_content = response.choices[0].message.content.strip().replace("```json", "").replace("```", "")
            logger.info("OpenAI response: %s", response_content)
            response_content = json.loads(response_content)
            if not isinstance(response_content,dict):
                logger.warning("OpenAI response is not a dictionary, falling back to UUID: '%s', '%s'", f"Agent_{uuid.uuid4().hex[:8]}", f"Client_{uuid.uuid4().hex[:8]}")
                return {"agent_name": f"Agent_{uuid.uuid4().hex[:8]}", "client_name": f"Client_{uuid.uuid4().hex[:8]}"}
            

            agent_name = response_content.get("Agent Name", f"Agent_{uuid.uuid4().hex[:8]}")
            client_name = response_content.get("Client Name", f"Client_{uuid.uuid4().hex[:8]}")
            
            if agent_name and client_name:
                if agent_name and len(agent_name) >= 2:
                    logger.info("Extracted agent name via OpenAI: '%s'", agent_name)
                    agent_name = agent_name.title()
                else:
                    logger.warning("Agent name not found, falling back to UUID: '%s'", agent_name)
                    agent_name = f"Agent_{uuid.uuid4().hex[:8]}"    
                if client_name and len(client_name) >= 2:
                    logger.info("Extracted client name via OpenAI: '%s'", client_name)
                    client_name = client_name.title()
                else:
                    logger.warning("Client name not found, falling back to UUID: '%s'", client_name)
                    client_name = f"Client_{uuid.uuid4().hex[:8]}"
                return {"agent_name": agent_name, "client_name": client_name}  
            else:
                logger.warning("Agent and client name not found, falling back to UUID if condition : '%s', '%s'", f"Agent_{uuid.uuid4().hex[:8]}", f"Client_{uuid.uuid4().hex[:8]}")
                return {"agent_name": f"Agent_{uuid.uuid4().hex[:8]}", "client_name": f"Client_{uuid.uuid4().hex[:8]}"} 
        else:
            logger.warning("OpenAI client not available ")
            return {"agent_name": f"Agent_{uuid.uuid4().hex[:8]}", "client_name": f"Client_{uuid.uuid4().hex[:8]}"}
    except Exception as e:
        logger.warning("Error in extract_agent_name: %s", e)
        logger.warning("Agent and client name not found, falling back to UUID outer If condition: '%s', '%s'", f"Agent_{uuid.uuid4().hex[:8]}", f"Client_{uuid.uuid4().hex[:8]}")
        return {"agent_name": f"Agent_{uuid.uuid4().hex[:8]}", "client_name": f"Client_{uuid.uuid4().hex[:8]}"}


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
    enriched_segments: Optional[List[Dict[str, Any]]] = None,
) -> None:
    """
    Insert all enriched transcript segments into call_segments table.
    One row per segment.
    """
  

    if not enriched_segments:
        logger.warning("save_segments: no segments to save for call %s", call_id)
        return

    db = get_supabase()

    # rows = [
    #     {
    #         "call_id":        call_id,
    #         "speaker":        seg.get("speaker", "Unknown"),
    #         "start_time":     seg.get("start_time", 0.0),
    #         "end_time":       seg.get("end_time", 0.0),
    #         "duration":       seg.get("duration", 0.0),
    #         "text":           seg.get("text", ""),
    #         "emotion":        seg.get("emotion", "neutral"),
    #         "emotion_source": seg.get("emotion_source", "fallback"),
    #         "stage":          seg.get("stage", "start"),
    #     }
    #     for seg in enriched_segments
    # ]
    rows = []
   
    for seg in enriched_segments:
        
        row = {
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
        rows.append(row)

        
        
    # db.table("call_segments").insert(rows).execute()
    # logger.info("Saved %d segments → call_segments (call_id: %s)", len(enriched_segments), call_id)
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

    qualitative   = report.get("qualitative_report") or {}
    summaries     = qualitative.get("summaries") or {}
    agent_summary = summaries.get("agent_summary") or {}

    row = {
        "call_id":              call_id,
        "overall_score":        agent_score.get("overall_score"),
        "overall_grade":        agent_score.get("overall_grade"),
        "score_breakdown":      agent_score.get("score_breakdown"),
        "overall_assessment":   report.get("overall_assessment", ""),
        "dominant_emotion":     emotion.get("dominant_emotion", "neutral"),
        "alignment_coverage":   meta.get("alignment_coverage", ""),
        "stage_summaries":      json.dumps(stage_summaries),
        "overall_summary":      summaries.get("overall_summary", ""),
        "agent_overview":       agent_summary.get("overview", ""),
        "client_summary":       summaries.get("client_summary", ""),
        "well_performed":       json.dumps(agent_summary.get("well_performed", [])),
        "areas_of_improvement": json.dumps(agent_summary.get("areas_of_improvement", [])),
    }

    last_exc = None
    for attempt in range(2):
        try:
            response         = db.table("call_analysis").insert(row).execute()
            analysis_id: str = response.data[0]["id"]
            logger.info("Saved analysis → call_analysis.id = %s", analysis_id)
            return analysis_id
        except Exception as exc:
            last_exc = exc
            if attempt == 0 and "disconnected" in str(exc).lower():
                logger.warning(
                    "Supabase connection dropped saving call_analysis — "
                    "reinitialising client and retrying..."
                )
                global _client
                _client = None
                db = get_supabase()
            else:
                break

    raise last_exc


def save_soft_skills(
    call_analysis_id: str,
    soft_skill_issues: List[Dict[str, Any]],
    per_skill_scores: Dict[str, Any],
) -> None:
    """Insert soft skill findings into soft_skill_scores table."""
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
    """Insert failure moments from OpenAI into failure_moments table."""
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
    """Insert emotional insights from OpenAI into emotional_insights table."""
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
    """Insert emotion distribution summary into emotion_analytics table."""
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
    Insert per-parameter rubric scoring detail into rubric_scores table.
    Saves Empire rubric scores only.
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
        9. rubric_scores      → linked to call_analysis_id (empire scoring)

    After all saves, updates the in-memory dashboard cache incrementally
    so the dashboard reflects the new call immediately without a full reload.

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
            names = extract_agent_name(transcription, audio_filename)
            resolved_name = names.get("agent_name")

        agent_id: Optional[str] = None
        if resolved_name:
            agent_id = get_or_create_agent(str(resolved_name))
            if agent_id is None:
                logger.warning(
                    "Agent '%s' not found in agents table for %s — "
                    "call saved without agent link. Add agent manually in Supabase.",
                    resolved_name,
                    audio_filename,
                )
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

        # 9 — Save rubric scores (Empire only)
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

        # ── Incremental dashboard cache update ────────────────────────────
        # Update cache with new call data without requiring a full reload.
        # Uses existing aggregated data already in result — no extra DB call.
        try:
            from .dashboard_cache import update_cache_on_new_call
            lead = result.get("lead_classification") or {}
            update_cache_on_new_call({
                "call_id":               call_id,
                "audio_filename":        audio_filename,
                "agent_name":            resolved_name or "Unknown",
                "agent_id":              agent_id,
                "date": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).strftime("%Y-%m-%d"),
                "overall_score":         report.get("agent_score", {}).get("overall_score"),
                "overall_grade":         report.get("agent_score", {}).get("overall_grade"),
                "dominant_emotion":      report.get("emotion_analytics", {}).get("dominant_emotion", "neutral"),
                "lead_classification":   lead.get("classification"),
                "lead_score":            lead.get("score"),
                "failure_count":         len(llm_analysis.get("failure_moments", [])),
                "emotional_insight_count": len(llm_analysis.get("emotional_insights", [])),
                "analysis_id":           call_analysis_id,
            })
            logger.info("Dashboard cache updated incrementally for call_id=%s", call_id)
        except Exception as cache_exc:
            # Non-fatal — dashboard will pick it up on next refresh
            logger.warning("Dashboard cache update failed (non-fatal): %s", cache_exc)

        return call_id

    except Exception as exc:
        logger.error(
            "Failed to save pipeline result for %s: %s",
            audio_filename, exc,
        )
        raise



def save_transcription_record(
    audio_filename: str,
    agent_id: Optional[str],
    transcription: str,
    speaker_segments: List[Dict[str, Any]],
    duration_seconds: Optional[float],
    speaker_count: Optional[int],
    agent_name: str,
    client_name: str,
    extraction_status: str = "success",
    extraction_source: Optional[str] = "openai",
    model_name: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Persist transcription row and return stable transcription id."""
    db = get_supabase()
    existing = (
        db.table("call_transcriptions")
        .select("id")
        .eq("transcription", transcription)
        .limit(1)
        .execute()
    )
    if existing.data:
        t_id = existing.data[0]["id"]
        logger.info("Transcription already exists with ID: %s", t_id)
        return {
            "status": "success",
            "message": "Transcription already exists",
            "Transcription_Id": t_id,
        }

    row = {
        "audio_filename": audio_filename,
        "agent_id": agent_id,
        "transcription": transcription,
        "speaker_segments": speaker_segments or [],
        "duration_seconds": duration_seconds,
        "speaker_count": speaker_count,
        "agent_name": agent_name,
        "client_name": client_name,
        "extraction_status": extraction_status,
        "extraction_source": extraction_source,
        "model_name": model_name,
        "metadata": metadata or {},
    }
    resp = db.table("call_transcriptions").insert(row).execute()
    t_id = resp.data[0]["id"]
    logger.info("Transcription record saved with ID: %s", t_id)
    return {
        "status": "success",
        "message": "Transcription record saved successfully",
        "Transcription_Id": t_id,
    }


def save_call_score(call_id: str, score_data: Dict[str, Any]) -> Dict[str, Any]:
    """Upsert one summary score row per call."""
    try:
        db = get_supabase()
        engagement = score_data.get("engagement_curve") or {}
        row = {
            "call_id": call_id,
            "rubric_title": score_data.get("rubric_title"),
            "total_points": score_data.get("total_points", 0),
            "total_score": score_data.get("total_score", 0),
            "max_score": score_data.get("total_points", 0),
            "percentage": score_data.get("percentage", 0),
            "scoring_version": score_data.get("version", "v2"),
            "core_sentiment": engagement.get("core_sentiment"),
            "engagement_summary": engagement.get("engagement_summary"),
            "num_points": engagement.get("num_points"),
        }
        db.table("call_scores").upsert(row, on_conflict="call_id").execute()
        return {"status": "success", "message": "Call score saved successfully"}
    except Exception as e:
        logger.error("Error saving call score: %s", e)
        return {"status": "error", "message": "Error saving call score", "error": str(e)}


def save_call_parameter_scores(
    call_id: str,
    criteria_scores: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Replace per-criterion rows and return inserted ids for notes linkage."""
    try:
        db = get_supabase()
        db.table("call_parameter_scores").delete().eq("call_id", call_id).execute()

        rows: List[Dict[str, Any]] = []
        for c in criteria_scores or []:
            rows.append(
                {
                    "call_id": call_id,
                    "criterion_id": c.get("id"),
                    "parameter_name": c.get("name") or c.get("parameter_name"),
                    "score": c.get("score"),
                    "max_points": c.get("max_points"),
                    "criterion_percentage": c.get("percentage"),
                    "is_na": bool(c.get("is_na", False)),
                    "rationale": c.get("rationale"),
                    "evidence": c.get("evidence", []),
                    "validation_notes": c.get("validation_notes", {}),
                }
            )

        if not rows:
            logger.info("No call parameter scores to save for call_id: %s", call_id)
            return {"status": "success", "message": "No call parameter scores to save", "rows": []}

        resp = db.table("call_parameter_scores").insert(rows).execute()
        logger.info("Saved %d call parameter scores for call_id: %s", len(resp.data or []), call_id)
        return {"status": "success", "message": "Call parameter scores saved successfully", "rows": resp.data or []}
    except Exception as e:
        logger.error("Error saving call parameter scores: %s", e)
        return {"status": "error", "message": "Error saving call parameter scores", "error": str(e), "rows": []}


def save_call_parameter_validation_notes(inserted_rows: List[Dict[str, Any]], criteria_scores: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Persist validation notes in child table keyed by inserted parameter row id."""
    try:
        if not inserted_rows:
            return {"status": "success", "message": "No inserted parameter rows", "count": 0}

        db = get_supabase()
        notes_rows: List[Dict[str, Any]] = []
        for idx, row in enumerate(inserted_rows):
            row_id = row.get("id")
            criterion = criteria_scores[idx] if idx < len(criteria_scores) else {}
            notes = criterion.get("validation_notes")

            if isinstance(notes, dict):
                for k, v in notes.items():
                    notes_rows.append(
                        {
                            "parameter_score_id": row_id,
                            "note_key": str(k),
                            "note_value": "" if v is None else str(v),
                        }
                    )
            elif notes is not None:
                notes_rows.append(
                    {
                        "parameter_score_id": row_id,
                        "note_key": "text",
                        "note_value": str(notes),
                    }
                )

        if not notes_rows:
            return {"status": "success", "message": "No validation notes to save", "count": 0}

        db.table("call_parameter_validation_notes").insert(notes_rows).execute()
        return {"status": "success", "message": "Validation notes saved", "count": len(notes_rows)}
    except Exception as e:
        logger.error("Error saving call parameter validation notes: %s", e)
        return {"status": "error", "message": "Error saving call parameter validation notes", "error": str(e), "count": 0}


def save_call_engagement_curve(
    call_id: str,
    engagement_curve: Dict[str, Any],
    duration_seconds: Optional[float] = None,
) -> Dict[str, Any]:
    """Replace point-wise engagement curve rows for a call."""
    try:
        db = get_supabase()
        db.table("call_engagement_curve").delete().eq("call_id", call_id).execute()

        trace = engagement_curve.get("sentiment_trace") or []
        num_points = max(len(trace), 0)
        if num_points == 0:
            return {"status": "success", "message": "No engagement points to save", "count": 0}

        rows = []
        for i, value in enumerate(trace):
            if duration_seconds and num_points > 1:
                t_sec = round((i / (num_points - 1)) * float(duration_seconds), 2)
            else:
                t_sec = float(i)
            rows.append(
                {
                    "call_id": call_id,
                    "t_sec": t_sec,
                    "engagement": float(value),
                }
            )

        db.table("call_engagement_curve").insert(rows).execute()
        return {"status": "success", "message": "Engagement curve saved", "count": len(rows)}
    except Exception as e:
        logger.error("Error saving engagement curve: %s", e)
        return {"status": "error", "message": "Error saving engagement curve", "error": str(e), "count": 0}

def save_scoring_result(
    transcription_id: str,
    score_data: Dict[str, Any],
    duration_seconds: Optional[float] = None,
) -> Dict[str, Any]:
    try:
        db = get_supabase()

        # ── Step 1: Get audio_filename from transcription ───────────────
        tr_resp = (
            db.table("call_transcriptions")
            .select("audio_filename")
            .eq("id", transcription_id)
            .limit(1)
            .execute()
        )

        if not tr_resp.data:
            raise ValueError(f"Transcription not found: {transcription_id}")

        audio_fname = tr_resp.data[0].get("audio_filename")
        if not audio_fname:
            raise ValueError(f"Missing audio_filename for transcription_id={transcription_id}")

        # ── Step 2: Resolve call_id ─────────────────────────────────────
        call_resp = (
            db.table("calls")
            .select("id")
            .eq("audio_filename", audio_fname)
            .order("created_at", desc=True)
            .limit(1)
            .execute()
        )

        if not call_resp.data:
            raise ValueError(f"No call found for audio_filename={audio_fname}")

        call_id = call_resp.data[0]["id"]

        logger.info(
            "Resolved call_id=%s from transcription_id=%s",
            call_id, transcription_id
        )

        # ── Step 3: Save scoring ────────────────────────────────────────
        criteria_scores = score_data.get("criteria_scores", [])
        engagement_curve = score_data.get("engagement_curve") or {}

        score_resp = save_call_score(call_id, score_data)
        params_resp = save_call_parameter_scores(call_id, criteria_scores)
        notes_resp = save_call_parameter_validation_notes(
            params_resp.get("rows", []), criteria_scores
        )
        curve_resp = save_call_engagement_curve(
            call_id, engagement_curve, duration_seconds
        )

        return {
            "status": "success",
            "message": "Scoring results saved successfully",
            "call_score": score_resp,
            "parameter_scores": params_resp,
            "validation_notes": notes_resp,
            "engagement_curve": curve_resp,
        }

    except Exception as e:
        import traceback
        logger.error("Error saving scoring results: %s", str(e))
        logger.error(traceback.format_exc())
        raise  # ← DO NOT silently return error
