"""
dashboard_cache.py — In-memory cache layer for dashboard filtering
===================================================================
Cache is populated by dashboard.py's build_cache() which reads from
existing Supabase tables (calls, call_analysis, rubric_scores, etc.)

No separate call_dashboard_data table is needed or used.

Filter functions run entirely on the in-memory cache — zero DB hits.
"""

from typing import Any, Dict, List, Optional

_dashboard_cache: Dict[str, Dict[str, Any]] = {}


def load_dashboard_cache() -> Dict[str, Dict[str, Any]]:
    """
    Build the dashboard cache from existing Supabase tables.
    Delegates to dashboard.build_cache() which aggregates all data.
    Cache is keyed by call_id for fast per-call lookup.
    """
    global _dashboard_cache
    try:
        from .dashboard import build_cache, get_cache
        build_cache()
        data = get_cache()
        _dashboard_cache = {}
        for call in data.get("calls_list", []):
            call_id = call.get("call_id")
            if call_id:
                _dashboard_cache[call_id] = call
    except Exception as e:
        import logging
        logging.getLogger(__name__).error("load_dashboard_cache failed: %s", e)
    return _dashboard_cache


def get_dashboard_cache() -> Dict[str, Dict[str, Any]]:
    """Return current cache. Triggers a load if cache is empty."""
    if not _dashboard_cache:
        load_dashboard_cache()
    return _dashboard_cache


def update_cache_on_new_call(new_record: Dict[str, Any]) -> None:
    """
    Incrementally update cache with a new call record.
    Called from database.save_full_pipeline_result() after every call is saved.
    No full reload needed — just insert/overwrite the single record.
    """
    call_id = new_record.get("call_id")
    if not call_id:
        return
    _dashboard_cache[call_id] = new_record


def filter_by_score_range(min_score: float, max_score: float) -> List[Dict[str, Any]]:
    """Filter calls by overall score range (cache-only)."""
    return [
        r for r in get_dashboard_cache().values()
        if r.get("overall_score") is not None
        and min_score <= float(r["overall_score"]) <= max_score
    ]


def filter_by_emotion(emotion: str) -> List[Dict[str, Any]]:
    """Filter calls by dominant emotion (cache-only)."""
    emotion_low = emotion.lower().strip()
    return [
        r for r in get_dashboard_cache().values()
        if str(r.get("dominant_emotion", "")).lower() == emotion_low
    ]


def filter_by_failure_count(count: int) -> List[Dict[str, Any]]:
    """Filter calls by failure moment count (cache-only)."""
    return [
        r for r in get_dashboard_cache().values()
        if r.get("failure_count") == count
    ]


def filter_by_criteria(criteria_id: str, level: str) -> List[Dict[str, Any]]:
    """
    Filter calls where a specific GSquare criterion is at a given label level.
    Uses gsquare_score stored in cache record (set by database.py on save).
    """
    level_low = level.lower().strip()
    out = []
    for r in get_dashboard_cache().values():
        gsquare = r.get("gsquare_score") or {}
        scores  = gsquare.get("criteria_scores", [])
        for cs in scores:
            if (
                cs.get("id") == criteria_id
                and str(cs.get("label", "")).lower() == level_low
            ):
                out.append(r)
                break
    return out