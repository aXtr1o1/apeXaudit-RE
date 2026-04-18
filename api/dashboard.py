"""
unified_dashboard.py — Single Dashboard Aggregation Layer
==========================================================
Replaces both dashboard.py and central_dashboard.py.

Reads ALL 14 Supabase tables:
    agents                        → agent identity
    calls                         → call metadata, lead classification, report URLs
    call_transcriptions           → transcription records with agent/client names
    call_segments                 → per-segment emotion + stage + speaker text
    call_analysis                 → qualitative scores, summaries, assessments
    soft_skill_scores             → per-skill ratings and evidence
    failure_moments               → critical failure timestamps
    emotional_insights            → emotional observations per segment
    emotion_analytics             → emotion distribution summaries
    rubric_scores                 → per-parameter Empire rubric scoring
    call_scores                   → overall rubric score summary row
    call_parameter_scores         → per-criterion detailed scores
    call_parameter_validation_notes → validation note key/value pairs
    call_engagement_curve         → point-wise engagement sentiment trace

Scoring logic:
    combined_score = average(rubric_avg%, soft_skill_score%)
    if fatal_error (project_knowledge_accuracy == 0) → combined_score = 0, grade = F

Single endpoint:
    GET /dashboard/central        → all aggregated data in one response
"""

import asyncio
import json
import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse
from openai import OpenAI

from .config import OPENAI_API_KEY, AZURE_ENDPOINT, OPENAI_MODEL
from .database import get_supabase

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

# Persistent per-call engagement cache — survives across full cache rebuilds
_engagement_memo: Dict[str, Dict] = {}


# ─────────────────────────────────────────────────────────────────────────────
# Section 1 — Database helpers
# ─────────────────────────────────────────────────────────────────────────────

def _get_db():
    try:
        db = get_supabase()
        if db is None:
            raise ConnectionError("Supabase client returned None.")
        return db
    except ConnectionError:
        raise
    except Exception as exc:
        logger.error("Supabase connection failed: %s", exc)
        raise ConnectionError(f"Database connection failed: {exc}") from exc


def _parse_json_field(val: Any, fallback: Any) -> Any:
    """Safely parse a JSON string field back to a Python object."""
    if isinstance(val, (dict, list)):
        return val
    if isinstance(val, str):
        try:
            return json.loads(val)
        except Exception:
            return fallback
    return fallback if val is None else val


def _parse_validation_notes(raw) -> str:
    """
    validation_notes for project_knowledge_accuracy is stored as a JSON dict.
    Convert it to a flat lowercase string suitable for keyword matching.
    """
    if isinstance(raw, dict):
        fatal_errors = raw.get("fatal_errors", [])
        parts = [f.get("type", "") + " " + f.get("agent_said", "") for f in fatal_errors]
        return " ".join(parts).lower()
    return str(raw or "").lower()


def _grade_from_score(score: float) -> str:
    """Convert a 0-100 score to a letter grade."""
    if score >= 90:
        return "A"
    elif score >= 75:
        return "B"
    elif score >= 60:
        return "C"
    elif score >= 45:
        return "D"
    else:
        return "F"


# ─────────────────────────────────────────────────────────────────────────────
# Section 2 — Fatal subtype parser
# ─────────────────────────────────────────────────────────────────────────────

def _parse_fatal_subtypes(notes) -> Dict[str, int]:
    """Parse validation_notes (string or dict) into structured fatal subtype counts."""
    text = _parse_validation_notes(notes)
    return {
        "wrong_project_name": int(any(w in text for w in ["project name", "wrong project", "wrong_project_name"])),
        "wrong_pricing":      int(any(w in text for w in ["pricing", "price", "per sq", "per sqft", "rs.", "wrong_pricing"])),
        "wrong_plot_size":    int(any(w in text for w in ["plot size", "minimum", "sq.ft", "617", "671", "wrong_plot_size"])),
        "wrong_approval":     int(any(w in text for w in ["approval", "dtcp", "rera", "wrong_approval"])),
        "wrong_location":     int(any(w in text for w in ["location", "kelambakkam", "omr", "wrong_location"])),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Section 3 — OpenAI engagement drop analysis (per call)
# ─────────────────────────────────────────────────────────────────────────────

def _call_openai_engagement_analysis(
    engagement_payload: Dict[str, Any],
    failure_moments: List[Dict[str, Any]],
    call_id: str,
) -> Dict[str, Any]:
    """Run OpenAI engagement drop analysis for one call. Results are memoized."""

    _fallback: Dict[str, Any] = {
        "drop_moments": [],
        "overall_engagement_summary": "Engagement analysis unavailable.",
        "peak_disengagement_stage": "unknown",
        "recovery_noted": False,
    }

    if call_id in _engagement_memo:
        logger.info("Engagement analysis cache hit for call %s", call_id)
        return _engagement_memo[call_id]

    if not OPENAI_API_KEY:
        return _fallback

    segments = engagement_payload.get("segments", [])
    emotion_summary = engagement_payload.get("emotion_summary", {})
    if not segments:
        return _fallback

    transcript_lines = [
        f"[{s['start_time']:.1f}s-{s['end_time']:.1f}s] [{s['stage'].upper()}] "
        f"{s['speaker']} | emotion: {s['emotion']} | \"{s['text']}\""
        for s in segments
    ]
    transcript_block = "\n".join(transcript_lines)

    dominant     = emotion_summary.get("dominant_emotion", "neutral")
    distribution = emotion_summary.get("emotion_distribution", {})
    transitions  = emotion_summary.get("transitions", [])

    dist_lines = "\n".join(
        f"  {em}: {pct:.1f}%" for em, pct in sorted(distribution.items(), key=lambda x: -x[1])
    ) or "  Not available"

    transition_lines = "\n".join(
        f"  {t.get('from')} → {t.get('to')} at {t.get('timestamp', 0.0):.1f}s"
        for t in transitions[:20]
    ) or "  None detected"

    failure_block = "\n".join(
        f"  [{fm.get('timestamp', 0.0):.1f}s] [{fm.get('stage', '?').upper()}] "
        f"\"{fm.get('transcript_snippet', '')}\" — {fm.get('explanation', '')}"
        for fm in failure_moments
    ) or "  None recorded"

    prompt = f"""You are an expert conversation analyst for real estate pre-sales call engagement.

EMOTION ANALYTICS:
Dominant: {dominant}
Distribution:\n{dist_lines}
Transitions:\n{transition_lines}

FAILURE MOMENTS:\n{failure_block}

TRANSCRIPT:\n{transcript_block}

Return JSON with exactly four keys:
- drop_moments: list of {{timestamp, stage, speaker, emotion_shift, trigger_text, reason, severity}}
- overall_engagement_summary: 2-3 sentence string
- peak_disengagement_stage: "start"|"mid"|"close"|"none"
- recovery_noted: boolean

Valid JSON only, no markdown."""

    try:
        client = OpenAI(api_key=OPENAI_API_KEY, base_url=AZURE_ENDPOINT)
        response = client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=[
                {"role": "system", "content": "Expert sales call engagement analyst. Return JSON only."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
            response_format={"type": "json_object"},
        )
        raw = response.choices[0].message.content or "{}"
        result = json.loads(raw)
        result.setdefault("drop_moments", [])
        result.setdefault("overall_engagement_summary", "")
        result.setdefault("peak_disengagement_stage", "unknown")
        result.setdefault("recovery_noted", False)
        _engagement_memo[call_id] = result
        logger.info("Engagement analysis complete for call %s — %d drops", call_id, len(result["drop_moments"]))
        return result
    except Exception as exc:
        logger.error("Engagement analysis failed for call %s: %s", call_id, exc)
        return _fallback


# ─────────────────────────────────────────────────────────────────────────────
# Section 4 — Full aggregation (all 14 tables)
# ─────────────────────────────────────────────────────────────────────────────

def _aggregate_all() -> Dict[str, Any]:
    """
    Query all 14 Supabase tables and build the complete dashboard payload.

    Scoring logic per call:
        rubric_avg  = average of all non-NA rubric parameter percentages
        soft_skill  = overall_score from call_analysis (empathy/tone/etc.)
        combined    = average(rubric_avg, soft_skill)
        fatal_error → combined = 0, grade = F
    """
    logger.info("[dashboard] Starting full aggregation from all 14 tables...")
    db = _get_db()

    # ── TABLE 1: agents ───────────────────────────────────────────────────
    agents_rows = db.table("agents").select("id, name, created_at").execute().data or []
    logger.info("[dashboard] agents: %d rows", len(agents_rows))

    # ── TABLE 2: calls ────────────────────────────────────────────────────
    calls = db.table("calls").select(
        "id, audio_filename, duration_seconds, created_at, status, "
        "agent_id, lead_classification, lead_score, lead_confidence, lead_reasoning, "
        "pdf_report_url, excel_report_url, rubric_version, agents(name)"
    ).order("created_at", desc=True).execute().data or []
    logger.info("[dashboard] calls: %d rows", len(calls))

    # ── TABLE 3: call_transcriptions ──────────────────────────────────────
    try:
        transcriptions = db.table("call_transcriptions").select(
            "id, audio_filename, agent_id, agent_name, client_name, "
            "duration_seconds, speaker_count, extraction_status, extraction_source, "
            "model_name, created_at"
        ).execute().data or []
    except Exception as exc:
        logger.warning("[dashboard] call_transcriptions unavailable: %s", exc)
        transcriptions = []
    logger.info("[dashboard] call_transcriptions: %d rows", len(transcriptions))

    # ── TABLE 4: call_segments ────────────────────────────────────────────
    try:
        call_segments_rows = db.table("call_segments").select(
            "call_id, speaker, start_time, end_time, duration, "
            "stage, emotion, emotion_source, text"
        ).execute().data or []
    except Exception as exc:
        logger.warning("[dashboard] call_segments unavailable: %s", exc)
        call_segments_rows = []
    logger.info("[dashboard] call_segments: %d rows", len(call_segments_rows))

    # ── TABLE 5: call_analysis ────────────────────────────────────────────
    analyses = db.table("call_analysis").select(
        "id, call_id, overall_score, overall_grade, score_breakdown, "
        "overall_assessment, dominant_emotion, alignment_coverage, "
        "overall_summary, agent_overview, client_summary, "
        "well_performed, areas_of_improvement, stage_summaries, created_at"
    ).execute().data or []
    logger.info("[dashboard] call_analysis: %d rows", len(analyses))

    # ── TABLE 6: soft_skill_scores ────────────────────────────────────────
    try:
        soft_skills = db.table("soft_skill_scores").select(
            "id, call_analysis_id, skill, rating, score, rating_summary, "
            "stage, timestamp, evidence, explanation"
        ).execute().data or []
    except Exception as exc:
        logger.warning("[dashboard] soft_skill_scores unavailable: %s", exc)
        soft_skills = []
    logger.info("[dashboard] soft_skill_scores: %d rows", len(soft_skills))

    # ── TABLE 7: failure_moments ──────────────────────────────────────────
    failure_moments = db.table("failure_moments").select(
        "id, call_analysis_id, timestamp, stage, transcript_snippet, explanation"
    ).execute().data or []
    logger.info("[dashboard] failure_moments: %d rows", len(failure_moments))

    # ── TABLE 8: emotional_insights ───────────────────────────────────────
    try:
        emotional_insights = db.table("emotional_insights").select(
            "id, call_analysis_id, timestamp, stage, speaker, observation"
        ).execute().data or []
    except Exception as exc:
        logger.warning("[dashboard] emotional_insights unavailable: %s", exc)
        emotional_insights = []
    logger.info("[dashboard] emotional_insights: %d rows", len(emotional_insights))

    # ── TABLE 9: emotion_analytics ────────────────────────────────────────
    try:
        emotion_analytics = db.table("emotion_analytics").select(
            "id, call_analysis_id, emotion_distribution, "
            "emotion_durations, transitions, summary"
        ).execute().data or []
    except Exception as exc:
        logger.warning("[dashboard] emotion_analytics unavailable: %s", exc)
        emotion_analytics = []
    logger.info("[dashboard] emotion_analytics: %d rows", len(emotion_analytics))

    # ── TABLE 10: rubric_scores ───────────────────────────────────────────
    rubric_scores = db.table("rubric_scores").select(
        "id, call_analysis_id, parameter_id, parameter_name, "
        "score, max_points, percentage, is_na, rationale, validation_notes"
    ).execute().data or []
    logger.info("[dashboard] rubric_scores: %d rows", len(rubric_scores))

    # ── TABLE 11: call_scores ─────────────────────────────────────────────
    try:
        call_scores = db.table("call_scores").select(
            "id, call_id, rubric_title, total_points, total_score, "
            "max_score, percentage, scoring_version, "
            "core_sentiment, engagement_summary, num_points, created_at"
        ).execute().data or []
    except Exception as exc:
        logger.warning("[dashboard] call_scores unavailable: %s", exc)
        call_scores = []
    logger.info("[dashboard] call_scores: %d rows", len(call_scores))

    # ── TABLE 12: call_parameter_scores ──────────────────────────────────
    try:
        param_scores = db.table("call_parameter_scores").select(
            "id, call_id, criterion_id, parameter_name, score, "
            "max_points, criterion_percentage, is_na, rationale"
        ).execute().data or []
    except Exception as exc:
        logger.warning("[dashboard] call_parameter_scores unavailable: %s", exc)
        param_scores = []
    logger.info("[dashboard] call_parameter_scores: %d rows", len(param_scores))

    # ── TABLE 13: call_parameter_validation_notes ─────────────────────────
    try:
        validation_notes_rows = db.table("call_parameter_validation_notes").select(
            "id, parameter_score_id, note_key, note_value"
        ).execute().data or []
    except Exception as exc:
        logger.warning("[dashboard] call_parameter_validation_notes unavailable: %s", exc)
        validation_notes_rows = []
    logger.info("[dashboard] call_parameter_validation_notes: %d rows", len(validation_notes_rows))

    # ── TABLE 14: call_engagement_curve ───────────────────────────────────
    try:
        engagement_curve_rows = db.table("call_engagement_curve").select(
            "call_id, t_sec, engagement"
        ).order("call_id").execute().data or []
    except Exception as exc:
        logger.warning("[dashboard] call_engagement_curve unavailable: %s", exc)
        engagement_curve_rows = []
    logger.info("[dashboard] call_engagement_curve: %d rows", len(engagement_curve_rows))

    logger.info(
        "[dashboard] All tables fetched — calls:%d analyses:%d rubric:%d "
        "segments:%d failures:%d insights:%d param_scores:%d curve_points:%d",
        len(calls), len(analyses), len(rubric_scores), len(call_segments_rows),
        len(failure_moments), len(emotional_insights), len(param_scores),
        len(engagement_curve_rows),
    )

    # ── Build lookup maps ──────────────────────────────────────────────────
    analysis_by_id:   Dict[str, Dict] = {a["id"]: a for a in analyses}
    analysis_by_call: Dict[str, Dict] = {a["call_id"]: a for a in analyses}
    call_by_id:       Dict[str, Dict] = {c["id"]: c for c in calls}

    ss_by_analysis:       Dict[str, List] = {}
    failure_by_analysis:  Dict[str, List] = {}
    insights_by_analysis: Dict[str, List] = {}
    emotion_by_analysis:  Dict[str, Dict] = {}
    rubric_by_analysis:   Dict[str, List] = {}

    for ss in soft_skills:
        ss_by_analysis.setdefault(ss["call_analysis_id"], []).append(ss)
    for fm in failure_moments:
        failure_by_analysis.setdefault(fm["call_analysis_id"], []).append(fm)
    for ei in emotional_insights:
        insights_by_analysis.setdefault(ei["call_analysis_id"], []).append(ei)
    for ea in emotion_analytics:
        emotion_by_analysis[ea["call_analysis_id"]] = {
            **ea,
            "emotion_distribution": _parse_json_field(ea.get("emotion_distribution"), {}),
            "emotion_durations":    _parse_json_field(ea.get("emotion_durations"), {}),
            "transitions":          _parse_json_field(ea.get("transitions"), []),
        }
    for rs in rubric_scores:
        rubric_by_analysis.setdefault(rs["call_analysis_id"], []).append(rs)

    # ── Pre-compute rubric average per analysis (excludes NA parameters) ──
    rubric_avg_by_analysis: Dict[str, float] = {}
    for aid, rs_list in rubric_by_analysis.items():
        pcts = [float(rs.get("percentage") or 0) for rs in rs_list if not rs.get("is_na")]
        rubric_avg_by_analysis[aid] = round(sum(pcts) / len(pcts), 1) if pcts else 0.0
    # ── DEBUG: print rubric averages and fatal set ─────────────────────────
    
    print("[DEBUG] rubric_avg_by_analysis:", rubric_avg_by_analysis)
    print("[DEBUG] total rubric_scores rows:", len(rubric_scores))
    for rs in rubric_scores[:3]:  # print first 3 to confirm structure
        print("[DEBUG] sample rubric_score row:", {
            "parameter_id": rs.get("parameter_id"),
            "percentage": rs.get("percentage"),
            "is_na": rs.get("is_na"),
            "call_analysis_id": rs.get("call_analysis_id"),
        })
    # call_id → items
    segments_by_call:       Dict[str, List] = {}
    call_score_by_call:     Dict[str, Dict] = {}
    param_scores_by_call:   Dict[str, List] = {}
    curve_by_call:          Dict[str, List] = {}
    transcription_by_audio: Dict[str, Dict] = {}

    for seg in call_segments_rows:
        segments_by_call.setdefault(seg["call_id"], []).append(seg)
    for cs in call_scores:
        call_score_by_call[cs["call_id"]] = cs
    for ps in param_scores:
        param_scores_by_call.setdefault(ps["call_id"], []).append(ps)
    for pt in engagement_curve_rows:
        curve_by_call.setdefault(pt["call_id"], []).append(pt)
    for t in transcriptions:
        transcription_by_audio[t.get("audio_filename", "")] = t

    notes_by_param_score: Dict[str, List] = {}
    for vn in validation_notes_rows:
        notes_by_param_score.setdefault(vn["parameter_score_id"], []).append(vn)

    # ── Pre-build fatal_call_ids ───────────────────────────────────────────
    # Must be built before agent loop and calls loop so both can reference it.
    fatal_call_ids: set = set()
    for rs in rubric_scores:
        if rs.get("parameter_id") == "project_knowledge_accuracy":
            if float(rs.get("percentage") or 0) == 0 and not rs.get("is_na"):
                _aid      = rs.get("call_analysis_id", "")
                _analysis = analysis_by_id.get(_aid, {})
                _cid      = _analysis.get("call_id")
                if _cid:
                    fatal_call_ids.add(_cid)

    # ── Per-agent performance ──────────────────────────────────────────────
    agent_stats: Dict[str, Dict] = {}

    for call in calls:
        agent_id   = call.get("agent_id")
        agent_name = (call.get("agents") or {}).get("name") or "Unknown"
        if not agent_id:
            continue

        analysis    = analysis_by_call.get(call["id"], {})
        analysis_id = analysis.get("id", "")
        lead        = call.get("lead_classification") or "UNKNOWN"
        duration    = float(call.get("duration_seconds") or 0)

        # Combined score: average(rubric_avg%, soft_skill%) → 0 on fatal
        soft_skill = float(analysis.get("overall_score") or 0)
        rubric_avg = rubric_avg_by_analysis.get(analysis_id, 0.0)
        is_fatal   = call["id"] in fatal_call_ids

        if is_fatal:
            score = 0.0
            grade = "F"
        else:
            score = round((soft_skill + rubric_avg) / 2, 1)
            grade = _grade_from_score(score)

        if agent_id not in agent_stats:
            agent_stats[agent_id] = {
                "agent_id":          agent_id,
                "agent_name":        agent_name,
                "call_count":        0,
                "scores":            [],
                "rubric_scores":     [],
                "grades":            {},
                "leads":             {"HOT": 0, "WARM": 0, "COLD": 0, "UNKNOWN": 0},
                "skill_ratings":     {
                    "empathy": [], "tone": [], "modulation": [],
                    "professionalism": [], "active_listening": [],
                },
                "failure_count":     0,
                "fatal_error_count": 0,
                "durations":         [],
                "insight_count":     0,
            }

        s = agent_stats[agent_id]
        s["call_count"] += 1
        s["scores"].append(score)
        s["rubric_scores"].append(rubric_avg)
        s["grades"][grade] = s["grades"].get(grade, 0) + 1
        s["leads"][lead]   = s["leads"].get(lead, 0) + 1
        s["durations"].append(duration)

        if is_fatal:
            s["fatal_error_count"] += 1

        if analysis_id:
            for ss in ss_by_analysis.get(analysis_id, []):
                skill  = ss.get("skill", "")
                rating = ss.get("rating", "")
                if skill in s["skill_ratings"]:
                    s["skill_ratings"][skill].append(rating)
            s["failure_count"] += len(failure_by_analysis.get(analysis_id, []))
            s["insight_count"] += len(insights_by_analysis.get(analysis_id, []))

    # Finalise agent summaries
    agents_summary = []
    for aid, s in agent_stats.items():
        avg_sc     = round(sum(s["scores"]) / len(s["scores"]), 1) if s["scores"] else 0.0
        avg_rubric = round(sum(s["rubric_scores"]) / len(s["rubric_scores"]), 1) if s["rubric_scores"] else 0.0
        avg_dur    = round(sum(s["durations"]) / len(s["durations"]), 1) if s["durations"] else 0.0

        skill_summary: Dict[str, Dict] = {}
        for skill, ratings in s["skill_ratings"].items():
            if ratings:
                good  = ratings.count("good")
                poor  = ratings.count("poor")
                needs = ratings.count("needs_improvement")
                skill_summary[skill] = {
                    "good":              good,
                    "needs_improvement": needs,
                    "poor":              poor,
                    "dominant": max(
                        ["good", "needs_improvement", "poor"],
                        key=lambda r, _r=ratings: _r.count(r),
                    ),
                }

        agents_summary.append({
            "agent_id":             aid,
            "agent_name":           s["agent_name"],
            "call_count":           s["call_count"],
            "avg_score":            avg_sc,
            "avg_rubric_score_pct": avg_rubric,
            "grades":               s["grades"],
            "leads":                s["leads"],
            "skill_summary":        skill_summary,
            "failure_count":        s["failure_count"],
            "fatal_error_count":    s["fatal_error_count"],
            "avg_duration_seconds": avg_dur,
            "insight_count":        s["insight_count"],
        })
    agents_summary.sort(key=lambda x: -x["avg_score"])

    # ── Failing rubric parameters ──────────────────────────────────────────
    param_stats: Dict[str, Dict] = {}

    for rs in rubric_scores:
        pid   = rs.get("parameter_id") or ""
        pname = rs.get("parameter_name") or pid
        pct   = float(rs.get("percentage") or 0)
        is_na = rs.get("is_na") or False

        if pid not in param_stats:
            param_stats[pid] = {
                "parameter_id":   pid,
                "parameter_name": pname,
                "occurrences":    0,
                "zero_scores":    0,
                "percentages":    [],
                "fatal_errors":   0,
                "fatal_subtypes": {
                    "wrong_project_name": 0, "wrong_pricing":  0,
                    "wrong_plot_size":    0, "wrong_approval": 0,
                    "wrong_location":     0,
                },
            }

        p = param_stats[pid]
        if not is_na:
            p["occurrences"] += 1
            p["percentages"].append(pct)
            if pct == 0:
                p["zero_scores"] += 1
                if pid == "project_knowledge_accuracy":
                    p["fatal_errors"] += 1
                    subtypes = _parse_fatal_subtypes(rs.get("validation_notes"))
                    for k, v in subtypes.items():
                        p["fatal_subtypes"][k] += v

    failing_params = []
    for pid, p in param_stats.items():
        if p["occurrences"] > 0:
            avg_pct   = round(sum(p["percentages"]) / len(p["percentages"]), 1)
            fail_rate = round((p["zero_scores"] / p["occurrences"]) * 100, 1)
            failing_params.append({
                "parameter_id":     pid,
                "parameter_name":   p["parameter_name"],
                "occurrences":      p["occurrences"],
                "avg_score_pct":    avg_pct,
                "zero_score_count": p["zero_scores"],
                "fail_rate_pct":    fail_rate,
                "fatal_errors":     p["fatal_errors"],
                "fatal_subtypes":   p["fatal_subtypes"],
            })
    failing_params.sort(key=lambda x: -x["fail_rate_pct"])

    # ── Fatal errors list ─────────────────────────────────────────────────
    fatal_errors = []

    for rs in rubric_scores:
        if rs.get("parameter_id") == "project_knowledge_accuracy":
            pct = float(rs.get("percentage") or 0)
            if pct == 0 and not rs.get("is_na"):
                analysis_id  = rs.get("call_analysis_id")
                analysis     = analysis_by_id.get(analysis_id, {})
                call         = call_by_id.get(analysis.get("call_id", ""), {})
                call_id_val  = call.get("id")
                agent_id_val = call.get("agent_id")
                agent_name   = (call.get("agents") or {}).get("name") or "Unknown"
                notes        = rs.get("validation_notes") or ""

                fatal_errors.append({
                    "call_id":          call_id_val,
                    "audio_filename":   call.get("audio_filename"),
                    "agent_id":         agent_id_val,
                    "agent_name":       agent_name,
                    "date":             (call.get("created_at") or "")[:10],
                    "validation_notes": notes if isinstance(notes, str) else json.dumps(notes),
                    "source":           "rubric_project_knowledge",
                    "fatal_subtypes":   _parse_fatal_subtypes(notes),
                })

    # ── Lead trends ───────────────────────────────────────────────────────
    lead_trend_map: Dict[str, Dict] = {}
    lead_totals = {"HOT": 0, "WARM": 0, "COLD": 0, "UNKNOWN": 0}

    for call in calls:
        date = (call.get("created_at") or "")[:10]
        lead = call.get("lead_classification") or "UNKNOWN"
        if date not in lead_trend_map:
            lead_trend_map[date] = {"date": date, "HOT": 0, "WARM": 0, "COLD": 0, "UNKNOWN": 0}
        lead_trend_map[date][lead] = lead_trend_map[date].get(lead, 0) + 1
        lead_totals[lead] = lead_totals.get(lead, 0) + 1

    lead_trend = sorted(lead_trend_map.values(), key=lambda x: x["date"])

    # ── Engagement drop analysis (OpenAI per call, memoized) ──────────────
    stage_failures: Dict[str, int] = {"start": 0, "mid": 0, "close": 0}
    engagement_by_call: Dict[str, Dict] = {}

    for call in calls:
        call_id_key   = call["id"]
        call_segs     = segments_by_call.get(call_id_key, [])
        analysis      = analysis_by_call.get(call_id_key, {})
        analysis_id   = analysis.get("id")
        call_failures = failure_by_analysis.get(analysis_id, []) if analysis_id else []

        if not call_segs:
            engagement_by_call[call_id_key] = {
                "drop_moments": [],
                "overall_engagement_summary": "No segment data available.",
                "peak_disengagement_stage": "unknown",
                "recovery_noted": False,
            }
            continue

        emotion_row      = emotion_by_analysis.get(analysis_id, {}) if analysis_id else {}
        dominant_emotion = (analysis.get("dominant_emotion") or "neutral")
        curve_points     = sorted(curve_by_call.get(call_id_key, []), key=lambda x: x.get("t_sec", 0))

        payload = {
            "segments": [
                {
                    "speaker":    s.get("speaker",    "Unknown"),
                    "start_time": float(s.get("start_time", 0.0)),
                    "end_time":   float(s.get("end_time",   0.0)),
                    "stage":      s.get("stage",      "unknown"),
                    "emotion":    s.get("emotion",    "neutral"),
                    "text":       s.get("text",       ""),
                }
                for s in sorted(call_segs, key=lambda x: x.get("start_time", 0.0))
            ],
            "emotion_summary": {
                "dominant_emotion":     dominant_emotion,
                "emotion_distribution": emotion_row.get("emotion_distribution", {}),
                "emotion_durations":    emotion_row.get("emotion_durations",    {}),
                "transitions":          emotion_row.get("transitions",          []),
                "summary":              emotion_row.get("summary",              ""),
            },
            "engagement_curve": [
                {"t_sec": pt.get("t_sec", 0), "engagement": pt.get("engagement", 0)}
                for pt in curve_points
            ],
        }

        result = _call_openai_engagement_analysis(payload, call_failures, call_id_key)
        engagement_by_call[call_id_key] = result

        for drop in result.get("drop_moments", []):
            s = drop.get("stage", "unknown")
            if s in stage_failures:
                stage_failures[s] += 1

    # ── Full call list ────────────────────────────────────────────────────
    failure_count_by_call: Dict[str, int] = {}
    for call in calls:
        a_id = (analysis_by_call.get(call["id"]) or {}).get("id")
        failure_count_by_call[call["id"]] = len(failure_by_analysis.get(a_id, [])) if a_id else 0

    calls_list = []
    for call in calls:
        analysis      = analysis_by_call.get(call["id"], {})
        cs            = call_score_by_call.get(call["id"], {})
        agent_name    = (call.get("agents") or {}).get("name") or "Unknown"
        cid           = call["id"]
        audio_fname   = call.get("audio_filename", "")
        transcription = transcription_by_audio.get(audio_fname, {})

        # ── Combined score: average(rubric_avg%, soft_skill%) → 0 on fatal
        analysis_id_for_score = analysis.get("id", "")
        soft_skill_score      = float(analysis.get("overall_score") or 0)
        rubric_avg            = rubric_avg_by_analysis.get(analysis_id_for_score, 0.0)
        is_fatal              = cid in fatal_call_ids

        if is_fatal:
            combined_score = 0.0
            combined_grade = "F"
        else:
            combined_score = round((soft_skill_score + rubric_avg) / 2, 1)
            combined_grade = _grade_from_score(combined_score)

        # Engagement curve
        curve_pts       = sorted(curve_by_call.get(cid, []), key=lambda x: x.get("t_sec", 0))
        sentiment_trace = [pt.get("engagement", 0) for pt in curve_pts]
        print(f"[DEBUG CALL {cid[:8]}] soft_skill={soft_skill_score} rubric_avg={rubric_avg} is_fatal={is_fatal} combined={combined_score} grade={combined_grade} analysis_id='{analysis_id_for_score[:8] if analysis_id_for_score else 'MISSING'}'")
        calls_list.append({
            "call_id":             cid,
            "audio_filename":      audio_fname,
            "agent_id":            call.get("agent_id"),
            "agent_name":          agent_name,
            "client_name":         transcription.get("client_name"),
            "date":                (call.get("created_at") or "")[:10],
            "duration_seconds":    float(call.get("duration_seconds") or 0),
            "status":              call.get("status"),
            "rubric_version":      call.get("rubric_version"),
            # Combined score (rubric avg + soft skill avg, 0 on fatal)
            "overall_score":       combined_score,
            "overall_grade":       combined_grade,
            # Raw components (for drill-down / debugging)
            "soft_skill_score":    soft_skill_score,
            "rubric_avg_score":    rubric_avg,
            "is_fatal":            is_fatal,
            # Other analysis fields
            "dominant_emotion":    analysis.get("dominant_emotion"),
            "overall_assessment":  analysis.get("overall_assessment"),
            # call_scores table summary (may be empty if table unused)
            "rubric_score":        cs.get("total_score"),
            "rubric_total_points": cs.get("total_points"),
            "rubric_percentage":   cs.get("percentage"),
            "core_sentiment":      cs.get("core_sentiment"),
            "engagement_summary":  cs.get("engagement_summary"),
            # Lead
            "lead_classification": call.get("lead_classification"),
            "lead_score":          call.get("lead_score"),
            "lead_confidence":     call.get("lead_confidence"),
            # Counts
            "failure_count":       failure_count_by_call.get(cid, 0),
            "fatal_error":         is_fatal,
            "segment_count":       len(segments_by_call.get(cid, [])),
            "insight_count":       len(insights_by_analysis.get(
                (analysis_by_call.get(cid) or {}).get("id", ""), []
            )),
            # Engagement curve
            "sentiment_trace":     sentiment_trace,
            # Report URLs
            "pdf_report_url":      call.get("pdf_report_url"),
            "excel_report_url":    call.get("excel_report_url"),
            "analysis_id":         analysis.get("id"),
        })

    # ── Overview KPIs — derived from combined scores in calls_list ─────────
    all_scores   = [float(c.get("overall_score") or 0) for c in calls_list]
    avg_score    = round(sum(all_scores) / len(all_scores), 1) if all_scores else 0.0
    total_calls  = len(calls)
    total_agents = len(agent_stats)

    # Grade distribution from combined grades
    grade_dist: Dict[str, int] = {}
    for c in calls_list:
        g = c.get("overall_grade") or "F"
        grade_dist[g] = grade_dist.get(g, 0) + 1

    emotion_dist: Dict[str, int] = {}
    for a in analyses:
        e = a.get("dominant_emotion") or "neutral"
        emotion_dist[e] = emotion_dist.get(e, 0) + 1

    all_durations    = [float(c.get("duration_seconds") or 0) for c in calls]
    avg_duration     = round(sum(all_durations) / len(all_durations), 1) if all_durations else 0.0
    fatal_count      = len(fatal_errors)
    fatal_rate       = round((fatal_count / total_calls) * 100, 1) if total_calls else 0.0
    classified_calls = sum(v for k, v in lead_totals.items() if k != "UNKNOWN")
    hot_rate         = round((lead_totals["HOT"] / classified_calls) * 100, 1) if classified_calls else 0.0

    all_rubric_pcts  = [float(cs.get("percentage") or 0) for cs in call_scores]
    avg_rubric_score = round(sum(all_rubric_pcts) / len(all_rubric_pcts), 1) if all_rubric_pcts else 0.0

    extraction_success = sum(1 for t in transcriptions if t.get("extraction_status") == "success")

    overview = {
        "total_calls":                total_calls,
        "total_agents":               total_agents,
        "avg_score":                  avg_score,
        "avg_rubric_score_pct":       avg_rubric_score,
        "grade_distribution":         grade_dist,
        "lead_totals":                lead_totals,
        "emotion_distribution":       emotion_dist,
        "total_failure_moments":      len(failure_moments),
        "total_emotional_insights":   len(emotional_insights),
        "total_fatal_errors":         fatal_count,
        "fatal_error_rate_pct":       fatal_rate,
        "avg_call_duration_seconds":  avg_duration,
        "hot_rate_pct":               hot_rate,
        "total_transcriptions":       len(transcriptions),
        "transcription_success_rate": round(extraction_success / len(transcriptions) * 100, 1) if transcriptions else 0.0,
    }

    logger.info(
        "[dashboard] Aggregation complete — calls:%d agents:%d avg_score:%.1f%% fatal:%d",
        total_calls, total_agents, avg_score, fatal_count,
    )

    filter_options = {
        "agents":  [{"id": a["agent_id"], "name": a["agent_name"]} for a in agents_summary],
        "grades":  sorted(grade_dist.keys()),
        "leads":   ["HOT", "WARM", "COLD", "UNKNOWN"],
        "stages":  ["start", "mid", "close"],
        "skills":  ["empathy", "tone", "modulation", "professionalism", "active_listening"],
        "emotions": list(emotion_dist.keys()),
        "date_range": {
            "min": calls_list[-1]["date"] if calls_list else None,
            "max": calls_list[0]["date"]  if calls_list else None,
        },
    }

    return {
        "overview":           overview,
        "agents":             agents_summary,
        "failing_params":     failing_params,
        "fatal_errors":       fatal_errors,
        "lead_trend":         lead_trend,
        "stage_failures":     stage_failures,
        "engagement_by_call": engagement_by_call,
        "calls":              calls_list,
        "filter_options":     filter_options,
        "last_updated":       datetime.now(timezone.utc).isoformat(),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Section 5 — Cache (frontend-managed, no server cache)
# ─────────────────────────────────────────────────────────────────────────────

def build_central_cache() -> None:
    """No-op — cache removed, frontend handles caching."""
    pass

build_cache = build_central_cache

def get_cache() -> Dict[str, Any]:
    """Query Supabase fresh on every call."""
    return _aggregate_all()

get_central_cache = get_cache


# ─────────────────────────────────────────────────────────────────────────────
# Section 6 — Filter helper
# ─────────────────────────────────────────────────────────────────────────────

def _filter_calls(
    calls: List[Dict],
    agent_id:   Optional[str]   = None,
    grade:      Optional[str]   = None,
    lead:       Optional[str]   = None,
    date_from:  Optional[str]   = None,
    date_to:    Optional[str]   = None,
    min_score:  Optional[float] = None,
    max_score:  Optional[float] = None,
) -> List[Dict]:
    result = calls
    if agent_id:
        result = [c for c in result if c.get("agent_id") == agent_id]
    if grade:
        result = [c for c in result if c.get("overall_grade") == grade]
    if lead:
        result = [c for c in result if c.get("lead_classification") == lead]
    if date_from:
        result = [c for c in result if (c.get("date") or "") >= date_from]
    if date_to:
        result = [c for c in result if (c.get("date") or "") <= date_to]
    if min_score is not None:
        result = [c for c in result if float(c.get("overall_score") or 0) >= min_score]
    if max_score is not None:
        result = [c for c in result if float(c.get("overall_score") or 0) <= max_score]
    return result


# ─────────────────────────────────────────────────────────────────────────────
# Section 7 — Endpoints
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/central")
async def dashboard_central(
    agent_id:   Optional[str]   = Query(None),
    grade:      Optional[str]   = Query(None),
    lead:       Optional[str]   = Query(None),
    date_from:  Optional[str]   = Query(None),
    date_to:    Optional[str]   = Query(None),
    min_score:  Optional[float] = Query(None),
    max_score:  Optional[float] = Query(None),
    trend_days: int             = Query(30, ge=1, le=365),
    top_params: int             = Query(10, ge=1, le=50),
    page:       int             = Query(1,  ge=1),
    page_size:  int             = Query(20, ge=1, le=100),
):
    """Single endpoint — returns all dashboard data from all 14 tables."""
    for label, val in [("date_from", date_from), ("date_to", date_to)]:
        if val:
            try:
                datetime.strptime(val, "%Y-%m-%d")
            except ValueError:
                raise HTTPException(status_code=400, detail=f"Invalid {label} — expected YYYY-MM-DD.")

    if lead and lead not in ("HOT", "WARM", "COLD", "UNKNOWN"):
        raise HTTPException(status_code=400, detail="lead must be HOT, WARM, COLD, or UNKNOWN.")

    try:
        data = _aggregate_all()
        if not data:
            raise HTTPException(status_code=503, detail="Dashboard data unavailable.")

        cutoff     = (datetime.now(timezone.utc) - timedelta(days=trend_days)).strftime("%Y-%m-%d")
        lead_trend = [t for t in data.get("lead_trend", []) if t.get("date", "") >= cutoff]

        all_calls = data.get("calls", [])
        filtered  = _filter_calls(
            all_calls, agent_id=agent_id, grade=grade, lead=lead,
            date_from=date_from, date_to=date_to,
            min_score=min_score, max_score=max_score,
        )
        total = len(filtered)
        start = (page - 1) * page_size
        paged = filtered[start: start + page_size]

        fatal_errors = data.get("fatal_errors", [])
        if agent_id:
            fatal_errors = [e for e in fatal_errors if e.get("agent_id") == agent_id]

        return JSONResponse(content={
            "overview":             data.get("overview", {}),
            "agents":               data.get("agents", []),
            "failing_params":       data.get("failing_params", [])[:top_params],
            "fatal_errors":         fatal_errors,
            "lead_trend":           lead_trend,
            "stage_failures":       data.get("stage_failures", {}),
            "engagement_by_call":   data.get("engagement_by_call", {}),
            "calls":                paged,
            "filter_options":       data.get("filter_options", {}),
            "last_updated":         data.get("last_updated"),
            "total_calls_returned": total,
            "page":                 page,
            "page_size":            page_size,
            "total_pages":          -(-total // page_size),
        })

    except HTTPException:
        raise
    except ConnectionError as exc:
        raise HTTPException(status_code=503, detail=f"Database connection failed: {exc}")
    except Exception as exc:
        logger.exception("[dashboard] Aggregation error: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to build dashboard.")


@router.get("/overview")
async def dashboard_overview():
    try:
        data = get_cache()
        if not data:
            raise HTTPException(status_code=503, detail="Dashboard data unavailable.")
        return JSONResponse(content={**data.get("overview", {}), "last_updated": data.get("last_updated")})
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/agents")
async def dashboard_agents(agent_id: Optional[str] = Query(None)):
    try:
        data   = get_cache()
        agents = data.get("agents", [])
        if agent_id:
            agents = [a for a in agents if a["agent_id"] == agent_id]
            if not agents:
                raise HTTPException(status_code=404, detail=f"Agent '{agent_id}' not found.")
        return JSONResponse(content={"agents": agents, "last_updated": data.get("last_updated")})
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/calls")
async def dashboard_calls(
    agent_id:  Optional[str]   = Query(None),
    grade:     Optional[str]   = Query(None),
    lead:      Optional[str]   = Query(None),
    date_from: Optional[str]   = Query(None),
    date_to:   Optional[str]   = Query(None),
    min_score: Optional[float] = Query(None),
    max_score: Optional[float] = Query(None),
    page:      int             = Query(1,  ge=1),
    page_size: int             = Query(20, ge=1, le=100),
):
    try:
        data     = get_cache()
        filtered = _filter_calls(
            data.get("calls", []),
            agent_id=agent_id, grade=grade, lead=lead,
            date_from=date_from, date_to=date_to,
            min_score=min_score, max_score=max_score,
        )
        total = len(filtered)
        start = (page - 1) * page_size
        return JSONResponse(content={
            "calls":        filtered[start: start + page_size],
            "total":        total,
            "page":         page,
            "page_size":    page_size,
            "total_pages":  -(-total // page_size),
            "last_updated": data.get("last_updated"),
        })
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/call/{call_id}")
async def dashboard_call_detail(call_id: str):
    """Full drill-down for one call — reads live from all relevant tables."""
    try:
        db = _get_db()

        call_resp = db.table("calls").select("*, agents(name)").eq("id", call_id).single().execute()
        if not call_resp.data:
            raise HTTPException(status_code=404, detail="Call not found.")
        call = call_resp.data

        analysis_resp = db.table("call_analysis").select("*").eq(
            "call_id", call_id
        ).order("created_at", desc=True).limit(1).execute()
        analysis    = analysis_resp.data[0] if analysis_resp.data else {}
        analysis_id = analysis.get("id")

        soft_skills             = []
        failure_moments_data    = []
        emotional_insights_data = []
        emotion_analytics_data  = {}
        rubric_scores_data      = []
        segments                = []
        call_score_data         = {}
        param_scores_data       = []
        curve_data              = []
        transcription_data      = {}

        if analysis_id:
            soft_skills             = db.table("soft_skill_scores").select("*").eq("call_analysis_id", analysis_id).execute().data or []
            failure_moments_data    = db.table("failure_moments").select("*").eq("call_analysis_id", analysis_id).execute().data or []
            emotional_insights_data = db.table("emotional_insights").select("*").eq("call_analysis_id", analysis_id).execute().data or []
            ea                      = db.table("emotion_analytics").select("*").eq("call_analysis_id", analysis_id).execute().data or []
            emotion_analytics_data  = ea[0] if ea else {}
            rubric_scores_data      = db.table("rubric_scores").select("*").eq("call_analysis_id", analysis_id).execute().data or []

        segments          = db.table("call_segments").select("*").eq("call_id", call_id).order("start_time").execute().data or []
        cs                = db.table("call_scores").select("*").eq("call_id", call_id).execute().data or []
        call_score_data   = cs[0] if cs else {}
        param_scores_data = db.table("call_parameter_scores").select("*").eq("call_id", call_id).execute().data or []
        curve_data        = db.table("call_engagement_curve").select("*").eq("call_id", call_id).order("t_sec").execute().data or []

        audio_fname = call.get("audio_filename", "")
        if audio_fname:
            tr = db.table("call_transcriptions").select("*").eq("audio_filename", audio_fname).limit(1).execute().data or []
            transcription_data = tr[0] if tr else {}

        param_score_ids       = [ps["id"] for ps in param_scores_data if ps.get("id")]
        validation_notes_data = []
        if param_score_ids:
            validation_notes_data = db.table("call_parameter_validation_notes").select("*").in_(
                "parameter_score_id", param_score_ids
            ).execute().data or []

        return JSONResponse(content={
            "call":               call,
            "transcription":      transcription_data,
            "analysis":           analysis,
            "soft_skills":        soft_skills,
            "failure_moments":    failure_moments_data,
            "emotional_insights": emotional_insights_data,
            "emotion_analytics":  emotion_analytics_data,
            "rubric_scores":      rubric_scores_data,
            "call_score":         call_score_data,
            "parameter_scores":   param_scores_data,
            "validation_notes":   validation_notes_data,
            "segments":           segments,
            "engagement_curve":   curve_data,
        })

    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Call detail error for %s: %s", call_id, exc)
        raise HTTPException(status_code=500, detail="Failed to retrieve call details.")


@router.get("/failing-params")
async def dashboard_failing_params(limit: int = Query(10)):
    try:
        data = get_cache()
        return JSONResponse(content={
            "failing_params": data.get("failing_params", [])[:limit],
            "last_updated":   data.get("last_updated"),
        })
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/fatal-errors")
async def dashboard_fatal_errors(
    agent_id:  Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to:   Optional[str] = Query(None),
):
    try:
        data   = get_cache()
        errors = data.get("fatal_errors", [])
        if agent_id:
            errors = [e for e in errors if e.get("agent_id") == agent_id]
        if date_from:
            errors = [e for e in errors if (e.get("date") or "") >= date_from]
        if date_to:
            errors = [e for e in errors if (e.get("date") or "") <= date_to]
        return JSONResponse(content={
            "fatal_errors": errors,
            "count":        len(errors),
            "last_updated": data.get("last_updated"),
        })
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/lead-trends")
async def dashboard_lead_trends(days: int = Query(30)):
    try:
        data   = get_cache()
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
        trend  = [t for t in data.get("lead_trend", []) if t.get("date", "") >= cutoff]
        return JSONResponse(content={
            "trend":        trend,
            "totals":       data.get("overview", {}).get("lead_totals", {}),
            "last_updated": data.get("last_updated"),
        })
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/engagement-drops")
async def dashboard_engagement_drops(call_id: Optional[str] = Query(None)):
    try:
        data     = get_cache()
        per_call = data.get("engagement_by_call", {})
        if call_id:
            result = per_call.get(call_id)
            if result is None:
                raise HTTPException(status_code=404, detail=f"No engagement analysis for call '{call_id}'.")
            return JSONResponse(content={"call_id": call_id, "analysis": result, "last_updated": data.get("last_updated")})
        return JSONResponse(content={
            "stage_failures":    data.get("stage_failures", {}),
            "per_call_analysis": per_call,
            "last_updated":      data.get("last_updated"),
        })
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/filters")
async def dashboard_filters():
    try:
        return JSONResponse(content=get_cache().get("filter_options", {}))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/refresh")
async def dashboard_refresh():
    return JSONResponse(content={"message": "Cache is frontend-managed. No server cache to refresh."})


@router.post("/central/refresh")
async def central_refresh():
    return await dashboard_refresh()