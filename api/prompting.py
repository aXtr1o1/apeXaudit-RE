from __future__ import annotations

import json
import logging
import re
from typing import Dict, List

from .schemas import Rubric

logger = logging.getLogger(__name__)

# System prompt optimized for GPT-4o-mini
SYSTEM_PROMPT = """You are a strict quality assurance auditor evaluating pre-sales calls for Adityaram Empire real estate project.

EVALUATION CONTEXT:
- SOP Document: AP/SOP/QA#001 dated 02/01/2024
- Reference Materials: Calling script guidelines and Ready Reckoner (project knowledge document)
- Scoring System: Each parameter scored as a numeric value from 0 to max_points, or 'na' (full points)

YOUR TASK:
Evaluate the call transcript against 19 quality parameters INDEPENDENTLY. For EACH parameter, carefully assess fulfillment and award points based STRICTLY on evidence found in the transcript.

CRITICAL SCORING RULES:
1. Read the complete transcript first to understand context
2. For EACH parameter, evaluate it SEPARATELY - do not assume all parameters are met
3. Look for SPECIFIC EVIDENCE - actual words, phrases, or behaviors from the transcript
4. Award points STRICTLY based on evidence:
   - 0 = requirement not met or NO evidence found
   - max_points = requirement FULLY met with COMPLETE evidence
   - Partial scores = award ONLY if you find PARTIAL evidence (e.g., if 3 out of 4 aspects met, award ~75% of max_points)
5. DO NOT default to high scores - most calls will have mixed performance
6. BE CONSERVATIVE - when in doubt, award lower points
7. Each parameter must be evaluated independently - poor performance in one does not affect others

SCORING VALUES:
- Numeric score (0 to max_points): Award points STRICTLY based on evidence found
  - 0 = requirement not met or no evidence found in transcript
  - max_points = requirement FULLY met with COMPLETE evidence in transcript
  - Partial scores = award ONLY when you find PARTIAL evidence (e.g., if 50% of requirements met, award ~50% of max_points)
- 'na': Not applicable to this call context → Awards full points (associate not penalized) - Use VERY sparingly, only when truly not applicable

CRITICAL: 
- DO NOT give high scores by default
- DO NOT assume requirements are met without evidence
- EVALUATE EACH PARAMETER INDEPENDENTLY
- Most calls will have scores ranging from 40-80, not consistently 88
- Require CLEAR EVIDENCE from transcript for every point awarded

Return valid JSON only. No explanations outside the JSON structure."""


def build_user_prompt(transcript: str, rubric: Rubric) -> str:
	"""Build user prompt optimized for GPT-4o-mini following best practices."""
	
	# Build criteria list with clear structure
	criteria_section = "EVALUATION PARAMETERS (Evaluate all 19):\n\n"
	for idx, c in enumerate(rubric.criteria, 1):
		criteria_section += f"{idx}. {c.name} ({c.max_points} points)\n"
		criteria_section += f"   ID: {c.id}\n"
		criteria_section += f"   Requirement: {c.description}\n\n"
	
	total_criteria_count = len(rubric.criteria)

	logger.info(f"Total criteria count: {total_criteria_count}")
	logger.info(f"Criteria section: {criteria_section}")
	logger.info(f"Rubric title: {rubric.title}")
	logger.info(f"Rubric total points: {rubric.total_points}")
	logger.info(f"Rubric criteria: {rubric.criteria}")
	
	prompt = f"""Evaluate this pre-sales call transcript against the quality parameters below.

=== RUBRIC INFORMATION ===
Title: {rubric.title}
Total Points: {rubric.total_points}
Parameters to Evaluate: {total_criteria_count}

=== EVALUATION INSTRUCTIONS ===

STEP 1: Read the entire transcript from start to finish to understand the conversation flow and context.

STEP 2: For EACH parameter below, evaluate it INDEPENDENTLY by:
- Searching the transcript for SPECIFIC evidence of each requirement mentioned in the description
- Counting how many requirements are ACTUALLY met (all, some, or none) - DO NOT assume
- Looking for actual words, phrases, or behaviors from the transcript
- Being STRICT - if evidence is missing or unclear, award lower points
- Evaluating each parameter SEPARATELY - do not let one parameter's score influence others

STEP 3: Score each parameter STRICTLY based on evidence found:
- Numeric score (0 to max_points): Award points ONLY based on evidence found in transcript
  - 0 = requirement not met or NO evidence found in transcript
  - max_points = requirement FULLY met with COMPLETE evidence clearly visible in transcript
  - Partial scores = award ONLY when you find PARTIAL evidence (e.g., if 3 out of 4 aspects met, award ~75% of max_points)
- 'na' = Not applicable to this call or skipped by agent due to client not interested (awards full points) - Use VERY sparingly

IMPORTANT EXAMPLES:
- If max_points is 12 and you find evidence for 75% of requirements → award 9 points
- If max_points is 12 and you find evidence for 50% of requirements → award 6 points
- If max_points is 12 and you find NO evidence → award 0 points
- If max_points is 12 and you find evidence for ALL requirements → award 12 points

DO NOT default to high scores. Most parameters will have partial fulfillment, resulting in partial scores.

{criteria_section}

=== OUTPUT FORMAT ===

Return ONLY a valid JSON object with this exact structure:

{{
  "criteria": [
    {{"id": "greeting_intro", "name": "Greeting & Introduced Self", "points_awarded": 2}},
    {{"id": "brand_intro", "name": "Brand Intro", "points_awarded": 2}},
    {{"id": "effective_probing", "name": "Effective Probing", "points_awarded": 8}},
    ... (include all {total_criteria_count} parameters)
  ]
}}

Note: points_awarded can be a number (0 to max_points) or "na" (for not applicable).

SCORE DISTRIBUTION EXPECTATION:
- Your scores should show SIGNIFICANT VARIATION - not all parameters will score the same
- Some parameters MUST score 0 (no evidence found) - do not be afraid to give zeros
- Some parameters should score partial points (30-70% of max_points when partial evidence found)
- Some parameters should score full points (max_points when complete evidence found)
- DO NOT give similar scores to all parameters - this indicates you are not evaluating properly
- If you find yourself giving similar scores (like 8-10 for most parameters), you are being too lenient
- If total score is consistently around 88, you are defaulting to high scores - BE STRICTER
- Be STRICT: Require clear evidence for each point awarded
- A typical call should have a mix of: some 0s, some low scores (1-3), some medium scores (4-7), some high scores (8-10), and a few full scores

REQUIREMENTS:
- Use the key "criteria" (not "evaluation")
- Include exactly {total_criteria_count} items in the array
- Each item must have: "id" (exact id from above), "name" (exact name from above), "points_awarded" (numeric 0 to max_points, or "na")
- Return ONLY the JSON object - no other text before or after
- Ensure valid JSON syntax

=== CRITICAL REMINDERS ===
- Evaluate ALL {total_criteria_count} parameters INDEPENDENTLY - do not skip any
- Base scores STRICTLY on evidence found in the transcript, NOT assumptions
- DO NOT default to high scores - most calls will have mixed performance
- Award points conservatively: 0 = not met, max_points = fully met, partial = award points between 0 and max_points
- Be STRICT: If evidence is missing or unclear, award lower points
- Use 'na' VERY sparingly - only when parameter is truly not applicable to the call context
- Consider ALL aspects mentioned in the description when awarding points
- EXPECT VARIATION: Scores should vary significantly between parameters (some 0, some partial, some full)
- Most calls will score between 40-80 out of 100, NOT consistently 88
- Each parameter must be evaluated separately - poor performance in one area does not mean all areas are poor
- Require CLEAR EVIDENCE from transcript for every point awarded
- DO NOT give similar scores to all parameters - evaluate each one independently
- If you cannot find evidence for a requirement, award 0 points for that aspect
- Typical score distribution: Some parameters will score 0, some will score partial (30-70% of max), some will score full

=== TRANSCRIPT ===

{transcript}
"""
	
	return prompt


def _clean_json_string(text: str) -> str:
	"""Clean and repair common JSON issues."""
	# Remove code fences
	logger.info(f"Cleaning JSON string: {text}")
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
