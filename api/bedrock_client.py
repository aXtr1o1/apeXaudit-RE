import json
import logging
from typing import Any, Dict

import boto3
from botocore.config import Config
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

logger = logging.getLogger(__name__)


class BedrockError(Exception):
	pass


class BedrockClient:
	def __init__(
		self,
		*,
		region: str,
		model_id: str = "anthropic.claude-3-5-sonnet-20240620",
		max_tokens: int = 2000,
		temperature: float = 0.0,
		timeout_seconds: int = 60,
	) -> None:
		self.region = region
		self.model_id = model_id
		self.max_tokens = max_tokens
		self.temperature = temperature
		logger.info(f"Initializing Bedrock client for region: {region}, model: {model_id}")
		self.client = boto3.client(
			"bedrock-runtime",
			region_name=region,
			config=Config(
				read_timeout=timeout_seconds,
				retries={"max_attempts": 3, "mode": "standard"},
			),
		)

	@retry(
		reraise=True,
		stop=stop_after_attempt(3),
		wait=wait_exponential(multiplier=0.5, min=1, max=6),
		retry=retry_if_exception_type(BedrockError),
	)
	def generate(self, *, system: str, user: str) -> str:
		if not self.model_id.startswith("anthropic."):
			error_msg = f"Model '{self.model_id}' not supported by this wrapper. Use an Anthropic Claude 3.5 model."
			logger.error(error_msg)
			raise BedrockError(error_msg)

		body: Dict[str, Any] = {
			"anthropic_version": "bedrock-2023-05-31",
			"max_tokens": self.max_tokens,
			"temperature": self.temperature,
			"messages": [
				{"role": "user", "content": [{"type": "text", "text": user}]}
			],
			"system": [{"type": "text", "text": system}],
		}

		logger.info(f"Sending request to Bedrock model: {self.model_id}")
		try:
			response = self.client.invoke_model(modelId=self.model_id, body=json.dumps(body))
			payload = json.loads(response["body"].read())
			logger.info("Successfully received response from Bedrock")
			return payload["content"][0]["text"]
		except Exception as e:  # noqa: BLE001
			msg = f"Bedrock API call failed: {e}"
			logger.error(msg)
			raise BedrockError(msg) from e
		
