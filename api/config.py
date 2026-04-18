"""
Configuration settings for the API.
"""

import os
from pathlib import Path
from dotenv import load_dotenv
import logging
# Load environment variables
load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env", override=True)
logger = logging.getLogger(__name__)
# Soniox API configuration (used for transcription throughout the system)
# Set SONIOX_API_KEY in your environment or .env file.
SONIOX_API_KEY = os.getenv("SONIOX_API_KEY")
SUPABASE_URL: str = os.getenv("SUPABASE_URL", "")
SUPABASE_KEY: str = os.getenv("SUPABASE_SERVICE_KEY", "")

# Base URL for Soniox speech-to-text API.
SONIOX_API_BASE_URL = os.getenv("SONIOX_API_BASE_URL", "https://api.soniox.com")

# Default Soniox model to use for async STT.
# "stt-async-v3" is Soniox's current recommended async model family.
SONIOX_MODEL_ID = os.getenv("SONIOX_MODEL_ID", "stt-async-v3")

# Real-time streaming (WebSocket) Soniox endpoint and model.
# See: soniox.com/docs/stt/api-reference/websocket-api
SONIOX_WS_URL = os.getenv("SONIOX_WS_URL", "wss://stt-rt.soniox.com/transcribe-websocket")
SONIOX_RT_MODEL = os.getenv("SONIOX_RT_MODEL", "stt-rt-v3")

# Azure OpenAI API configuration
AZURE_KEY = os.getenv("AZURE_KEY")
AZURE_ENDPOINT = os.getenv("AZURE_ENDPOINT", "https://demo-kyc.openai.azure.com/openai/v1")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")  # Default to gpt-4o-mini for cost efficiency

# For backward compatibility, also check OPENAI_API_KEY
OPENAI_API_KEY = AZURE_KEY or os.getenv("OPENAI_API_KEY")
# ─────────────────────────────────────────────────────────────────────────────
# Config
# ─────────────────────────────────────────────────────────────────────────────

# "http"        → POST audio to REST endpoint
# "integration" → call integration.analyze_audio_emotions() directly
EMOTION_MODE: str = os.getenv("EMOTION_MODE", "http")

EMOTION_ENDPOINT_URL: str = os.getenv(
    "EMOTION_ENDPOINT_URL", "http://localhost:8001/analyze-emotion"
)

OPENAI_API_KEY: str  = os.getenv("AZURE_KEY") or os.getenv("OPENAI_API_KEY", "")
OPENAI_BASE_URL: str = os.getenv("AZURE_ENDPOINT", "https://api.openai.com/v1")
OPENAI_MODEL: str    = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
