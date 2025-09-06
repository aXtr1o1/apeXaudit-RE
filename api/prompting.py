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
	"Use whole numbers for points_awarded. "
	"Be conservative in scoring - award points only when criteria are clearly met."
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
		"- Award points only when criteria are clearly demonstrated\n"
		"- Use whole numbers (0, 1, 2, etc.) for points_awarded\n"
		"- Be consistent and objective\n"
		"- If evidence is unclear or missing, award 0 points\n"
		"- Provide specific rationale based on transcript content\n\n"
		"Criteria:\n" + "\n".join(criteria_lines) +
		"\n\nTranscript:\n" + transcript +
		"\n\nReturn ONLY valid JSON with this exact schema:\n"
		"{\n"
		'  "rubric_title": "string",\n'
		'  "total_points": number,\n'
		'  "total_score": number (sum of all points_awarded),\n'
		'  "criteria": [\n'
		'    {\n'
		'      "id": "string",\n'
		'      "name": "string",\n'
		'      "description": "string",\n'
		'      "max_points": number,\n'
		'      "points_awarded": number (0 to max_points),\n'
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
