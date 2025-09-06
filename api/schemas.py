from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel, Field, model_validator


class RubricCriterion(BaseModel):
	id: str = Field(..., description="Stable identifier for the criterion")
	name: str
	description: str
	max_points: int = Field(..., ge=0)


class Rubric(BaseModel):
	title: str
	total_points: int = Field(..., ge=1)
	criteria: List[RubricCriterion]

	@model_validator(mode="after")
	def _validate_points(self) -> "Rubric":
		if sum(c.max_points for c in self.criteria) != self.total_points:
			raise ValueError("Sum of criteria.max_points must equal total_points")
		return self


class CriterionScore(BaseModel):
	id: str
	name: str
	description: str
	max_points: int
	points_awarded: int = 0
	rationale: str = ""


class EvaluationResult(BaseModel):
	rubric_title: str
	total_points: int
	total_score: int
	criteria: List[CriterionScore]
	metadata: Dict[str, str] = Field(default_factory=dict)
	passed: bool = False
