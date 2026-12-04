"""
Configuration settings for the API.
"""

import os
import re
from dotenv import load_dotenv

# Load environment variables
load_dotenv(override=True)

# Amazon Transcribe & S3 configuration
AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
S3_BUCKET = os.getenv("S3_BUCKET", "axpxauditaudiofiles")
TRANSCRIBE_LANGUAGE_CODE = os.getenv("TRANSCRIBE_LANGUAGE_CODE", "").strip()
TRANSCRIBE_LANGUAGE_OPTIONS = [
    lang.strip()
    for lang in os.getenv("TRANSCRIBE_LANGUAGE_OPTIONS", "en-IN,ta-IN").split(",")
    if lang.strip()
]
TRANSCRIBE_MAX_SPEAKERS = int(os.getenv("TRANSCRIBE_MAX_SPEAKERS", "2"))


def _env(name: str):
    """Read an env var, tolerating whitespace/quotes that secret stores often add."""
    value = (os.getenv(name) or "").strip().strip('"').strip("'").strip()
    return value or None


# For backward compatibility, also check OPENAI_API_KEY
OPENAI_API_KEY = _env("OPENAI_API_KEY")

# Bedrock API keys (prefixed "ABSK") are rejected by api.openai.com, so they
# must be sent to Bedrock's OpenAI-compatible endpoint instead.
IS_BEDROCK_KEY = bool(OPENAI_API_KEY and OPENAI_API_KEY.startswith("ABSK"))
BEDROCK_REGION = _env("BEDROCK_REGION") or AWS_REGION

OPENAI_BASE_URL = _env("OPENAI_BASE_URL") or _env("AZURE_ENDPOINT")
if IS_BEDROCK_KEY and (not OPENAI_BASE_URL or "api.openai.com" in OPENAI_BASE_URL):
    OPENAI_BASE_URL = f"https://bedrock-runtime.{BEDROCK_REGION}.amazonaws.com/openai/v1"
OPENAI_BASE_URL = (OPENAI_BASE_URL or "https://api.openai.com/v1").rstrip("/")
if OPENAI_BASE_URL.endswith("/chat/completions"):
    OPENAI_BASE_URL = OPENAI_BASE_URL[: -len("/chat/completions")]
if OPENAI_BASE_URL.startswith("https://bedrock-runtime.") and OPENAI_BASE_URL.endswith(".amazonaws.com"):
    OPENAI_BASE_URL += "/openai/v1"

IS_BEDROCK_RUNTIME = "bedrock-runtime." in OPENAI_BASE_URL

OPENAI_MODEL = _env("OPENAI_MODEL") or ("openai.gpt-oss-20b-1:0" if IS_BEDROCK_KEY else "gpt-4o-mini")
# bedrock-runtime only accepts versioned gpt-oss IDs; the bare ones are bedrock-mantle IDs.
if IS_BEDROCK_RUNTIME and re.fullmatch(r"openai\.gpt-oss-(20b|120b)", OPENAI_MODEL):
    OPENAI_MODEL = f"{OPENAI_MODEL}-1:0"
