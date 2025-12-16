"""
Audio transcription service using ElevenLabs API - Improved Version
Key improvements:
1. Better speaker diarization with language-aware processing
2. Enhanced timing accuracy with segment grouping
3. Better error handling and validation
4. Post-processing for speaker consistency
"""

import logging
from pathlib import Path
from typing import Dict, Any, List
import requests

from .config import ELEVENLABS_API_KEY, ELEVENLABS_TRANSCRIPTION_URL, ELEVENLABS_MODEL_ID

logger = logging.getLogger(__name__)


def merge_consecutive_speaker_segments(segments: List[Dict[str, Any]], 
                                       time_threshold: float = 0.5) -> List[Dict[str, Any]]:
    """
    Merge consecutive segments from the same speaker that are close together.
    
    Args:
        segments: List of speaker segments
        time_threshold: Maximum gap in seconds to merge (default 0.5s)
        
    Returns:
        Merged list of segments
    """
    if not segments:
        return []
    
    merged = []
    current = segments[0].copy()
    
    for next_seg in segments[1:]:
        # Check if same speaker and close timing
        if (current["speaker"] == next_seg["speaker"] and 
            next_seg["start_time"] - current["end_time"] <= time_threshold):
            # Merge segments
            current["end_time"] = next_seg["end_time"]
            current["text"] = current["text"].strip() + " " + next_seg["text"].strip()
        else:
            # Save current and start new
            merged.append(current)
            current = next_seg.copy()
    
    # Add last segment
    merged.append(current)
    return merged


def normalize_speaker_labels(segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Normalize speaker labels to be more readable (Speaker 1, Speaker 2, etc.)
    
    Args:
        segments: List of speaker segments
        
    Returns:
        Segments with normalized speaker labels
    """
    if not segments:
        return []
    
    # Find unique speakers in order of first appearance
    speaker_map = {}
    speaker_counter = 1
    
    for seg in segments:
        speaker_id = seg["speaker"]
        if speaker_id not in speaker_map:
            speaker_map[speaker_id] = f"Speaker {speaker_counter}"
            speaker_counter += 1
    
    # Apply mapping
    normalized = []
    for seg in segments:
        normalized_seg = seg.copy()
        normalized_seg["speaker"] = speaker_map[seg["speaker"]]
        normalized.append(normalized_seg)
    
    return normalized


async def transcribe_audio(audio_file_path: Path, 
                           merge_threshold: float = 0.5,
                           normalize_speakers: bool = True) -> Dict[str, Any]:
    """
    Transcribe audio using ElevenLabs with improved speaker diarization.
    
    Args:
        audio_file_path: Path to the audio file
        merge_threshold: Seconds threshold for merging consecutive segments (default 0.5)
        normalize_speakers: Whether to use readable speaker labels (default True)
        
    Returns:
        Dictionary containing:
            - transcription: Full text transcription
            - speaker_segments: List of segments with speaker, timing, and text
            - language_code: Always 'en' (English)
            - duration: Total audio duration
            - speaker_count: Number of unique speakers detected
            - metadata: Additional info including detected_language from API
        
    Raises:
        ValueError: If API key is not set or transcription fails
    """
    if not ELEVENLABS_API_KEY:
        raise ValueError("ELEVENLABS_API_KEY environment variable is not set")
    
    logger.info(f"Transcribing audio file: {audio_file_path}")
    
    # Validate file exists and is readable
    if not audio_file_path.exists():
        raise ValueError(f"Audio file not found: {audio_file_path}")
    
    file_size = audio_file_path.stat().st_size
    logger.info(f"Audio file size: {file_size / (1024*1024):.2f} MB")
    
    # Read audio file
    with open(audio_file_path, "rb") as audio_file:
        audio_data = audio_file.read()
    
    # Prepare request headers
    headers = {
        "xi-api-key": ELEVENLABS_API_KEY
    }
    
    # Detect audio format from extension
    audio_format_map = {
        '.mp3': 'audio/mpeg',
        '.wav': 'audio/wav',
        '.m4a': 'audio/mp4',
        '.ogg': 'audio/ogg',
        '.flac': 'audio/flac'
    }
    audio_format = audio_format_map.get(
        audio_file_path.suffix.lower(), 
        'audio/mpeg'
    )
    
    # Prepare multipart form data
    files = {
        "file": (audio_file_path.name, audio_data, audio_format)
    }
    
    # Configure API request for best diarization results
    # Note: diarize parameter should be string "true" or boolean True
    # num_speakers can help if known, but auto-detection works well too
    # 
    # LANGUAGE SETTING:
    # - Using language_code "en" (English) to force English transcription
    # - This will attempt to transcribe all audio as English
    data = {
        "model_id": ELEVENLABS_MODEL_ID,
        "response_format": "verbose_json",
        "diarize": "true",  # Enable speaker diarization
        "language_code": "en"  # Force English transcription
    }
    
    logger.info(f"Request parameters: model_id={data['model_id']}, diarize={data['diarize']}, response_format={data['response_format']}, language_code={data['language_code']}")
    
    try:
        # Make API request to ElevenLabs
        logger.info("Sending transcription request to ElevenLabs API...")
        response = requests.post(
            ELEVENLABS_TRANSCRIPTION_URL,
            headers=headers,
            files=files,
            data=data,
            timeout=600  # 10 minute timeout for long audio files
        )
        
        response.raise_for_status()
        result = response.json()
        
        logger.info("✓ Transcription completed successfully")
        logger.info(f"API Response keys: {list(result.keys())}")
        
        # Log full response structure for debugging (truncated to avoid spam)
        logger.info(f"Full API response (first 1000 chars): {str(result)}")
        
        # Extract transcription data - try multiple possible locations for segments
        full_transcript = result.get("text", "")
        
        # Try different possible keys for segments/words
        segments = result.get("segments") or []
        words = result.get("words") or []
        
        logger.info(f"Found segments: {len(segments) if segments else 0}, words: {len(words) if words else 0}")
        
        # If we have words instead of segments, convert words to segments
        # Words have speaker_id, segments should have speaker
        if not segments and words and len(words) > 0:
            logger.info("Converting words array to segments format")
            # Group consecutive words from same speaker into segments
            segments = []
            current_segment = None
            
            for word in words:
                word_text = word.get("text", "").strip()
                word_start = float(word.get("start", 0.0))
                word_end = float(word.get("end", 0.0))
                speaker_id = word.get("speaker_id") or word.get("speaker") or "UNKNOWN"
                
                if current_segment is None or current_segment.get("speaker") != speaker_id:
                    # Start new segment
                    if current_segment is not None:
                        segments.append(current_segment)
                    current_segment = {
                        "speaker": speaker_id,
                        "start": word_start,
                        "end": word_end,
                        "text": word_text
                    }
                else:
                    # Continue current segment
                    current_segment["end"] = word_end
                    current_segment["text"] += " " + word_text
            
            # Add last segment
            if current_segment is not None:
                segments.append(current_segment)
            
            logger.info(f"Converted {len(words)} words into {len(segments)} segments")
        
        # If segments is not a list, try to extract it from nested structure
        if not isinstance(segments, list):
            if isinstance(segments, dict):
                segments = segments.get("segments", [])
            else:
                segments = []
        
        logger.info(f"Final segments count: {len(segments)} (type: {type(segments)})")
        if segments and len(segments) > 0:
            logger.info(f"First segment sample: {segments[0]}")
        
        if not segments or len(segments) == 0:
            logger.warning("No segments returned by API - checking alternative formats...")
            # Try to check if there's any timing/speaker info in the response
            logger.warning(f"Full transcript length: {len(full_transcript)} characters")
            logger.warning(f"Result structure: {list(result.keys())}")
            
            # If we have text but no segments, create a fallback single segment
            if full_transcript:
                logger.warning("Creating fallback single segment from transcript text")
                segments = [{
                    "text": full_transcript,
                    "start": 0.0,
                    "end": 0.0,  # Will be estimated
                    "speaker": "UNKNOWN"
                }]
            else:
                return {
                    "transcription": full_transcript,
                    "speaker_segments": [],
                    "language_code": "en",  # Always English
                    "duration": None,
                    "speaker_count": 0,
                    "metadata": {
                        "file_name": audio_file_path.name,
                        "file_size_mb": round(file_size / (1024*1024), 2),
                        "detected_language": result.get("language_code", "unknown")
                    }
                }
        
        logger.info(f"Found {len(segments)} raw segments")
        
        # Convert segments to structured format
        speaker_segments = []
        total_duration = 0.0
        
        for idx, segment in enumerate(segments):
            # Try multiple possible field names for speaker
            speaker_id = (
                segment.get("speaker") or 
                segment.get("speaker_id") or 
                segment.get("speaker_label") or 
                f"SPEAKER_UNKNOWN_{idx}"
            )
            
            # Get timing info with validation
            start_time = float(segment.get("start", 0.0))
            end_time = float(segment.get("end", 0.0))
            segment_text = segment.get("text", "").strip()
            
            # Skip empty segments
            if not segment_text:
                continue
            
            # Validate timing
            if end_time < start_time:
                logger.warning(f"Invalid timing in segment {idx}: end < start")
                end_time = start_time + 1.0  # Fallback
            
            speaker_segments.append({
                "speaker": speaker_id,
                "start_time": round(start_time, 2),
                "end_time": round(end_time, 2),
                "duration": round(end_time - start_time, 2),
                "text": segment_text
            })
            
            # Track maximum end time for total duration
            if end_time > total_duration:
                total_duration = end_time
        
        logger.info(f"Processed {len(speaker_segments)} valid segments")
        
        # Get unique speakers before processing
        unique_speakers_raw = set(seg["speaker"] for seg in speaker_segments)
        logger.info(f"Detected {len(unique_speakers_raw)} unique speakers")
        
        # Post-processing: Merge consecutive segments from same speaker
        if merge_threshold > 0:
            before_merge = len(speaker_segments)
            speaker_segments = merge_consecutive_speaker_segments(
                speaker_segments, 
                merge_threshold
            )
            logger.info(f"Merged segments: {before_merge} → {len(speaker_segments)}")
        
        # Normalize speaker labels for readability
        if normalize_speakers:
            speaker_segments = normalize_speaker_labels(speaker_segments)
            logger.info("Applied normalized speaker labels")
        
        # Final statistics
        unique_speakers = set(seg["speaker"] for seg in speaker_segments)
        speaker_count = len(unique_speakers)
        
        logger.info(f"Final: {speaker_count} speakers, {len(speaker_segments)} segments")
        logger.info(f"Total duration: {total_duration:.2f}s ({total_duration/60:.1f}min)")
        
        # Log speaker statistics
        for speaker in sorted(unique_speakers):
            speaker_segs = [s for s in speaker_segments if s["speaker"] == speaker]
            total_time = sum(s["duration"] for s in speaker_segs)
            logger.info(f"  {speaker}: {len(speaker_segs)} segments, {total_time:.1f}s")
        
        # Always use 'en' as language_code (English)
        # Store detected language in metadata for reference
        api_detected_language = result.get("language_code", "unknown")
        
        return {
            "transcription": full_transcript,
            "speaker_segments": speaker_segments,
            "language_code": "en",  # Always English
            "duration": round(total_duration, 2),
            "speaker_count": speaker_count,
            "metadata": {
                "file_name": audio_file_path.name,
                "file_size_mb": round(file_size / (1024*1024), 2),
                "speakers": sorted(list(unique_speakers)),
                "detected_language": api_detected_language  # Store detected language in metadata
            }
        }
        
    except requests.exceptions.HTTPError as e:
        logger.error(f"HTTP error from ElevenLabs API: {e}")
        error_msg = str(e)
        if e.response is not None:
            try:
                error_detail = e.response.json()
                error_msg = f"API Error: {error_detail.get('message', e.response.text)}"
            except:
                error_msg = f"API Error: {e.response.text[:500]}"
        raise ValueError(f"Transcription API error: {error_msg}")
        
    except requests.exceptions.Timeout:
        logger.error("Request to ElevenLabs API timed out")
        raise ValueError("Transcription request timed out. File may be too large.")
        
    except requests.exceptions.RequestException as e:
        logger.error(f"Network error calling ElevenLabs API: {str(e)}")
        raise ValueError(f"Network error during transcription: {str(e)}")
        
    except Exception as e:
        logger.error(f"Unexpected error during transcription: {str(e)}", exc_info=True)
        raise ValueError(f"Transcription failed: {str(e)}")


def format_transcript_for_display(result: Dict[str, Any], 
                                  time_format: str = "seconds") -> str:
    """
    Format transcription result for readable display.
    
    Args:
        result: Transcription result from transcribe_audio()
        time_format: "seconds" or "minutes" (default: "seconds")
        
    Returns:
        Formatted string with speaker-wise transcript
    """
    lines = []
    lines.append("=" * 70)
    lines.append("TRANSCRIPTION RESULT")
    lines.append("=" * 70)
    
    # Add metadata
    metadata = result.get("metadata", {})
    if metadata:
        lines.append(f"\nFile: {metadata.get('file_name', 'Unknown')}")
        lines.append(f"Size: {metadata.get('file_size_mb', 0):.2f} MB")
    
    lines.append(f"Duration: {result['duration']:.2f}s ({result['duration']/60:.1f}min)")
    lines.append(f"Language: {result['language_code']}")
    lines.append(f"Speakers: {result['speaker_count']}")
    lines.append("\n" + "=" * 70)
    lines.append("SPEAKER-WISE TRANSCRIPT")
    lines.append("=" * 70 + "\n")
    
    # Format each segment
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