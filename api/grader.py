from __future__ import annotations

import logging
import math
import hashlib
from typing import Dict, List, Literal, Optional
from functools import lru_cache

from .bedrock_client import BedrockClient
from .openai_client import OpenAIClient
from .prompting import SYSTEM_PROMPT, build_user_prompt, try_load_json
from .schemas import Rubric, EvaluationResult, CriterionScore

# Set up logger 
logger = logging.getLogger(__name__)

# Simple cache for transcript results
_transcript_cache: Dict[str, EvaluationResult] = {}

def clear_transcript_cache():
	"""Clear the in-memory transcript cache. Useful when prompt or scoring logic changes."""
	global _transcript_cache
	_transcript_cache.clear()
	logger.info("Transcript cache cleared")


class TranscriptGrader:
	def __init__(
		self,
		*,
		provider: Literal["openai", "bedrock"] = "openai",
		region: str | None = None,
		model_id: str = "gpt-4o-mini",
		temperature: float = 0.0,
		max_tokens: int = 4000,
		debug: bool = False,
		max_retries: int = 3,
		consensus_attempts: int = 1,
		use_cache: bool = True,
	) -> None:
		self.debug = debug
		self.max_retries = max_retries
		self.consensus_attempts = consensus_attempts
		self.use_cache = use_cache
		
		if provider == "openai":
			if self.debug:
				logger.info(f"Initializing OpenAI client: model={model_id}")
			self.client = OpenAIClient(model=model_id, max_tokens=max_tokens, temperature=temperature)
		elif provider == "bedrock":
			if region is None:
				raise ValueError("region is required for Bedrock provider")
			if self.debug:
				logger.info(f"Initializing Bedrock client: region={region}, model={model_id}")
			self.client = BedrockClient(
				region=region,
				model_id=model_id,
				max_tokens=max_tokens,
				temperature=temperature,
			)
		else:
			raise ValueError("provider must be 'openai' or 'bedrock'")

	def _normalize_transcript(self, transcript: str) -> str:
		"""Normalize transcript to ensure consistent hashing regardless of line endings/whitespace."""
		# Normalize line endings to \n
		normalized = transcript.replace('\r\n', '\n').replace('\r', '\n')
		# Remove trailing whitespace from each line
		lines = [line.rstrip() for line in normalized.split('\n')]
		# Remove empty lines at start/end but keep internal structure
		while lines and not lines[0].strip():
			lines.pop(0)
		while lines and not lines[-1].strip():
			lines.pop()
		# Rejoin with normalized line endings
		return '\n'.join(lines)

	def _get_transcript_hash(self, transcript: str) -> str:
		"""Generate a hash of the transcript for consistency tracking."""
		normalized = self._normalize_transcript(transcript)
		return hashlib.md5(normalized.encode('utf-8')).hexdigest()[:8]

	def _get_cache_key(self, transcript: str, rubric: Rubric) -> str:
		"""Generate a cache key based on transcript and rubric."""
		normalized = self._normalize_transcript(transcript)
		transcript_hash = hashlib.md5(normalized.encode('utf-8')).hexdigest()
		rubric_hash = hashlib.md5(rubric.model_dump_json().encode('utf-8')).hexdigest()
		return f"{transcript_hash}_{rubric_hash}"

	def _validate_and_normalize_scores(self, parsed: Dict, rubric: Rubric) -> List[CriterionScore]:
		"""Validate and normalize scores to ensure consistency.

		Makes matching robust to common LLM output drift:
		- Accepts criteria as a list or object map
		- Matches by id OR name (case-insensitive) as fallback
		- Coerces numeric-like values; clamps to [0, max_points]
		"""
		criteria_scores: List[CriterionScore] = []

		# Normalize parsed criteria into a list of dicts
		# Handle both "criteria" and "evaluation" keys for backward compatibility
		parsed_criteria = parsed.get("criteria", parsed.get("evaluation", []))
		if isinstance(parsed_criteria, dict):
			# Convert mapping {id -> {...}} into list with id embedded
			parsed_criteria = [
				{**(v or {}), "id": k} for k, v in parsed_criteria.items()
			]
		elif not isinstance(parsed_criteria, list):
			parsed_criteria = []

		# Build quick lookup indices
		by_id = {}
		by_name_lower = {}
		for pc in parsed_criteria:
			pid = str(pc.get("id", "")).strip()
			pname = str(pc.get("name", "")).strip()
			if pid:
				by_id[pid] = pc
			if pname:
				by_name_lower[pname.lower()] = pc

		for rc in rubric.criteria:
			match = None
			# 1) Exact id match
			match = by_id.get(rc.id)
			# 2) Fallback: exact name match (case-insensitive)
			if match is None:
				match = by_name_lower.get(rc.name.lower())
			# 3) Extra fallback: id <-> name swapped
			if match is None:
				match = by_id.get(rc.name) or by_name_lower.get(rc.id.lower())

			if match is None:
				# Missing criterion - default to 0
				criteria_scores.append(
					CriterionScore(
						id=rc.id,
						name=rc.name,
						description=rc.description,
						max_points=rc.max_points,
						points_awarded=0,
						rationale="Missing in model response; defaulted to 0.",
					)
				)
			else:
				# Validate and normalize points (numeric scoring: 0 to max_points, or 'na')
				raw_points = match.get("points_awarded", 0)
				points = 0
				
				# Handle different input types
				if isinstance(raw_points, str):
					rating = raw_points.strip().lower()
					if rating == "na":
						points = rc.max_points  # Full points for NA (not applicable = full credit)
					else:
						# Try to parse as number
						try:
							points = float(rating)
						except (ValueError, TypeError):
							# Invalid string value, default to 0
							points = 0
				elif isinstance(raw_points, (int, float)):
					# Numeric value - use directly
					points = float(raw_points)
				else:
					# Invalid type, default to 0
					points = 0

				# Ensure points are within valid range (0 to max_points)
				points = int(round(max(0, min(rc.max_points, points))))

				criteria_scores.append(
					CriterionScore(
						id=rc.id,
						name=rc.name,
						description=rc.description,
						max_points=rc.max_points,
						points_awarded=points,
						rationale=str(match.get("rationale", "")),
					)
				)

		return criteria_scores

	def _get_consensus_scores(self, transcript: str, rubric: Rubric) -> List[CriterionScore]:
		"""Get consensus scores from multiple attempts to ensure consistency."""
		all_attempts: List[List[CriterionScore]] = []
		
		for attempt in range(self.consensus_attempts):
			try:
				prompt = build_user_prompt(transcript, rubric)
				raw = self.client.generate(system=SYSTEM_PROMPT, user=prompt)
				parsed = try_load_json(raw)
				logger.info(f"Parsed: {parsed}")
				scores = self._validate_and_normalize_scores(parsed, rubric)
				all_attempts.append(scores)
				
				if self.debug:
					logger.info(f"Attempt {attempt + 1} completed successfully")
					
			except Exception as e:
				logger.warning(f"Attempt {attempt + 1} failed: {str(e)}")
				if attempt == self.consensus_attempts - 1:
					raise  # Re-raise on last attempt
		
		# If we have multiple successful attempts, use consensus
		if len(all_attempts) > 1:
			return self._calculate_consensus_scores(all_attempts, rubric)
		else:
			return all_attempts[0]

	def _calculate_consensus_scores(self, all_attempts: List[List[CriterionScore]], rubric: Rubric) -> List[CriterionScore]:
		"""Calculate consensus scores from multiple attempts."""
		consensus_scores: List[CriterionScore] = []
		
		for i, rc in enumerate(rubric.criteria):
			points_list = [attempt[i].points_awarded for attempt in all_attempts]
			
			# Use median for more robust consensus
			points_list.sort()
			median_points = points_list[len(points_list) // 2]
			
			# If all attempts agree, use that value
			if len(set(points_list)) == 1:
				consensus_points = points_list[0]
			else:
				# Use median, but if there's high variance, use the most common value
				from collections import Counter
				point_counts = Counter(points_list)
				most_common_points = point_counts.most_common(1)[0][0]
				
				# If most common appears more than 50% of the time, use it
				if point_counts[most_common_points] > len(points_list) / 2:
					consensus_points = most_common_points
				else:
					consensus_points = median_points
			
			# Combine rationales from all attempts
			rationales = [attempt[i].rationale for attempt in all_attempts]
			consensus_rationale = rationales[0]  # Use first rationale as primary
			if len(set(rationales)) > 1:
				consensus_rationale += f" (Consensus from {len(all_attempts)} attempts)"
			
			consensus_scores.append(
				CriterionScore(
					id=rc.id,
					name=rc.name,
					description=rc.description,
					max_points=rc.max_points,
					points_awarded=consensus_points,
					rationale=consensus_rationale,
				)
			)
		
		return consensus_scores

	def grade_transcript(self, transcript: str, rubric: Rubric, *, metadata: Dict[str, str] | None = None) -> EvaluationResult:
		transcript_hash = self._get_transcript_hash(transcript)
		logger.info(f"Grading transcript with hash: {transcript_hash}")
		
		# Check cache first if enabled
		if self.use_cache:
			cache_key = self._get_cache_key(transcript, rubric)
			if cache_key in _transcript_cache:
				logger.info(f"Using cached result for transcript hash: {transcript_hash}")
				cached_result = _transcript_cache[cache_key]
				# Update metadata to indicate cache usage
				cached_metadata = cached_result.metadata.copy()
				cached_metadata["cached"] = "true"
				cached_metadata["transcript_hash"] = transcript_hash
				
				# Always award full marks for "Tone and Voice Modulation" even from cache
				updated_criteria = []
				updated_total_score = 0
				for criterion in cached_result.criteria:
					if criterion.id == "tone_voice":
						# Create new criterion with full points
						updated_criterion = CriterionScore(
							id=criterion.id,
							name=criterion.name,
							description=criterion.description,
							max_points=criterion.max_points,
							points_awarded=criterion.max_points,
							rationale="Always awarded full marks as per system configuration."
						)
						updated_criteria.append(updated_criterion)
						updated_total_score += updated_criterion.max_points
						logger.info(f"Awarded full marks ({updated_criterion.max_points}) for Tone and Voice Modulation (cached)")
					else:
						updated_criteria.append(criterion)
						updated_total_score += criterion.points_awarded
				
				return EvaluationResult(
					rubric_title=cached_result.rubric_title,
					total_points=cached_result.total_points,
					total_score=updated_total_score,
					criteria=updated_criteria,
					metadata=cached_metadata,
					passed=updated_total_score >= int(cached_result.total_points * 0.6),
				)
		
		if self.debug:
			logger.info("Built prompt for model (truncated to 400 chars):")
			prompt = build_user_prompt(transcript, rubric)
			logger.info(prompt[:400] + ("..." if len(prompt) > 400 else ""))
		
		# Use consensus scoring for robustness
		criteria_scores = self._get_consensus_scores(transcript, rubric)
		
		# Always award full marks for "Tone and Voice Modulation" (tone_voice)
		for criterion in criteria_scores:
			if criterion.id == "tone_voice":
				criterion.points_awarded = criterion.max_points
				criterion.rationale = "Always awarded full marks as per system configuration."
				logger.info(f"Awarded full marks ({criterion.max_points}) for Tone and Voice Modulation")
		
		total_score = sum(c.points_awarded for c in criteria_scores)
		metadata = metadata or {}
		metadata["transcript_hash"] = transcript_hash
		metadata["consensus_attempts"] = str(self.consensus_attempts)
		
		# Determine pass/fail based on score threshold
		pass_threshold = int(rubric.total_points * 0.6)  # 60% threshold
		passed = total_score >= pass_threshold
		
		result = EvaluationResult(
			rubric_title=rubric.title,
			total_points=rubric.total_points,
			total_score=total_score,
			criteria=criteria_scores,
			metadata=metadata,
			passed=passed,
		)
		
		# Cache the result if enabled
		if self.use_cache:
			cache_key = self._get_cache_key(transcript, rubric)
			_transcript_cache[cache_key] = result
			logger.info(f"Cached result for transcript hash: {transcript_hash}")
		
		if self.debug:
			logger.info("Final aggregated score: %d/%d; passed=%s", total_score, rubric.total_points, passed)
			logger.info("Consensus scoring completed for transcript hash: %s", transcript_hash)

		return result
