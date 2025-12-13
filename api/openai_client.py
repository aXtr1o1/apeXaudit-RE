import os
import logging
from typing import Optional

from openai import OpenAI
from dotenv import load_dotenv

load_dotenv(override=True)

logger = logging.getLogger(__name__)


class OpenAIError(Exception):
	pass


class OpenAIClient:
	def __init__(
		self,
		*,
		model: str = "gpt-4o-mini",
		api_key: Optional[str] = None,
		max_tokens: int = 4000,
		temperature: float = 0.0,
	) -> None:
		self.model = model
		self.max_tokens = max_tokens
		self.temperature = temperature
		logger.info(f"Initializing OpenAI client with model: {model}")
		self.client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
		if self.client.api_key is None:
			error_msg = "OPENAI_API_KEY not set"
			logger.error(error_msg)
			raise OpenAIError(error_msg)

	def generate(self, *, system: str, user: str) -> str:
		messages = [
			{"role": "system", "content": system},
			{"role": "user", "content": user},
		]
		logger.info(f"Sending request to OpenAI model: {self.model}")
		try:
			resp = self.client.chat.completions.create(
				model=self.model,
				messages=messages,
				max_tokens=self.max_tokens,
				temperature=self.temperature,
			)
			logger.info("Successfully received response from OpenAI")
			return resp.choices[0].message.content or ""
		except Exception as e:
			logger.error(f"OpenAI API call failed: {str(e)}")
			raise OpenAIError(f"OpenAI API call failed: {str(e)}") from e
