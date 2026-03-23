"""
test_core_functions.py
======================
Essential unit tests for core pipeline functions built before the dashboard.
Covers: agent name extraction, agent DB operations, rubric scoring logic,
        gsquare scoring, lead classification, stage tagging, emotion alignment.

Run with:
    pytest tests/test_core_functions.py -v
"""

import json
import sys
import os
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# ─────────────────────────────────────────────────────────────────────────────
# Shared mock data
# ─────────────────────────────────────────────────────────────────────────────

MOCK_SEGMENTS = [
    {"speaker": "Speaker 2", "start_time": 0.0,  "end_time": 5.0,
     "text": "Good afternoon sir. This is Sheryl calling from Adityaram Property.",
     "emotion": "happy", "stage": "start"},
    {"speaker": "Speaker 1", "start_time": 5.0,  "end_time": 7.0,
     "text": "Yeah.", "emotion": "neutral", "stage": "start"},
    {"speaker": "Speaker 2", "start_time": 7.0,  "end_time": 20.0,
     "text": "We received your enquiry about a plot in Kelambakkam OMR. "
             "Price is Rs. 6000 per sqft. Plots from 671 sqft.",
     "emotion": "happy", "stage": "mid"},
    {"speaker": "Speaker 1", "start_time": 20.0, "end_time": 25.0,
     "text": "Can you visit this weekend?",
     "emotion": "happy", "stage": "close"},
    {"speaker": "Speaker 2", "start_time": 25.0, "end_time": 35.0,
     "text": "Sure sir. I will share details on WhatsApp. "
             "Thank you for choosing Adityaram Property.",
     "emotion": "happy", "stage": "close"},
]

MOCK_TRANSCRIPTION = " ".join(s["text"] for s in MOCK_SEGMENTS)

MOCK_LLM_ANALYSIS = {
    "stage_analysis": {
        "start": "Agent opened professionally.",
        "mid":   "Agent gathered requirements.",
        "close": "Call closed with follow-up plan.",
    },
    "soft_skill_issues": [
        {"skill": "empathy",         "rating": "good",             "timestamp": 7.0,
         "stage": "start", "evidence": "We received your enquiry.",
         "explanation": "Agent acknowledged customer interest."},
        {"skill": "tone",            "rating": "good",             "timestamp": 0.0,
         "stage": "start", "evidence": "Good afternoon sir.",
         "explanation": "Warm greeting."},
        {"skill": "modulation",      "rating": "needs_improvement","timestamp": 20.0,
         "stage": "mid",   "evidence": "Price is Rs. 6000.",
         "explanation": "Flat delivery."},
        {"skill": "professionalism", "rating": "good",             "timestamp": 35.0,
         "stage": "close", "evidence": "Thank you for choosing Adityaram.",
         "explanation": "Professional close."},
        {"skill": "active_listening","rating": "good",             "timestamp": 20.0,
         "stage": "mid",   "evidence": "Can you visit?",
         "explanation": "Responded to customer need."},
    ],
    "failure_moments": [
        {"timestamp": 20.0, "stage": "mid",
         "transcript_snippet": "Price is Rs. 6000.",
         "explanation": "Did not mention early bird offer."},
    ],
    "emotional_insights": [
        {"timestamp": 25.0, "stage": "close", "speaker": "Speaker 1",
         "observation": "Customer showed positive interest."},
    ],
    "overall_assessment": "Good call overall.",
}

MOCK_REPORT = {
    "agent_score": {"overall_score": 78, "overall_grade": "B",
                    "per_skill": {}, "score_breakdown": {}},
    "emotion_analytics": {
        "dominant_emotion": "happy",
        "emotion_distribution": {"happy": 80.0, "neutral": 20.0},
        "emotion_durations": {"happy": 28.0, "neutral": 7.0},
        "transitions": [{"from": "happy", "to": "neutral", "timestamp": 5.0}],
        "summary": "Dominant: happy. 2 unique emotions.",
    },
    "stage_summaries": MOCK_LLM_ANALYSIS["stage_analysis"],
    "overall_assessment": "Good call.",
    "meta": {"alignment_coverage": "100%", "total_segments": 5,
             "duration_seconds": 35.0},
    "soft_skills": {"flagged": [], "by_skill": {}},
}

MOCK_PIPELINE_RESULT = {
    "enriched_segments": MOCK_SEGMENTS,
    "llm_analysis":      MOCK_LLM_ANALYSIS,
    "report":            MOCK_REPORT,
}

MOCK_SCORE_DATA = {
    "rubric_title":  "Empire Pre-Sales Call Quality Audit",
    "total_points":  100,
    "total_score":   78,
    "percentage":    78.0,
    "criteria_scores": [
        {"id": "greeting_intro_self", "name": "Greeting & Introduced Self",
         "score": 2, "max_points": 2, "percentage": 100.0,
         "rationale": "Agent greeted professionally.",
         "evidence": ["[0:00] Speaker 2: Good afternoon sir."],
         "validation_notes": "", "is_na": False},
        {"id": "project_knowledge_accuracy", "name": "Project Knowledge",
         "score": 12, "max_points": 12, "percentage": 100.0,
         "rationale": "Agent stated correct pricing.",
         "evidence": ["[0:07] Speaker 2: Rs. 6000 per sqft."],
         "validation_notes": "✓ Pricing correct per reckoner.",
         "is_na": False},
    ],
    "category_scores": {},
    "metadata": {"scoring_system": "granular_v2"},
}


# ═════════════════════════════════════════════════════════════════════════════
# 1. AGENT NAME EXTRACTION
# ═════════════════════════════════════════════════════════════════════════════

class TestExtractAgentName:

    def _regex_only(self, text):
        """Force regex path by making OpenAI raise."""
        with patch("openai.OpenAI", side_effect=Exception("no openai")):
            from api.database import extract_agent_name
            return extract_agent_name(text)

    def test_this_is_name_from(self):
        assert self._regex_only(
            "Good afternoon. This is Sheryl calling from Adityaram."
        ) == "Sheryl"

    def test_my_name_is(self):
        assert self._regex_only("Good morning, my name is Priya.") == "Priya"

    def test_no_greeting_returns_none(self):
        assert self._regex_only(
            "The property is located in Kelambakkam OMR."
        ) is None

    def test_openai_returns_name(self):
        mock_resp = MagicMock()
        mock_resp.choices[0].message.content = "Divya"
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_resp
        with patch("openai.OpenAI", return_value=mock_client):
            from api.database import extract_agent_name
            assert extract_agent_name("This is Divya speaking.") == "Divya"

    def test_openai_unknown_falls_back_to_regex(self):
        mock_resp = MagicMock()
        mock_resp.choices[0].message.content = "UNKNOWN"
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_resp
        with patch("openai.OpenAI", return_value=mock_client):
            from api.database import extract_agent_name
            result = extract_agent_name("My name is Ravi from Adityaram.")
        assert result != "UNKNOWN"


# ═════════════════════════════════════════════════════════════════════════════
# 2. GET OR CREATE AGENT
# ═════════════════════════════════════════════════════════════════════════════

class TestGetOrCreateAgent:

    def test_empty_name_raises(self):
        with patch("supabase.create_client", return_value=MagicMock()):
            from api.database import get_or_create_agent
            with pytest.raises(ValueError):
                get_or_create_agent("")

    def test_existing_agent_returned(self):
        mock_db = MagicMock()
        mock_db.table.return_value.select.return_value.eq.return_value\
            .execute.return_value.data = [{"id": "existing-uuid"}]
        with patch("api.database.get_supabase", return_value=mock_db):
            from api.database import get_or_create_agent
            assert get_or_create_agent("Sheryl") == "existing-uuid"

    def test_new_agent_created(self):
        mock_db = MagicMock()
        mock_db.table.return_value.select.return_value.eq.return_value\
            .execute.return_value.data = []
        mock_db.table.return_value.insert.return_value\
            .execute.return_value.data = [{"id": "new-uuid"}]
        with patch("api.database.get_supabase", return_value=mock_db):
            from api.database import get_or_create_agent
            assert get_or_create_agent("NewAgent") == "new-uuid"


# ═════════════════════════════════════════════════════════════════════════════
# 3. SAVE FUNCTIONS
# ═════════════════════════════════════════════════════════════════════════════

class TestSaveFunctions:

    @pytest.fixture
    def mock_db(self):
        db = MagicMock()
        db.table.return_value.insert.return_value\
            .execute.return_value.data = [{"id": "fake-uuid"}]
        db.table.return_value.select.return_value.eq.return_value\
            .execute.return_value.data = []
        return db

    def test_save_segments_calls_correct_table(self, mock_db):
        with patch("api.database.get_supabase", return_value=mock_db):
            from api.database import save_segments
            save_segments("call-id", MOCK_SEGMENTS)
        mock_db.table.assert_called_with("call_segments")

    def test_save_failure_moments_with_data(self, mock_db):
        with patch("api.database.get_supabase", return_value=mock_db):
            from api.database import save_failure_moments
            save_failure_moments("analysis-id", MOCK_LLM_ANALYSIS["failure_moments"])
        mock_db.table.assert_called_with("failure_moments")

    def test_save_rubric_scores_empire_only(self, mock_db):
        with patch("api.database.get_supabase", return_value=mock_db):
            from api.database import save_rubric_scores
            save_rubric_scores("analysis-id", MOCK_SCORE_DATA)
        mock_db.table.assert_called_with("rubric_scores")

    def test_save_full_pipeline_returns_call_id(self, mock_db):
        with (
            patch("api.database.get_supabase", return_value=mock_db),
            patch("api.database.extract_agent_name", return_value="Sheryl"),
            patch("api.database.get_or_create_agent", return_value="agent-uuid"),
            patch("api.dashboard_cache.update_cache_on_new_call"),
        ):
            from api.database import save_full_pipeline_result
            call_id = save_full_pipeline_result(
                audio_filename="test.wav",
                duration_seconds=35.0,
                transcription=MOCK_TRANSCRIPTION,
                result={**MOCK_PIPELINE_RESULT, "score_data": MOCK_SCORE_DATA},
            )
        assert isinstance(call_id, str)

    def test_save_full_pipeline_no_agent_still_saves(self, mock_db):
        with (
            patch("api.database.get_supabase", return_value=mock_db),
            patch("api.database.extract_agent_name", return_value=None),
            patch("api.dashboard_cache.update_cache_on_new_call"),
        ):
            from api.database import save_full_pipeline_result
            call_id = save_full_pipeline_result(
                audio_filename="unknown.wav",
                duration_seconds=20.0,
                transcription="No name here.",
                result=MOCK_PIPELINE_RESULT,
            )
        assert isinstance(call_id, str)


# ═════════════════════════════════════════════════════════════════════════════
# 4. COMPILE FINAL REPORT — scoring_v2 logic
# ═════════════════════════════════════════════════════════════════════════════

class TestCompileFinalReport:

    @pytest.fixture
    def rubric(self):
        return {
            "title": "Test Rubric",
            "total_points": 100,
            "categories": [
                {
                    "id": "cat1", "name": "Greeting", "max_points": 10,
                    "sub_parameters": [
                        {"id": "greeting_intro_self", "name": "Greeting", "max_points": 5},
                        {"id": "project_knowledge_accuracy", "name": "Project Knowledge",
                         "max_points": 5},
                    ]
                }
            ]
        }

    def test_total_score_calculated_correctly(self, rubric):
        from api.scoring_v2 import compile_final_report
        results = {
            "greeting_intro_self":       {"score": 5, "rationale": "", "evidence": [], "validation_notes": ""},
            "project_knowledge_accuracy":{"score": 3, "rationale": "", "evidence": [], "validation_notes": ""},
        }
        result = compile_final_report(results, rubric, 1000, 5)
        assert result["total_score"] == 8

    def test_negative_score_set_to_zero(self, rubric):
        from api.scoring_v2 import compile_final_report
        results = {
            "greeting_intro_self":       {"score": -5, "rationale": "", "evidence": [], "validation_notes": ""},
            "project_knowledge_accuracy":{"score": 3,  "rationale": "", "evidence": [], "validation_notes": ""},
        }
        result = compile_final_report(results, rubric, 1000, 5)
        greeting = next(c for c in result["criteria_scores"] if c["id"] == "greeting_intro_self")
        assert greeting["score"] == 0

    def test_percentage_calculated(self, rubric):
        from api.scoring_v2 import compile_final_report
        results = {
            "greeting_intro_self":       {"score": 5, "rationale": "", "evidence": [], "validation_notes": ""},
            "project_knowledge_accuracy":{"score": 5, "rationale": "", "evidence": [], "validation_notes": ""},
        }
        result = compile_final_report(results, rubric, 1000, 5)
        assert result["percentage"] == 10.0  # 10/100


# ═════════════════════════════════════════════════════════════════════════════
# 5. LEAD CLASSIFICATION
# ═════════════════════════════════════════════════════════════════════════════

class TestLeadClassification:

    def _classify(self, transcription, failure_moments=None, overall_assessment=""):
        from api.lead_classification import classify_lead
        pipeline = {
            "enriched_segments": MOCK_SEGMENTS,
            "llm_analysis": {
                "overall_assessment": overall_assessment,
                "failure_moments": failure_moments or [],
            },
            "report": {
                "emotion_analytics": {
                    "dominant_emotion": "neutral",
                    "emotion_distribution": {},
                },
            },
        }
        return classify_lead(pipeline_result=pipeline, transcription=transcription)

    def test_classification_valid_value(self):
        result = self._classify("")
        assert result["classification"] in ("HOT", "WARM", "COLD")

    def test_score_in_range(self):
        result = self._classify("")
        assert 0 <= result["score"] <= 100

    def test_explicit_disinterest_is_cold(self):
        result = self._classify("Not interested. Please remove my number.")
        assert result["classification"] == "COLD"
        assert result["score"] == 0

    def test_site_visit_boosts_score(self):
        result = self._classify("Yes I will visit the project this Saturday.")
        assert result["score"] >= 50

    def test_reasoning_is_non_empty_string(self):
        result = self._classify("")
        assert isinstance(result["reasoning"], str)
        assert len(result["reasoning"]) > 0


# ═════════════════════════════════════════════════════════════════════════════
# 6. GSQUARE SCORING
# ═════════════════════════════════════════════════════════════════════════════

class TestGSquareScoring:

    @pytest.fixture
    def rubric(self):
        from api.gsquare_scoring import load_gsquare_rubric
        return load_gsquare_rubric()

    def test_rubric_loads_correctly(self, rubric):
        assert "criteria" in rubric
        assert len(rubric["criteria"]) == 11
        assert rubric["total_points"] == 100

    def test_score_returns_required_keys(self, rubric):
        from api.gsquare_scoring import score_gsquare
        with patch("api.gsquare_scoring._extract_signals_via_openai", return_value=None):
            result = score_gsquare(
                {"llm_analysis": MOCK_LLM_ANALYSIS, "report": MOCK_REPORT},
                rubric,
                MOCK_TRANSCRIPTION,
            )
        for key in ("total_score","total_points","percentage","criteria_scores",
                    "dominant_emotion","failure_moment_count","emotional_insight_count"):
            assert key in result

    def test_score_in_valid_range(self, rubric):
        from api.gsquare_scoring import score_gsquare
        with patch("api.gsquare_scoring._extract_signals_via_openai", return_value=None):
            result = score_gsquare(
                {"llm_analysis": MOCK_LLM_ANALYSIS, "report": MOCK_REPORT},
                rubric,
                MOCK_TRANSCRIPTION,
            )
        assert 0 <= result["total_score"] <= 100

    def test_angry_emotion_makes_professionalism_bad(self, rubric):
        from api.gsquare_scoring import score_gsquare
        angry_report = {**MOCK_REPORT,
                        "emotion_analytics": {**MOCK_REPORT["emotion_analytics"],
                                              "dominant_emotion": "angry"}}
        with patch("api.gsquare_scoring._extract_signals_via_openai", return_value=None):
            result = score_gsquare(
                {"llm_analysis": MOCK_LLM_ANALYSIS, "report": angry_report},
                rubric,
                MOCK_TRANSCRIPTION,
            )
        prof = next(c for c in result["criteria_scores"] if c["id"] == "professionalism_tone")
        assert prof["label"] == "Bad"
        assert prof["score"] == 0

    def test_invalid_rubric_raises(self):
        from api.gsquare_scoring import score_gsquare
        with pytest.raises(ValueError):
            score_gsquare({}, {}, "")

    def test_failure_moments_in_output(self, rubric):
        from api.gsquare_scoring import score_gsquare
        with patch("api.gsquare_scoring._extract_signals_via_openai", return_value=None):
            result = score_gsquare(
                {"llm_analysis": MOCK_LLM_ANALYSIS, "report": MOCK_REPORT},
                rubric,
                MOCK_TRANSCRIPTION,
            )
        assert result["failure_moment_count"] == len(MOCK_LLM_ANALYSIS["failure_moments"])