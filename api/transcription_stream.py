
"""
Amazon Transcribe integration for the existing streaming API interface.

Uses the existing Amazon Transcribe + S3 batch implementation.
Preserves the frontend transcript_complete event structure.
"""

import logging
from pathlib import Path
from typing import Any, AsyncIterator, Dict

from .transcription import transcribe_audio

logger = logging.getLogger(__name__)


async def stream_transcribe_audio(
    audio_file_path: Path,
    merge_threshold: float = 0.5,
) -> AsyncIterator[Dict[str, Any]]:
    """
    Transcribe audio using Amazon Transcribe via S3.

    Yields the final transcript in the existing frontend event format.
    """

    if not audio_file_path.exists():
        raise ValueError(f"Audio file not found: {audio_file_path}")

    logger.info(
        "Starting Amazon Transcribe for: %s",
        audio_file_path.name,
    )

    try:
        result = await transcribe_audio(audio_file_path)

        yield {
            "event": "transcript_complete",
            "transcription": result["transcription"],
            "speaker_segments": result["speaker_segments"],
            "duration": result["duration"],
            "speaker_count": result["speaker_count"],
            "metadata": result["metadata"],
        }

    except Exception as e:
        logger.exception("Amazon Transcribe failed")
        raise ValueError(f"Transcription stream error: {e}") from e
