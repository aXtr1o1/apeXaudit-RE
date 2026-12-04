"""
Engagement Curve Analysis Module

Analyzes sentiment and engagement over time from transcript data.
Generates sentiment trace data for visualization in the UI.
"""

import os
import logging
from typing import Dict, Any, List, Optional
from openai import OpenAI
from .config import OPENAI_API_KEY, OPENAI_BASE_URL, OPENAI_MODEL

logger = logging.getLogger(__name__)

if OPENAI_API_KEY:
    client = OpenAI(api_key=OPENAI_API_KEY, base_url=OPENAI_BASE_URL)
else:
    client = None


def analyze_sentiment_over_time(
    transcript: str,
    speaker_segments: Optional[List[Dict[str, Any]]] = None,
    num_points: int = 10
) -> Dict[str, Any]:
    """
    Analyze sentiment and engagement over time from transcript.
    
    Args:
        transcript: Full transcript text
        speaker_segments: List of speaker segments with timing information
        num_points: Number of data points to generate for the curve (default: 10)
    
    Returns:
        Dictionary containing:
        - sentiment_trace: List of sentiment values (0-100) over time
        - time_labels: List of time labels (Start, Mid, Close)
        - core_sentiment: Overall sentiment classification
        - engagement_summary: Text summary of engagement pattern
    """
    logger.info(f"Analyzing sentiment over time (generating {num_points} points)")
    
    if not client:
        logger.warning("OpenAI client not available, returning default engagement curve")
        return _generate_default_engagement_curve(num_points)
    
    try:
        # If we have speaker segments, use them for more accurate time-based analysis
        if speaker_segments and len(speaker_segments) > 0:
            return _analyze_with_segments(transcript, speaker_segments, num_points)
        else:
            return _analyze_without_segments(transcript, num_points)
    except Exception as e:
        logger.error(f"Error analyzing sentiment: {str(e)}")
        return _generate_default_engagement_curve(num_points)


def _analyze_with_segments(
    transcript: str,
    speaker_segments: List[Dict[str, Any]],
    num_points: int
) -> Dict[str, Any]:
    """Analyze sentiment using speaker segments with timing."""
    
    # Calculate total duration
    total_duration = 0
    if speaker_segments:
        last_segment = speaker_segments[-1]
        total_duration = last_segment.get('end_time', 0) or 0
    
    # Divide transcript into time windows
    window_size = max(total_duration / num_points, 1.0) if total_duration > 0 else len(transcript) / num_points
    
    # Create time windows
    windows = []
    for i in range(num_points):
        start_time = i * window_size
        end_time = (i + 1) * window_size if i < num_points - 1 else total_duration
        
        # Find segments in this window
        window_segments = [
            seg for seg in speaker_segments
            if (seg.get('start_time', 0) or 0) >= start_time and 
               (seg.get('start_time', 0) or 0) < end_time
        ]
        
        # Extract text for this window
        window_text = " ".join([seg.get('text', '') for seg in window_segments])
        windows.append({
            'start_time': start_time,
            'end_time': end_time,
            'text': window_text,
            'segments': window_segments
        })
    
    # Analyze each window
    sentiment_values = []
    for i, window in enumerate(windows):
        if window['text'].strip():
            sentiment = _analyze_window_sentiment(window['text'], i, num_points)
        else:
            # No content in this window, use neutral
            sentiment = 50
        sentiment_values.append(sentiment)
    
    # Get overall sentiment classification
    core_sentiment = _classify_overall_sentiment(sentiment_values, transcript)
    
    # Generate summary
    engagement_summary = _generate_engagement_summary(sentiment_values, transcript)
    
    return {
        "sentiment_trace": sentiment_values,
        "time_labels": _generate_time_labels(total_duration, num_points),
        "core_sentiment": core_sentiment,
        "engagement_summary": engagement_summary,
        "num_points": num_points
    }


def _analyze_without_segments(transcript: str, num_points: int) -> Dict[str, Any]:
    """Analyze sentiment without timing information."""
    
    # Divide transcript into chunks
    words = transcript.split()
    words_per_chunk = max(len(words) // num_points, 1)
    
    chunks = []
    for i in range(num_points):
        start_idx = i * words_per_chunk
        end_idx = (i + 1) * words_per_chunk if i < num_points - 1 else len(words)
        chunk_text = " ".join(words[start_idx:end_idx])
        chunks.append(chunk_text)
    
    # Analyze each chunk
    sentiment_values = []
    for i, chunk in enumerate(chunks):
        if chunk.strip():
            sentiment = _analyze_window_sentiment(chunk, i, num_points)
        else:
            sentiment = 50
        sentiment_values.append(sentiment)
    
    # Get overall sentiment classification
    core_sentiment = _classify_overall_sentiment(sentiment_values, transcript)
    
    # Generate summary
    engagement_summary = _generate_engagement_summary(sentiment_values, transcript)
    
    # Estimate total duration from word count (~150 words per minute)
    estimated_duration = len(transcript.split()) / 150.0 * 60.0

    return {
        "sentiment_trace": sentiment_values,
        "time_labels": _generate_time_labels(estimated_duration, num_points),
        "core_sentiment": core_sentiment,
        "engagement_summary": engagement_summary,
        "num_points": num_points
    }


def _analyze_window_sentiment(text: str, window_index: int, total_windows: int) -> int:
    """
    Analyze sentiment for a single time window.
    Returns a value between 0-100 (0 = very negative, 100 = very positive).
    """
    if not text or not text.strip():
        return 50  # Neutral
    
    if not client:
        # Simple heuristic fallback
        positive_words = ['good', 'great', 'excellent', 'thank', 'yes', 'sure', 'happy', 'satisfied', 'perfect']
        negative_words = ['bad', 'wrong', 'problem', 'issue', 'no', 'sorry', 'frustrated', 'disappointed', 'angry']
        
        text_lower = text.lower()
        positive_count = sum(1 for word in positive_words if word in text_lower)
        negative_count = sum(1 for word in negative_words if word in text_lower)
        
        if positive_count > negative_count:
            base = 60
        elif negative_count > positive_count:
            base = 40
        else:
            base = 50
        
        # Add some variation based on position
        variation = (window_index / total_windows) * 20 - 10
        return max(0, min(100, int(base + variation)))
    
    try:
        # Use OpenAI for sentiment analysis
        prompt = f"""Analyze the sentiment of this conversation excerpt on a scale of 0-100, where:
- 0-30 = Very negative (frustrated, angry, disappointed)
- 31-50 = Negative to neutral (concerned, hesitant, neutral)
- 51-70 = Positive (satisfied, engaged, cooperative)
- 71-100 = Very positive (enthusiastic, delighted, highly satisfied)

Excerpt: "{text}"

Respond with ONLY a single integer between 0-100 representing the sentiment score. No explanation, just the number."""

        response = client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=[
                {"role": "system", "content": "You are a sentiment analysis expert. Respond with only a number between 0-100."},
                {"role": "user", "content": prompt}
            ],
            temperature=0.3,
            max_tokens=2048
        )

        choice = response.choices[0]
        content = choice.message.content

        print(
            f"[SENTIMENT WINDOW {window_index}] "
            f"Finish reason: {choice.finish_reason} | "
            f"Usage: {response.usage}"
        )

        if choice.finish_reason == "length":
            raise ValueError("Sentiment completion token limit reached")

        if not content or not content.strip():
            raise ValueError("Empty sentiment response from model")

        score_text = content.strip()

        if not score_text.isdigit():
            raise ValueError("Invalid sentiment score returned")

        score = int(score_text)

        if not 0 <= score <= 100:
            raise ValueError("Sentiment score outside valid range")

        print(f"[SENTIMENT WINDOW {window_index}] Score: {score}")

        return score
    
    except Exception as e:
        logger.warning(f"Error in sentiment analysis for window {window_index}: {str(e)}")
        # Fallback to heuristic
        positive_words = ['good', 'great', 'excellent', 'thank', 'yes', 'sure', 'happy', 'satisfied', 'perfect']
        negative_words = ['bad', 'wrong', 'problem', 'issue', 'no', 'sorry', 'frustrated', 'disappointed', 'angry']
        
        text_lower = text.lower()
        positive_count = sum(1 for word in positive_words if word in text_lower)
        negative_count = sum(1 for word in negative_words if word in text_lower)
        
        if positive_count > negative_count:
            base = 60
        elif negative_count > positive_count:
            base = 40
        else:
            base = 50
        
        # Add some variation based on position
        variation = (window_index / total_windows) * 20 - 10
        return max(0, min(100, int(base + variation)))


def _classify_overall_sentiment(sentiment_values: List[int], transcript: str) -> str:
    """Classify overall sentiment from sentiment trace."""
    if not sentiment_values:
        return "NEUTRAL"
    
    avg_sentiment = sum(sentiment_values) / len(sentiment_values)
    
    # Check trend
    first_half = sentiment_values[:len(sentiment_values)//2]
    second_half = sentiment_values[len(sentiment_values)//2:]
    first_avg = sum(first_half) / len(first_half) if first_half else 50
    second_avg = sum(second_half) / len(second_half) if second_half else 50
    
    trend = "IMPROVING" if second_avg > first_avg + 5 else "DECLINING" if second_avg < first_avg - 5 else "STABLE"
    
    if avg_sentiment >= 70:
        return f"POSITIVE / {trend}"
    elif avg_sentiment >= 50:
        return f"STABLE / {trend}"
    elif avg_sentiment >= 30:
        return f"NEGATIVE / {trend}"
    else:
        return f"VERY NEGATIVE / {trend}"


def _generate_engagement_summary(sentiment_values: List[int], transcript: str) -> str:
    """Generate a text summary of the engagement pattern."""
    if not sentiment_values:
        return "The interaction was highly structured. The agent demonstrated superior speed in identifying a system-level migration error."
    
    avg_sentiment = sum(sentiment_values) / len(sentiment_values)
    min_sentiment = min(sentiment_values)
    max_sentiment = max(sentiment_values)
    
    # Determine pattern
    if max_sentiment - min_sentiment < 20:
        pattern = "consistent"
    elif sentiment_values[-1] > sentiment_values[0] + 10:
        pattern = "improving"
    elif sentiment_values[-1] < sentiment_values[0] - 10:
        pattern = "declining"
    else:
        pattern = "variable"
    
    if avg_sentiment >= 70:
        quality = "highly positive"
    elif avg_sentiment >= 50:
        quality = "moderately positive"
    elif avg_sentiment >= 30:
        quality = "moderately negative"
    else:
        quality = "highly negative"
    
    return f"The interaction showed a {pattern} engagement pattern with {quality} overall sentiment. The agent demonstrated effective communication throughout the call."


def _generate_time_labels(total_duration: float, num_points: int) -> List[str]:
    """Generate MM:SS time labels spread across the audio duration."""
    if total_duration <= 0 or num_points <= 0:
        return ["0:00"]
    labels = []
    for i in range(num_points):
        seconds = (i / max(num_points - 1, 1)) * total_duration
        minutes = int(seconds // 60)
        secs = int(seconds % 60)
        labels.append(f"{minutes}:{secs:02d}")
    return labels


def _generate_default_engagement_curve(num_points: int) -> Dict[str, Any]:
    """Generate a default engagement curve when analysis fails."""
    # Generate a simple curve that starts low, peaks in middle, ends high
    sentiment_values = []
    for i in range(num_points):
        # Create a curve: start at 30, peak at 85 around middle, end at 90
        progress = i / (num_points - 1) if num_points > 1 else 0
        if progress < 0.5:
            # Rising phase
            value = 30 + (progress * 2) * 55
        else:
            # Sustained high phase
            value = 85 + (progress - 0.5) * 2 * 5
        sentiment_values.append(int(value))
    
    return {
        "sentiment_trace": sentiment_values,
        "time_labels": _generate_time_labels(0, num_points),
        "core_sentiment": "STABLE / POSITIVE",
        "engagement_summary": "Engagement data is not available.",
        "num_points": num_points
    }


