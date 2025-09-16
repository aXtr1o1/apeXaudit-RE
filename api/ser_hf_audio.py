from __future__ import annotations

import json
import mimetypes
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Tuple

import boto3
from dotenv import load_dotenv

load_dotenv()


BASE_LABELS = [
    "angry",
    "fearful",
    "happy",
    "neutral",
    "surprised",
    "sad",
    "disgust",
]


def _title_label(lab: str) -> str:
    mapping = {
        "angry": "Angry",
        "disgust": "Disgust",
        "fear": "Fear",
        "fearful": "Fear",
        "happy": "Happy",
        "neutral": "Neutral",
        "sad": "Sad",
        "sadness": "Sad",
        "surprised": "Surprised",
        "surprise": "Surprised",
    }
    return mapping.get((lab or "").lower().strip(), (lab or "").title())


@lru_cache(maxsize=1)
def _get_sagemaker_client():
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "us-east-1"
    aws_access_key_id = os.getenv("AWS_ACCESS_KEY_ID")
    aws_secret_access_key = os.getenv("AWS_SECRET_ACCESS_KEY")

    kwargs: Dict[str, Any] = {"region_name": region}
    # Use explicit creds if provided; otherwise rely on default provider chain
    if aws_access_key_id and aws_secret_access_key:
        kwargs.update(
            {
                "aws_access_key_id": aws_access_key_id,
                "aws_secret_access_key": aws_secret_access_key,
            }
        )
    return boto3.client("sagemaker-runtime", **kwargs)


def _detect_mime(path: Path) -> str:
    mt, _ = mimetypes.guess_type(str(path))
    # Reasonable defaults for common audio
    return mt or ("audio/wav" if path.suffix.lower() in {".wav"} else "audio/mpeg")


def _invoke_endpoint(audio_path: Path) -> Any:
    # Use the provided SageMaker endpoint for speech emotion recognition
    endpoint_name = os.getenv("SAGEMAKER_SER_ENDPOINT_NAME", "huggingface-pytorch-inference-2025-09-06-09-20-51-075")
    if not endpoint_name:
        raise RuntimeError("SAGEMAKER_SER_ENDPOINT_NAME not set in environment")
    
    client = _get_sagemaker_client()
    with audio_path.open("rb") as f:
        payload = f.read()
    content_type = _detect_mime(audio_path)
    
    try:
        resp = client.invoke_endpoint(
            EndpointName=endpoint_name, 
            ContentType=content_type, 
            Body=payload,
            Accept='application/json'
        )
        body = resp.get("Body")
        text = body.read().decode("utf-8") if hasattr(body, "read") else str(body)
        
        # Parse JSON response
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            # Try alternative parsing for different response formats
            try:
                # Some endpoints return Python-like literals
                return json.loads(text.replace("'", '"'))
            except Exception:
                # If all parsing fails, return the raw text for debugging
                print(f"Warning: Could not parse SER response: {text[:200]}...")
                return {"error": "parse_failed", "raw_response": text[:500]}
    except Exception as e:
        print(f"Error calling SageMaker SER endpoint {endpoint_name}: {str(e)}")
        raise


def predict_emotion_distribution(audio_path: Path) -> List[Dict[str, Any]]:
    """Call the SageMaker endpoint and return a list of {label, score}.

    Expected formats supported:
    - List of objects: [{"score": 0.98, "label": "angry"}, ...]
    - Dict with key 'predictions': same list under that key
    - Any other format -> empty list
    """
    try:
        result = _invoke_endpoint(audio_path)
        if isinstance(result, list):
            items = result
        elif isinstance(result, dict) and "predictions" in result:
            items = result["predictions"]
        else:
            items = []
        out: List[Dict[str, Any]] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            label = str(it.get("label", "")).strip().lower()
            score = float(it.get("score", 0.0))
            if label:
                out.append({"label": label, "score": score})
        # Ensure all base labels exist at least with 0 score to simplify fusion later
        seen = {o["label"] for o in out}
        for bl in BASE_LABELS:
            if bl not in seen:
                out.append({"label": bl, "score": 0.0})
        # Sort by score descending
        out.sort(key=lambda x: x.get("score", 0.0), reverse=True)
        return out
    except Exception:
        return []


def predict_emotion_hf_audio(audio_path: Path) -> Tuple[str, float]:
    """Compatibility wrapper: returns (label, confidence) using SageMaker SER.

    Falls back to ("Neutral", 0.5) on error or empty response.
    """
    items = predict_emotion_distribution(audio_path)
    if not items:
        return ("Neutral", 0.5)
    top = items[0]
    return (_title_label(top.get("label", "Neutral")), float(top.get("score", 0.5)))
