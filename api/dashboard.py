"""
dashboard.py — Dashboard API Router
=====================================
Provides all dashboard data endpoints with in-memory caching.

Cache is populated on platform startup and refreshed:
- Automatically every CACHE_TTL_SECONDS seconds
- Immediately when /dashboard/refresh is called (e.g. after a new call is saved)

Endpoints:
    GET  /dashboard/overview          — top-level KPIs
    GET  /dashboard/agents            — per-agent performance
    GET  /dashboard/failing-params    — top failing rubric parameters
    GET  /dashboard/fatal-errors      — pricing/fact violations
    GET  /dashboard/lead-trends       — HOT/WARM/COLD distribution over time
    GET  /dashboard/engagement-drops  — failure moments by stage
    GET  /dashboard/calls             — paginated call list with filters
    GET  /dashboard/call/{call_id}    — full drill-down for one call
    POST /dashboard/refresh           — force cache refresh
    GET  /dashboard/filters           — available filter options (from cache)
"""

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

# ─────────────────────────────────────────────────────────────────────────────
# In-memory cache
# ─────────────────────────────────────────────────────────────────────────────

CACHE_TTL_SECONDS = 300  # 5 minutes — refresh automatically

_cache: Dict[str, Any] = {
    "data":         None,   # full aggregated dashboard data
    "last_updated": None,   # datetime of last refresh
    "is_building":  False,  # lock to prevent parallel rebuilds
}


def _cache_is_stale() -> bool:
    if _cache["data"] is None:
        return True
    if _cache["last_updated"] is None:
        return True
    age = (datetime.now(timezone.utc) - _cache["last_updated"]).total_seconds()
    return age > CACHE_TTL_SECONDS


def _get_db():
    from api.database import get_supabase
    return get_supabase()


# ─────────────────────────────────────────────────────────────────────────────
# Parameter extraction — pull and aggregate all data from Supabase
# ─────────────────────────────────────────────────────────────────────────────

def _extract_parameters() -> Dict[str, Any]:
    """
    Query all relevant tables and extract dashboard parameters.
    Returns a fully aggregated dict that powers all dashboard views.
    """
    logger.info("Dashboard: extracting parameters from Supabase...")
    db = _get_db()

    # ── Raw table fetches ─────────────────────────────────────────────────
    calls_resp = db.table("calls").select(
        "id, audio_filename, duration_seconds, created_at, status, "
        "agent_id, lead_classification, lead_score, lead_confidence, lead_reasoning, "
        "pdf_report_url, excel_report_url, agents(name)"
    ).order("created_at", desc=True).execute()
    calls = calls_resp.data or []

    analysis_resp = db.table("call_analysis").select(
        "id, call_id, overall_score, overall_grade, score_breakdown, "
        "overall_assessment, dominant_emotion, alignment_coverage, "
        "overall_summary, agent_overview, client_summary, "
        "well_performed, areas_of_improvement, created_at"
    ).execute()
    analyses = analysis_resp.data or []

    soft_skills_resp = db.table("soft_skill_scores").select(
        "id, call_analysis_id, skill, rating, score, stage, timestamp, evidence, explanation"
    ).execute()
    soft_skills = soft_skills_resp.data or []

    rubric_resp = db.table("rubric_scores").select(
        "id, call_analysis_id, parameter_id, parameter_name, "
        "score, max_points, percentage, is_na, validation_notes"
    ).execute()
    rubric_scores = rubric_resp.data or []

    failure_resp = db.table("failure_moments").select(
        "id, call_analysis_id, timestamp, stage, transcript_snippet, explanation"
    ).execute()
    failure_moments = failure_resp.data or []

    emotion_resp = db.table("emotion_analytics").select(
        "id, call_analysis_id, emotion_distribution, "
        "emotion_durations, transitions, summary"
    ).execute()
    emotion_analytics = emotion_resp.data or []

    agents_resp = db.table("agents").select("id, name, created_at").execute()
    agents = agents_resp.data or []

    logger.info(
        "Dashboard: fetched %d calls, %d analyses, %d soft skill rows, "
        "%d rubric rows, %d failure moments",
        len(calls), len(analyses), len(soft_skills), len(rubric_scores), len(failure_moments),
    )

    # ── Build lookup maps ─────────────────────────────────────────────────
    # analysis_id → call_id
    analysis_by_id    = {a["id"]: a for a in analyses}
    analysis_by_call  = {a["call_id"]: a for a in analyses}
    call_by_id        = {c["id"]: c for c in calls}
    agent_by_id       = {a["id"]: a for a in agents}

    # call_analysis_id → list of items
    ss_by_analysis:      Dict[str, list] = {}
    rubric_by_analysis:  Dict[str, list] = {}
    failure_by_analysis: Dict[str, list] = {}
    emotion_by_analysis: Dict[str, dict] = {}

    for ss in soft_skills:
        ss_by_analysis.setdefault(ss["call_analysis_id"], []).append(ss)
    for rs in rubric_scores:
        rubric_by_analysis.setdefault(rs["call_analysis_id"], []).append(rs)
    for fm in failure_moments:
        failure_by_analysis.setdefault(fm["call_analysis_id"], []).append(fm)
    for ea in emotion_analytics:
        emotion_by_analysis[ea["call_analysis_id"]] = ea

    # ── Aggregate: per-agent performance ──────────────────────────────────
    agent_stats: Dict[str, Dict] = {}
    for call in calls:
        agent_id   = call.get("agent_id")
        agent_name = (call.get("agents") or {}).get("name") or "Unknown"
        if not agent_id:
            continue

        analysis = analysis_by_call.get(call["id"], {})
        score    = analysis.get("overall_score") or 0
        grade    = analysis.get("overall_grade") or "F"
        lead     = call.get("lead_classification") or "UNKNOWN"

        if agent_id not in agent_stats:
            agent_stats[agent_id] = {
                "agent_id":   agent_id,
                "agent_name": agent_name,
                "call_count": 0,
                "scores":     [],
                "grades":     {},
                "leads":      {"HOT": 0, "WARM": 0, "COLD": 0},
                "skill_ratings": {
                    "empathy": [], "tone": [], "modulation": [],
                    "professionalism": [], "active_listening": [],
                },
                "failure_count": 0,
            }

        s = agent_stats[agent_id]
        s["call_count"] += 1
        s["scores"].append(score)
        s["grades"][grade] = s["grades"].get(grade, 0) + 1
        if lead in s["leads"]:
            s["leads"][lead] += 1

        # Soft skill ratings
        analysis_id = analysis.get("id")
        if analysis_id:
            for ss in ss_by_analysis.get(analysis_id, []):
                skill  = ss.get("skill", "")
                rating = ss.get("rating", "")
                if skill in s["skill_ratings"]:
                    s["skill_ratings"][skill].append(rating)
            s["failure_count"] += len(failure_by_analysis.get(analysis_id, []))

    # Summarise agent stats
    agents_summary = []
    for agent_id, s in agent_stats.items():
        avg_score = round(sum(s["scores"]) / len(s["scores"]), 1) if s["scores"] else 0
        skill_summary = {}
        for skill, ratings in s["skill_ratings"].items():
            if ratings:
                good  = ratings.count("good")
                poor  = ratings.count("poor")
                needs = ratings.count("needs_improvement")
                skill_summary[skill] = {
                    "good":             good,
                    "needs_improvement":needs,
                    "poor":             poor,
                    "dominant": max(
                        ["good", "needs_improvement", "poor"],
                        key=lambda r: ratings.count(r),
                    ),
                }
        agents_summary.append({
            "agent_id":      agent_id,
            "agent_name":    s["agent_name"],
            "call_count":    s["call_count"],
            "avg_score":     avg_score,
            "grades":        s["grades"],
            "leads":         s["leads"],
            "skill_summary": skill_summary,
            "failure_count": s["failure_count"],
        })
    agents_summary.sort(key=lambda x: -x["avg_score"])

    # ── Aggregate: top failing rubric parameters ───────────────────────────
    param_stats: Dict[str, Dict] = {}
    for rs in rubric_scores:
        pid  = rs.get("parameter_id") or ""
        pname = rs.get("parameter_name") or pid
        pct  = float(rs.get("percentage") or 0)
        is_na = rs.get("is_na") or False

        if pid not in param_stats:
            param_stats[pid] = {
                "parameter_id":   pid,
                "parameter_name": pname,
                "occurrences":    0,
                "zero_scores":    0,
                "percentages":    [],
                "fatal_errors":   0,
            }

        p = param_stats[pid]
        if not is_na:
            p["occurrences"] += 1
            p["percentages"].append(pct)
            if pct == 0:
                p["zero_scores"] += 1

            # Fatal error = project knowledge accuracy with 0 score
            if pid == "project_knowledge_accuracy" and pct == 0:
                p["fatal_errors"] += 1

    failing_params = []
    for pid, p in param_stats.items():
        if p["occurrences"] > 0:
            avg_pct = round(sum(p["percentages"]) / len(p["percentages"]), 1)
            fail_rate = round((p["zero_scores"] / p["occurrences"]) * 100, 1)
            failing_params.append({
                "parameter_id":   p["parameter_id"],
                "parameter_name": p["parameter_name"],
                "occurrences":    p["occurrences"],
                "avg_score_pct":  avg_pct,
                "zero_score_count": p["zero_scores"],
                "fail_rate_pct":  fail_rate,
                "fatal_errors":   p["fatal_errors"],
            })
    failing_params.sort(key=lambda x: -x["fail_rate_pct"])

    # ── Aggregate: fatal errors (pricing/fact violations) ─────────────────
    fatal_errors = []
    for rs in rubric_scores:
        if rs.get("parameter_id") == "project_knowledge_accuracy":
            pct = float(rs.get("percentage") or 0)
            if pct == 0:
                analysis_id = rs.get("call_analysis_id")
                analysis    = analysis_by_id.get(analysis_id, {})
                call        = call_by_id.get(analysis.get("call_id",""), {})
                agent_name  = (call.get("agents") or {}).get("name") or "Unknown"
                fatal_errors.append({
                    "call_id":         call.get("id"),
                    "audio_filename":  call.get("audio_filename"),
                    "agent_name":      agent_name,
                    "date":            (call.get("created_at") or "")[:10],
                    "validation_notes":rs.get("validation_notes") or "",
                })

    # ── Aggregate: lead trends ─────────────────────────────────────────────
    lead_trend: Dict[str, Dict] = {}
    for call in calls:
        date  = (call.get("created_at") or "")[:10]
        lead  = call.get("lead_classification") or "UNKNOWN"
        if date not in lead_trend:
            lead_trend[date] = {"date": date, "HOT": 0, "WARM": 0, "COLD": 0, "UNKNOWN": 0}
        if lead in lead_trend[date]:
            lead_trend[date][lead] += 1
    lead_trend_list = sorted(lead_trend.values(), key=lambda x: x["date"])

    lead_totals = {"HOT": 0, "WARM": 0, "COLD": 0, "UNKNOWN": 0}
    for call in calls:
        lead = call.get("lead_classification") or "UNKNOWN"
        if lead in lead_totals:
            lead_totals[lead] += 1

    # ── Aggregate: engagement drops by stage ──────────────────────────────
    stage_failures: Dict[str, int] = {"start": 0, "mid": 0, "close": 0}
    failure_types:  Dict[str, int] = {}
    for fm in failure_moments:
        stage = fm.get("stage") or "unknown"
        if stage in stage_failures:
            stage_failures[stage] += 1
        # Categorise by first few words of explanation
        explanation = (fm.get("explanation") or "")[:50].lower()
        for keyword in ["pricing", "script", "follow", "knowledge", "probe", "close", "listen"]:
            if keyword in explanation:
                failure_types[keyword] = failure_types.get(keyword, 0) + 1
                break

    # ── Aggregate: overview KPIs ──────────────────────────────────────────
    all_scores  = [a.get("overall_score") or 0 for a in analyses]
    avg_score   = round(sum(all_scores) / len(all_scores), 1) if all_scores else 0
    total_calls = len(calls)

    grade_dist: Dict[str, int] = {}
    for a in analyses:
        g = a.get("overall_grade") or "F"
        grade_dist[g] = grade_dist.get(g, 0) + 1

    emotion_dist: Dict[str, int] = {}
    for a in analyses:
        e = a.get("dominant_emotion") or "neutral"
        emotion_dist[e] = emotion_dist.get(e, 0) + 1

    # ── Aggregate: call list (for table view) ─────────────────────────────
    calls_list = []
    for call in calls:
        analysis   = analysis_by_call.get(call["id"], {})
        agent_name = (call.get("agents") or {}).get("name") or "Unknown"
        calls_list.append({
            "call_id":          call["id"],
            "audio_filename":   call.get("audio_filename"),
            "agent_name":       agent_name,
            "agent_id":         call.get("agent_id"),
            "date":             (call.get("created_at") or "")[:10],
            "duration_seconds": call.get("duration_seconds"),
            "overall_score":    analysis.get("overall_score"),
            "overall_grade":    analysis.get("overall_grade"),
            "dominant_emotion": analysis.get("dominant_emotion"),
            "lead_classification": call.get("lead_classification"),
            "lead_score":       call.get("lead_score"),
            "pdf_report_url":   call.get("pdf_report_url"),
            "excel_report_url": call.get("excel_report_url"),
            "analysis_id":      analysis.get("id"),
        })

    # ── Filter options (for frontend dropdowns) ───────────────────────────
    filter_options = {
        "agents":       [{"id": a["agent_id"], "name": a["agent_name"]} for a in agents_summary],
        "grades":       sorted(grade_dist.keys()),
        "leads":        ["HOT", "WARM", "COLD"],
        "stages":       ["start", "mid", "close"],
        "skills":       ["empathy", "tone", "modulation", "professionalism", "active_listening"],
        "date_range":   {
            "min": calls_list[-1]["date"] if calls_list else None,
            "max": calls_list[0]["date"]  if calls_list else None,
        },
    }

    logger.info("Dashboard: parameter extraction complete.")

    return {
        "overview": {
            "total_calls":       total_calls,
            "total_agents":      len(agent_stats),
            "avg_score":         avg_score,
            "grade_distribution":grade_dist,
            "lead_totals":       lead_totals,
            "emotion_distribution": emotion_dist,
            "total_failure_moments": len(failure_moments),
            "total_fatal_errors":    len(fatal_errors),
        },
        "agents":           agents_summary,
        "failing_params":   failing_params,
        "fatal_errors":     fatal_errors,
        "lead_trend":       lead_trend_list,
        "stage_failures":   stage_failures,
        "failure_types":    failure_types,
        "calls_list":       calls_list,
        "filter_options":   filter_options,
        "last_updated":     datetime.now(timezone.utc).isoformat(),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Cache management
# ─────────────────────────────────────────────────────────────────────────────

def build_cache() -> None:
    """Build or rebuild the in-memory dashboard cache. Called on startup and refresh."""
    if _cache["is_building"]:
        logger.info("Dashboard cache build already in progress — skipping.")
        return
    try:
        _cache["is_building"] = True
        data = _extract_parameters()
        _cache["data"]         = data
        _cache["last_updated"] = datetime.now(timezone.utc)
        logger.info("Dashboard cache built successfully at %s", _cache["last_updated"].isoformat())
    except Exception as e:
        logger.error("Dashboard cache build failed: %s", e)
    finally:
        _cache["is_building"] = False


def get_cache() -> Dict[str, Any]:
    """Return cached data, rebuilding if stale."""
    if _cache_is_stale():
        logger.info("Dashboard cache stale — rebuilding...")
        build_cache()
    return _cache["data"] or {}


# ─────────────────────────────────────────────────────────────────────────────
# Helper: apply filters to calls_list
# ─────────────────────────────────────────────────────────────────────────────

def _filter_calls(
    calls: List[Dict],
    agent_id:   Optional[str] = None,
    grade:      Optional[str] = None,
    lead:       Optional[str] = None,
    date_from:  Optional[str] = None,
    date_to:    Optional[str] = None,
    min_score:  Optional[int] = None,
    max_score:  Optional[int] = None,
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
        result = [c for c in result if (c.get("overall_score") or 0) >= min_score]
    if max_score is not None:
        result = [c for c in result if (c.get("overall_score") or 0) <= max_score]
    return result


# ─────────────────────────────────────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/overview")
async def dashboard_overview():
    """Top-level KPIs — total calls, avg score, grade dist, lead totals, emotions."""
    try:
        data = get_cache()
        if not data:
            raise HTTPException(status_code=503, detail="Dashboard data unavailable — cache is empty.")
        return JSONResponse(content={
            **data.get("overview", {}),
            "last_updated": data.get("last_updated"),
        })
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Dashboard overview error: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to retrieve overview")


@router.get("/filters")
async def dashboard_filters():
    """Available filter options for frontend dropdowns — built from cached data."""
    try:
        data = get_cache()
        return JSONResponse(content=data.get("filter_options", {}))
    except Exception as exc:
        logger.error("Dashboard filters error: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to retrieve filter options")


@router.get("/agents")
async def dashboard_agents(
    agent_id: Optional[str] = Query(None, description="Filter by specific agent UUID"),
):
    """Per-agent performance — avg score, grades, lead dist, skill ratings, failure count."""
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
        logger.error("Dashboard agents error: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to retrieve agent data")


@router.get("/failing-params")
async def dashboard_failing_params(
    limit: int = Query(10, description="Number of top failing parameters to return"),
):
    """Top failing rubric parameters ranked by fail rate."""
    try:
        data   = get_cache()
        params = data.get("failing_params", [])[:limit]
        return JSONResponse(content={"failing_params": params, "last_updated": data.get("last_updated")})
    except Exception as exc:
        logger.error("Dashboard failing-params error: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to retrieve failing parameters")


@router.get("/fatal-errors")
async def dashboard_fatal_errors(
    agent_id:  Optional[str] = Query(None),
    date_from: Optional[str] = Query(None, description="YYYY-MM-DD"),
    date_to:   Optional[str] = Query(None, description="YYYY-MM-DD"),
):
    """Fatal error tracker — calls where project knowledge / pricing was wrong."""
    try:
        # Validate date formats if provided
        for label, val in [("date_from", date_from), ("date_to", date_to)]:
            if val:
                try:
                    datetime.strptime(val, "%Y-%m-%d")
                except ValueError:
                    raise HTTPException(status_code=400, detail=f"Invalid {label} format — expected YYYY-MM-DD.")
        data   = get_cache()
        errors = data.get("fatal_errors", [])
        if agent_id:
            errors = [e for e in errors if e.get("agent_id") == agent_id]
        if date_from:
            errors = [e for e in errors if (e.get("date") or "") >= date_from]
        if date_to:
            errors = [e for e in errors if (e.get("date") or "") <= date_to]
        return JSONResponse(content={"fatal_errors": errors, "count": len(errors),
                                      "last_updated": data.get("last_updated")})
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Dashboard fatal-errors error: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to retrieve fatal errors")


@router.get("/lead-trends")
async def dashboard_lead_trends(
    days: int = Query(30, description="Number of days to include in trend"),
):
    """Lead heat classification trend — HOT/WARM/COLD over time."""
    try:
        data  = get_cache()
        trend = data.get("lead_trend", [])
        if days:
            cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
            trend  = [t for t in trend if t.get("date", "") >= cutoff]
        return JSONResponse(content={
            "trend":        trend,
            "totals":       data.get("overview", {}).get("lead_totals", {}),
            "last_updated": data.get("last_updated"),
        })
    except Exception as exc:
        logger.error("Dashboard lead-trends error: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to retrieve lead trends")


@router.get("/engagement-drops")
async def dashboard_engagement_drops():
    """Engagement drop patterns — failure moments by stage and type."""
    try:
        data = get_cache()
        return JSONResponse(content={
            "stage_failures": data.get("stage_failures", {}),
            "failure_types":  data.get("failure_types",  {}),
            "last_updated":   data.get("last_updated"),
        })
    except Exception as exc:
        logger.error("Dashboard engagement-drops error: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to retrieve engagement data")


@router.get("/calls")
async def dashboard_calls(
    agent_id:  Optional[str] = Query(None),
    grade:     Optional[str] = Query(None),
    lead:      Optional[str] = Query(None),
    date_from: Optional[str] = Query(None, description="YYYY-MM-DD"),
    date_to:   Optional[str] = Query(None, description="YYYY-MM-DD"),
    min_score: Optional[int] = Query(None),
    max_score: Optional[int] = Query(None),
    page:      int           = Query(1,  ge=1),
    page_size: int           = Query(20, ge=1, le=100),
):
    """
    Paginated, filtered call list.
    All filtering is done on the cache — no DB hit.
    """
    try:
        for label, val in [("date_from", date_from), ("date_to", date_to)]:
            if val:
                try:
                    datetime.strptime(val, "%Y-%m-%d")
                except ValueError:
                    raise HTTPException(status_code=400, detail=f"Invalid {label} format — expected YYYY-MM-DD.")
        if lead and lead not in ("HOT", "WARM", "COLD"):
            raise HTTPException(status_code=400, detail="Invalid lead value — must be HOT, WARM, or COLD.")

        data  = get_cache()
        calls = data.get("calls_list", [])

        filtered = _filter_calls(
            calls, agent_id=agent_id, grade=grade, lead=lead,
            date_from=date_from, date_to=date_to,
            min_score=min_score, max_score=max_score,
        )

        total  = len(filtered)
        start  = (page - 1) * page_size
        paged  = filtered[start:start + page_size]

        return JSONResponse(content={
            "calls":        paged,
            "total":        total,
            "page":         page,
            "page_size":    page_size,
            "total_pages":  -(-total // page_size),  # ceiling division
            "last_updated": data.get("last_updated"),
        })
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Dashboard calls error: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to retrieve calls list")


@router.get("/call/{call_id}")
async def dashboard_call_detail(call_id: str):
    """
    Full drill-down for a single call.
    Fetches live from Supabase (not cache) for accuracy.
    """
    try:
        db = _get_db()

        call_resp = db.table("calls").select(
            "*, agents(name)"
        ).eq("id", call_id).single().execute()
        if not call_resp.data:
            raise HTTPException(status_code=404, detail="Call not found")
        call = call_resp.data

        analysis_resp = db.table("call_analysis").select("*").eq(
            "call_id", call_id
        ).order("created_at", desc=True).limit(1).execute()
        analysis    = analysis_resp.data[0] if analysis_resp.data else {}
        analysis_id = analysis.get("id")

        soft_skills = failure_moments = emotional_insights = []
        emotion_analytics = {}
        rubric_scores = []
        segments = []

        if analysis_id:
            soft_skills = (
                db.table("soft_skill_scores").select("*")
                .eq("call_analysis_id", analysis_id).execute().data or []
            )
            failure_moments = (
                db.table("failure_moments").select("*")
                .eq("call_analysis_id", analysis_id).execute().data or []
            )
            emotional_insights = (
                db.table("emotional_insights").select("*")
                .eq("call_analysis_id", analysis_id).execute().data or []
            )
            ea = (
                db.table("emotion_analytics").select("*")
                .eq("call_analysis_id", analysis_id).execute().data or []
            )
            emotion_analytics = ea[0] if ea else {}
            rubric_scores = (
                db.table("rubric_scores").select("*")
                .eq("call_analysis_id", analysis_id).execute().data or []
            )

        segments = (
            db.table("call_segments").select("*")
            .eq("call_id", call_id)
            .order("start_time").execute().data or []
        )

        return JSONResponse(content={
            "call":               call,
            "analysis":           analysis,
            "soft_skills":        soft_skills,
            "failure_moments":    failure_moments,
            "emotional_insights": emotional_insights,
            "emotion_analytics":  emotion_analytics,
            "rubric_scores":      rubric_scores,
            "segments":           segments,
        })
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Dashboard call detail error for %s: %s", call_id, exc)
        raise HTTPException(status_code=500, detail="Failed to retrieve call details")


@router.post("/refresh")
async def dashboard_refresh():
    """
    Force a full cache rebuild.
    Call this after /analyze-call saves new data so dashboard
    reflects the latest call immediately.
    """
    try:
        import asyncio
        asyncio.get_event_loop().run_in_executor(None, build_cache)
        return JSONResponse(content={
            "message": "Cache refresh triggered.",
            "previous_update": _cache["last_updated"].isoformat() if _cache["last_updated"] else None,
        })
    except Exception as exc:
        logger.error("Dashboard refresh error: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to trigger cache refresh")