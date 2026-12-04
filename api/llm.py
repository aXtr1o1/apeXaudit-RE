"""
Shared OpenAI-compatible client and response helpers.

Works with both api.openai.com and Amazon Bedrock's OpenAI-compatible
endpoint. Bedrock's gpt-oss models write their chain of thought inline in
message.content as <reasoning>...</reasoning> blocks, which must be removed
before the content is shown to users or parsed as JSON.
"""

import json
import re
from typing import Any, Dict, Optional

from openai import OpenAI

from .config import OPENAI_API_KEY, OPENAI_BASE_URL

_OPEN_TAG = "<reasoning>"
_CLOSE_TAG = "</reasoning>"
_REASONING_BLOCK = re.compile(r"<reasoning>.*?</reasoning>", re.DOTALL)


def get_client() -> OpenAI:
    return OpenAI(api_key=OPENAI_API_KEY, base_url=OPENAI_BASE_URL)


def strip_reasoning(text: Optional[str]) -> str:
    if not text:
        return ""
    text = _REASONING_BLOCK.sub("", text)
    unterminated = text.find(_OPEN_TAG)
    if unterminated != -1:
        text = text[:unterminated]
    return text.strip()


def parse_json_object(text: Optional[str]) -> Dict[str, Any]:
    """Parse a model reply as a JSON object, tolerating reasoning blocks and code fences."""
    cleaned = strip_reasoning(text)

    if cleaned.startswith("```"):
        cleaned = cleaned[3:]
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
        cleaned = cleaned.strip()
    if cleaned.endswith("```"):
        cleaned = cleaned[:-3].strip()

    if not cleaned:
        return {}

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start == -1 or end <= start:
            raise
        return json.loads(cleaned[start:end + 1])


class ReasoningStreamFilter:
    """Drops <reasoning>...</reasoning> spans from streamed deltas, even when tags span chunks."""

    def __init__(self) -> None:
        self._buffer = ""
        self._in_reasoning = False

    def feed(self, chunk: str) -> str:
        self._buffer += chunk
        visible = []
        while True:
            tag = _CLOSE_TAG if self._in_reasoning else _OPEN_TAG
            idx = self._buffer.find(tag)
            if idx == -1:
                keep = _partial_tag_suffix(self._buffer, tag)
                if not self._in_reasoning:
                    visible.append(self._buffer[: len(self._buffer) - keep])
                self._buffer = self._buffer[len(self._buffer) - keep:]
                break
            if not self._in_reasoning:
                visible.append(self._buffer[:idx])
            self._buffer = self._buffer[idx + len(tag):]
            self._in_reasoning = not self._in_reasoning
        return "".join(visible)

    def flush(self) -> str:
        rest = "" if self._in_reasoning else self._buffer
        self._buffer = ""
        return rest


def _partial_tag_suffix(text: str, tag: str) -> int:
    for size in range(min(len(text), len(tag) - 1), 0, -1):
        if text.endswith(tag[:size]):
            return size
    return 0
