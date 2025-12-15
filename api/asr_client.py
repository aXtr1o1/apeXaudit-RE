from __future__ import annotations

import mimetypes
import os
from pathlib import Path
from typing import Dict, List, Optional

import requests
from pydantic import BaseModel
from dotenv import load_dotenv

path = Path(__file__).resolve().parent.parent / "config.env"



load_dotenv(path)


class AudioEvent(BaseModel):
    type: str
    start: float
    end: float


class Segment(BaseModel):
    speaker_id: str
    start: float
    end: float
    text: str


class TranscribeResponse(BaseModel):
    status: str
    segments: List[Segment]
    language_code: str
    language_probability: float
    diarize: bool
    num_speakers: Optional[int]
    audio_events: Optional[List[AudioEvent]]
    exec_time: Optional[float] = None


class ASRClientError(Exception):
    pass


def _detect_mime(path: Path) -> str:
    mime_type, _ = mimetypes.guess_type(str(path))
    return mime_type or "application/octet-stream"


def transcribe_audio_file(audio_path: Path, *, model_id: str = "scribe_v1") -> 'TranscribeResponse':
    # Try multiple environment variable names for API key
    api_key = os.getenv("ELEVENLABS_API_KEY") or os.getenv("ELEVENLABS")
    if not api_key or not api_key.strip():
        raise ASRClientError("ELEVENLABS API key not set. Please set ELEVENLABS_API_KEY environment variable with a valid ElevenLabs API key.")
    
    # Validate API key format (ElevenLabs API keys are typically long alphanumeric strings)
    api_key = api_key.strip()
    if len(api_key) < 20:
        raise ASRClientError(f"ELEVENLABS_API_KEY appears to be invalid (too short: {len(api_key)} characters). Please check your API key.")

    if not audio_path.exists():
        raise ASRClientError(f"Audio file not found: {audio_path}")

    url = "https://api.elevenlabs.io/v1/speech-to-text"
    mime_type = _detect_mime(audio_path)

    # Read the entire file into memory to ensure complete upload
    # This fixes the issue where only partial audio was being transcribed
    with open(audio_path, "rb") as f:
        file_content = f.read()
    
    # Get file size for logging
    file_size_mb = len(file_content) / (1024 * 1024)
    print(f"[ElevenLabs] Transcribing file: {audio_path.name}, size: {file_size_mb:.2f} MB")
    
    files = {
        "file": (audio_path.name, file_content, mime_type),
    }
    data = {
        "model_id": model_id,
        "diarize": "true",  # Keep diarization enabled for speaker separation
        "tag_audio_events": "true",
        "timestamps_granularity": "word",
        "multilingual": "true",  # Enable multilingual support
    }
    headers = {
        "xi-api-key": api_key,
    }

    try:
        # Increased timeout to handle large files (up to 10 minutes)
        # For very long audio files, ElevenLabs may take longer to process
        timeout_seconds = max(600, int(file_size_mb * 60))  # At least 10 minutes, or 1 minute per MB
        print(f"[ElevenLabs] Using timeout: {timeout_seconds} seconds")
        print(f"API KEY: {api_key}")
        resp = requests.post(url, headers=headers, data=data, files=files, timeout=timeout_seconds)
        resp.raise_for_status()
        payload: Dict = resp.json()
        print(f"[ElevenLabs] Transcription completed successfully {payload}")
    except requests.exceptions.HTTPError as e:
        try:
            error_detail = e.response.json().get("detail", {}).get("message", str(e))
        except:
            error_detail = str(e)
        raise ASRClientError(f"ElevenLabs API error ({e.response.status_code}): {error_detail}")
    except requests.exceptions.Timeout as e:
        raise ASRClientError(f"Transcription request timed out after {timeout_seconds} seconds. The audio file may be too long. Error: {e}")
    except Exception as e:
        raise ASRClientError(f"Transcription request failed: {e}") from e

    # Parse the payload into our response model and segments
    language_code = payload.get("language_code", "")
    language_probability = float(payload.get("language_probability", 0.0))
    diarize_flag = bool(payload.get("diarize", False))
    num_speakers = payload.get("num_speakers")
    raw_events = payload.get("audio_events", [])
    audio_events = [AudioEvent(**evt) for evt in raw_events if isinstance(evt, dict)]

    # Build segments by grouping words by speaker_id, relying on ElevenLabs' default formatting
    words = [w for w in payload.get("words", []) if w.get("type") == "word" and (w.get("text") or "").strip()]
    segments: List[Segment] = []

    if words:
        current_speaker = words[0].get("speaker_id", "speaker_0")  # Default speaker ID
        start_time = float(words[0].get("start", 0.0))
        end_time = float(words[0].get("end", 0.0))
        buffer: List[str] = [str(words[0].get("text", "").strip())]

        for w in words[1:]:
            speaker_id = w.get("speaker_id", current_speaker)
            text_piece = str(w.get("text", "").strip())

            # If the speaker changes, finalize the current segment
            if speaker_id != current_speaker:
                segments.append(Segment(speaker_id=current_speaker, start=start_time, end=end_time, text=" ".join(buffer).strip()))
                current_speaker = speaker_id
                start_time = float(w.get("start", end_time))
                buffer = [text_piece]
            else:
                buffer.append(text_piece)

            end_time = float(w.get("end", end_time))

        # Finalize the last segment
        segments.append(Segment(speaker_id=current_speaker, start=start_time, end=end_time, text=" ".join(buffer).strip()))

    return TranscribeResponse(
        status="success" if language_code else "error",
        segments=segments,
        language_code=language_code,
        language_probability=language_probability,
        diarize=diarize_flag,
        num_speakers=num_speakers,
        audio_events=audio_events,
    )


def segments_to_transcript_text(segments: List[Segment]) -> str:
    lines: List[str] = []
    for seg in segments:
        lines.append(f"{seg.speaker_id}: {seg.text}")
    return "\n".join(lines)


