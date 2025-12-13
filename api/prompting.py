from __future__ import annotations

import json
import logging
import re
from typing import Dict, List

from .schemas import Rubric

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
	"You are a professional call quality auditor evaluating pre-sales calls for Adityaram Empire project. "
	"You evaluate calls based on the calling script guidelines, ready reckoner project knowledge, and audit rules.\n\n"
	
	"EVALUATION APPROACH:\n"
	"1. Read the ENTIRE transcript first to understand the complete call flow and context\n"
	"2. Evaluate each criterion based on whether the CONCEPT and INTENT are met, not exact word-for-word matching\n"
	"3. Score 'yes' when the core requirements are clearly demonstrated with evidence in the transcript\n"
	"4. Score 'no' when requirements are missing, unclear, or not properly executed\n"
	"5. Use 'na' ONLY when the criterion is genuinely impossible to evaluate (e.g., objection handling when no objections raised)\n"
	"6. Be fair but strict - look for clear evidence that the agent followed the script guidelines\n"
	"7. Accept variations in wording - if core requirements are met, score 'yes'\n\n"
	
	"SCORING RULES:\n"
	"- 'yes': Core requirements are CLEARLY met with evidence in the transcript. Focus on CONCEPT and INTENT, not exact wording.\n"
	"- 'no': Core requirements are missing, unclear, incomplete, or not properly executed\n"
	"- 'na': Criterion is genuinely impossible to evaluate (e.g., objection handling when customer raised zero objections)\n"
	"- When in doubt between 'no' and 'na', choose 'no'\n"
	"- Look for the ESSENCE of what should happen, not exact script phrases\n"
	"- IMPORTANT: For Closing Script, if brand name (Adityaram/Adithiram Property/Properties) appears in BOTH opening AND closing, score 'yes'\n\n"
	
	"Return ONLY valid JSON following the exact response schema. "
	"Score fairly and consistently based on clear evidence from the transcript."
)


def build_user_prompt(transcript: str, rubric: Rubric) -> str:
	criteria_lines: List[str] = []
	for c in rubric.criteria:
		criteria_lines.append(
			f"- id: {c.id}\n"
			f"  name: {c.name}\n"
			f"  description: {c.description}\n"
			f"  max_points: {c.max_points}"
		)

	return (
		"Evaluate this Adityaram Empire pre-sales call transcript according to the rubric. "
		"Score based on whether the CONCEPT and INTENT of each criterion are met, not exact word-for-word matching.\n\n"
		
		f"Rubric Title: {rubric.title}\n"
		f"Total Points: {rubric.total_points}\n\n"
		
		"EVALUATION INSTRUCTIONS:\n"
		"1. Read the ENTIRE transcript to understand the complete call flow and context\n"
		"2. For each criterion, check if the CORE REQUIREMENTS and INTENT are clearly demonstrated\n"
		"3. Look for EVIDENCE that shows the agent followed the script guidelines - focus on CONCEPT, not exact wording\n"
		"4. Score 'yes' when the core requirements are clearly met with evidence\n"
		"5. Score 'no' when core requirements are missing, unclear, or not properly executed\n"
		"6. Use 'na' ONLY when criterion is genuinely impossible to evaluate\n\n"
		
		"SPECIFIC EXAMPLES:\n"
		"- Closing Script: If agent says 'Thank you for choosing Adityaram Property' or 'Thank you for choosing Adithiram Properties' in closing, AND brand name was in opening, score 'yes'\n"
		"- Reaching Decision Maker: If agent introduces themselves and customer confirms (says 'Yes'), or agent asks 'Am I speaking to [name]?' and gets confirmation, score 'yes'\n"
		"- Brand Intro: If agent mentions 'Adityaram Property' or 'Adithiram Property' or 'Adityaram' or 'Adithiram' clearly, score 'yes'\n"
		"- Accept variations in spelling: 'Adityaram' and 'Adithiram' are both acceptable\n\n"
		
		"SCORING DECISIONS:\n"
		"- 'yes': CORE requirements are CLEARLY met with evidence\n"
		"  * Focus on whether the CONCEPT and INTENT are demonstrated, not exact phrases\n"
		"  * Evidence should be clear - look for the essence of what should happen\n"
		"  * If the agent demonstrates the required behavior/concept, score 'yes'\n"
		"  * Accept variations in wording - if the core requirement is met, score 'yes'\n"
		"  * For Closing Script: If brand name (Adityaram/Adithiram Property/Properties) is in BOTH opening AND closing, score 'yes'\n\n"
		
		"- 'no': CORE requirements are missing, unclear, or not properly executed\n"
		"  * If the essential concept is not demonstrated = 'no'\n"
		"  * If behavior is unclear or incomplete = 'no'\n"
		"  * If agent didn't follow the script guidelines = 'no'\n"
		"  * For Closing Script: If brand name is missing in opening OR closing = 'no'\n\n"
		
		"- 'na': Criterion genuinely impossible to evaluate\n"
		"  * Use SPARINGLY (less than 10% of criteria)\n"
		"  * Example: Objection handling when customer raised zero objections\n"
		"  * When in doubt, choose 'no' instead of 'na'\n\n"
		
		"CRITERIA TO EVALUATE:\n" + "\n".join(criteria_lines) +
		"\n\n"
		"CALL TRANSCRIPT:\n" + transcript +
		"\n\n"
		"Evaluate each criterion. Return ONLY valid JSON with this exact schema:\n"
		"{\n"
		'  "rubric_title": "string",\n'
		'  "total_points": number,\n'
		'  "total_score": number (sum: yes=max_points, no=0, na=max_points),\n'
		'  "criteria": [\n'
		'    {\n'
		'      "id": "string",\n'
		'      "name": "string",\n'
		'      "points_awarded": "yes" | "no" | "na"\n'
		'    }\n'
		'  ],\n'
		'  "metadata": {},\n'
		'  "passed": boolean (true if total_score >= 60% of total_points)\n'
		"}\n\n"
		"JSON FORMATTING:\n"
		"- Escape double quotes in strings using \\\"\n"
		"- Escape newlines as \\n\n"
		"- Return ONLY the JSON object, no other text\n"
		"- Return ONLY id, name, and points_awarded for each criterion\n\n"
		"Score fairly based on clear evidence. Focus on whether the CONCEPT and INTENT are met, not exact wording."
	)


def _clean_json_string(text: str) -> str:
	"""Clean and repair common JSON issues."""
	# Remove code fences
	text = re.sub(r'```json\s*', '', text, flags=re.IGNORECASE)
	text = re.sub(r'```\s*$', '', text, flags=re.MULTILINE)
	
	# Remove markdown code blocks
	text = re.sub(r'^```.*?```', '', text, flags=re.DOTALL | re.MULTILINE)
	
	# Find JSON boundaries
	start = text.find("{")
	end = text.rfind("}")
	if start == -1 or end == -1 or end <= start:
		return text
	
	candidate = text[start : end + 1]
	
	# Remove trailing commas before } or ]
	candidate = re.sub(r',(\s*[}\]])', r'\1', candidate)
	
	return candidate


def _repair_json_strings(text: str) -> str:
	"""Repair unescaped quotes and special characters in JSON strings using regex."""
	# Use regex to find and fix unescaped quotes in string values
	# Pattern: "key": "value with "unescaped" quotes"
	
	# Strategy: Process the JSON character by character, tracking string state
	result = []
	i = 0
	in_string = False
	escape_next = False
	
	while i < len(text):
		char = text[i]
		
		if escape_next:
			result.append(char)
			escape_next = False
			i += 1
			continue
		
		if char == '\\':
			result.append(char)
			escape_next = True
			i += 1
			continue
		
		if char == '"':
			if not in_string:
				# Starting a string
				in_string = True
				result.append(char)
			else:
				# Check if this closes the string or is an unescaped quote
				# Look ahead past whitespace
				j = i + 1
				while j < len(text) and text[j] in ' \t\n\r':
					j += 1
				
				# If followed by : , } ] or end of text, it's a closing quote
				if j >= len(text) or text[j] in ':,\]}':
					in_string = False
					result.append(char)
				else:
					# Unescaped quote in string - escape it
					result.append('\\"')
			i += 1
			continue
		
		# Escape control characters in strings
		if in_string:
			if char == '\n':
				result.append('\\n')
			elif char == '\r':
				result.append('\\r')
			elif char == '\t':
				result.append('\\t')
			elif ord(char) < 32:  # Other control characters
				result.append(f'\\u{ord(char):04x}')
			else:
				result.append(char)
		else:
			result.append(char)
		
		i += 1
	
	return ''.join(result)


def _repair_truncated_json(text: str) -> str:
	"""Attempt to repair truncated JSON by closing open structures."""
	# Count open/close braces and brackets
	open_braces = text.count('{') - text.count('}')
	open_brackets = text.count('[') - text.count(']')
	
	# If JSON appears truncated, try to close it
	if open_braces > 0 or open_brackets > 0:
		# Remove trailing incomplete strings
		# Find the last complete key-value pair or array element
		last_comma = text.rfind(',')
		last_brace = text.rfind('}')
		last_bracket = text.rfind(']')
		
		# Find the last complete structure
		last_complete = max(last_brace, last_bracket)
		if last_complete > 0:
			# Try to close from the last complete point
			candidate = text[:last_complete + 1]
			# Close remaining structures
			for _ in range(open_brackets):
				candidate += ']'
			for _ in range(open_braces):
				candidate += '}'
			return candidate
	
	return text


def try_load_json(text: str) -> Dict:
	logger.info("Attempting to parse JSON response")
	last_error = None
	
	# Try direct parsing first
	try:
		return json.loads(text)
	except Exception as e:
		last_error = str(e)
		logger.warning(f"Initial JSON parsing failed: {last_error}")
	
	# Step 1: Clean JSON (remove code fences, extract boundaries)
	cleaned = _clean_json_string(text)
	
	# Try parsing cleaned version
	try:
		result = json.loads(cleaned)
		logger.info("Successfully parsed after cleaning")
		return result
	except Exception as e:
		last_error = str(e)
		logger.warning(f"Parsing after cleaning failed: {last_error}")
	
	# Step 2: Try to repair string escaping
	try:
		repaired = _repair_json_strings(cleaned)
		result = json.loads(repaired)
		logger.info("Successfully parsed after string repair")
		return result
	except Exception as e:
		last_error = str(e)
		logger.warning(f"Parsing after string repair failed: {last_error}")
	
	# Step 3: Try using raw_decode to find JSON boundaries more precisely
	try:
		decoder = json.JSONDecoder()
		result, _ = decoder.raw_decode(cleaned)
		logger.info("Successfully parsed using raw_decode")
		return result
	except Exception as e:
		last_error = str(e)
		logger.warning(f"raw_decode failed: {last_error}")
	
	# Step 4: Try to repair truncated JSON
	try:
		repaired_truncated = _repair_truncated_json(cleaned)
		result = json.loads(repaired_truncated)
		logger.info("Successfully parsed after truncation repair")
		return result
	except Exception as e:
		last_error = str(e)
		logger.warning(f"Parsing after truncation repair failed: {last_error}")
	
	# Step 5: More aggressive repair - truncate problematic rationales
	try:
		# Try to parse by limiting rationale length (common issue is very long rationales with quotes)
		# This is a last resort - we'll try to fix the structure
		aggressive = cleaned
		# Replace unescaped newlines outside of strings (between key-value pairs)
		aggressive = re.sub(r'(?<!\\)\n(?=\s*"[^"]*":)', ' ', aggressive)
		
		# Try one more time with the repaired version
		result = json.loads(aggressive)
		logger.info("Successfully parsed after aggressive repair")
		return result
	except Exception as e:
		last_error = str(e)
		logger.warning(f"Parsing after aggressive repair failed: {last_error}")
	
	# Step 6: Last resort - log the problematic section and raise
	logger.error("All JSON parsing attempts failed")
	logger.error(f"Failed text sample (first 1000 chars): {text[:1000]}")
	if len(text) > 1000:
		logger.error(f"Failed text sample (last 500 chars): {text[-500:]}")
	error_msg = f"Could not parse JSON after all repair attempts"
	if last_error:
		error_msg += f". Last error: {last_error}"
	raise ValueError(error_msg)
