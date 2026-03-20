"""
lead_classification.py — Lead Heat Classification
===================================================
Classifies a call's lead as HOT / WARM / COLD based on signals
already present in the pipeline output — no extra LLM call needed.

Entry point:
    classify_lead(pipeline_result, score_data, transcription) -> Dict

Returns:
{
    "classification":  "HOT" | "WARM" | "COLD",
    "confidence":      "high" | "medium" | "low",
    "score":           int,          # 0-100 composite lead score
    "signals": {
        "positive": [...],           # list of positive signal strings
        "negative": [...],           # list of negative signal strings
    },
    "reasoning": "string"            # one sentence explanation
}
"""

import logging
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Signal keyword lists
# ─────────────────────────────────────────────────────────────────────────────

# Customer phrases that indicate strong interest / intent to buy
_HOT_KEYWORDS = [
    "site visit", "visit", "come", "when can i", "book", "booking",
    "advance", "cheque", "payment", "token", "interested", "ready",
    "finalise", "finalize", "confirm", "yes", "okay", "ok",
    "this weekend", "tomorrow", "today", "schedule", "appointment",
    "how much", "price", "budget", "loan", "emi",
]

# Customer phrases that indicate hesitation / low intent
_COLD_KEYWORDS = [
    "not interested", "no thank you", "don't call", "remove",
    "already have", "not looking", "busy", "call later",
    "will think", "let me think", "not now", "maybe later",
    "too expensive", "out of budget", "not affordable",
    "will discuss", "will let you know", "will inform",
]

# Emotions that indicate positive engagement
_POSITIVE_EMOTIONS = {"happy", "surprised"}

# Emotions that indicate disengagement
_NEGATIVE_EMOTIONS = {"angry", "disgust", "fearful", "sad"}


# ─────────────────────────────────────────────────────────────────────────────
# Signal extractors
# ─────────────────────────────────────────────────────────────────────────────

def _check_site_visit(transcription: str) -> Optional[str]:
    """Returns positive signal string if site visit was agreed, else None."""
    patterns = [
        r"(?:i will|i'll|will|can|okay|ok|yes)\s+(?:come|visit|be there)",
        r"(?:visit|come)\s+(?:by|on|this|tomorrow|today|weekend|saturday|sunday)",
        r"(?:saturday|sunday|tomorrow|today|this week)\s+(?:visit|come|i will)",
        r"fix(?:ing|ed)?\s+(?:your\s+)?appointment",
        r"appointment\s+(?:is\s+)?(?:fixed|confirmed|booked|set)",
    ]
    t_lower = transcription.lower()
    for pattern in patterns:
        if re.search(pattern, t_lower):
            return "Customer agreed to site visit"
    return None


def _check_budget_confirmed(transcription: str) -> Optional[str]:
    """Returns positive signal if customer confirmed budget."""
    patterns = [
        r"(?:my\s+)?budget\s+(?:is|was|around|of)\s+[\d\w\s]+(?:lakh|crore|l\b|cr\b)",
        r"[\d]+\s*(?:lakh|crore|l\b|cr\b)\s+budget",
        r"budget\s+[\d]+",
        r"(?:i have|have)\s+[\d\w\s]+(?:lakh|crore)",
    ]
    t_lower = transcription.lower()
    for pattern in patterns:
        if re.search(pattern, t_lower):
            return "Customer disclosed budget"
    return None


def _check_explicit_disinterest(transcription: str) -> Optional[str]:
    """Returns negative signal if customer explicitly said not interested."""
    t_lower = transcription.lower()
    for kw in ["not interested", "no thank you", "don't call me", "remove my number",
               "already bought", "not looking", "stop calling"]:
        if kw in t_lower:
            return f"Customer expressed disinterest: '{kw}'"
    return None


def _check_call_outcome(llm_analysis: Dict[str, Any]) -> List[str]:
    """Extract signals from overall_assessment text."""
    signals = []
    assessment = (llm_analysis.get("overall_assessment") or "").lower()

    if any(w in assessment for w in ["site visit", "visit confirmed", "appointment"]):
        signals.append("Pipeline noted site visit / appointment in assessment")
    if any(w in assessment for w in ["not interested", "disinterested", "cold", "unresponsive"]):
        signals.append("Pipeline noted customer disinterest in assessment")
    if any(w in assessment for w in ["engaged", "interested", "positive", "enthusiastic"]):
        signals.append("Pipeline noted positive customer engagement")
    return signals


def _check_emotion_signals(
    enriched_segments: List[Dict[str, Any]],
    emotion_analytics: Dict[str, Any],
) -> tuple:
    """Returns (positive_signals, negative_signals) from emotion data."""
    positive, negative = [], []

    dominant = emotion_analytics.get("dominant_emotion", "neutral")
    distribution = emotion_analytics.get("emotion_distribution", {})

    if dominant in _POSITIVE_EMOTIONS:
        positive.append(f"Dominant emotion was {dominant}")
    elif dominant in _NEGATIVE_EMOTIONS:
        negative.append(f"Dominant emotion was {dominant}")

    # Check if customer (Speaker 2) had positive emotion in close stage
    close_emotions = [
        s.get("emotion") for s in enriched_segments
        if s.get("stage") == "close" and s.get("speaker") == "Speaker 2"
    ]
    if close_emotions:
        pos_close = sum(1 for e in close_emotions if e in _POSITIVE_EMOTIONS)
        neg_close = sum(1 for e in close_emotions if e in _NEGATIVE_EMOTIONS)
        if pos_close > neg_close:
            positive.append("Customer showed positive emotion during close stage")
        elif neg_close > pos_close:
            negative.append("Customer showed negative emotion during close stage")

    # Check happy percentage
    happy_pct = distribution.get("happy", 0)
    angry_pct = distribution.get("angry", 0) + distribution.get("disgust", 0)
    if happy_pct > 40:
        positive.append(f"High happy emotion: {happy_pct:.0f}% of call")
    if angry_pct > 30:
        negative.append(f"High negative emotion: {angry_pct:.0f}% of call")

    return positive, negative


def _check_failure_moments(failure_moments: List[Dict[str, Any]]) -> List[str]:
    """Returns negative signals from failure moments."""
    negative = []
    if len(failure_moments) >= 3:
        negative.append(f"{len(failure_moments)} failure moments detected in call")
    return negative


def _check_rubric_score(score_data: Optional[Dict[str, Any]]) -> tuple:
    """Returns (positive_signals, negative_signals) from rubric score."""
    positive, negative = [], []
    if not score_data:
        return positive, negative

    pct = score_data.get("percentage", 0)
    if pct >= 75:
        positive.append(f"High rubric score: {pct:.0f}%")
    elif pct < 50:
        negative.append(f"Low rubric score: {pct:.0f}%")

    # Check for fatal errors in criteria scores
    for criterion in score_data.get("criteria_scores", []):
        if criterion.get("id") == "project_knowledge_accuracy":
            if criterion.get("points_awarded", 1) == 0:
                negative.append("Fatal error: incorrect project facts/pricing detected")
    return positive, negative


def _check_keyword_signals(transcription: str) -> tuple:
    """Scan transcript for hot/cold keywords, return (positive, negative)."""
    t_lower = transcription.lower()
    positive, negative = [], []

    hot_found = [kw for kw in _HOT_KEYWORDS if kw in t_lower]
    cold_found = [kw for kw in _COLD_KEYWORDS if kw in t_lower]

    if hot_found:
        positive.append(f"Hot keywords found: {', '.join(hot_found[:5])}")
    if cold_found:
        negative.append(f"Cold keywords found: {', '.join(cold_found[:3])}")

    return positive, negative


# ─────────────────────────────────────────────────────────────────────────────
# Composite scorer
# ─────────────────────────────────────────────────────────────────────────────

def _compute_lead_score(
    positive_signals: List[str],
    negative_signals: List[str],
    explicit_disinterest: Optional[str],
    site_visit: Optional[str],
    budget_confirmed: Optional[str],
) -> int:
    """
    Compute a 0-100 composite lead score.
    Weights:
      - Site visit agreed:     +35
      - Budget confirmed:      +20
      - Each positive signal:  +8 (capped at 30)
      - Each negative signal:  -10 (capped at -40)
      - Explicit disinterest:  -60
    Base score: 30 (neutral)
    """
    score = 30

    if site_visit:
        score += 35
    if budget_confirmed:
        score += 20

    # Positive signals (excluding site visit and budget already counted)
    other_positive = [
        s for s in positive_signals
        if "site visit" not in s.lower() and "budget" not in s.lower()
    ]
    score += min(len(other_positive) * 8, 30)

    # Negative signals
    score -= min(len(negative_signals) * 10, 40)

    # Explicit disinterest is a strong override
    if explicit_disinterest:
        score -= 60

    return max(0, min(100, score))


# ─────────────────────────────────────────────────────────────────────────────
# Main entry point
# ─────────────────────────────────────────────────────────────────────────────

def classify_lead(
    pipeline_result: Dict[str, Any],
    score_data: Optional[Dict[str, Any]] = None,
    transcription: str = "",
) -> Dict[str, Any]:
    """
    Classify lead heat from pipeline output.

    Args:
        pipeline_result: Output from run_full_pipeline() containing
                         enriched_segments, llm_analysis, report
        score_data:      Output from score_transcript_main() (optional)
        transcription:   Full transcript text

    Returns:
    {
        "classification": "HOT" | "WARM" | "COLD",
        "confidence":     "high" | "medium" | "low",
        "score":          int,        # 0-100
        "signals": {
            "positive": [...],
            "negative": [...],
        },
        "reasoning": "string"
    }
    """
    logger.info("Classifying lead heat...")

    enriched_segments = pipeline_result.get("enriched_segments", [])
    llm_analysis      = pipeline_result.get("llm_analysis", {})
    report            = pipeline_result.get("report", {})
    emotion_analytics = report.get("emotion_analytics", {})
    failure_moments   = llm_analysis.get("failure_moments", [])

    positive_signals: List[str] = []
    negative_signals: List[str] = []

    # ── Run all signal checks ─────────────────────────────────────────────────
    site_visit        = _check_site_visit(transcription)
    budget_confirmed  = _check_budget_confirmed(transcription)
    explicit_disint   = _check_explicit_disinterest(transcription)

    if site_visit:
        positive_signals.append(site_visit)
    if budget_confirmed:
        positive_signals.append(budget_confirmed)
    if explicit_disint:
        negative_signals.append(explicit_disint)

    # Emotion signals
    emo_pos, emo_neg = _check_emotion_signals(enriched_segments, emotion_analytics)
    positive_signals.extend(emo_pos)
    negative_signals.extend(emo_neg)

    # Outcome from LLM assessment
    outcome_signals = _check_call_outcome(llm_analysis)
    for s in outcome_signals:
        if any(w in s.lower() for w in ["positive", "engaged", "site visit", "appointment"]):
            positive_signals.append(s)
        else:
            negative_signals.append(s)

    # Failure moments
    negative_signals.extend(_check_failure_moments(failure_moments))

    # Rubric score signals
    rb_pos, rb_neg = _check_rubric_score(score_data)
    positive_signals.extend(rb_pos)
    negative_signals.extend(rb_neg)

    # Keyword signals
    kw_pos, kw_neg = _check_keyword_signals(transcription)
    positive_signals.extend(kw_pos)
    negative_signals.extend(kw_neg)

    # ── Compute composite score ───────────────────────────────────────────────
    lead_score = _compute_lead_score(
        positive_signals, negative_signals,
        explicit_disint, site_visit, budget_confirmed,
    )

    # ── Classify ─────────────────────────────────────────────────────────────
    # Explicit disinterest overrides everything → always COLD
    if explicit_disint:
        classification = "COLD"
        confidence     = "high"
    elif site_visit and lead_score >= 60:
        classification = "HOT"
        confidence     = "high"
    elif lead_score >= 65:
        classification = "HOT"
        confidence     = "medium" if not site_visit else "high"
    elif lead_score >= 40:
        classification = "WARM"
        confidence     = "high" if budget_confirmed else "medium"
    else:
        classification = "COLD"
        confidence     = "high" if lead_score < 20 else "medium"

    # ── Reasoning ────────────────────────────────────────────────────────────
    if classification == "HOT":
        reasoning = (
            f"Lead scored {lead_score}/100. "
            + (f"Site visit confirmed. " if site_visit else "")
            + (f"Budget disclosed. " if budget_confirmed else "")
            + f"{len(positive_signals)} positive signals detected."
        )
    elif classification == "WARM":
        reasoning = (
            f"Lead scored {lead_score}/100. "
            f"Customer showed interest but no firm commitment. "
            f"{len(positive_signals)} positive and {len(negative_signals)} negative signals."
        )
    else:
        reasoning = (
            f"Lead scored {lead_score}/100. "
            + (f"Customer explicitly not interested. " if explicit_disint else "")
            + f"{len(negative_signals)} negative signals detected."
        )

    result = {
        "classification": classification,
        "confidence":     confidence,
        "score":          lead_score,
        "signals": {
            "positive": positive_signals,
            "negative": negative_signals,
        },
        "reasoning": reasoning,
    }

    logger.info(
        "Lead classification: %s (confidence: %s, score: %d/100)",
        classification, confidence, lead_score,
    )

    return result
