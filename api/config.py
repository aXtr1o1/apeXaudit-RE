from pathlib import Path
from dataclasses import dataclass


@dataclass(frozen=True)
class AppConfig:
	# Defaults: OpenAI provider
	provider: str = "openai"  # or "bedrock"
	model_id: str = "gpt-4o-mini"
	region: str | None = None  # required for bedrock
	temperature: float = 0.0
	max_tokens: int = 2000
	consensus_attempts: int = 1
	rubric_path: Path = Path("api/gsquare_pointing.yaml")
	transcripts_dir: Path = Path("fuel-docs")
	output_dir: Path = Path("grading-output")
	ser_model_path: Path | None = Path("api/ser_model.h5")


def get_default_config() -> AppConfig:
	return AppConfig()
