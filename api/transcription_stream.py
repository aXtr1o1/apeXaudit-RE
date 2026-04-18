"""
Real-time streaming transcription using Soniox WebSocket API.
Streams audio file to Soniox and yields token/segment updates for live UI.
"""

import asyncio
import json
import logging
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional
from .database import extract_agent_name, save_transcription_record,get_or_create_agent
import uuid
import websockets

from .config import SONIOX_API_KEY, SONIOX_WS_URL, SONIOX_RT_MODEL
from .transcription import (
    merge_consecutive_speaker_segments,
    normalize_speaker_labels,
    sanitize_text,
    sanitize_token_text,
)

logger = logging.getLogger(__name__)


def _token_display_text(text: str) -> str:
    """Clean token text for display: strip Soniox <end> marker and sanitize."""
    if not text:
        return ""
    return sanitize_token_text(text.replace("<end>", ""))

# Chunk size for streaming file to WebSocket (matches Soniox real-time example: 3840 bytes)
STREAM_CHUNK_SIZE = 3840


def _build_speaker_segments_from_tokens(tokens: List[Dict[str, Any]], merge_threshold: float = 0.5) -> List[Dict[str, Any]]:
    """Build speaker segments from Soniox WebSocket tokens (same structure as REST)."""
    if not tokens:
        return []
    segments: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None

    for tok in tokens:
        text = _token_display_text(tok.get("text", ""))
        if not text:
            continue
        speaker_raw = tok.get("speaker")
        # Soniox may emit speaker 0 temporarily (unassigned). Don't treat it as a real speaker.
        if speaker_raw is None:
            speaker = "UNKNOWN"
        else:
            speaker_str = str(speaker_raw)
            if speaker_str == "0":
                # Carry forward the last assigned speaker if possible; otherwise skip until assigned.
                if current is None:
                    continue
                speaker = current["speaker"]
            else:
                speaker = speaker_str
        start_raw = tok.get("start_ms") or tok.get("start_time")
        end_raw = tok.get("end_ms") or tok.get("end_time")
        # Soniox may send ms (e.g. 5000) or seconds (e.g. 5.0); treat as ms if >= 1000
        if start_raw is not None:
            start = float(start_raw) / 1000.0 if float(start_raw) >= 1000 else float(start_raw)
        else:
            start = 0.0
        if end_raw is not None:
            end = float(end_raw) / 1000.0 if float(end_raw) >= 1000 else float(end_raw)
        else:
            end = start

        if current is None or current["speaker"] != speaker or start - current["end_time"] > merge_threshold:
            if current is not None:
                segments.append(current)
            current = {
                "speaker": speaker,
                "start_time": start,
                "end_time": end,
                "text": text,
            }
        else:
            current["end_time"] = end
            # Rely on Soniox token spacing directly (no extra separators) to avoid
            # breaking words in either English or Tamil.
            current["text"] += text

    if current is not None:
        segments.append(current)

    # Assign cumulative timestamps when missing (Soniox RT may omit start_ms/end_ms)
    running_time = 0.0
    for seg in segments:
        if seg["start_time"] == 0.0 and seg["end_time"] == 0.0:
            seg["start_time"] = running_time
            # Rough: 1 second per ~15 chars for duration
            dur = max(0.5, len(seg.get("text", "")) / 15.0)
            seg["end_time"] = running_time + dur
            running_time = seg["end_time"]
        else:
            running_time = seg["end_time"]

    # Convert to API format (duration, etc.)
    result = []
    for seg in segments:
        st, et = seg["start_time"], seg["end_time"]
        result.append({
            "speaker": seg["speaker"],
            "start_time": round(st, 2),
            "end_time": round(et, 2),
            "duration": round(et - st, 2),
            "text": sanitize_text(seg["text"]),
        })
    result = merge_consecutive_speaker_segments(result)
    result = normalize_speaker_labels(result)
    return result


async def stream_transcribe_audio(
    audio_file_path: Path,
    merge_threshold: float = 0.5,
) -> AsyncIterator[Dict[str, Any]]:
    """
    Stream transcription via Soniox WebSocket. Yields events for live UI:
    - {"event": "token", "tokens": [...]} for incremental tokens
    - {"event": "transcript_complete", "transcription": ..., "speaker_segments": ..., ...} when done

    Caller can show tokens in real time and then apply full transcript when transcript_complete.
    """
    if not SONIOX_API_KEY:
        raise ValueError("SONIOX_API_KEY environment variable is not set")
    if not audio_file_path.exists():
        raise ValueError(f"Audio file not found: {audio_file_path}")

    file_size = audio_file_path.stat().st_size
    logger.info(f"Stream transcribing audio file: {audio_file_path} ({file_size} bytes)")

    # Config aligned with Soniox real-time WebSocket API (see soniox.com/docs/stt/api-reference/websocket-api)
    config = {
        "api_key": SONIOX_API_KEY,
        "model": SONIOX_RT_MODEL,
        "audio_format": "auto",
        "enable_language_identification": True,
        "enable_speaker_diarization": True,
        "enable_endpoint_detection": True,  # Finalize non-final tokens on pause, minimizes latency
        # Match transcription.py (REST) config for same model behaviour and output shape
        "context": {
                        "general": [
                            {"key": "domain", "value": "Real estate"},
                            {"key": "topic", "value": "Property review conversation"},
                            {"key": "speakers", "value": "Agent and customer"},
                            {"key": "language", "value": "English only"}
                        ],
                        "text": "In-person real estate review conversation between two speakers "
                                "(agent and customer), both in Tamil with some English words, or else completely in English. "
                                "Clearly separate the two speakers when performing speaker diarization."
                                "Provide transcription in english."
                                "As it is a recorded call, some words can lead to mistranscription, hear the audio carefully and provide the accurate transcription."
                    },
    }

    all_final_tokens: List[Dict[str, Any]] = []
    full_text_parts: List[str] = []
    receive_error: Optional[Exception] = None

    async with websockets.connect(
        SONIOX_WS_URL,
        close_timeout=10,
        ping_interval=20,
        ping_timeout=20,
    ) as ws:
        # Send config as first text message
        await ws.send(json.dumps(config))

        async def send_audio():
            nonlocal receive_error
            try:
                chunks_sent = 0
                with open(audio_file_path, "rb") as f:
                    while True:
                        if receive_error:
                            break
                        chunk = f.read(STREAM_CHUNK_SIZE)
                        if not chunk:
                            break
                        await ws.send(chunk)
                        chunks_sent += 1
                        if chunks_sent % 100 == 0:
                            logger.info(f"Streaming audio: sent {chunks_sent} chunks...")
                        
                        # Safer pacing: 3840 bytes is ~0.12s of 16kHz mono audio.
                        # Sleeping 0.05s sends at ~2.4x real-time.
                        # This avoids overwhelming the server-side RT buffer.
                        await asyncio.sleep(0.05)
                
                # Empty string signals end-of-audio
                if not receive_error:
                    logger.info("Audio stream sending complete. Sending end-of-audio signal.")
                    await ws.send("")
            except Exception as e:
                if not receive_error:
                    receive_error = e
                logger.error(f"Error sending audio: {e}")

        async def receive_responses():
            nonlocal receive_error
            try:
                while True:
                    try:
                        msg = await asyncio.wait_for(ws.recv(), timeout=300)
                    except asyncio.TimeoutError:
                        logger.warning("Soniox WebSocket recv timeout")
                        break

                    if isinstance(msg, bytes):
                        continue

                    try:
                        data = json.loads(msg)
                    except json.JSONDecodeError:
                        continue

                    if data.get("error_code") or data.get("error_message"):
                        raise ValueError(
                            f"Soniox WebSocket error: {data.get('error_message', data)}"
                        )

                    if data.get("finished"):
                        logger.info("Soniox WebSocket received finished signal.")
                        break

                    tokens = data.get("tokens") or []
                    if tokens:
                        cleaned = [
                            {**t, "text": _token_display_text(t.get("text", ""))}
                            for t in tokens
                        ]
                        yield_queue.put_nowait({"event": "token", "tokens": cleaned})
                        
                        for t in tokens:
                            if t.get("is_final") and t.get("text"):
                                all_final_tokens.append({**t, "text": _token_display_text(t["text"])})
                                full_text_parts.append(_token_display_text(t["text"]))
            except Exception as e:
                receive_error = e
                logger.error(f"Error receiving responses: {e}")
        full_transcript_of_both_speakers = ""
        
        yield_queue = asyncio.Queue()
        
        # Start both tasks
        send_task = asyncio.create_task(send_audio())
        recv_task = asyncio.create_task(receive_responses())

        while True:
            # Check for errors from tasks
            if receive_error:
                send_task.cancel()
                recv_task.cancel()
                # Wrap in ValueError to ensure it's caught correctly up the chain
                raise ValueError(f"Transcription stream error: {receive_error}")

            # Get next yielded item or check if done
            try:
                item = await asyncio.wait_for(yield_queue.get(), timeout=5.0)
                if item is None:
                    break
                yield item
            except asyncio.TimeoutError:
                if send_task.done() and recv_task.done() and yield_queue.empty():
                    break
                continue

    # Build final transcript...

    # Build final transcript directly from Soniox token text (no extra separators),
    # so we don't accidentally insert spaces inside English or Tamil words.
    parts = [p for p in full_text_parts if p.strip()]
    full_transcript = sanitize_text("".join(parts)) if parts else ""
    speaker_segments = _build_speaker_segments_from_tokens(all_final_tokens, merge_threshold)
    
    # If no segments (e.g. Soniox didn't return speaker/timing), create one so UI always has segment view
    if not speaker_segments and full_transcript:
        speaker_segments = [
            {
                "speaker": "Speaker 1",
                "start_time": 0.0,
                "end_time": max(0.5, len(full_transcript) / 15.0),
                "duration": max(0.5, len(full_transcript) / 15.0),
                "text": full_transcript,
            }
        ]

    total_duration = max((s["end_time"] for s in speaker_segments), default=0.0)
    unique_speakers = set(s["speaker"] for s in speaker_segments)
    name_val = extract_agent_name(full_transcript, audio_file_path.name)
    logger.info("full_transcript: %s", full_transcript)
    agent_name = name_val.get("agent_name", f"Agent_{uuid.uuid4().hex[:8]}")
    client_name = name_val.get("client_name", f"Client_{uuid.uuid4().hex[:8]}")
    metadata = {
        "file_name": audio_file_path.name,
        "file_size_mb": round(file_size / (1024 * 1024), 2),
        "speakers": sorted(unique_speakers),
    }

    transcription_id: Optional[str] = None
    try:
        agent_id = get_or_create_agent(agent_name)
        transcription_result = save_transcription_record(
            audio_filename=audio_file_path.name,
            agent_id=agent_id,
            transcription=full_transcript,
            speaker_segments=speaker_segments,
            duration_seconds=total_duration,
            speaker_count=len(unique_speakers),
            agent_name=agent_name,
            client_name=client_name,
            extraction_status="success",
            model_name=SONIOX_RT_MODEL,
            metadata=metadata,
        )
        transcription_id = transcription_result.get("Transcription_Id")
    except Exception as exc:
        # Non-fatal: frontend should still receive transcript even if DB save fails.
        logger.warning("Failed to persist transcription record: %s", exc)

    result = {
        
        "event": "transcript_complete",
        "transcription_id": transcription_id,
        "transcription": full_transcript,
        "agent_name": agent_name,
        "client_name": client_name,
        "speaker_segments": speaker_segments,
        "duration": round(total_duration, 2),
        "speaker_count": len(unique_speakers),
        "metadata": metadata,
    }
    yield result
    
    
    


    
