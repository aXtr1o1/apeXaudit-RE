"""
Configuration settings for the API.
"""

import os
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

# Soniox API configuration (kept for legacy compatibility with transcription_stream.py)
SONIOX_API_KEY = os.getenv("SONIOX_API_KEY")
SONIOX_API_BASE_URL = os.getenv("SONIOX_API_BASE_URL", "https://api.soniox.com")
SONIOX_MODEL_ID = os.getenv("SONIOX_MODEL_ID", "stt-async-v3")
SONIOX_WS_URL = os.getenv("SONIOX_WS_URL", "wss://stt-rt.soniox.com/transcribe-websocket")
SONIOX_RT_MODEL = os.getenv("SONIOX_RT_MODEL", "stt-rt-v3")

# Azure OpenAI API configuration
AZURE_KEY = os.getenv("AZURE_KEY")
AZURE_ENDPOINT = os.getenv("AZURE_ENDPOINT", "https://demo-kyc.openai.azure.com/openai/v1")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")  # Default to gpt-4o-mini for cost efficiency

# For backward compatibility, also check OPENAI_API_KEY
OPENAI_API_KEY = AZURE_KEY or os.getenv("OPENAI_API_KEY")
