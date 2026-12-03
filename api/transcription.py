"""
Audio transcription service using Amazon Transcribe + Amazon S3.
Key behaviours:
1. Speaker diarization with language-aware processing (via Amazon Transcribe)
2. Timing accuracy with segment grouping
3. Robust error handling and validation
4. Post-processing for speaker consistency
"""

import asyncio
import json
import logging
import mimetypes
import re
import subprocess
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from .config import (
    AWS_REGION,
    S3_BUCKET,
    TRANSCRIBE_LANGUAGE_CODE,
    TRANSCRIBE_LANGUAGE_OPTIONS,
    TRANSCRIBE_MAX_SPEAKERS,
)

logger = logging.getLogger(__name__)

_TRANSCRIBE_SUPPORTED_FORMATS = {"mp3", "mp4", "wav", "flac", "ogg", "amr", "webm"}
_EXTENSION_FORMAT_MAP = {
    "mp3": "mp3",
    "mp4": "mp4",
    "m4a": "mp4",
    "wav": "wav",
    "flac": "flac",
    "ogg": "ogg",
    "oga": "ogg",
    "amr": "amr",
    "webm": "webm",
}


def _clean_unicode(text: str) -> str:
    """Common unicode sanitization without stripping spaces."""
    if not text:
        return ""
    try:
        text = text.replace("\ufffd", "")
        text = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]", "", text)
        text = text.encode("utf-8", errors="ignore").decode("utf-8")
        text = "".join(char for char in text if ord(char) < 0x110000)
    except (UnicodeEncodeError, UnicodeDecodeError) as e:
        logger.warning(f"Encoding error while sanitizing text: {e}")
        try:
            text = text.encode("ascii", errors="ignore").decode("ascii")
        except Exception:
            text = ""
    return text


def sanitize_text(text: str) -> str:
    """
    Sanitize text for full transcripts (safe to trim leading/trailing spaces).
    """
    if not text:
        return ""
    return _clean_unicode(text).strip()


def sanitize_token_text(text: str) -> str:
    """
    Sanitize token text without stripping leading/trailing spaces.
    """
    if not text:
        return ""
    return _clean_unicode(text)


def merge_consecutive_speaker_segments(segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Merge consecutive segments from the same speaker, regardless of time gap.
    """
    if not segments:
        return []

    merged = []
    current = segments[0].copy()

    for next_seg in segments[1:]:
        if current["speaker"] == next_seg["speaker"]:
            current["end_time"] = next_seg["end_time"]
            current["duration"] = round(current["end_time"] - current["start_time"], 2)
            merged_text = current["text"].strip() + " " + next_seg["text"].strip()
            current["text"] = sanitize_text(merged_text)
        else:
            merged.append(current)
            current = next_seg.copy()

    merged.append(current)
    return merged


def normalize_speaker_labels(segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Normalize speaker labels to be more readable (Speaker 1, Speaker 2, etc.)
    """
    if not segments:
        return []

    speaker_map = {}
    speaker_counter = 1

    for seg in segments:
        speaker_id = seg["speaker"]
        if speaker_id not in speaker_map:
            speaker_map[speaker_id] = f"Speaker {speaker_counter}"
            speaker_counter += 1

    normalized = []
    for seg in segments:
        normalized_seg = seg.copy()
        normalized_seg["speaker"] = speaker_map[seg["speaker"]]
        normalized.append(normalized_seg)

    return normalized


def _resolve_media_format(filename: str) -> Optional[str]:
    ext = Path(filename).suffix.lower().lstrip(".")
    fmt = _EXTENSION_FORMAT_MAP.get(ext)
    return fmt if fmt in _TRANSCRIBE_SUPPORTED_FORMATS else None


def _convert_to_wav(audio_file_path: Path) -> Path:
    """Convert unsupported audio formats to 16kHz mono WAV using ffmpeg."""
    wav_path = audio_file_path.with_suffix(".converted.wav")
    proc = subprocess.run(
        ["ffmpeg", "-y", "-i", str(audio_file_path), "-ac", "1", "-ar", "16000", str(wav_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0 or not wav_path.exists():
        raise ValueError(f"ffmpeg conversion failed: {proc.stderr[:400]}")
    return wav_path


def _parse_transcribe_segments(transcript_json: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Convert Amazon Transcribe JSON output (asrOutput.json) into speaker_segments.
    """
    results = transcript_json.get("results", {})
    raw_segments = results.get("audio_segments") or []
    speaker_segments: List[Dict[str, Any]] = []

    if raw_segments:
        for idx, seg in enumerate(raw_segments):
            text = sanitize_text(seg.get("transcript", ""))
            if not text:
                continue
            start_time = float(seg.get("start_time", 0.0) or 0.0)
            end_time = float(seg.get("end_time", start_time) or start_time)
            if end_time < start_time:
                end_time = start_time + 0.5
            speaker_segments.append({
                "speaker": seg.get("speaker_label") or f"spk_{idx}",
                "start_time": round(start_time, 2),
                "end_time": round(end_time, 2),
                "duration": round(end_time - start_time, 2),
                "text": text,
            })
        return speaker_segments

    # Fallback: reconstruct from speaker_labels.segments + items
    speaker_label_segments = (results.get("speaker_labels") or {}).get("segments") or []
    word_items = [
        item for item in (results.get("items") or [])
        if item.get("type") in ("pronunciation", "punctuation")
    ]

    for idx, seg in enumerate(speaker_label_segments):
        start_time = float(seg.get("start_time", 0.0) or 0.0)
        end_time = float(seg.get("end_time", start_time) or start_time)
        speaker_id = seg.get("speaker_label") or f"spk_{idx}"

        tokens: List[str] = []
        in_segment = False
        for item in word_items:
            if item.get("type") == "pronunciation":
                w_start = float(item.get("start_time", 0.0) or 0.0)
                in_segment = start_time - 0.01 <= w_start <= end_time + 0.01
                if in_segment:
                    alts = item.get("alternatives") or []
                    if alts and alts[0].get("content"):
                        tokens.append((" " if tokens else "") + alts[0]["content"])
            elif item.get("type") == "punctuation" and in_segment:
                alts = item.get("alternatives") or []
                if alts and alts[0].get("content"):
                    tokens.append(alts[0]["content"])

        text = sanitize_text("".join(tokens))
        if not text:
            continue
        if end_time < start_time:
            end_time = start_time + 0.5
        speaker_segments.append({
            "speaker": speaker_id,
            "start_time": round(start_time, 2),
            "end_time": round(end_time, 2),
            "duration": round(end_time - start_time, 2),
            "text": text,
        })

    return speaker_segments


async def transcribe_audio(
    audio_file_path: Path,
    merge_threshold: float = 0.5,
    normalize_speakers: bool = True,
) -> Dict[str, Any]:
    """
    Transcribe audio using Amazon Transcribe (via S3) with speaker diarization.
    """
    if not S3_BUCKET:
        raise ValueError("S3_BUCKET environment variable is not set")

    logger.info("Transcribing audio file via Amazon Transcribe: %s", audio_file_path)

    if not audio_file_path.exists():
        raise ValueError(f"Audio file not found: {audio_file_path}")

    file_size = audio_file_path.stat().st_size
    logger.info("Audio file size: %.2f MB", file_size / (1024 * 1024))

    s3 = boto3.client("s3", region_name=AWS_REGION)
    transcribe = boto3.client("transcribe", region_name=AWS_REGION)

    converted_wav: Optional[Path] = None
    job_id = uuid.uuid4().hex[:12]
    job_name = f"apexaudit-{job_id}"

    try:
        upload_path = audio_file_path
        media_format = _resolve_media_format(audio_file_path.name)
        if not media_format:
            logger.info("Converting %s to WAV for Amazon Transcribe", audio_file_path.name)
            converted_wav = await asyncio.to_thread(_convert_to_wav, audio_file_path)
            upload_path = converted_wav
            media_format = "wav"

        safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", upload_path.name)
        s3_audio_key = f"audio/{job_id}/{safe_name}"
        content_type, _ = mimetypes.guess_type(str(upload_path))
        extra_args = {"ContentType": content_type or "application/octet-stream"}

        logger.info("Uploading audio to s3://%s/%s", S3_BUCKET, s3_audio_key)
        await asyncio.to_thread(
            s3.upload_file,
            str(upload_path),
            S3_BUCKET,
            s3_audio_key,
            ExtraArgs=extra_args,
        )

        output_key = f"transcripts/{job_name}.json"
        job_params: Dict[str, Any] = {
            "TranscriptionJobName": job_name,
            "Media": {"MediaFileUri": f"s3://{S3_BUCKET}/{s3_audio_key}"},
            "MediaFormat": media_format,
            "OutputBucketName": S3_BUCKET,
            "OutputKey": output_key,
            "Settings": {
                "ShowSpeakerLabels": True,
                "MaxSpeakerLabels": TRANSCRIBE_MAX_SPEAKERS,
            },
        }

        if TRANSCRIBE_LANGUAGE_CODE:
            job_params["LanguageCode"] = TRANSCRIBE_LANGUAGE_CODE
        else:
            job_params["IdentifyLanguage"] = True
            if TRANSCRIBE_LANGUAGE_OPTIONS:
                job_params["LanguageOptions"] = TRANSCRIBE_LANGUAGE_OPTIONS

        logger.info("Starting Amazon Transcribe job %s", job_name)
        await asyncio.to_thread(transcribe.start_transcription_job, **job_params)

        elapsed = 0.0
        poll_interval = 2.0
        max_wait_seconds = 900.0
        job_info: Dict[str, Any] = {}

        while elapsed < max_wait_seconds:
            resp = await asyncio.to_thread(
                transcribe.get_transcription_job,
                TranscriptionJobName=job_name,
            )
            job_info = resp.get("TranscriptionJob", {})
            status = job_info.get("TranscriptionJobStatus")
            if status == "COMPLETED":
                break
            if status == "FAILED":
                raise ValueError(
                    f"Amazon Transcribe failed: {job_info.get('FailureReason', 'Unknown error')}"
                )
            await asyncio.sleep(poll_interval)
            elapsed += poll_interval
        else:
            raise ValueError("Amazon Transcribe request timed out.")

        s3_obj = await asyncio.to_thread(s3.get_object, Bucket=S3_BUCKET, Key=output_key)
        transcript_json = json.loads(s3_obj["Body"].read().decode("utf-8"))

        results = transcript_json.get("results", {})
        transcripts = results.get("transcripts") or []
        full_transcript = sanitize_text(transcripts[0].get("transcript", "")) if transcripts else ""

        speaker_segments = _parse_transcribe_segments(transcript_json)
        if not speaker_segments and full_transcript:
            speaker_segments = [{
                "speaker": "spk_0",
                "start_time": 0.0,
                "end_time": 1.0,
                "duration": 1.0,
                "text": full_transcript,
            }]

        before_merge = len(speaker_segments)
        speaker_segments = merge_consecutive_speaker_segments(speaker_segments)
        logger.info("Merged segments: %d → %d", before_merge, len(speaker_segments))

        if normalize_speakers:
            speaker_segments = normalize_speaker_labels(speaker_segments)

        if not full_transcript and speaker_segments:
            full_transcript = " ".join(seg["text"] for seg in speaker_segments)

        total_duration = max((seg["end_time"] for seg in speaker_segments), default=0.0)
        unique_speakers = set(seg["speaker"] for seg in speaker_segments)
        detected_language = (
            results.get("language_code")
            or job_info.get("LanguageCode")
            or "unknown"
        )

        return {
            "transcription": full_transcript,
            "speaker_segments": speaker_segments,
            "duration": round(total_duration, 2),
            "speaker_count": len(unique_speakers),
            "metadata": {
                "file_name": audio_file_path.name,
                "file_size_mb": round(file_size / (1024 * 1024), 2),
                "speakers": sorted(list(unique_speakers)),
                "detected_language": detected_language,
                "s3_audio_key": s3_audio_key,
                "s3_transcript_key": output_key,
                "transcription_job_name": job_name,
            },
        }

    except (BotoCoreError, ClientError) as e:
        logger.error("AWS error from Amazon Transcribe / S3: %s", e, exc_info=True)
        raise ValueError(f"Amazon Transcribe API error: {e}")
    except ValueError:
        raise
    except Exception as e:
        logger.error("Unexpected error during transcription: %s", e, exc_info=True)
        raise ValueError(f"Transcription failed: {e}")
    finally:
        if converted_wav and converted_wav.exists():
            try:
                converted_wav.unlink()
            except Exception:
                pass


def format_transcript_for_display(
    result: Dict[str, Any],
    time_format: str = "seconds",
) -> str:
    """Format transcription result for readable display."""
    lines = ["=" * 70, "TRANSCRIPTION RESULT", "=" * 70]

    metadata = result.get("metadata", {})
    if metadata:
        lines.append(f"\nFile: {metadata.get('file_name', 'Unknown')}")
        lines.append(f"Size: {metadata.get('file_size_mb', 0):.2f} MB")

    lines.append(f"Duration: {result['duration']:.2f}s ({result['duration']/60:.1f}min)")
    lines.append(f"Speakers: {result['speaker_count']}")
    lines.append("\n" + "=" * 70)
    lines.append("SPEAKER-WISE TRANSCRIPT")
    lines.append("=" * 70 + "\n")

    for seg in result["speaker_segments"]:
        if time_format == "minutes":
            start_min = int(seg["start_time"] // 60)
            start_sec = seg["start_time"] % 60
            end_min = int(seg["end_time"] // 60)
            end_sec = seg["end_time"] % 60
            time_str = f"[{start_min:02d}:{start_sec:05.2f} - {end_min:02d}:{end_sec:05.2f}]"
        else:
            time_str = f"[{seg['start_time']:.2f}s - {seg['end_time']:.2f}s]"

        lines.append(f"{seg['speaker']} {time_str}")
        lines.append(f"  {seg['text']}")
        lines.append("")

    return "\n".join(lines)
