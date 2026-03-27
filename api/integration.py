"""
integration.py — SageMaker Emotion Detection (per-segment)
===========================================================
Splits the audio file into per-dialogue chunks using Soniox speaker
segment timestamps, sends each chunk individually to the SageMaker
emotion detection endpoint, and returns a full emotion response in
the shape expected by call_analysis_pipeline._parse_emotion_response().

Required .env vars:
    SAGEMAKER_ENDPOINT_NAME   (default: apeXaudit-emotion-detection)
    SAGEMAKER_REGION          (default: ap-south-1)
    SAGEMAKER_ACCESS_KEY
    SAGEMAKER_SECRET_KEY
"""

import base64
import io
import json
import logging
import os
import tempfile
from collections import Counter
from typing import Any, Dict, List, Optional

import boto3
from dotenv import load_dotenv
from pydub import AudioSegment

load_dotenv(override=True)

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# Config
# ─────────────────────────────────────────────────────────────────────────────

ENDPOINT_NAME = os.getenv("SAGEMAKER_ENDPOINT_NAME", "apeXaudit-emotion-detection")
REGION_NAME   = os.getenv("SAGEMAKER_REGION", "ap-south-1")
ACCESS_KEY    = os.getenv("SAGEMAKER_ACCESS_KEY")
SECRET_KEY    = os.getenv("SAGEMAKER_SECRET_KEY")

# Minimum chunk duration to send to SageMaker (very short clips give poor results)
MIN_CHUNK_MS = 500   # 0.5 seconds

# Maximum retries per chunk on transient SageMaker errors
MAX_RETRIES = 2


# ─────────────────────────────────────────────────────────────────────────────
# AWS client
# ─────────────────────────────────────────────────────────────────────────────

def _get_runtime_client():
    return boto3.client(
        "sagemaker-runtime",
        region_name=REGION_NAME,
        aws_access_key_id=ACCESS_KEY,
        aws_secret_access_key=SECRET_KEY,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Audio splitting
# ─────────────────────────────────────────────────────────────────────────────

def _load_audio(audio_path: str) -> AudioSegment:
    """Load audio file — supports wav, mp3, m4a, ogg, flac."""
    ext = os.path.splitext(audio_path)[-1].lower().lstrip(".")
    fmt = ext if ext else "wav"
    return AudioSegment.from_file(audio_path, format=fmt)


def _slice_segment(audio: AudioSegment, start_s: float, end_s: float) -> AudioSegment:
    """Slice an AudioSegment between start_s and end_s (in seconds)."""
    start_ms = int(start_s * 1000)
    end_ms   = int(end_s   * 1000)
    # Clamp to audio bounds
    start_ms = max(0, min(start_ms, len(audio)))
    end_ms   = max(start_ms, min(end_ms, len(audio)))
    return audio[start_ms:end_ms]


def _segment_to_base64(segment: AudioSegment) -> str:
    """Export an AudioSegment to WAV bytes and base64-encode it."""
    buf = io.BytesIO()
    segment.export(buf, format="wav")
    return base64.b64encode(buf.getvalue()).decode()


# ─────────────────────────────────────────────────────────────────────────────
# SageMaker call (single chunk)
# ─────────────────────────────────────────────────────────────────────────────

def _call_sagemaker(b64_audio: str, runtime_client) -> Optional[str]:
    """
    Send one base64-encoded audio chunk to SageMaker.
    Returns the emotion label string, or None on failure.
    """
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = runtime_client.invoke_endpoint(
                EndpointName=ENDPOINT_NAME,
                ContentType="application/json",
                Body=json.dumps({"audio": b64_audio}),
            )
            raw = json.loads(response["Body"].read().decode())
            # Expected: [{"label": "happy", "score": 0.95}]
            if isinstance(raw, list) and raw:
                return raw[0].get("label", "neutral").lower()
            logger.warning("Unexpected SageMaker response shape: %s", raw)
            return "neutral"
        except Exception as exc:
            logger.warning(
                "SageMaker call failed (attempt %d/%d): %s",
                attempt, MAX_RETRIES, exc,
            )
    return None  # All retries exhausted


# ─────────────────────────────────────────────────────────────────────────────
# Main entry point
# ─────────────────────────────────────────────────────────────────────────────

def analyze_audio_emotions(
    audio_path: str,
    speaker_segments: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Split the audio by speaker dialogue segments, call SageMaker for each
    chunk, and return the full emotion response shape expected by
    call_analysis_pipeline._parse_emotion_response().

    Args:
        audio_path:       Path to the original audio file.
        speaker_segments: List of Soniox segments — each must have
                          start_time, end_time, speaker, text.
                          If None or empty, falls back to whole-file analysis.

    Returns:
    {
        "summary":              str,
        "dominant_emotion":     str,
        "emotion_distribution": { "happy": float, ... },   # percentages 0-100
        "emotion_durations":    { "happy": float, ... },   # seconds per emotion
        "transitions":          [ {"from": str, "to": str, "timestamp": float} ],
        "segments":             [ {"text": str, "emotion": str, "start": float,
                                   "end": float, "duration": float} ]
    }
    """
    logger.info(
        "Loading audio for emotion analysis: %s (%d segments)",
        audio_path,
        len(speaker_segments) if speaker_segments else 0,
    )

    empty = {
        "summary": "",
        "dominant_emotion": "neutral",
        "emotion_distribution": {},
        "emotion_durations": {},
        "transitions": [],
        "segments": [],
    }

    try:
        audio = _load_audio(audio_path)
    except Exception as exc:
        logger.error("Failed to load audio file %s: %s", audio_path, exc)
        return empty

    runtime = _get_runtime_client()

    # ── Fallback: no segments provided → whole file ──────────────────────────
    if not speaker_segments:
        logger.warning("No speaker segments provided — analysing whole file as one chunk.")
        b64 = _segment_to_base64(audio)
        label = _call_sagemaker(b64, runtime) or "neutral"
        duration_s = len(audio) / 1000.0
        return _build_response(
            segments_out=[{
                "text":     "",
                "emotion":  label,
                "start":    0.0,
                "end":      round(duration_s, 2),
                "duration": round(duration_s, 2),
            }]
        )

    # ── Per-segment analysis ─────────────────────────────────────────────────
    segments_out: List[Dict[str, Any]] = []
    total = len(speaker_segments)

    for idx, seg in enumerate(speaker_segments):
        start_s = float(seg.get("start_time", 0.0))
        end_s   = float(seg.get("end_time",   start_s))
        text    = seg.get("text", "")
        duration_s = round(end_s - start_s, 2)

        # Skip chunks that are too short — model gives unreliable results
        if (end_s - start_s) * 1000 < MIN_CHUNK_MS:
            logger.debug(
                "Segment %d/%d too short (%.2fs) — defaulting to neutral",
                idx + 1, total, end_s - start_s,
            )
            emotion = "neutral"
        else:
            chunk = _slice_segment(audio, start_s, end_s)
            b64   = _segment_to_base64(chunk)
            emotion = _call_sagemaker(b64, runtime) or "neutral"

        logger.debug(
            "Segment %d/%d [%.1fs–%.1fs] → %s  (%s...)",
            idx + 1, total, start_s, end_s, emotion, text[:40],
        )

        segments_out.append({
            "text":     text,
            "emotion":  emotion,
            "start":    round(start_s, 2),
            "end":      round(end_s,   2),
            "duration": duration_s,
        })

    logger.info(
        "SageMaker emotion analysis complete — %d/%d segments processed",
        len(segments_out), total,
    )

    return _build_response(segments_out)


# ─────────────────────────────────────────────────────────────────────────────
# Response builder
# ─────────────────────────────────────────────────────────────────────────────

def _build_response(segments_out: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Derive distribution, durations, transitions and dominant emotion
    from the per-segment results and return the full response shape.
    """
    if not segments_out:
        return {
            "summary": "",
            "dominant_emotion": "neutral",
            "emotion_distribution": {},
            "emotion_durations": {},
            "transitions": [],
            "segments": [],
        }

    # Durations per emotion
    duration_map: Dict[str, float] = {}
    for seg in segments_out:
        e = seg["emotion"]
        duration_map[e] = round(duration_map.get(e, 0.0) + seg["duration"], 2)

    total_duration = sum(seg["duration"] for seg in segments_out)

    # Distribution as percentages
    distribution: Dict[str, float] = {
        e: round((d / total_duration) * 100, 1) if total_duration > 0 else 0.0
        for e, d in duration_map.items()
    }

    # Dominant = emotion with most total duration
    dominant = max(duration_map, key=duration_map.get)

    # Transitions — moments where adjacent segments change emotion
    transitions: List[Dict[str, Any]] = []
    for i in range(1, len(segments_out)):
        prev, curr = segments_out[i - 1], segments_out[i]
        if prev["emotion"] != curr["emotion"]:
            transitions.append({
                "from":      prev["emotion"],
                "to":        curr["emotion"],
                "timestamp": curr["start"],
            })

    emotion_counts = Counter(s["emotion"] for s in segments_out)
    summary = (
        f"Dominant emotion: {dominant}. "
        f"Analysed {len(segments_out)} dialogue segment(s) with "
        f"{len(emotion_counts)} unique emotion(s). "
        f"{len(transitions)} emotional transition(s) detected."
    )

    logger.info(
        "Emotion summary — dominant: %s | unique: %d | transitions: %d",
        dominant, len(emotion_counts), len(transitions),
    )

    return {
        "summary":              summary,
        "dominant_emotion":     dominant,
        "emotion_distribution": distribution,
        "emotion_durations":    duration_map,
        "transitions":          transitions,
        "segments":             segments_out,
    }