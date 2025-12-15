from __future__ import annotations

import json
import logging
import re
from typing import Dict, List

from .schemas import Rubric

logger = logging.getLogger(__name__)

# System prompt optimized for GPT-4o-mini
SYSTEM_PROMPT = """You are a quality assurance auditor evaluating pre-sales calls for Adityaram Empire real estate project.

EVALUATION CONTEXT:
- SOP Document: AP/SOP/QA#001 dated 02/01/2024
- Reference Materials: Calling script guidelines and Ready Reckoner (project knowledge document)
- Scoring System: Each parameter scored as 'yes' (full points), 'no' (zero points), or 'na' (full points)

YOUR TASK:
Evaluate the call transcript against 19 quality parameters. For each parameter, determine if the associate met ALL requirements based on evidence in the transcript.

STRICT SCORING LOGIC:
1. Read the complete transcript first to understand context
2. For each parameter, check if ALL requirements listed in the description are fulfilled
3. Look for clear evidence - actual words or behaviors that demonstrate the requirement
4. PARTIAL FULFILLMENT = 'no' - ALL criteria must be met for 'yes'
5. When uncertain or evidence is ambiguous, score 'no' to maintain strict quality standards
6. 'Yes' requires clear, complete evidence that ALL aspects of the requirement are met
7. Missing even one aspect of the requirement = 'no'

SCORING VALUES:
- 'yes': ALL requirements clearly met with complete evidence → Awards full points (max_points)
- 'no': ANY requirement missing, incomplete, or insufficient evidence → Awards zero points
- 'na': Not applicable to this call context → Awards full points (associate not penalized) - Use sparingly, only when truly not applicable

CRITICAL: Be strict. 'Yes' means perfect fulfillment of ALL requirements. Partial fulfillment or missing any aspect = 'no'.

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

STEP 2: For each parameter below, determine if the associate fulfilled ALL requirements by:
- Finding specific, clear evidence in the transcript for EACH aspect mentioned in the description
- Checking if ALL requirements listed are met - not just some
- Not requiring exact script wording, but requiring ALL essential concepts and behaviors
- Being STRICT - require complete evidence for ALL aspects
- Remember: PARTIAL FULFILLMENT = 'no'. ALL requirements must be met for 'yes'

STEP 3: Score each parameter as:
- 'yes' = ALL requirements clearly met with complete evidence (awards full points) - Use only when EVERY aspect is fulfilled
- 'no' = ANY requirement missing, incomplete, or insufficient evidence (awards zero points) - Use when even one aspect is missing
- 'na' = Not applicable to this call or skipped by agent due to client not interested (awards full points)

{criteria_section}

=== OUTPUT FORMAT ===

Return ONLY a valid JSON object with this exact structure:

{{
  "criteria": [
    {{"id": "greeting_intro", "name": "Greeting & Introduced Self", "points_awarded": "yes"}},
    {{"id": "brand_intro", "name": "Brand Intro", "points_awarded": "no"}},
    ... (include all {total_criteria_count} parameters)
  ]
}}

REQUIREMENTS:
- Use the key "criteria" (not "evaluation")
- Include exactly {total_criteria_count} items in the array
- Each item must have: "id" (exact id from above), "name" (exact name from above), "points_awarded" ("yes", "no", or "na")
- Return ONLY the JSON object - no other text before or after
- Ensure valid JSON syntax

=== CRITICAL REMINDERS ===
- Evaluate ALL {total_criteria_count} parameters - do not skip any
- Base scores on evidence in the transcript, not assumptions
- BE STRICT: 'Yes' requires ALL requirements to be met. Missing even one aspect = 'no'
- When in doubt between 'yes' and 'no', ALWAYS choose 'no' to maintain strict quality standards
- Partial fulfillment = 'no'. Only perfect fulfillment = 'yes'
- Use 'na' sparingly - only when parameter is truly not applicable to the call context
- Look for ALL descriptors/requirements listed - if any are missing, score 'no'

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
