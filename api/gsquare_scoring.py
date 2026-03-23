"""
gsquare_scoring.py — GSquare Property Pre-Sales Rubric Scorer
==============================================================
Two-phase scoring:

  Phase 1 — AI Signal Extraction (OpenAI)
      Send transcript + existing LLM analysis to OpenAI.
      Ask it to extract boolean/evidence signals per criterion.
      OpenAI ONLY answers factual questions about what happened in the call.
      It does NOT assign labels or scores.

  Phase 2 — Rule Logic (Python)
      Python code reads the extracted signals and applies deterministic rules
      to assign Good / Neutral / Bad per criterion.
      Scores calculated from rubric level points.
      All label assignment logic lives here — auditable and consistent.

Entry point:
    load_gsquare_rubric() -> Dict
    score_gsquare(analysis_output, rubric, transcription) -> Dict
"""

import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Rubric loader
# ─────────────────────────────────────────────────────────────────────────────

def load_gsquare_rubric(rubric_path: str = None) -> Dict[str, Any]:
    """Load and normalise gsquare_pointing.yaml."""
    if rubric_path is None:
        rubric_path = Path(__file__).resolve().parent / "gsquare_pointing.yaml"

    rubric_path = Path(rubric_path)
    if not rubric_path.exists():
        raise FileNotFoundError(f"GSquare rubric not found: {rubric_path}")

    with rubric_path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    if not isinstance(data, dict) or "criteria" not in data:
        raise ValueError("Invalid GSquare rubric format")

    criteria = []
    for item in data.get("criteria", []):
        levels = []
        for lvl in item.get("levels", []):
            levels.append({
                "label":       str(lvl.get("label", "")).strip(),
                "points":      int(lvl.get("points", 0)),
                "descriptors": lvl.get("descriptors", []),
            })
        criteria.append({
            "id":          item["id"],
            "name":        item["name"],
            "description": item.get("description", ""),
            "max_points":  int(item.get("max_points", 0)),
            "levels":      levels,
        })

    return {
        "title":        data.get("title", "GSquare Rubric"),
        "total_points": int(data.get("total_points", 100)),
        "criteria":     criteria,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Phase 1 — AI signal extraction
# ─────────────────────────────────────────────────────────────────────────────

def _build_signal_extraction_prompt(
    transcription: str,
    soft_skill_issues: List[Dict],
    failure_moments: List[Dict],
    stage_analysis: Dict,
    overall_assessment: str,
) -> str:
    """
    Build a prompt that asks OpenAI to extract factual boolean/evidence signals
    for each GSquare criterion. OpenAI does NOT label or score — just reports
    what happened.
    """
    # Summarise existing analysis for context
    failures_text = "\n".join(
        f"- [{fm.get('stage','')} @ {fm.get('timestamp',0):.0f}s] {fm.get('explanation','')}"
        for fm in failure_moments[:10]
    ) or "None detected"

    skills_text = "\n".join(
        f"- {ss.get('skill','')}: {ss.get('rating','')} — {ss.get('explanation','')}"
        for ss in soft_skill_issues[:10]
    ) or "None"

    stage_text = "\n".join(
        f"- {stage.upper()}: {summary}"
        for stage, summary in (stage_analysis or {}).items()
    ) or "Not available"

    # Truncate transcript to avoid token overflow
    transcript_excerpt = transcription[:4000] if len(transcription) > 4000 else transcription

    return f"""You are a call quality analyst. Your job is to extract factual signals from a real estate pre-sales call transcript.

DO NOT assign scores, labels, or judgements. Only answer the specific questions below with factual YES/NO or PARTIAL answers based on explicit transcript evidence.

=== EXISTING ANALYSIS CONTEXT ===
Stage Analysis:
{stage_text}

Soft Skill Issues:
{skills_text}

Failure Moments:
{failures_text}

Overall Assessment: {overall_assessment or 'Not available'}

=== TRANSCRIPT (excerpt) ===
{transcript_excerpt}

=== YOUR TASK ===
For each criterion below, answer the signal questions with:
- "yes" = clearly present with evidence
- "partial" = partially present or unclear
- "no" = clearly absent

Return ONLY a single JSON object with this exact structure:

{{
  "opening_greeting": {{
    "greeted_within_3s": "yes/partial/no",
    "introduced_self_with_name": "yes/partial/no",
    "mentioned_company": "yes/partial/no"
  }},
  "identity_consent": {{
    "verified_customer_name": "yes/partial/no",
    "asked_permission_to_proceed": "yes/partial/no"
  }},
  "needs_budget": {{
    "asked_about_budget": "yes/partial/no",
    "asked_about_purpose": "yes/partial/no",
    "asked_about_financing": "yes/partial/no",
    "uncovered_key_needs": "yes/partial/no"
  }},
  "location_fit": {{
    "discussed_location_preference": "yes/partial/no",
    "mapped_to_suitable_project": "yes/partial/no",
    "provided_rationale_for_fit": "yes/partial/no"
  }},
  "timeline_urgency": {{
    "identified_timeline": "yes/partial/no",
    "identified_stakeholders": "yes/partial/no",
    "asked_about_visit_availability": "yes/partial/no"
  }},
  "objection_handling": {{
    "objection_raised_by_customer": "yes/partial/no",
    "acknowledged_objection": "yes/partial/no",
    "responded_with_facts": "yes/partial/no",
    "checked_resolution": "yes/partial/no"
  }},
  "value_prop": {{
    "articulated_differentiators": "yes/partial/no",
    "differentiators_relevant_to_prospect": "yes/partial/no",
    "claims_were_credible_and_verifiable": "yes/partial/no"
  }},
  "next_steps_cta": {{
    "made_concrete_ask": "yes/partial/no",
    "offered_time_options": "yes/partial/no",
    "got_confirmation": "yes/partial/no"
  }},
  "professionalism_tone": {{
    "polite_and_patient": "yes/partial/no",
    "empathetic": "yes/partial/no",
    "no_interruptions": "yes/partial/no",
    "avoided_jargon": "yes/partial/no"
  }},
  "accuracy_compliance": {{
    "no_misleading_claims": "yes/partial/no",
    "approvals_stated_factually": "yes/partial/no",
    "honored_callback_preference": "yes/partial/no"
  }},
  "summary_recap": {{
    "summarized_needs": "yes/partial/no",
    "confirmed_next_step": "yes/partial/no",
    "recapped_objections_handled": "yes/partial/no"
  }}
}}

Return ONLY the JSON object. No explanation, no preamble."""


def _extract_signals_via_openai(
    transcription: str,
    soft_skill_issues: List[Dict],
    failure_moments: List[Dict],
    stage_analysis: Dict,
    overall_assessment: str,
) -> Optional[Dict[str, Any]]:
    """
    Call OpenAI to extract boolean signals per criterion.
    Returns parsed signals dict or None if call fails.
    """
    try:
        from openai import OpenAI
        api_key  = os.getenv("AZURE_KEY") or os.getenv("OPENAI_API_KEY")
        endpoint = os.getenv("AZURE_ENDPOINT")
        model    = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

        if not api_key:
            logger.warning("GSquare: no OpenAI key — falling back to keyword signals")
            return None

        client = OpenAI(api_key=api_key, base_url=endpoint)
        prompt = _build_signal_extraction_prompt(
            transcription, soft_skill_issues, failure_moments,
            stage_analysis, overall_assessment,
        )

        response = client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a call quality analyst. Extract factual signals only. "
                        "Return ONLY a single valid JSON object, no other text."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.0,
            response_format={"type": "json_object"},
        )
        raw = response.choices[0].message.content or "{}"
        signals = json.loads(raw)
        logger.info("GSquare: AI signal extraction complete")
        return signals

    except Exception as e:
        logger.warning("GSquare: AI signal extraction failed — using fallback: %s", e)
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Phase 1 fallback — keyword-based signal extraction (no OpenAI)
# ─────────────────────────────────────────────────────────────────────────────

_KEYWORD_SIGNALS: Dict[str, List[str]] = {
    "opening_greeting":   ["good morning", "good afternoon", "hello", "hi", "this is", "calling from"],
    "identity_consent":   ["am i speaking", "is this", "may i speak", "can i speak", "mr.", "ms."],
    "needs_budget":       ["budget", "how much", "afford", "range", "financing", "loan", "emi"],
    "location_fit":       ["location", "area", "kelambakkam", "omr", "commute", "prefer", "project"],
    "timeline_urgency":   ["when", "timeline", "visit", "weekend", "tomorrow", "today", "schedule"],
    "objection_handling": ["concern", "worried", "but", "however", "issue", "problem", "hesitant"],
    "value_prop":         ["feature", "amenity", "benefit", "advantage", "unique", "best", "approved"],
    "next_steps_cta":     ["visit", "site", "appointment", "schedule", "confirm", "book", "whatsapp"],
    "professionalism_tone":["thank", "please", "sorry", "understand", "sir", "madam", "certainly"],
    "accuracy_compliance":["approved", "rera", "dtcp", "price", "sqft", "accuracy", "fact"],
    "summary_recap":      ["recap", "summary", "confirm", "as discussed", "so we have", "to summarize"],
}


def _keyword_signals_fallback(transcription: str) -> Dict[str, Any]:
    """Generate simple yes/partial/no signals from keyword presence."""
    t = transcription.lower()
    signals = {}
    for crit_id, keywords in _KEYWORD_SIGNALS.items():
        found = sum(1 for kw in keywords if kw in t)
        level = "yes" if found >= 2 else ("partial" if found == 1 else "no")
        # Build minimal signal dict matching OpenAI structure
        signals[crit_id] = {"_keyword_match": level}
    return signals


# ─────────────────────────────────────────────────────────────────────────────
# Phase 2 — Rule logic: signals → Good / Neutral / Bad
# ─────────────────────────────────────────────────────────────────────────────

def _sv(signals: Dict, criterion_id: str, key: str) -> str:
    """Safely get a signal value, default 'no'."""
    return str(signals.get(criterion_id, {}).get(key, "no")).lower().strip()


def _all_yes(signals: Dict, criterion_id: str, keys: List[str]) -> bool:
    return all(_sv(signals, criterion_id, k) == "yes" for k in keys)


def _any_yes(signals: Dict, criterion_id: str, keys: List[str]) -> bool:
    return any(_sv(signals, criterion_id, k) == "yes" for k in keys)


def _any_partial_or_yes(signals: Dict, criterion_id: str, keys: List[str]) -> bool:
    return any(_sv(signals, criterion_id, k) in ("yes", "partial") for k in keys)


def _apply_rules(
    criterion_id: str,
    signals: Dict[str, Any],
    failure_moments: List[Dict],
    dominant_emotion: str,
    soft_skill_issues: List[Dict],
) -> tuple:
    """
    Apply deterministic rules to assign label + reason.
    Returns (label: str, reasons: List[str])

    Rules are explicit and hierarchical:
    1. Check for Good conditions (all key signals present)
    2. Check for Bad conditions (critical signals absent or failures)
    3. Default to Neutral
    """
    reasons = []
    label   = "Neutral"  # safe default

    # ── opening_greeting ──────────────────────────────────────────────────
    if criterion_id == "opening_greeting":
        greeted   = _sv(signals, "opening_greeting", "greeted_within_3s")
        named     = _sv(signals, "opening_greeting", "introduced_self_with_name")
        company   = _sv(signals, "opening_greeting", "mentioned_company")

        if greeted == "yes" and named == "yes" and company == "yes":
            label = "Good"
            reasons.append("Greeted on time, introduced self with name and company")
        elif greeted == "no" and named == "no":
            label = "Bad"
            reasons.append("No greeting and no self-introduction detected")
        else:
            label = "Neutral"
            reasons.append(f"Partial greeting — greeted:{greeted} named:{named} company:{company}")

    # ── identity_consent ──────────────────────────────────────────────────
    elif criterion_id == "identity_consent":
        verified = _sv(signals, "identity_consent", "verified_customer_name")
        consent  = _sv(signals, "identity_consent", "asked_permission_to_proceed")

        if verified == "yes":
            label = "Good"
            reasons.append("Customer name verified")
            if consent == "yes":
                reasons.append("Permission to proceed asked")
        elif verified == "no" and consent == "no":
            label = "Bad"
            reasons.append("Neither customer name verified nor permission asked")
        else:
            label = "Neutral"
            reasons.append(f"Partial identity check — verified:{verified} consent:{consent}")

    # ── needs_budget ──────────────────────────────────────────────────────
    elif criterion_id == "needs_budget":
        budget  = _sv(signals, "needs_budget", "asked_about_budget")
        purpose = _sv(signals, "needs_budget", "asked_about_purpose")
        needs   = _sv(signals, "needs_budget", "uncovered_key_needs")

        if budget == "yes" and (purpose == "yes" or needs == "yes"):
            label = "Good"
            reasons.append("Budget and needs/purpose probed")
        elif budget == "no" and purpose == "no" and needs == "no":
            label = "Bad"
            reasons.append("No discovery on budget, purpose, or needs")
        else:
            label = "Neutral"
            reasons.append(f"Partial discovery — budget:{budget} purpose:{purpose} needs:{needs}")

    # ── location_fit ──────────────────────────────────────────────────────
    elif criterion_id == "location_fit":
        discussed = _sv(signals, "location_fit", "discussed_location_preference")
        mapped    = _sv(signals, "location_fit", "mapped_to_suitable_project")

        if discussed == "yes" and mapped == "yes":
            label = "Good"
            reasons.append("Location discussed and project mapped")
        elif discussed == "no" and mapped == "no":
            label = "Bad"
            reasons.append("Location preference not discussed and no project mapping")
        else:
            label = "Neutral"
            reasons.append(f"Partial location discussion — discussed:{discussed} mapped:{mapped}")

    # ── timeline_urgency ─────────────────────────────────────────────────
    elif criterion_id == "timeline_urgency":
        timeline = _sv(signals, "timeline_urgency", "identified_timeline")
        visit    = _sv(signals, "timeline_urgency", "asked_about_visit_availability")

        if timeline in ("yes","partial") and visit == "yes":
            label = "Good"
            reasons.append("Timeline identified and visit availability confirmed")
        elif timeline == "no" and visit == "no":
            label = "Bad"
            reasons.append("Timeline and visit availability not addressed")
        else:
            label = "Neutral"
            reasons.append(f"Partial timeline — timeline:{timeline} visit:{visit}")

    # ── objection_handling ────────────────────────────────────────────────
    elif criterion_id == "objection_handling":
        raised      = _sv(signals, "objection_handling", "objection_raised_by_customer")
        acknowledged= _sv(signals, "objection_handling", "acknowledged_objection")
        responded   = _sv(signals, "objection_handling", "responded_with_facts")
        resolved    = _sv(signals, "objection_handling", "checked_resolution")

        if raised == "no":
            # No objection raised — Good by default (nothing to handle)
            label = "Good"
            reasons.append("No objections raised by customer")
        elif raised in ("yes","partial") and acknowledged == "yes" and responded == "yes":
            label = "Good" if resolved == "yes" else "Neutral"
            reasons.append("Objection acknowledged and addressed with facts")
            if resolved != "yes":
                reasons.append("Resolution not confirmed")
        elif raised == "yes" and acknowledged == "no":
            label = "Bad"
            reasons.append("Objection raised but not acknowledged")
        else:
            label = "Neutral"
            reasons.append(f"Objection partially handled — ack:{acknowledged} responded:{responded}")

        # Hard override: if failure moments mention objection, downgrade
        obj_failures = [
            fm for fm in failure_moments
            if any(w in (fm.get("explanation","") or "").lower()
                   for w in ["objection", "concern", "hesitant", "pushback"])
        ]
        if obj_failures and label == "Good":
            label = "Neutral"
            reasons.append(f"{len(obj_failures)} objection-related failure moment(s) detected")

    # ── value_prop ────────────────────────────────────────────────────────
    elif criterion_id == "value_prop":
        articulated = _sv(signals, "value_prop", "articulated_differentiators")
        relevant    = _sv(signals, "value_prop", "differentiators_relevant_to_prospect")
        credible    = _sv(signals, "value_prop", "claims_were_credible_and_verifiable")

        if articulated == "yes" and relevant == "yes":
            label = "Good" if credible != "no" else "Neutral"
            reasons.append("Differentiators articulated and relevant")
        elif articulated == "no":
            label = "Bad"
            reasons.append("No value proposition or differentiators articulated")
        else:
            label = "Neutral"
            reasons.append(f"Partial value prop — articulated:{articulated} relevant:{relevant}")

    # ── next_steps_cta ────────────────────────────────────────────────────
    elif criterion_id == "next_steps_cta":
        ask      = _sv(signals, "next_steps_cta", "made_concrete_ask")
        options  = _sv(signals, "next_steps_cta", "offered_time_options")
        confirm  = _sv(signals, "next_steps_cta", "got_confirmation")

        if ask == "yes" and confirm == "yes":
            label = "Good"
            reasons.append("Concrete CTA made and confirmed")
            if options == "yes":
                reasons.append("Time options offered")
        elif ask == "no":
            label = "Bad"
            reasons.append("No concrete ask or CTA made")
        else:
            label = "Neutral"
            reasons.append(f"CTA partially executed — ask:{ask} options:{options} confirm:{confirm}")

    # ── professionalism_tone ──────────────────────────────────────────────
    elif criterion_id == "professionalism_tone":
        polite      = _sv(signals, "professionalism_tone", "polite_and_patient")
        empathetic  = _sv(signals, "professionalism_tone", "empathetic")
        interrupted = _sv(signals, "professionalism_tone", "no_interruptions")

        # Emotion override — angry/frustrated dominant emotion → Bad
        NEGATIVE_EMOTIONS = {"angry", "frustrated", "sad", "disappointed", "tense", "annoyed", "disgust", "fearful"}
        if dominant_emotion in NEGATIVE_EMOTIONS:
            label = "Bad"
            reasons.append(f"Dominant emotion was {dominant_emotion}")
        elif polite == "yes" and empathetic in ("yes","partial"):
            label = "Good"
            reasons.append("Polite and empathetic tone demonstrated")
        elif polite == "no":
            label = "Bad"
            reasons.append("Agent not polite or professional")
        else:
            label = "Neutral"
            reasons.append(f"Moderate professionalism — polite:{polite} empathetic:{empathetic}")

        # Check soft skill issues for tone/professionalism poor ratings
        poor_tone = [
            ss for ss in soft_skill_issues
            if ss.get("skill") in ("tone","professionalism") and ss.get("rating") == "poor"
        ]
        if poor_tone and label == "Good":
            label = "Neutral"
            reasons.append("Soft skill tone/professionalism rated poor")

    # ── accuracy_compliance ───────────────────────────────────────────────
    elif criterion_id == "accuracy_compliance":
        no_mislead = _sv(signals, "accuracy_compliance", "no_misleading_claims")
        approvals  = _sv(signals, "accuracy_compliance", "approvals_stated_factually")

        if no_mislead == "yes" and approvals in ("yes","partial"):
            label = "Good"
            reasons.append("No misleading claims, approvals stated factually")
        elif no_mislead == "no":
            label = "Bad"
            reasons.append("Misleading claims detected")
        else:
            label = "Neutral"
            reasons.append(f"Partial accuracy — no_mislead:{no_mislead} approvals:{approvals}")

        # Hard override: rubric_scores project_knowledge_accuracy = 0 → Bad
        # (checked via failure moments mentioning pricing/facts)
        fact_failures = [
            fm for fm in failure_moments
            if any(w in (fm.get("explanation","") or "").lower()
                   for w in ["pricing", "price", "wrong", "incorrect", "fact", "reckoner"])
        ]
        if fact_failures:
            label = "Bad"
            reasons.append(f"{len(fact_failures)} factual error(s) detected in failure moments")

    # ── summary_recap ─────────────────────────────────────────────────────
    elif criterion_id == "summary_recap":
        summarized  = _sv(signals, "summary_recap", "summarized_needs")
        confirmed   = _sv(signals, "summary_recap", "confirmed_next_step")
        recapped_obj= _sv(signals, "summary_recap", "recapped_objections_handled")

        if summarized == "yes" and confirmed == "yes":
            label = "Good"
            reasons.append("Needs summarized and next step confirmed")
        elif summarized == "no" and confirmed == "no":
            label = "Bad"
            reasons.append("No recap or next step confirmation")
        else:
            label = "Neutral"
            reasons.append(f"Partial recap — summarized:{summarized} confirmed:{confirmed}")

    else:
        # Unknown criterion — default Neutral
        label = "Neutral"
        reasons.append("No rule defined for this criterion")

    return label, reasons


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _get_level_points(levels: List[Dict], label: str) -> Dict[str, Any]:
    for lvl in levels:
        if lvl.get("label","").strip().lower() == label.lower():
            return lvl
    return {"label": "Bad", "points": 0}


# ─────────────────────────────────────────────────────────────────────────────
# Main entry point
# ─────────────────────────────────────────────────────────────────────────────

def score_gsquare(
    analysis_output: Dict[str, Any],
    rubric: Dict[str, Any],
    transcription: str = "",
) -> Dict[str, Any]:
    """
    Score a call against the GSquare rubric.

    Phase 1: OpenAI extracts boolean/evidence signals per criterion
    Phase 2: Python rules assign Good/Neutral/Bad and calculate score

    Args:
        analysis_output: Full pipeline result dict containing llm_analysis and report
        rubric:          Loaded rubric from load_gsquare_rubric()
        transcription:   Full transcript text

    Returns:
        {
          "total_score": int,
          "total_points": int,
          "percentage": float,
          "criteria_scores": [
              {
                "id": str,
                "name": str,
                "label": "Good" | "Neutral" | "Bad",
                "score": int,
                "max_points": int,
                "reasons": [str],
              }, ...
          ],
          "dominant_emotion": str,
          "failure_moment_count": int,
          "emotional_insight_count": int,
        }
    """
    if not rubric or "criteria" not in rubric:
        raise ValueError("Invalid rubric data")

    # Extract existing analysis data
    llm_analysis    = analysis_output.get("llm_analysis", {}) or {}
    report          = analysis_output.get("report", {}) or {}
    soft_skills     = llm_analysis.get("soft_skill_issues", []) or []
    failure_moments = llm_analysis.get("failure_moments", []) or []
    emotional_insights = llm_analysis.get("emotional_insights", []) or []
    stage_analysis  = llm_analysis.get("stage_analysis", {}) or {}
    overall_assessment = llm_analysis.get("overall_assessment", "") or ""
    emotion_analytics  = report.get("emotion_analytics", {}) or {}
    dominant_emotion   = str(emotion_analytics.get("dominant_emotion", "neutral")).lower()

    # ── Phase 1: AI signal extraction ─────────────────────────────────────
    logger.info("GSquare Phase 1: extracting signals via OpenAI...")
    signals = _extract_signals_via_openai(
        transcription   = transcription,
        soft_skill_issues = soft_skills,
        failure_moments = failure_moments,
        stage_analysis  = stage_analysis,
        overall_assessment = overall_assessment,
    )

    # Fallback to keyword signals if OpenAI failed
    if signals is None:
        logger.info("GSquare Phase 1: using keyword fallback signals")
        signals = _keyword_signals_fallback(transcription)

    # ── Phase 2: Rule-based label assignment ──────────────────────────────
    logger.info("GSquare Phase 2: applying rule logic...")
    criteria_scores = []
    total_scored    = 0

    for criterion in rubric["criteria"]:
        crit_id    = criterion["id"]
        levels     = criterion["levels"]
        max_points = criterion["max_points"]

        label, reasons = _apply_rules(
            criterion_id    = crit_id,
            signals         = signals,
            failure_moments = failure_moments,
            dominant_emotion= dominant_emotion,
            soft_skill_issues = soft_skills,
        )

        level_obj = _get_level_points(levels, label)
        points    = min(int(level_obj.get("points", 0)), max_points)
        total_scored += points

        criteria_scores.append({
            "id":         crit_id,
            "name":       criterion["name"],
            "label":      label,
            "score":      points,
            "max_points": max_points,
            "percentage": round((points / max_points) * 100, 1) if max_points > 0 else 0,
            "reasons":    reasons,
        })

    total_points = rubric.get("total_points", 100)
    percentage   = round((total_scored / total_points) * 100, 2) if total_points > 0 else 0

    logger.info(
        "GSquare scoring complete: %d/%d (%.1f%%)",
        total_scored, total_points, percentage,
    )

    return {
        "total_score":            total_scored,
        "total_points":           total_points,
        "percentage":             percentage,
        "criteria_scores":        criteria_scores,
        "dominant_emotion":       dominant_emotion,
        "failure_moment_count":   len(failure_moments),
        "emotional_insight_count":len(emotional_insights),
    }