from __future__ import annotations

import json
import logging
from typing import Dict, List

from .schemas import Rubric

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
	"You are a precise call evaluator. Score sales/support calls strictly against the provided rubric. "
	"Be consistent and objective in your scoring. "
	"Only return valid JSON following the exact response schema. "
	"For each criterion, set points_awarded to one of: 'bad', 'neutral', or 'good' based on transcript evidence. "
	"The system will map these to numeric points as: bad=0, neutral=int(max_points/2), good=max_points. "
	"Select 'good' when the criterion is clearly met with explicit evidence; select 'neutral' when partially met; otherwise 'bad'."
)


def build_user_prompt(transcript: str, rubric: Rubric) -> str:
	criteria_lines: List[str] = []
	for c in rubric.criteria:
		criteria_lines.append(
			f"- id: {c.id}\n  name: {c.name}\n  max_points: {c.max_points}\n  description: {c.description}"
		)

	return (
		"Evaluate the following transcript according to the rubric.\n\n"
		f"Rubric Title: {rubric.title}\n"
		f"Total Points: {rubric.total_points}\n"
		"Scoring Guidelines:\n"
		"- For each criterion, set points_awarded to 'bad' | 'neutral' | 'good'\n"
		"  - bad: insufficient or missing evidence (maps to 0)\n"
		"  - neutral: partially addressed (maps to int(max_points/2))\n"
		"  - good: fully addressed with clear evidence (maps to max_points)\n"
		"- Be consistent and objective; if evidence is unclear, choose 'bad'\n"
		"- Provide a concise rationale with specific quotes or references from the transcript\n\n"
		"Criteria:\n" + "\n".join(criteria_lines) +
		"\n\nTranscript:\n" + transcript +
		"\n\nReturn ONLY valid JSON with this exact schema:\n"
		"{\n"
		'  "rubric_title": "string",\n'
		'  "total_points": number,\n'
		'  "total_score": number (sum after mapping each points_awarded),\n'
		'  "criteria": [\n'
		'    {\n'
		'      "id": "string",\n'
		'      "name": "string",\n'
		'      "description": "string",\n'
		'      "max_points": number,\n'
		'      "points_awarded": "bad" | "neutral" | "good",\n'
		'      "rationale": "string"\n'
		'    }\n'
		'  ],\n'
		'  "metadata": {},\n'
		'  "passed": boolean\n'
		"}"
	)


def try_load_json(text: str) -> Dict:
	logger.info("Attempting to parse JSON response")
	try:
		return json.loads(text)
	except Exception as e:
		logger.warning(f"Initial JSON parsing failed: {str(e)}")
		# Attempt to repair common JSON issues (code fences, stray text)
		start = text.find("{")
		end = text.rfind("}")
		if start != -1 and end != -1 and end > start:
			candidate = text[start : end + 1]
			logger.info("Attempting to extract JSON from text boundaries")
			try:
				result = json.loads(candidate)
				logger.info("Successfully repaired and parsed JSON")
				return result
			except Exception as repair_error:
				logger.error(f"JSON repair attempt failed: {str(repair_error)}")
				pass
		logger.error("All JSON parsing attempts failed")
		raise
