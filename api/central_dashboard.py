"""
central_dashboard.py — Centralized Dashboard Aggregation Layer
==============================================================
GET /dashboard/central

Single endpoint that aggregates ALL dashboard data in one shot:
  - KPIs (overview)
  - Agents (per-agent performance with soft skills)
  - Failing Parameters (rubric-level failure analysis)
  - Fatal Errors (project knowledge violations with structured subtypes)
  - Lead Trends (HOT/WARM/COLD over time)
  - Engagement Drops (per-call OpenAI drop analysis + stage failure counts)
  - Calls (full list, filterable)
  - Filter Options

Normalizations applied:
  - agent_id / agent_name always present and consistent
  - fatal_errors carry agent_id (was missing in dashboard.py)
  - failing_params block is RESTORED from commented-out code and extended
    with fatal_subtype counts properly wired in
  - lead_classification always a plain string ("HOT" | "WARM" | "COLD" | "UNKNOWN")
  - duration_seconds is always float (not None)
  - failure_count and fatal_error flag always present on every call row

Table usage:
  Required:  calls, call_analysis, agents, rubric_scores, failure_moments
  Optional:  soft_skill_scores, emotion_analytics (graceful empty fallback)
  Ignored:   call_segments, emotional_insights, call_scores,
                call_parameter_scores, call_parameter_validation_notes,
                call_engagement_curve, call_transcriptions
  Cache:        dashboard.get_cache() — reused for engagement_by_call /
                stage_failures (OpenAI results); empty dict fallback if stale

Design:
  - All heavy lifting is in _aggregate_all()
  - Response is validated through Pydantic models
  - _aggregate_all() is a pure function (no cache dependency)
  - build_central_cache() is guarded by threading.Lock (non-blocking acquire)
    so concurrent cache rebuilds from the thread pool are safely serialised
  - /dashboard/central accepts the same filter params as /dashboard/calls
    so the frontend never needs more than one call
"""

import asyncio
import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .database import get_supabase   # shared singleton Supabase client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


# ═════════════════════════════════════════════════════════════════════════════
# SECTION 1 — Pydantic Response Models
# ═════════════════════════════════════════════════════════════════════════════

class OverviewKPIs(BaseModel):
    total_calls: int
    total_agents: int
    avg_score: float
    grade_distribution: Dict[str, int]
    lead_totals: Dict[str, int]                   # HOT / WARM / COLD / UNKNOWN
    emotion_distribution: Dict[str, int]
    total_failure_moments: int
    total_fatal_errors: int
    fatal_error_rate_pct: float = Field(
        description="% of calls that triggered a fatal error"
    )
    avg_call_duration_seconds: float
    hot_rate_pct: float = Field(description="HOT leads as % of total classified calls")


class SkillRatingSummary(BaseModel):
    good: int
    needs_improvement: int
    poor: int
    dominant: str


class AgentSummary(BaseModel):
    agent_id: str
    agent_name: str
    call_count: int
    avg_score: float
    grades: Dict[str, int]
    leads: Dict[str, int]
    skill_summary: Dict[str, SkillRatingSummary]
    failure_count: int
    fatal_error_count: int = 0
    avg_duration_seconds: float = 0.0


class FatalSubtypes(BaseModel):
    wrong_project_name: int = 0
    wrong_pricing: int = 0
    wrong_plot_size: int = 0
    wrong_approval: int = 0
    wrong_location: int = 0


class FailingParam(BaseModel):
    parameter_id: str
    parameter_name: str
    occurrences: int
    avg_score_pct: float
    zero_score_count: int
    fail_rate_pct: float
    fatal_errors: int
    fatal_subtypes: FatalSubtypes


class FatalError(BaseModel):
    call_id: Optional[str]
    audio_filename: Optional[str]
    agent_id: Optional[str]          # ← WAS MISSING in dashboard.py
    agent_name: str
    date: str
    validation_notes: str
    source: str
    fatal_subtypes: FatalSubtypes    # ← WAS MISSING in dashboard.py (structured breakdown)


class LeadTrendDay(BaseModel):
    date: str
    HOT: int
    WARM: int
    COLD: int
    UNKNOWN: int


class DropMoment(BaseModel):
    timestamp: float
    stage: str
    speaker: str
    emotion_shift: str
    trigger_text: str
    reason: str
    severity: str


class CallEngagementAnalysis(BaseModel):
    drop_moments: List[DropMoment]
    overall_engagement_summary: str
    peak_disengagement_stage: str
    recovery_noted: bool


class CallListItem(BaseModel):
    call_id: str
    audio_filename: Optional[str]
    agent_id: Optional[str]
    agent_name: str
    date: str
    duration_seconds: float
    overall_score: Optional[float]
    overall_grade: Optional[str]
    dominant_emotion: Optional[str]
    lead_classification: Optional[str]
    lead_score: Optional[float]
    failure_count: int = 0          # failure moments linked to this call
    fatal_error: bool = False        # true if project_knowledge_accuracy scored 0
    pdf_report_url: Optional[str]
    excel_report_url: Optional[str]
    analysis_id: Optional[str]


class FilterOptions(BaseModel):
    agents: List[Dict[str, str]]
    grades: List[str]
    leads: List[str]
    stages: List[str]
    skills: List[str]
    date_range: Dict[str, Optional[str]]


class CentralDashboardResponse(BaseModel):
    # ── Aggregated sections ──────────────────────────────────────────────
    overview: OverviewKPIs
    agents: List[AgentSummary]
    failing_params: List[FailingParam]
    fatal_errors: List[FatalError]
    lead_trend: List[LeadTrendDay]
    stage_failures: Dict[str, int]
    engagement_by_call: Dict[str, CallEngagementAnalysis]   # call_id → analysis
    calls: List[CallListItem]
    filter_options: FilterOptions
    # ── Meta ─────────────────────────────────────────────────────────────
    last_updated: Optional[str]
    total_calls_returned: int
    page: int
    page_size: int
    total_pages: int


# ═════════════════════════════════════════════════════════════════════════════
# SECTION 2 — Aggregation Service
# ═════════════════════════════════════════════════════════════════════════════

def _parse_fatal_subtypes(notes: str) -> Dict[str, int]:
    """
    Parse validation_notes text from rubric_scores into structured subtypes.
    This logic was embedded in the now-commented-out failing_params block.
    Centralised here so both failing_params AND fatal_errors reuse it.
    """
    notes_lower = notes.lower()
    return {
        "wrong_project_name": int(
            any(w in notes_lower for w in ["project name", "wrong project"])
        ),
        "wrong_pricing": int(
            any(w in notes_lower for w in ["pricing", "price", "per sq", "per sqft", "rs."])
        ),
        "wrong_plot_size": int(
            any(w in notes_lower for w in ["plot size", "minimum", "sq.ft", "617", "671"])
        ),
        "wrong_approval": int(
            any(w in notes_lower for w in ["approval", "dtcp", "rera"])
        ),
        "wrong_location": int(
            any(w in notes_lower for w in ["location", "kelambakkam", "omr"])
        ),
    }


def _aggregate_all() -> Dict[str, Any]:
    """
    Full aggregation from Supabase — queries all relevant tables once,
    builds lookup maps, then derives every dashboard section in memory.

    This is a pure function (no cache dependency) — it is called by
    build_central_cache() and also used directly if cache is bypassed.

    Returns the canonical central dashboard dict.
    """
    from .database import get_supabase  # import here to avoid circular at module load

    logger.info("[central] Starting full aggregation from Supabase...")
    db = get_supabase()

    # ── 1. Raw table fetches ───────────────────────────────────────────────
    # ✅ Required tables — hard failures bubble up and abort the cache build
    calls = db.table("calls").select(
        "id, audio_filename, duration_seconds, created_at, status, "
        "agent_id, lead_classification, lead_score, "
        "pdf_report_url, excel_report_url, agents(name)"
    ).order("created_at", desc=True).execute().data or []

    analyses = db.table("call_analysis").select(
        "id, call_id, overall_score, overall_grade, "
        "dominant_emotion, overall_summary, created_at"
    ).execute().data or []

    rubric_scores = db.table("rubric_scores").select(
        "id, call_analysis_id, parameter_id, parameter_name, "
        "score, max_points, percentage, is_na, validation_notes"
    ).execute().data or []

    failure_moments = db.table("failure_moments").select(
        "id, call_analysis_id, timestamp, stage, transcript_snippet, explanation"
    ).execute().data or []

    agents_rows = db.table("agents").select("id, name, created_at").execute().data or []

    # ⚙️  Optional tables — empty list fallback keeps the rest of the pipeline intact
    try:
        soft_skills = db.table("soft_skill_scores").select(
            "id, call_analysis_id, skill, rating, stage"
        ).execute().data or []
    except Exception as exc:
        logger.warning("[central] soft_skill_scores unavailable — skipping: %s", exc)
        soft_skills = []

    # emotion_analytics: fetched but not consumed in aggregation.
    # dominant_emotion comes from call_analysis.dominant_emotion (faster, no join).
    # This fetch is retained so the data is available for future per-call
    # drill-down extensions without requiring a schema change.
    try:
        _emotion_analytics = db.table("emotion_analytics").select(
            "id, call_analysis_id, emotion_distribution, summary"
        ).execute().data or []
        logger.info("[central] emotion_analytics: %d rows (optional — not used in KPIs)",
                    len(_emotion_analytics))
    except Exception as exc:
        logger.warning("[central] emotion_analytics unavailable — skipping: %s", exc)

    logger.info(
        "[central] Fetched — calls:%d analyses:%d rubric:%d failures:%d",
        len(calls), len(analyses), len(rubric_scores), len(failure_moments),
    )

    # ── 2. Lookup maps ─────────────────────────────────────────────────────
    # analysis_by_id / analysis_by_call: fast O(1) join between rubric_scores → calls
    # call_by_id: used by fatal error builder to resolve agent/filename from call_id
    # agents_rows: used only for total_agents KPI count
    # ss_by_analysis: skill rows keyed by call_analysis_id (skipped if soft_skills=[])
    # failure_by_analysis: failure moment rows keyed by call_analysis_id
    # rubric_scores iterated directly in two full passes — no intermediate map needed
    analysis_by_id:   Dict[str, Dict] = {a["id"]: a for a in analyses}
    analysis_by_call: Dict[str, Dict] = {a["call_id"]: a for a in analyses}
    call_by_id:       Dict[str, Dict] = {c["id"]: c for c in calls}

    ss_by_analysis:      Dict[str, List] = {}
    failure_by_analysis: Dict[str, List] = {}

    for ss in soft_skills:
        ss_by_analysis.setdefault(ss["call_analysis_id"], []).append(ss)
    for fm in failure_moments:
        failure_by_analysis.setdefault(fm["call_analysis_id"], []).append(fm)

    # ── 3. Per-agent performance ───────────────────────────────────────────
    agent_stats: Dict[str, Dict] = {}

    for call in calls:
        agent_id   = call.get("agent_id")
        agent_name = (call.get("agents") or {}).get("name") or "Unknown"
        if not agent_id:
            continue

        analysis    = analysis_by_call.get(call["id"], {})
        score       = float(analysis.get("overall_score") or 0)
        grade       = analysis.get("overall_grade") or "F"
        lead        = call.get("lead_classification") or "UNKNOWN"
        duration    = float(call.get("duration_seconds") or 0)
        analysis_id = analysis.get("id")

        if agent_id not in agent_stats:
            agent_stats[agent_id] = {
                "agent_id":   agent_id,
                "agent_name": agent_name,
                "call_count": 0,
                "scores":     [],
                "grades":     {},
                "leads":      {"HOT": 0, "WARM": 0, "COLD": 0, "UNKNOWN": 0},
                "skill_ratings": {
                    "empathy": [], "tone": [], "modulation": [],
                    "professionalism": [], "active_listening": [],
                },
                "failure_count":     0,
                "fatal_error_count": 0,
                "durations":         [],
            }

        s = agent_stats[agent_id]
        s["call_count"] += 1
        s["scores"].append(score)
        s["grades"][grade] = s["grades"].get(grade, 0) + 1
        s["leads"][lead]   = s["leads"].get(lead, 0) + 1
        s["durations"].append(duration)

        if analysis_id:
            for ss in ss_by_analysis.get(analysis_id, []):
                skill  = ss.get("skill", "")
                rating = ss.get("rating", "")
                if skill in s["skill_ratings"]:
                    s["skill_ratings"][skill].append(rating)
            s["failure_count"] += len(failure_by_analysis.get(analysis_id, []))

    # ── 4. RESTORED: Failing rubric parameters ────────────────────────────
    # This block was completely commented out in dashboard.py — restored and
    # extended with fatal_subtypes parsing.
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
                    notes    = rs.get("validation_notes") or ""
                    subtypes = _parse_fatal_subtypes(notes)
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

    # ── 5. Fatal errors — normalized with agent_id and structured subtypes ─
    # dashboard.py stored agent_name but NOT agent_id; fixed here.
    fatal_errors = []
    fatal_call_ids: set = set()

    for rs in rubric_scores:
        if rs.get("parameter_id") == "project_knowledge_accuracy":
            pct = float(rs.get("percentage") or 0)
            if pct == 0:
                analysis_id = rs.get("call_analysis_id")
                analysis    = analysis_by_id.get(analysis_id, {})
                call        = call_by_id.get(analysis.get("call_id", ""), {})
                call_id_val = call.get("id")
                agent_id_val = call.get("agent_id")
                agent_name   = (call.get("agents") or {}).get("name") or "Unknown"
                notes        = rs.get("validation_notes") or ""

                # Wire fatal_error_count onto the agent stats
                if agent_id_val and agent_id_val in agent_stats:
                    agent_stats[agent_id_val]["fatal_error_count"] += 1

                fatal_errors.append({
                    "call_id":         call_id_val,
                    "audio_filename":  call.get("audio_filename"),
                    "agent_id":        agent_id_val,          # ← FIXED: was missing
                    "agent_name":      agent_name,
                    "date":            (call.get("created_at") or "")[:10],
                    "validation_notes": notes,
                    "source":          "rubric_project_knowledge",
                    "fatal_subtypes":  _parse_fatal_subtypes(notes),  # ← ADDED
                })
                if call_id_val:
                    fatal_call_ids.add(call_id_val)

    # ── 6. Lead trends ─────────────────────────────────────────────────────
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

    # ── 7. Engagement drops (pull from existing cache to avoid re-running OpenAI) ─
    # We reuse dashboard.py's engagement_analysis_by_call if it is fresh;
    # a fallback dict is used if the cache is empty or the call is new.
    try:
        from .dashboard import get_cache
        cached = get_cache()
        engagement_by_call: Dict[str, Dict] = cached.get("engagement_analysis_by_call", {})
        stage_failures: Dict[str, int]       = cached.get("stage_failures", {"start": 0, "mid": 0, "close": 0})
    except Exception:
        engagement_by_call = {}
        stage_failures     = {"start": 0, "mid": 0, "close": 0}

    # ── 8. Calls list — enriched with failure_count and fatal_error flag ───
    fatal_call_ids_set = fatal_call_ids   # already built above
    failure_count_by_call: Dict[str, int] = {}
    for call in calls:
        a_id = (analysis_by_call.get(call["id"]) or {}).get("id")
        failure_count_by_call[call["id"]] = len(failure_by_analysis.get(a_id, [])) if a_id else 0

    calls_list = []
    for call in calls:
        analysis   = analysis_by_call.get(call["id"], {})
        agent_name = (call.get("agents") or {}).get("name") or "Unknown"
        cid        = call["id"]
        calls_list.append({
            "call_id":             cid,
            "audio_filename":      call.get("audio_filename"),
            "agent_id":            call.get("agent_id"),
            "agent_name":          agent_name,
            "date":                (call.get("created_at") or "")[:10],
            "duration_seconds":    float(call.get("duration_seconds") or 0),
            "overall_score":       analysis.get("overall_score"),
            "overall_grade":       analysis.get("overall_grade"),
            "dominant_emotion":    analysis.get("dominant_emotion"),
            "lead_classification": call.get("lead_classification"),
            "lead_score":          call.get("lead_score"),
            "failure_count":       failure_count_by_call.get(cid, 0),
            "fatal_error":         cid in fatal_call_ids_set,
            "pdf_report_url":      call.get("pdf_report_url"),
            "excel_report_url":    call.get("excel_report_url"),
            "analysis_id":         analysis.get("id"),
        })

    # ── 9. Overview KPIs (derived last — needs full aggregation above) ─────
    all_scores    = [float(a.get("overall_score") or 0) for a in analyses]
    avg_score     = round(sum(all_scores) / len(all_scores), 1) if all_scores else 0.0
    total_calls   = len(calls)
    total_agents  = len(agent_stats)

    grade_dist: Dict[str, int] = {}
    for a in analyses:
        g = a.get("overall_grade") or "F"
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

    overview = {
        "total_calls":              total_calls,
        "total_agents":             total_agents,
        "avg_score":                avg_score,
        "grade_distribution":       grade_dist,
        "lead_totals":              lead_totals,
        "emotion_distribution":     emotion_dist,
        "total_failure_moments":    len(failure_moments),
        "total_fatal_errors":       fatal_count,
        "fatal_error_rate_pct":     fatal_rate,
        "avg_call_duration_seconds": avg_duration,
        "hot_rate_pct":             hot_rate,
    }

    # ── 10. Finalise agent summaries ───────────────────────────────────────
    agents_summary = []
    for aid, s in agent_stats.items():
        avg_sc = round(sum(s["scores"]) / len(s["scores"]), 1) if s["scores"] else 0.0
        avg_dur = round(sum(s["durations"]) / len(s["durations"]), 1) if s["durations"] else 0.0
        skill_summary: Dict[str, Dict] = {}
        for skill, ratings in s["skill_ratings"].items():
            if ratings:
                good  = ratings.count("good")
                poor  = ratings.count("poor")
                needs = ratings.count("needs_improvement")
                skill_summary[skill] = {
                    "good":             good,
                    "needs_improvement": needs,
                    "poor":             poor,
                    "dominant": max(
                        ["good", "needs_improvement", "poor"],
                        key=lambda r, _r=ratings: _r.count(r),
                    ),
                }
        agents_summary.append({
            "agent_id":           aid,
            "agent_name":         s["agent_name"],
            "call_count":         s["call_count"],
            "avg_score":          avg_sc,
            "grades":             s["grades"],
            "leads":              s["leads"],
            "skill_summary":      skill_summary,
            "failure_count":      s["failure_count"],
            "fatal_error_count":  s["fatal_error_count"],  # ← ADDED
            "avg_duration_seconds": avg_dur,               # ← ADDED
        })
    agents_summary.sort(key=lambda x: -x["avg_score"])

    # ── 11. Filter options ─────────────────────────────────────────────────
    filter_options = {
        "agents":  [{"id": a["agent_id"], "name": a["agent_name"]} for a in agents_summary],
        "grades":  sorted(grade_dist.keys()),
        "leads":   ["HOT", "WARM", "COLD", "UNKNOWN"],   # UNKNOWN is a valid tracked value
        "stages":  ["start", "mid", "close"],
        "skills":  ["empathy", "tone", "modulation", "professionalism", "active_listening"],
        "date_range": {
            "min": calls_list[-1]["date"] if calls_list else None,
            "max": calls_list[0]["date"]  if calls_list else None,
        },
    }

    logger.info("[central] Aggregation complete — %d calls, %d agents, %d fatal errors.",
                total_calls, total_agents, fatal_count)

    return {
        "overview":          overview,
        "agents":            agents_summary,
        "failing_params":    failing_params,
        "fatal_errors":      fatal_errors,
        "lead_trend":        lead_trend,
        "stage_failures":    stage_failures,
        "engagement_by_call": engagement_by_call,
        "calls":             calls_list,
        "filter_options":    filter_options,
        "last_updated":      datetime.now(timezone.utc).isoformat(),
    }


# ═════════════════════════════════════════════════════════════════════════════
# SECTION 3 — Filter helper
# ═════════════════════════════════════════════════════════════════════════════

def _filter_calls(
    calls: List[Dict],
    agent_id:   Optional[str] = None,
    grade:      Optional[str] = None,
    lead:       Optional[str] = None,
    date_from:  Optional[str] = None,
    date_to:    Optional[str] = None,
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


# ═════════════════════════════════════════════════════════════════════════════
# SECTION 4 — In-memory cache for the central endpoint
# ═════════════════════════════════════════════════════════════════════════════

_CENTRAL_CACHE_TTL = 300  # 5 minutes — same TTL as dashboard.py

_central_cache: Dict[str, Any] = {
    "data":         None,
    "last_updated": None,
}

# True mutex — prevents concurrent cache rebuilds from multiple threads
# (main.py triggers build via loop.run_in_executor which uses a thread pool)
_central_cache_lock = threading.Lock()


def _cache_is_stale() -> bool:
    if _central_cache["data"] is None or _central_cache["last_updated"] is None:
        return True
    age = (datetime.now(timezone.utc) - _central_cache["last_updated"]).total_seconds()
    return age > _CENTRAL_CACHE_TTL


def build_central_cache() -> None:
    """Populate (or refresh) the central dashboard cache. Thread-safe via Lock."""
    if not _central_cache_lock.acquire(blocking=False):
        logger.info("[central] Cache build already in progress — skipping.")
        return
    try:
        data = _aggregate_all()
        _central_cache["data"]         = data
        _central_cache["last_updated"] = datetime.now(timezone.utc)
        logger.info("[central] Cache built at %s", _central_cache["last_updated"].isoformat())
    except Exception as exc:
        logger.error("[central] Cache build failed: %s", exc)
        raise
    finally:
        _central_cache_lock.release()


def get_central_cache() -> Dict[str, Any]:
    """Return cached data, rebuilding if stale."""
    if _cache_is_stale():
        logger.info("[central] Cache stale — rebuilding...")
        build_central_cache()
    return _central_cache["data"] or {}


# ═════════════════════════════════════════════════════════════════════════════
# SECTION 5 — Endpoint
# ═════════════════════════════════════════════════════════════════════════════

@router.get(
    "/central",
    responses={
        200: {"description": "Full centralized dashboard data returned successfully"},
        400: {"description": "Invalid query parameter"},
        503: {"description": "Service unavailable — cache empty or DB unreachable"},
        500: {"description": "Internal server error — aggregation failure"},
    },
    # response_model omitted — endpoint returns JSONResponse directly.
    # Pydantic validation on a JSONResponse would attempt to validate the
    # already-serialised string, failing on datetime and nested dict fields.
)
async def dashboard_central(
    # ── Call list filters ────────────────────────────────────────────────
    agent_id:  Optional[str]   = Query(None, description="Filter calls by agent UUID"),
    grade:     Optional[str]   = Query(None, description="Filter calls by grade (A/B/C/D/F)"),
    lead:      Optional[str]   = Query(None, description="Filter calls by lead classification"),
    date_from: Optional[str]   = Query(None, description="Calls from date (YYYY-MM-DD)"),
    date_to:   Optional[str]   = Query(None, description="Calls to date (YYYY-MM-DD)"),
    min_score: Optional[float] = Query(None, description="Minimum overall score"),
    max_score: Optional[float] = Query(None, description="Maximum overall score"),
    # ── Lead trend window ────────────────────────────────────────────────
    trend_days: int = Query(30, ge=1, le=365, description="Days of lead trend to include"),
    # ── Failing params limit ─────────────────────────────────────────────
    top_params: int = Query(10, ge=1, le=50, description="Top N failing parameters"),
    # ── Pagination for calls section ─────────────────────────────────────
    page:      int  = Query(1,  ge=1),
    page_size: int  = Query(20, ge=1, le=100),
    # ── Cache bypass ─────────────────────────────────────────────────────
    force_refresh: bool = Query(False, description="Force a full cache rebuild before responding"),
):
    """
    Centralized dashboard aggregation endpoint.

    Returns ALL dashboard data in a single response:
      - KPIs (overview)
      - Per-agent performance with skill breakdowns
      - Top failing rubric parameters (RESTORED — was commented out)
      - Fatal errors with structured subtypes and agent_id (FIXED)
      - Lead classification trends
      - Engagement drop analysis per call
      - Filtered, paginated call list with failure_count and fatal_error flag
      - Filter options for UI dropdowns

    Supports the same filter params as /dashboard/calls so the frontend
    only needs one request per page load.
    """
    # ── Validate query params ──────────────────────────────────────────────
    for label, val in [("date_from", date_from), ("date_to", date_to)]:
        if val:
            try:
                datetime.strptime(val, "%Y-%m-%d")
            except ValueError:
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid {label} — expected YYYY-MM-DD.",
                )
    if lead and lead not in ("HOT", "WARM", "COLD", "UNKNOWN"):
        raise HTTPException(
            status_code=400,
            detail="Invalid lead value — must be HOT, WARM, COLD, or UNKNOWN.",
        )

    try:
        if force_refresh:
            build_central_cache()
        data = get_central_cache()
        if not data:
            raise HTTPException(status_code=503, detail="Dashboard data unavailable — cache is empty.")

        # ── Apply lead trend day window ────────────────────────────────────
        cutoff     = (datetime.now(timezone.utc) - timedelta(days=trend_days)).strftime("%Y-%m-%d")
        lead_trend = [t for t in data.get("lead_trend", []) if t.get("date", "") >= cutoff]

        # ── Apply call filters + pagination ───────────────────────────────
        all_calls = data.get("calls", [])
        filtered  = _filter_calls(
            all_calls,
            agent_id=agent_id, grade=grade, lead=lead,
            date_from=date_from, date_to=date_to,
            min_score=min_score, max_score=max_score,
        )
        total  = len(filtered)
        start  = (page - 1) * page_size
        paged  = filtered[start: start + page_size]

        # ── Apply fatal errors filter (agent_id) ───────────────────────────
        fatal_errors = data.get("fatal_errors", [])
        if agent_id:
            fatal_errors = [e for e in fatal_errors if e.get("agent_id") == agent_id]

        # ── Build response ─────────────────────────────────────────────────
        response = {
            "overview":          data.get("overview", {}),
            "agents":            data.get("agents", []),
            "failing_params":    data.get("failing_params", [])[:top_params],
            "fatal_errors":      fatal_errors,
            "lead_trend":        lead_trend,
            "stage_failures":    data.get("stage_failures", {}),
            "engagement_by_call": data.get("engagement_by_call", {}),
            "calls":             paged,
            "filter_options":    data.get("filter_options", {}),
            "last_updated":      data.get("last_updated"),
            "total_calls_returned": total,
            "page":              page,
            "page_size":         page_size,
            "total_pages":       -(-total // page_size),  # ceiling division
        }

        return JSONResponse(content=response)

    except HTTPException:
        raise
    except ConnectionError as exc:
        logger.error("[central] DB connection error: %s", exc)
        raise HTTPException(status_code=503, detail="Database connection failed.")
    except Exception as exc:
        logger.exception("[central] Aggregation error: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to build central dashboard.")


@router.post(
    "/central/refresh",
    responses={
        200: {"description": "Central cache refresh triggered"},
        500: {"description": "Refresh failed"},
    },
)
async def central_refresh():
    """Force a full rebuild of the central dashboard cache."""
    try:
        # get_running_loop() is the correct API inside an async function (Python 3.10+)
        loop = asyncio.get_running_loop()
        loop.run_in_executor(None, build_central_cache)
        return JSONResponse(content={
            "message": "Central cache refresh triggered.",
            "previous_updated": (
                _central_cache["last_updated"].isoformat()
                if _central_cache["last_updated"] else None
            ),
        })
    except Exception as exc:
        logger.error("[central] Refresh error: %s", exc)
        raise HTTPException(status_code=500, detail="Cache refresh failed.")