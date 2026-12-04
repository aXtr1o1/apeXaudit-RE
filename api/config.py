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

OPENAI_MODEL = os.getenv("OPENAI_MODEL")  # Default to gpt-4o-mini for cost efficiency

# For backward compatibility, also check OPENAI_API_KEY
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
