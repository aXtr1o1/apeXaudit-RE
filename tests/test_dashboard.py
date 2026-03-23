"""
test_dashboard.py
=================
Essential unit tests for the dashboard cache and filter functions.
All Supabase calls are mocked — no real DB connection needed.

Run with:
    pytest tests/test_dashboard.py -v
"""

import sys
import os
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# ─────────────────────────────────────────────────────────────────────────────
# Shared test records
# ─────────────────────────────────────────────────────────────────────────────

RECORD_HOT = {
    "call_id":             "call-hot-001",
    "audio_filename":      "hot_call.wav",
    "agent_name":          "Sheryl",
    "agent_id":            "agent-uuid-1",
    "date":                "2026-03-20",
    "overall_score":       85,
    "overall_grade":       "A",
    "dominant_emotion":    "happy",
    "lead_classification": "HOT",
    "lead_score":          80,
    "failure_count":       0,
    "emotional_insight_count": 2,
    "gsquare_score": {
        "total_score": 80,
        "criteria_scores": [
            {"id": "opening_greeting",   "label": "Good"},
            {"id": "needs_budget",       "label": "Good"},
            {"id": "objection_handling", "label": "Good"},
        ],
    },
}

RECORD_COLD = {
    "call_id":             "call-cold-002",
    "audio_filename":      "cold_call.wav",
    "agent_name":          "Loshini",
    "agent_id":            "agent-uuid-2",
    "date":                "2026-03-21",
    "overall_score":       42,
    "overall_grade":       "F",
    "dominant_emotion":    "angry",
    "lead_classification": "COLD",
    "lead_score":          15,
    "failure_count":       4,
    "emotional_insight_count": 1,
    "gsquare_score": {
        "total_score": 35,
        "criteria_scores": [
            {"id": "opening_greeting",   "label": "Bad"},
            {"id": "needs_budget",       "label": "Neutral"},
            {"id": "objection_handling", "label": "Bad"},
        ],
    },
}

RECORD_WARM = {
    "call_id":             "call-warm-003",
    "audio_filename":      "warm_call.wav",
    "agent_name":          "Sheryl",
    "agent_id":            "agent-uuid-1",
    "date":                "2026-03-22",
    "overall_score":       65,
    "overall_grade":       "C",
    "dominant_emotion":    "neutral",
    "lead_classification": "WARM",
    "lead_score":          50,
    "failure_count":       2,
    "emotional_insight_count": 3,
    "gsquare_score": {
        "total_score": 60,
        "criteria_scores": [
            {"id": "opening_greeting",   "label": "Good"},
            {"id": "needs_budget",       "label": "Neutral"},
            {"id": "objection_handling", "label": "Neutral"},
        ],
    },
}


# ─────────────────────────────────────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def isolate_cache():
    """
    Before each test: clear the cache dict and replace get_dashboard_cache
    with a version that never auto-loads from Supabase.
    After each test: restore everything.
    """
    import api.dashboard_cache as dc
    dc._dashboard_cache = {}
    original_fn = dc.get_dashboard_cache
    dc.get_dashboard_cache = lambda: dc._dashboard_cache
    yield
    dc.get_dashboard_cache = original_fn
    dc._dashboard_cache = {}


def _seed(*records):
    import api.dashboard_cache as dc
    for r in records:
        dc._dashboard_cache[r["call_id"]] = r


# ═════════════════════════════════════════════════════════════════════════════
# 1. update_cache_on_new_call
# ═════════════════════════════════════════════════════════════════════════════

class TestUpdateCacheOnNewCall:

    def test_record_added(self):
        import api.dashboard_cache as dc
        dc.update_cache_on_new_call(RECORD_HOT)
        assert "call-hot-001" in dc._dashboard_cache

    def test_missing_call_id_ignored(self):
        import api.dashboard_cache as dc
        dc.update_cache_on_new_call({"agent_name": "NoId", "overall_score": 50})
        assert len(dc._dashboard_cache) == 0

    def test_existing_record_overwritten(self):
        import api.dashboard_cache as dc
        dc.update_cache_on_new_call(RECORD_HOT)
        dc.update_cache_on_new_call({**RECORD_HOT, "overall_score": 99})
        assert dc._dashboard_cache["call-hot-001"]["overall_score"] == 99


# ═════════════════════════════════════════════════════════════════════════════
# 2. load_dashboard_cache
# ═════════════════════════════════════════════════════════════════════════════

class TestLoadDashboardCache:

    def test_load_populates_cache(self):
        mock_data = {
            "calls_list": [RECORD_HOT, RECORD_COLD],
            "overview": {}, "agents": [], "failing_params": [],
            "fatal_errors": [], "lead_trend": [], "stage_failures": {},
            "filter_options": {},
        }
        with patch("api.dashboard.build_cache"), \
             patch("api.dashboard.get_cache", return_value=mock_data):
            from api.dashboard_cache import load_dashboard_cache
            result = load_dashboard_cache()
        assert "call-hot-001" in result
        assert "call-cold-002" in result

    def test_load_empty_calls_list(self):
        mock_data = {"calls_list": []}
        with patch("api.dashboard.build_cache"), \
             patch("api.dashboard.get_cache", return_value=mock_data):
            from api.dashboard_cache import load_dashboard_cache
            result = load_dashboard_cache()
        assert result == {}

    def test_load_handles_failure_gracefully(self):
        with patch("api.dashboard.build_cache", side_effect=Exception("DB down")):
            from api.dashboard_cache import load_dashboard_cache
            result = load_dashboard_cache()
        assert isinstance(result, dict)


# ═════════════════════════════════════════════════════════════════════════════
# 3. filter_by_score_range
# ═════════════════════════════════════════════════════════════════════════════

class TestFilterByScoreRange:

    def test_returns_in_range(self):
        _seed(RECORD_HOT, RECORD_COLD, RECORD_WARM)
        from api.dashboard_cache import filter_by_score_range
        ids = [r["call_id"] for r in filter_by_score_range(60, 90)]
        assert "call-hot-001"  in ids   # 85 ✓
        assert "call-warm-003" in ids   # 65 ✓
        assert "call-cold-002" not in ids  # 42 ✗

    def test_nothing_in_range_returns_empty(self):
        _seed(RECORD_HOT, RECORD_COLD)
        from api.dashboard_cache import filter_by_score_range
        assert filter_by_score_range(90, 95) == []


# ═════════════════════════════════════════════════════════════════════════════
# 4. filter_by_emotion
# ═════════════════════════════════════════════════════════════════════════════

class TestFilterByEmotion:

    def test_matches_exact_emotion(self):
        _seed(RECORD_HOT, RECORD_COLD, RECORD_WARM)
        from api.dashboard_cache import filter_by_emotion
        results = filter_by_emotion("happy")
        assert len(results) == 1
        assert results[0]["call_id"] == "call-hot-001"

    def test_no_match_returns_empty(self):
        _seed(RECORD_HOT, RECORD_WARM)
        from api.dashboard_cache import filter_by_emotion
        assert filter_by_emotion("fearful") == []


# ═════════════════════════════════════════════════════════════════════════════
# 5. filter_by_failure_count
# ═════════════════════════════════════════════════════════════════════════════

class TestFilterByFailureCount:

    def test_exact_match(self):
        _seed(RECORD_HOT, RECORD_COLD, RECORD_WARM)
        from api.dashboard_cache import filter_by_failure_count
        results = filter_by_failure_count(0)
        assert len(results) == 1
        assert results[0]["call_id"] == "call-hot-001"


# ═════════════════════════════════════════════════════════════════════════════
# 6. filter_by_criteria
# ═════════════════════════════════════════════════════════════════════════════

class TestFilterByCriteria:

    def test_good_label_matches(self):
        _seed(RECORD_HOT, RECORD_COLD, RECORD_WARM)
        from api.dashboard_cache import filter_by_criteria
        ids = [r["call_id"] for r in filter_by_criteria("opening_greeting", "Good")]
        assert "call-hot-001"  in ids
        assert "call-warm-003" in ids
        assert "call-cold-002" not in ids

    def test_bad_label_matches(self):
        _seed(RECORD_HOT, RECORD_COLD)
        from api.dashboard_cache import filter_by_criteria
        results = filter_by_criteria("opening_greeting", "Bad")
        assert len(results) == 1
        assert results[0]["call_id"] == "call-cold-002"

    def test_unknown_criteria_returns_empty(self):
        _seed(RECORD_HOT, RECORD_COLD)
        from api.dashboard_cache import filter_by_criteria
        assert filter_by_criteria("nonexistent_param", "Good") == []

    def test_null_gsquare_score_skipped(self):
        _seed({**RECORD_HOT, "gsquare_score": None})
        from api.dashboard_cache import filter_by_criteria
        assert filter_by_criteria("opening_greeting", "Good") == []


# ═════════════════════════════════════════════════════════════════════════════
# 7. HTTP Status Codes — endpoint error scenarios
# ═════════════════════════════════════════════════════════════════════════════

@pytest.fixture
def client():
    """FastAPI test client with Supabase patched out."""
    with patch("supabase.create_client", return_value=MagicMock()):
        from fastapi.testclient import TestClient
        from api.main import app
        with TestClient(app, raise_server_exceptions=False) as c:
            yield c


@pytest.fixture
def wav_bytes():
    import io, wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(8000)
        wf.writeframes(b"\x00\x00" * 100)
    return buf.getvalue()


class TestStatusCodes:

    def test_analyze_call_empty_file_returns_400(self, client):
        resp = client.post(
            "/analyze-call",
            files={"file": ("empty.wav", b"", "audio/wav")},
        )
        assert resp.status_code == 400

    def test_analyze_call_no_segments_returns_422(self, client, wav_bytes):
        from unittest.mock import AsyncMock
        with patch("api.main.transcribe_audio", new=AsyncMock(
            return_value={"transcription": "hello", "speaker_segments": [], "duration": 5.0}
        )):
            resp = client.post(
                "/analyze-call",
                files={"file": ("test.wav", wav_bytes, "audio/wav")},
            )
        assert resp.status_code == 422

    def test_analyze_call_pipeline_crash_returns_500(self, client, wav_bytes):
        from unittest.mock import AsyncMock
        with patch("api.main.transcribe_audio", new=AsyncMock(
            return_value={
                "transcription": "Hello this is Uma.",
                "speaker_segments": [{"speaker": "S1", "start_time": 0.0,
                                       "end_time": 5.0, "text": "Hello"}],
                "duration": 5.0,
            }
        )), patch("api.main.run_full_pipeline", side_effect=Exception("crash")):
            resp = client.post(
                "/analyze-call",
                files={"file": ("test.wav", wav_bytes, "audio/wav")},
            )
        assert resp.status_code == 500

    def test_score_value_error_returns_400(self, client):
        with patch("api.scoring_v2.score_transcript_main",
                   side_effect=ValueError("bad input")):
            resp = client.post("/score-transcript", json={"transcription": "test"})
        assert resp.status_code == 400

    def test_score_crash_returns_500(self, client):
        with patch("api.scoring_v2.score_transcript_main",
                   side_effect=Exception("crash")):
            resp = client.post("/score-transcript", json={"transcription": "test"})
        assert resp.status_code == 500

    def test_call_not_found_returns_404(self, client):
        mock_db = MagicMock()
        mock_db.table.return_value.select.return_value.eq.return_value\
            .single.return_value.execute.return_value.data = None
        with patch("api.dashboard._get_db", return_value=mock_db):
            resp = client.get("/dashboard/call/nonexistent-uuid-0000")
        assert resp.status_code == 404

    def test_export_crash_returns_500(self, client):
        with patch("api.export_report.generate_and_upload_reports",
                   side_effect=Exception("upload failed")):
            resp = client.post("/export-report/00000000-0000-0000-0000-000000000000")
        assert resp.status_code == 500