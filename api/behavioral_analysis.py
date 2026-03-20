# """
# Behavioral + Temporal Analysis Module
# ======================================
# Integrates with the existing emotion_analysis.py pipeline.

# Pipeline:
#     raw segments
#         → emotion enrichment (HuggingFace)
#         → stage classification
#         → duration-weighted emotion scoring
#         → emotional spike detection
#         → failure moment identification
#         → soft skill analysis
#         → structured output for OpenAI + dashboard

# Entry point:
#     run_full_behavioral_pipeline(segments: List[Dict]) -> Dict
# """

# import logging
# import os
# import requests
# from typing import Any, Dict, List, Optional, Tuple

# logger = logging.getLogger(__name__)

# # ─────────────────────────────────────────────────────────────────────────────
# # Constants
# # ─────────────────────────────────────────────────────────────────────────────

# HF_API_KEY: str = os.getenv("HUGGINGFACE_API_KEY", "")
# HF_MODEL: str = "j-hartmann/emotion-english-distilroberta-base"
# HF_API_URL: str = f"https://api-inference.huggingface.co/models/{HF_MODEL}"

# VALID_EMOTIONS: List[str] = [
#     "neutral", "joy", "anger", "sadness", "fear", "disgust", "surprise"
# ]

# NEGATIVE_EMOTIONS: List[str] = ["anger", "sadness", "fear", "disgust"]

# # Stage boundaries (percentage of total call duration)
# STAGE_BOUNDARIES: Dict[str, Tuple[float, float]] = {
#     "start": (0.0,  0.33),
#     "mid":   (0.34, 0.66),
#     "close": (0.67, 1.0),
# }

# # Spike detection threshold — if emotion confidence jumps by this much
# # between consecutive segments it is flagged as a spike
# SPIKE_THRESHOLD: float = 0.35

# # Soft skill keyword patterns — text-based heuristics
# SOFT_SKILL_PATTERNS: Dict[str, Dict[str, Any]] = {
#     "empathy": {
#         "positive": ["understand", "i see", "i hear you", "that makes sense",
#                      "completely understand", "i appreciate", "i know how"],
#         "negative": ["but", "actually", "you're wrong", "that's not right",
#                      "no no", "listen"],
#         "explanation": "Empathy detected from language patterns in agent speech."
#     },
#     "active_listening": {
#         "positive": ["so you're saying", "let me confirm", "just to clarify",
#                      "what i'm hearing", "got it", "noted", "absolutely"],
#         "negative": ["as i said", "like i mentioned", "i already told you",
#                      "you're not listening"],
#         "explanation": "Active listening assessed from confirmation and clarification language."
#     },
#     "professionalism": {
#         "positive": ["certainly", "of course", "my pleasure", "thank you",
#                      "sir", "ma'am", "please", "kindly"],
#         "negative": ["whatever", "i don't know", "not my problem",
#                      "i can't help", "that's impossible"],
#         "explanation": "Professionalism assessed from formal/informal language use."
#     },
#     "tone": {
#         "positive": ["happy to help", "great question", "excellent",
#                      "wonderful", "perfect"],
#         "negative": ["sigh", "hmm", "ugh", "honestly", "look"],
#         "explanation": "Tone assessed from positive/negative sentiment markers."
#     },
#     "modulation": {
#         "positive": [],   # modulation is inferred from sentence variety
#         "negative": [],
#         "explanation": "Modulation assessed from repetitive phrasing patterns."
#     },
# }


# # ─────────────────────────────────────────────────────────────────────────────
# # 1. Emotion Analysis (HuggingFace)
# # ─────────────────────────────────────────────────────────────────────────────

# def _fallback_emotion() -> Dict[str, Any]:
#     """Return a safe neutral fallback when HuggingFace call fails."""
#     scores = {e: 0.0 for e in VALID_EMOTIONS}
#     scores["neutral"] = 1.0
#     return {
#         "dominant_emotion": "neutral",
#         "confidence": 0.0,
#         "all_scores": scores,
#         "fallback": True,
#     }


# def _call_huggingface(text: str) -> Dict[str, Any]:
#     """
#     Call HuggingFace Inference API for one segment's text.

#     Args:
#         text: Raw dialogue text from one transcript segment.

#     Returns:
#         {
#             dominant_emotion: str,
#             confidence: float,
#             all_scores: Dict[str, float],
#             fallback: bool (only present if API failed)
#         }
#     """
#     if not text or not text.strip():
#         return _fallback_emotion()

#     if not HF_API_KEY:
#         logger.error("HUGGINGFACE_API_KEY not set — returning fallback emotion.")
#         return _fallback_emotion()

#     headers = {"Authorization": f"Bearer {HF_API_KEY}"}
#     payload = {"inputs": text.strip()}

#     try:
#         response = requests.post(
#             HF_API_URL,
#             headers=headers,
#             json=payload,
#             timeout=30,
#         )
#         response.raise_for_status()
#         raw = response.json()

#         # HF returns: [[{"label": "neutral", "score": 0.89}, ...]]
#         if not raw or not isinstance(raw, list):
#             raise ValueError(f"Unexpected response shape: {raw}")

#         items = raw[0] if isinstance(raw[0], list) else raw

#         all_scores: Dict[str, float] = {}
#         for item in items:
#             label = item.get("label", "").lower()
#             score = float(item.get("score", 0.0))
#             all_scores[label] = round(score, 4)

#         if not all_scores:
#             raise ValueError("Empty scores from HuggingFace response.")

#         dominant = max(all_scores, key=all_scores.get)
#         return {
#             "dominant_emotion": dominant,
#             "confidence": round(all_scores[dominant], 4),
#             "all_scores": all_scores,
#         }

#     except requests.exceptions.Timeout:
#         logger.warning("HuggingFace timeout for text: %.50s", text)
#         return _fallback_emotion()
#     except requests.exceptions.RequestException as exc:
#         logger.warning("HuggingFace request error: %s", exc)
#         return _fallback_emotion()
#     except Exception as exc:
#         logger.warning("Unexpected HuggingFace error: %s", exc)
#         return _fallback_emotion()


# def enrich_segments_with_emotion(
#     segments: List[Dict[str, Any]]
# ) -> List[Dict[str, Any]]:
#     """
#     Loop every segment, call HuggingFace for its text, attach results.

#     Input segment shape:
#         { speaker, start_time, end_time, duration, text }

#     Output adds:
#         { emotion, emotion_confidence, emotion_scores, emotion_fallback? }
#     """
#     if not segments:
#         logger.warning("enrich_segments_with_emotion received empty list.")
#         return []

#     total = len(segments)
#     logger.info("Starting emotion enrichment for %d segments.", total)
#     enriched: List[Dict[str, Any]] = []

#     for idx, seg in enumerate(segments):
#         text = seg.get("text", "")
#         logger.debug("Segment %d/%d: %.60s", idx + 1, total, text)

#         result = _call_huggingface(text)

#         enriched_seg: Dict[str, Any] = {
#             **seg,
#             "emotion":            result["dominant_emotion"],
#             "emotion_confidence": result["confidence"],
#             "emotion_scores":     result["all_scores"],
#         }
#         if result.get("fallback"):
#             enriched_seg["emotion_fallback"] = True

#         enriched.append(enriched_seg)

#     logger.info("Emotion enrichment complete for %d segments.", total)
#     return enriched


# # ─────────────────────────────────────────────────────────────────────────────
# # 2. Stage Classification
# # ─────────────────────────────────────────────────────────────────────────────

# def _classify_stage(start_time: float, total_duration: float) -> str:
#     """
#     Classify a segment into start / mid / close based on its position
#     in the total call duration.

#     Args:
#         start_time:      Segment start in seconds.
#         total_duration:  Total call duration in seconds.

#     Returns:
#         "start" | "mid" | "close"
#     """
#     if total_duration <= 0:
#         return "start"

#     ratio = start_time / total_duration

#     for stage, (lo, hi) in STAGE_BOUNDARIES.items():
#         if lo <= ratio <= hi:
#             return stage

#     return "close"


# def classify_stages(
#     enriched_segments: List[Dict[str, Any]]
# ) -> List[Dict[str, Any]]:
#     """
#     Add a `stage` field to every enriched segment.

#     Returns:
#         Same list with stage field attached to each segment.
#     """
#     if not enriched_segments:
#         return []

#     total_duration = max(
#         (s.get("end_time", 0.0) for s in enriched_segments), default=0.0
#     )

#     staged: List[Dict[str, Any]] = []
#     for seg in enriched_segments:
#         stage = _classify_stage(seg.get("start_time", 0.0), total_duration)
#         staged.append({**seg, "stage": stage})

#     # Build stage summary counts
#     counts: Dict[str, int] = {"start": 0, "mid": 0, "close": 0}
#     for seg in staged:
#         counts[seg["stage"]] += 1

#     logger.info("Stage classification complete: %s", counts)
#     return staged


# def build_stage_summary(staged_segments: List[Dict[str, Any]]) -> Dict[str, Any]:
#     """
#     Summarise emotion distribution per stage.

#     Returns:
#         {
#             "start": { "segment_count": int, "dominant_emotion": str,
#                        "emotion_counts": Dict },
#             "mid":   { ... },
#             "close": { ... }
#         }
#     """
#     summary: Dict[str, Any] = {
#         stage: {
#             "segment_count":  0,
#             "dominant_emotion": "neutral",
#             "emotion_counts": {e: 0 for e in VALID_EMOTIONS},
#         }
#         for stage in ("start", "mid", "close")
#     }

#     for seg in staged_segments:
#         stage = seg.get("stage", "start")
#         emotion = seg.get("emotion", "neutral")
#         summary[stage]["segment_count"] += 1
#         ec = summary[stage]["emotion_counts"]
#         ec[emotion] = ec.get(emotion, 0) + 1

#     for stage, data in summary.items():
#         ec = data["emotion_counts"]
#         if any(v > 0 for v in ec.values()):
#             data["dominant_emotion"] = max(ec, key=ec.get)

#     return summary


# # ─────────────────────────────────────────────────────────────────────────────
# # 3. Duration-Weighted Emotion Scoring
# # ─────────────────────────────────────────────────────────────────────────────

# def compute_weighted_emotions(
#     staged_segments: List[Dict[str, Any]]
# ) -> Dict[str, Any]:
#     """
#     Weight each emotion by the duration of the segment it came from.
#     Longer segments have greater influence on the overall emotion picture.

#     Returns:
#         {
#             "weighted_scores": { "neutral": 0.62, "anger": 0.18, ... },
#             "dominant_weighted_emotion": "neutral",
#             "total_duration_analysed": 360.0
#         }
#     """
#     accumulated: Dict[str, float] = {e: 0.0 for e in VALID_EMOTIONS}
#     total_duration: float = 0.0

#     for seg in staged_segments:
#         duration = float(seg.get("duration", 0.0))
#         if duration <= 0:
#             duration = seg.get("end_time", 0.0) - seg.get("start_time", 0.0)
#         if duration <= 0:
#             duration = 1.0  # safe fallback so short segments still count

#         emotion = seg.get("emotion", "neutral")
#         confidence = float(seg.get("emotion_confidence", 1.0))

#         # Weight = duration × confidence so low-confidence calls count less
#         weight = duration * confidence
#         accumulated[emotion] = accumulated.get(emotion, 0.0) + weight
#         total_duration += duration

#     if total_duration == 0:
#         return {
#             "weighted_scores": accumulated,
#             "dominant_weighted_emotion": "neutral",
#             "total_duration_analysed": 0.0,
#         }

#     # Normalise to proportions
#     weighted_scores: Dict[str, float] = {
#         e: round(score / total_duration, 4)
#         for e, score in accumulated.items()
#     }
#     dominant = max(weighted_scores, key=weighted_scores.get)

#     logger.info(
#         "Weighted emotions — dominant: %s (%.2f)", dominant, weighted_scores[dominant]
#     )

#     return {
#         "weighted_scores": weighted_scores,
#         "dominant_weighted_emotion": dominant,
#         "total_duration_analysed": round(total_duration, 2),
#     }


# # ─────────────────────────────────────────────────────────────────────────────
# # 4. Emotional Spike Detection
# # ─────────────────────────────────────────────────────────────────────────────

# def detect_emotional_spikes(
#     staged_segments: List[Dict[str, Any]]
# ) -> List[Dict[str, Any]]:
#     """
#     Detect sudden negative emotion shifts between consecutive segments.
#     A spike is flagged when:
#       - the new emotion is negative (anger / sadness / fear / disgust)
#       - AND confidence of the negative emotion jumped by >= SPIKE_THRESHOLD

#     Returns:
#         List of spike events:
#         [
#             {
#                 "timestamp":  7.44,
#                 "stage":      "start",
#                 "speaker":    "Speaker 2",
#                 "from_emotion": "neutral",
#                 "emotion":    "anger",
#                 "severity":   "high" | "medium" | "low",
#                 "confidence": 0.82,
#                 "text_snippet": "..."
#             },
#             ...
#         ]
#     """
#     spikes: List[Dict[str, Any]] = []

#     if len(staged_segments) < 2:
#         return spikes

#     for i in range(1, len(staged_segments)):
#         prev = staged_segments[i - 1]
#         curr = staged_segments[i]

#         prev_emotion = prev.get("emotion", "neutral")
#         curr_emotion = curr.get("emotion", "neutral")
#         curr_confidence = float(curr.get("emotion_confidence", 0.0))
#         prev_confidence = float(prev.get("emotion_confidence", 0.0))

#         if curr_emotion not in NEGATIVE_EMOTIONS:
#             continue

#         confidence_jump = curr_confidence - prev_confidence

#         if confidence_jump >= SPIKE_THRESHOLD or (
#             prev_emotion not in NEGATIVE_EMOTIONS
#             and curr_emotion in NEGATIVE_EMOTIONS
#             and curr_confidence >= 0.55
#         ):
#             if curr_confidence >= 0.75:
#                 severity = "high"
#             elif curr_confidence >= 0.55:
#                 severity = "medium"
#             else:
#                 severity = "low"

#             spikes.append({
#                 "timestamp":    curr.get("start_time", 0.0),
#                 "stage":        curr.get("stage", "unknown"),
#                 "speaker":      curr.get("speaker", "Unknown"),
#                 "from_emotion": prev_emotion,
#                 "emotion":      curr_emotion,
#                 "severity":     severity,
#                 "confidence":   curr_confidence,
#                 "text_snippet": curr.get("text", "")[:120],
#             })

#             logger.info(
#                 "Spike detected at %.2fs — %s → %s (%s)",
#                 curr.get("start_time", 0.0),
#                 prev_emotion, curr_emotion, severity,
#             )

#     return spikes


# # ─────────────────────────────────────────────────────────────────────────────
# # 5. Failure Moment Identification
# # ─────────────────────────────────────────────────────────────────────────────

# def identify_failure_moments(
#     staged_segments: List[Dict[str, Any]],
#     spikes: List[Dict[str, Any]],
# ) -> List[Dict[str, Any]]:
#     """
#     Identify moments in the call that represent likely failure points.

#     A failure moment is any segment where:
#     - The speaker is the agent AND emotion is negative with high confidence
#     - OR the customer shows sustained anger / sadness for 2+ consecutive segments
#     - OR a spike was detected at that timestamp

#     Returns:
#         [
#             {
#                 "timestamp":       7.44,
#                 "stage":           "mid",
#                 "speaker":         "Speaker 1",
#                 "emotion":         "anger",
#                 "transcript_snippet": "...",
#                 "reason":          "Agent displayed negative emotion during customer interaction."
#             },
#             ...
#         ]
#     """
#     failures: List[Dict[str, Any]] = []
#     spike_timestamps = {s["timestamp"] for s in spikes}

#     # Track consecutive negative segments per speaker
#     consecutive_negative: Dict[str, int] = {}

#     for seg in staged_segments:
#         speaker = seg.get("speaker", "Unknown")
#         emotion = seg.get("emotion", "neutral")
#         confidence = float(seg.get("emotion_confidence", 0.0))
#         timestamp = seg.get("start_time", 0.0)
#         stage = seg.get("stage", "unknown")
#         text = seg.get("text", "")

#         is_negative = emotion in NEGATIVE_EMOTIONS
#         is_high_confidence = confidence >= 0.60

#         if is_negative:
#             consecutive_negative[speaker] = consecutive_negative.get(speaker, 0) + 1
#         else:
#             consecutive_negative[speaker] = 0

#         failure_reason: Optional[str] = None

#         # Rule 1: Spike at this timestamp
#         if timestamp in spike_timestamps:
#             failure_reason = (
#                 f"Sudden emotional spike detected — shifted to {emotion} "
#                 f"(confidence: {confidence:.0%})."
#             )

#         # Rule 2: High-confidence negative emotion from agent
#         elif "speaker 1" in speaker.lower() and is_negative and is_high_confidence:
#             failure_reason = (
#                 f"Agent expressed {emotion} (confidence: {confidence:.0%}) — "
#                 "may indicate unprofessional tone or loss of control."
#             )

#         # Rule 3: Customer sustained 2+ consecutive negative segments
#         elif consecutive_negative.get(speaker, 0) >= 2 and is_negative:
#             failure_reason = (
#                 f"Customer showed sustained {emotion} across multiple segments — "
#                 "agent may not be resolving concern effectively."
#             )

#         if failure_reason:
#             failures.append({
#                 "timestamp":          timestamp,
#                 "stage":              stage,
#                 "speaker":            speaker,
#                 "emotion":            emotion,
#                 "transcript_snippet": text[:150],
#                 "reason":             failure_reason,
#             })
#             logger.info("Failure moment at %.2fs: %s", timestamp, failure_reason)

#     return failures


# # ─────────────────────────────────────────────────────────────────────────────
# # 6. Soft Skill Analysis
# # ─────────────────────────────────────────────────────────────────────────────

# def _check_modulation(agent_segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
#     """
#     Detect repetitive phrasing in agent segments as a proxy for poor modulation.
#     If the same opening phrase appears 3+ times, flag it.
#     """
#     issues: List[Dict[str, Any]] = []
#     phrase_count: Dict[str, List[Dict[str, Any]]] = {}

#     for seg in agent_segments:
#         text = seg.get("text", "").strip().lower()
#         # Use first 6 words as the phrase fingerprint
#         phrase = " ".join(text.split()[:6])
#         if not phrase:
#             continue
#         if phrase not in phrase_count:
#             phrase_count[phrase] = []
#         phrase_count[phrase].append(seg)

#     for phrase, segs in phrase_count.items():
#         if len(segs) >= 3:
#             first = segs[0]
#             issues.append({
#                 "skill":       "modulation",
#                 "timestamp":   first.get("start_time", 0.0),
#                 "stage":       first.get("stage", "unknown"),
#                 "evidence":    f'Phrase "{phrase}..." repeated {len(segs)} times.',
#                 "explanation": (
#                     "Repetitive sentence openings suggest lack of vocal modulation. "
#                     "Agent should vary phrasing to maintain customer engagement."
#                 ),
#             })

#     return issues


# def analyse_soft_skills(
#     staged_segments: List[Dict[str, Any]]
# ) -> List[Dict[str, Any]]:
#     """
#     Detect soft skill issues from agent segments using text pattern matching
#     combined with emotion context.

#     Checks: empathy, active_listening, professionalism, tone, modulation.

#     Returns:
#         [
#             {
#                 "skill":       "empathy",
#                 "timestamp":   12.5,
#                 "stage":       "mid",
#                 "evidence":    "Agent said 'but' immediately after customer concern.",
#                 "explanation": "..."
#             },
#             ...
#         ]
#     """
#     issues: List[Dict[str, Any]] = []

#     # Only analyse agent segments (Speaker 1 by convention)
#     agent_segments = [
#         s for s in staged_segments
#         if "speaker 1" in s.get("speaker", "").lower()
#         or "agent" in s.get("speaker", "").lower()
#     ]

#     if not agent_segments:
#         logger.warning("No agent segments found for soft skill analysis.")
#         return issues

#     for seg in agent_segments:
#         text_lower = seg.get("text", "").lower()
#         timestamp = seg.get("start_time", 0.0)
#         stage = seg.get("stage", "unknown")
#         emotion = seg.get("emotion", "neutral")

#         for skill, patterns in SOFT_SKILL_PATTERNS.items():
#             if skill == "modulation":
#                 continue  # handled separately below

#             # Check for negative pattern violations
#             for neg_word in patterns.get("negative", []):
#                 if neg_word in text_lower:
#                     # Only flag if also paired with negative emotion or no positive words
#                     has_positive = any(
#                         pw in text_lower for pw in patterns.get("positive", [])
#                     )
#                     if not has_positive or emotion in NEGATIVE_EMOTIONS:
#                         issues.append({
#                             "skill":       skill,
#                             "timestamp":   timestamp,
#                             "stage":       stage,
#                             "evidence":    (
#                                 f'Agent used "{neg_word}" — '
#                                 f'text: "{seg.get("text", "")[:80]}"'
#                             ),
#                             "explanation": patterns["explanation"],
#                         })
#                         break  # one issue per skill per segment

#     # Modulation check runs across all agent segments together
#     modulation_issues = _check_modulation(agent_segments)
#     issues.extend(modulation_issues)

#     logger.info("Soft skill analysis found %d issues.", len(issues))
#     return issues


# # ─────────────────────────────────────────────────────────────────────────────
# # Entry Point
# # ─────────────────────────────────────────────────────────────────────────────

# def run_full_behavioral_pipeline(
#     segments: List[Dict[str, Any]]
# ) -> Dict[str, Any]:
#     """
#     Main entry point. Takes raw Soniox transcript segments and returns
#     a fully enriched behavioral analysis result.

#     Args:
#         segments: List of raw transcript segments from Soniox.
#             Each segment must have: speaker, start_time, end_time, duration, text

#     Returns:
#         {
#             "enriched_segments":  List[Dict],   # segments with emotion + stage
#             "stage_summary":      Dict,          # emotion breakdown per stage
#             "weighted_emotions":  Dict,          # duration-weighted emotion scores
#             "emotional_spikes":   List[Dict],    # sudden negative shifts
#             "failure_moments":    List[Dict],    # identified failure points
#             "soft_skill_issues":  List[Dict],    # empathy, tone, modulation etc.
#         }
#     """
#     if not segments:
#         logger.error("run_full_behavioral_pipeline received empty segments list.")
#         return {
#             "enriched_segments": [],
#             "stage_summary":     {},
#             "weighted_emotions": {},
#             "emotional_spikes":  [],
#             "failure_moments":   [],
#             "soft_skill_issues": [],
#         }

#     logger.info("=" * 60)
#     logger.info("Starting full behavioral pipeline for %d segments.", len(segments))
#     logger.info("=" * 60)

#     # Step 1 — Emotion enrichment (HuggingFace per segment)
#     logger.info("Step 1: Emotion enrichment via HuggingFace")
#     enriched = enrich_segments_with_emotion(segments)

#     # Step 2 — Stage classification (start / mid / close)
#     logger.info("Step 2: Stage classification")
#     staged = classify_stages(enriched)

#     # Step 3 — Stage summary
#     logger.info("Step 3: Building stage summary")
#     stage_summary = build_stage_summary(staged)

#     # Step 4 — Duration-weighted emotion scoring
#     logger.info("Step 4: Duration-weighted emotion scoring")
#     weighted_emotions = compute_weighted_emotions(staged)

#     # Step 5 — Emotional spike detection
#     logger.info("Step 5: Emotional spike detection")
#     spikes = detect_emotional_spikes(staged)

#     # Step 6 — Failure moment identification
#     logger.info("Step 6: Failure moment identification")
#     failures = identify_failure_moments(staged, spikes)

#     # Step 7 — Soft skill analysis
#     logger.info("Step 7: Soft skill analysis")
#     soft_skill_issues = analyse_soft_skills(staged)

#     logger.info("=" * 60)
#     logger.info(
#         "Pipeline complete — spikes: %d | failures: %d | skill issues: %d",
#         len(spikes), len(failures), len(soft_skill_issues),
#     )
#     logger.info("=" * 60)

#     return {
#         "enriched_segments": staged,
#         "stage_summary":     stage_summary,
#         "weighted_emotions": weighted_emotions,
#         "emotional_spikes":  spikes,
#         "failure_moments":   failures,
#         "soft_skill_issues": soft_skill_issues,
#     }
