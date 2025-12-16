"""
Transcript scoring service using OpenAI for yes/no/na classification.
"""

import logging
import json
from pathlib import Path
from typing import Dict, Any, List
import yaml

from openai import OpenAI

from .config import OPENAI_API_KEY, OPENAI_MODEL

logger = logging.getLogger(__name__)


def load_rubric(rubric_path: str = None) -> Dict[str, Any]:
    """Load the rubric YAML file."""
    if rubric_path is None:
        # Default to empire_rubric.yaml in the same directory as this file
        rubric_file = Path(__file__).parent / "empire_rubric.yaml"
    else:
        rubric_file = Path(rubric_path)
        if not rubric_file.exists() and not rubric_file.is_absolute():
            # Try relative to this file's directory
            rubric_file = Path(__file__).parent / rubric_path
            if not rubric_file.exists():
                # Try relative to project root
                rubric_file = Path(__file__).parent.parent / rubric_path
    
    if not rubric_file.exists():
        raise FileNotFoundError(f"Rubric file not found: {rubric_path or 'empire_rubric.yaml'}")
    
    logger.info(f"Loading rubric from: {rubric_file}")
    with open(rubric_file, 'r', encoding='utf-8') as f:
        rubric = yaml.safe_load(f)
    return rubric


def load_project_knowledge() -> Dict[str, Any]:
    """Load project knowledge from JSON file."""
    # Use the official Empire Ready Reckoner extracted data
    # located at fuel-docs/Empire/empire_extracted_data.json (project root)
    knowledge_file = (
        Path(__file__).parent.parent
        / "fuel-docs"
        / "Empire"
        / "empire_extracted_data.json"
    )
    if not knowledge_file.exists():
        logger.warning(f"Project knowledge file not found: {knowledge_file}")
        return {}
    
    with open(knowledge_file, 'r', encoding='utf-8') as f:
        return json.load(f)


def _format_time(seconds: float) -> str:
    """Format seconds as M:SS for readability."""
    try:
        s = float(seconds)
    except (TypeError, ValueError):
        return "0:00"
    if s < 0:
        s = 0
    minutes = int(s // 60)
    secs = int(s % 60)
    return f"{minutes}:{secs:02d}"


def create_scoring_prompt(
    transcript: str,
    rubric: Dict[str, Any],
    project_knowledge: Dict[str, Any],
    speaker_segments: List[Dict[str, Any]] | None = None,
) -> str:
    """Create the prompt for OpenAI to score the transcript, with contextual reasoning and timing."""
    
    # Format criteria descriptions
    criteria_text = ""
    for idx, criterion in enumerate(rubric['criteria'], 1):
        criteria_text += f"\n{idx}. {criterion['name']} (ID: {criterion['id']})\n"
        criteria_text += f"   Description: {criterion['description']}\n"
        criteria_text += f"   Max Points: {criterion['max_points']}\n"
    
    # Format project knowledge
    knowledge_text = json.dumps(project_knowledge, indent=2) if project_knowledge else "Not available"

    # Format speaker segments with timing (helps for confidence, buffering, call control, etc.)
    segments_text = "Not available"
    if speaker_segments:
        lines: List[str] = []
        sorted_segments = sorted(
            speaker_segments,
            key=lambda seg: seg.get("start_time", 0.0)
        )
        last_end = None
        for seg in sorted_segments:
            speaker = seg.get("speaker", "Unknown")
            start = seg.get("start_time", 0.0)
            end = seg.get("end_time", start)
            text = str(seg.get("text", "")).strip()
            start_str = _format_time(start)
            end_str = _format_time(end)
            if last_end is not None:
                gap = max(0.0, float(start) - float(last_end))
                if gap >= 2.5:
                    lines.append(f"- SILENCE ~{gap:.1f}s between { _format_time(last_end) } and { start_str}")
            lines.append(f"- {speaker} [{start_str} - {end_str}]: {text}")
            last_end = end
        segments_text = "\n".join(lines[:200])  # cap to avoid overly long prompts
    
    prompt = f"""You are an expert call quality auditor evaluating a pre-sales real estate call transcript for a real estate project (Adityaram Empire).

**CALL FLOW & SCRIPT EXPECTATIONS (USE AS GUIDELINES, NOT EXACT WORDING):**
- The original Adityaram Empire calling script describes an IDEAL flow, but real calls may deviate in wording and order.
- Treat the script as a reference for **intent and structure**, NOT for exact phrases.
- The agent can use different wording, different ordering, and a mix of English/Tamil, as long as the **meaning of each rubric criterion is satisfied**.
- A criterion should be marked **\"yes\"** whenever the agent's behaviour clearly meets the intent of that criterion, even if they do not follow the exact sample sentences from the script.
- Only mark **\"no\"** when, based on the actual conversation, the behaviour for that parameter is missing, wrong, or clearly below expectation.

**PROJECT KNOWLEDGE (STRICT VALIDATION REQUIRED FOR 'project_knowledge' PARAMETER ONLY):**
The JSON below is the official Ready Reckoner data for Adityaram Empire Phase 2 (empire_extracted_data.json).
- You MUST use this data **only when scoring the 'project_knowledge' criterion (ID: project_knowledge)** to verify factual project details.
- For all other parameters, you do NOT need to validate or reject the project name or project facts; focus only on the behavioural definition of that parameter.
- When evaluating 'project_knowledge', cross‑check the associate's statements about location, approvals, plot sizes, pricing, amenities and key USPs against this data and mark 'no' if there are clear mismatches or false information.

{knowledge_text}

**SPEAKER SEGMENTS WITH TIMING (CRITICAL - USE EXACT TIMESTAMPS FROM HERE):**
{segments_text}

**TRANSCRIPT TO EVALUATE:**
{transcript}

**TIMESTAMP USAGE:**
- If speaker segments with timing are provided above, you MUST use those EXACT timestamps [MM:SS - MM:SS] in your evidence snippets and rationale.
- When citing evidence, always include the exact timestamp where it appears (e.g., "Good afternoon. Lakshmi here from Adithya Ram Properties [0:02 - 0:06]").
- If multiple instances of relevant behavior occur, cite ALL of them with their timestamps.
- For timing-based parameters (confidence, buffering, silence, call control), analyze the gaps and segment durations shown in the speaker segments.

**SCORING RUBRIC CRITERIA:**
{criteria_text}

**INSTRUCTIONS:**
For each criterion, evaluate the transcript based on the **real call context** (customer interest level, call length, language used, objections raised, etc.) and decide one of: "yes", "no", or "na"
- "yes": The criterion was met/followed appropriately.
- "no": The criterion was not met/was not followed.
- "na": The criterion is not applicable to this call context, meaning it genuinely did not need to be evaluated in this call (e.g., customer was not interested, call ended very early, no objections were raised when evaluating objection handling, etc.).

**IMPORTANT:**
- DO NOT require the agent to repeat the **exact script wording** (for example, they do NOT have to say the greeting or brand intro verbatim). Focus on whether they achieved the **intent** of each criterion.
- For "na" responses, consider if the criterion could not be evaluated or was genuinely **not required** due to call context (for example, no objections at any point in the call = "na" for objection handling; customer clearly not interested or cuts the call short = "na" for some follow‑up behaviours), and clearly explain WHY it is "na".
- Do **NOT** use "na" just because the agent gave vague, weak or incomplete information; in those cases the expected behaviour was required but not done properly, so the answer should be "no" with an explanation.
- Be **balanced, not overly harsh**: if the agent clearly attempts to satisfy a criterion and covers **most of the key elements** with only minor omissions or wording differences, you may still answer "yes".
- Only answer "no" when there is a **clear absence** of the required behaviour, serious inaccuracy, or the behaviour is significantly below expectation for that parameter.
- Treat "yes" as requiring **moderate to high confidence** (approximately 75–80% or higher). If you are uncertain or the evidence is weak/ambiguous, prefer "no" or "na" and explain why.
- Be strict with requirements **inside the rubric descriptions themselves** – if a rubric description explicitly says "ALL must be present", then missing ANY of those specifically required elements should still lead to "no".
- For project knowledge, **STRICTLY verify** every factual statement against the reckoner data. **CRITICAL ERRORS** that automatically result in "no": (1) Wrong project name (e.g., mentioning 'Golden Gate' when reckoner only has 'Empire'), (2) Pricing errors (more than 10% deviation from Rs. 6000-6300/sq.ft), (3) Major plot size discrepancies, (4) Wrong approvals, (5) Mentioning amenities/features not in reckoner. Even one critical error = "no". Incorrect or misleading information = "no", even if the structure of the script is followed.
- When evaluating **closing_script (ID: closing_script)**, treat any clear closing line that both **thanks the customer** and **mentions the brand name** (for example, "Thank you for connecting Adithya Ram Property. Have a great day") as strong evidence **FOR** this criterion. Accept spelling/spacing variations of the brand such as "Adityaram Property", "Adithiram Property", "Adityaram Properties", "Adithiram Properties", "Adithya Ram Property", "Adithya Ram" etc. If such a line exists at the end of the call, you should normally score **"yes"** for closing_script unless there is a very strong reason not to.
- Reuse relevant utterances across criteria: e.g., a single line like "Thank you for connecting Adithya Ram Property. Have a great day" should contribute evidence for BOTH **thanking_customer** and **closing_script**, with the same timestamps.
- For **tone_voice (ID: tone_voice)**, default to **"yes"** unless there is clear evidence of harsh, rude, abusive or aggressive words, a raised/angry tone, or disrespect toward the customer (for example, shouting, arguing, mocking, or clearly irritated delivery). Only when such negative behaviour is present should you mark "no" for tone_voice.
- ALWAYS base your answers on explicit evidence from the transcript and/or timing data. If you cannot find clear supporting evidence for a \"yes\" (for example, you cannot quote or closely paraphrase any relevant line), default to \"no\" or \"na\" as appropriate and explain why.
- For every criterion, you MUST provide **comprehensive reasoning** that includes ALL relevant points (not just 2-4 sentences, but all reasons that support your decision).
- When writing the "rationale" and "evidence_snippet" fields, you may emphasise the MOST IMPORTANT words or short phrases by wrapping them in Markdown-style bold markers, e.g. **critical error**, **brand name missing in closing**, **excellent probing on budget**. Do not overuse bold; reserve it only for the key ideas.
- **CRITICAL: Include exact timestamps** for every piece of evidence you cite. Use the format [MM:SS - MM:SS] or [MM:SS] for single timestamps. If speaker segments with timing are provided, use those exact timestamps. If only transcript text is available, estimate timestamps based on call flow and segment positions.
- For every criterion, **quote or paraphrase ALL relevant phrases** from the transcript and indicate **exact timestamps** where they occur. Include multiple evidence points if relevant (e.g., if something appears multiple times, cite all occurrences with timestamps).

**OUTPUT FORMAT (STRICT):**
Respond with a single JSON object.
- Each key must be a criterion ID.
- Each value must be an object with:
  - "answer": "yes" | "no" | "na"
  - "rationale": COMPREHENSIVE explanation that includes ALL reasons for your decision, explicitly referencing the transcript context with exact timestamps. List all supporting evidence points and all issues/omissions found, each with their timestamps.
  - "evidence_snippet": ALL relevant direct quotes or close paraphrases from the transcript, each with exact timestamps in format [MM:SS - MM:SS] or [MM:SS]. If multiple pieces of evidence exist, include all of them separated by semicolons. Format: "Quote 1 [0:02 - 0:06]; Quote 2 [1:12 - 1:24]; ..." or "not explicitly mentioned" if truly absent.


ONLY return the JSON object, no other text.
"""
    return prompt


def score_with_openai(
    transcript: str,
    rubric: Dict[str, Any],
    project_knowledge: Dict[str, Any],
    speaker_segments: List[Dict[str, Any]] | None = None,
) -> Dict[str, Any]:
    """
    Use OpenAI to score transcript and return yes/no/na for each criterion.
    
    Args:
        transcript: The full transcript text
        rubric: The rubric dictionary loaded from YAML
        project_knowledge: Project knowledge dictionary for verification
        
    Returns:
        Dictionary with two keys:
            - "answers": mapping criterion IDs to "yes", "no", or "na"
            - "rationales": mapping criterion IDs to reasoning strings
    """
    if not OPENAI_API_KEY:
        raise ValueError("OPENAI_API_KEY environment variable is not set")
    
    client = OpenAI(api_key=OPENAI_API_KEY)
    
    prompt = create_scoring_prompt(transcript, rubric, project_knowledge, speaker_segments)
    
    logger.info(f"Calling OpenAI API with model: {OPENAI_MODEL}")
    
    try:
        response = client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are an expert call quality auditor. You evaluate call transcripts "
                        "against specific criteria and respond ONLY with a single JSON object. "
                        "Each key must be a criterion ID, and each value must be an object with "
                        "three fields: 'answer' (one of: yes, no, na), 'rationale' (COMPREHENSIVE explanation "
                        "including ALL reasons for your decision, with exact timestamps [MM:SS - MM:SS] "
                        "for every piece of evidence cited), and 'evidence_snippet' (ALL relevant direct quotes "
                        "or close paraphrases from the transcript, each with exact timestamps in format "
                        "[MM:SS - MM:SS] or [MM:SS], separated by semicolons if multiple, or 'not explicitly "
                        "mentioned' if absent). Do not include any text outside this JSON object."
                    )
                },
                {
                    "role": "user",
                    "content": prompt
                }
            ],
            temperature=0.1,  # Low temperature for consistent scoring
            response_format={"type": "json_object"}  # Force JSON response
        )
        
        result_text = response.choices[0].message.content
        logger.info(f"OpenAI response received: {result_text[:200]}...")
        
        # Parse JSON response
        raw = json.loads(result_text)

        criterion_ids = {c['id'] for c in rubric['criteria']}

        answers: Dict[str, str] = {}
        rationales: Dict[str, str] = {}

        # Support both the new structured format and the previous simple mapping
        if all(isinstance(v, dict) for v in raw.values()):
            logger.info("Parsed structured scoring response with reasoning")
            for cid in criterion_ids:
                entry = raw.get(cid, {})
                if isinstance(entry, dict):
                    answer = str(entry.get("answer", "na")).lower()
                    rationale_parts = []
                    if entry.get("rationale"):
                        rationale_parts.append(str(entry["rationale"]).strip())
                    if entry.get("evidence_snippet"):
                        rationale_parts.append(f"Evidence: {str(entry['evidence_snippet']).strip()}")
                    rationale_text = " ".join(rationale_parts).strip()
                else:
                    # Fallback if entry is not a dict
                    answer = str(entry or "na").lower()
                    rationale_text = ""

                if answer not in ["yes", "no", "na"]:
                    logger.warning(f"Invalid answer '{answer}' for {cid}, defaulting to 'na'")
                    answer = "na"

                answers[cid] = answer
                rationales[cid] = rationale_text
        else:
            logger.info("Parsed legacy scoring response without structured reasoning")
            for cid in criterion_ids:
                value = raw.get(cid, "na")
                answer = str(value or "na").lower()
                if answer not in ["yes", "no", "na"]:
                    logger.warning(f"Invalid value '{answer}' for {cid}, defaulting to 'na'")
                    answer = "na"
                answers[cid] = answer
                rationales[cid] = ""

        # Fill any completely missing IDs
        missing_ids = criterion_ids - set(answers.keys())
        if missing_ids:
            logger.warning(f"Missing criterion IDs in response: {missing_ids}")
            for missing_id in missing_ids:
                answers[missing_id] = "na"
                rationales[missing_id] = ""

        logger.info(
            "Scoring completed. Yes: %d, No: %d, NA: %d",
            sum(1 for v in answers.values() if v == "yes"),
            sum(1 for v in answers.values() if v == "no"),
            sum(1 for v in answers.values() if v == "na"),
        )

        return {"answers": answers, "rationales": rationales}
        
    except json.JSONDecodeError as e:
        logger.error(f"Failed to parse OpenAI JSON response: {e}")
        logger.error(f"Response was: {result_text}")
        raise ValueError(f"Invalid JSON response from OpenAI: {e}")
    except Exception as e:
        logger.error(f"Error calling OpenAI API: {str(e)}")
        raise ValueError(f"OpenAI API error: {str(e)}")


def convert_yes_no_na_to_scores(
    yes_no_na_scores: Dict[str, str],
    rubric: Dict[str, Any],
    rationales: Dict[str, str] | None = None,
) -> List[Dict[str, Any]]:
    """
    Convert yes/no/na responses to actual scores based on rubric.
    
    Args:
        yes_no_na_scores: Dictionary mapping criterion IDs to "yes", "no", or "na"
        rubric: The rubric dictionary
        
    Returns:
        List of criterion score dictionaries with points awarded
    """
    criteria_scores = []
    
    for criterion in rubric['criteria']:
        criterion_id = criterion['id']
        response = yes_no_na_scores.get(criterion_id, "na").lower()
        
        # Find matching level
        points_awarded = 0
        base_rationale = ""
        
        for level in criterion['levels']:
            if level['label'].lower() == response:
                points_awarded = level['points']
                base_rationale = f"Scored '{response.upper()}': {', '.join(level['descriptors'])}"
                break

        # Combine model-provided rationale (if any) with base rubric rationale
        model_reason = ""
        if rationales:
            model_reason = rationales.get(criterion_id, "").strip()

        if model_reason and base_rationale:
            rationale_text = f"{base_rationale}. {model_reason}"
        else:
            rationale_text = model_reason or base_rationale
        
        criteria_scores.append({
            "id": criterion_id,
            "name": criterion['name'],
            "max_points": criterion['max_points'],
            "points_awarded": points_awarded,
            "score": points_awarded,  # Alias for compatibility
            "response": response.upper(),  # YES, NO, or NA
            "rationale": rationale_text
        })
    
    return criteria_scores


def score_transcript(transcript_data: Dict[str, Any], rubric_path: str = None) -> Dict[str, Any]:
    """
    Score a transcript using OpenAI.
    
    Args:
        transcript_data: Dictionary containing transcription data
            Expected keys:
                - transcription: Full transcript text
                - speaker_segments: List of speaker segments with timing (optional, not used for scoring)
        rubric_path: Path to the rubric YAML file
        
    Returns:
        Dictionary with scoring results
    """
    logger.info("Starting transcript scoring with OpenAI")
    
    transcript = transcript_data.get("transcription", "")
    if not transcript or not transcript.strip():
        raise ValueError("Transcript is empty or missing")
    
    logger.info(f"Transcript length: {len(transcript)} characters")
    
    # Load rubric and project knowledge
    rubric = load_rubric(rubric_path)
    project_knowledge = load_project_knowledge()
    
    logger.info(f"Loaded rubric with {len(rubric['criteria'])} criteria")

    speaker_segments = transcript_data.get("speaker_segments", [])
    
    # Get yes/no/na scores and rationales from OpenAI (with timing info)
    scoring_data = score_with_openai(transcript, rubric, project_knowledge, speaker_segments)
    yes_no_na_scores: Dict[str, str] = scoring_data.get("answers", {})
    rationales: Dict[str, str] = scoring_data.get("rationales", {})

    # Convert to actual scores
    criteria_scores = convert_yes_no_na_to_scores(yes_no_na_scores, rubric, rationales)
    
    # Calculate totals
    total_points = rubric.get('total_points', 100)
    total_score = sum(c['points_awarded'] for c in criteria_scores)
    percentage = round((total_score / total_points) * 100, 2) if total_points > 0 else 0
    
    logger.info(f"Scoring complete: {total_score}/{total_points} ({percentage}%)")
    
    return {
        "rubric_title": rubric.get("title", "Call Quality Rubric"),
        "total_points": total_points,
        "total_score": total_score,
        "percentage": percentage,
        "criteria_scores": criteria_scores,
        "yes_no_na_responses": yes_no_na_scores,  # Include raw yes/no/na for reference
        "metadata": {
            "model_used": OPENAI_MODEL,
            "transcript_length": len(transcript),
            "num_segments": len(transcript_data.get("speaker_segments", []))
        }
    }
