from __future__ import annotations
import json, mimetypes, os, io
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Tuple

import boto3
import librosa
import soundfile as sf
from dotenv import load_dotenv
load_dotenv(override=True)

BASE_LABELS = ["angry","fearful","happy","neutral","surprised","sad","disgust"]

CONTENT_TYPE = "audio/x-audio"   # <-- critical for HF audio endpoints
MAX_PAYLOAD_BYTES = int(5.5 * 1024 * 1024)  # stay under InvokeEndpoint limit

def _title_label(lab: str) -> str:
    mapping = {"angry":"Angry","disgust":"Disgust","fear":"Fear","fearful":"Fear",
               "happy":"Happy","neutral":"Neutral","sad":"Sad","sadness":"Sad",
               "surprised":"Surprised","surprise":"Surprised"}
    return mapping.get((lab or "").lower().strip(), (lab or "").title())

@lru_cache(maxsize=1)
def _rt_client():
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "us-east-1"
    kwargs: Dict[str, Any] = {"region_name": region}
    if os.getenv("AWS_ACCESS_KEY_ID") and os.getenv("AWS_SECRET_ACCESS_KEY"):
        kwargs.update(
            aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID"),
            aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY"),
        )
    return boto3.client("sagemaker-runtime", **kwargs)

def _invoke_bytes(endpoint_name: str, payload: bytes) -> Any:
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise ValueError(f"Audio payload is {len(payload)/1024/1024:.2f} MB; must be <= ~5–6 MB for InvokeEndpoint.")
    resp = _rt_client().invoke_endpoint(
        EndpointName=endpoint_name,
        ContentType=CONTENT_TYPE,   # <-- force this
        Accept="application/json",
        Body=payload,
    )
    body = resp["Body"].read().decode("utf-8", "ignore")
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        # try very light fix for single quotes
        try:
            return json.loads(body.replace("'", '"'))
        except Exception:
            return {"raw": body}

def _to_wav_pcm16_mono_16k_bytes(audio_path: Path) -> bytes:
    """Load arbitrary audio and return 16 kHz mono PCM16 WAV bytes.

    This normalizes container/codec differences (e.g., m4a/mp3) to a format
    consistently accepted by HF audio models behind SageMaker endpoints.
    """
    # Load with resampling and mono mixdown
    y, sr = librosa.load(str(audio_path), sr=16000, mono=True)
    # Write to in-memory WAV (PCM16)
    buf = io.BytesIO()
    sf.write(file=buf, data=y, samplerate=16000, format="WAV", subtype="PCM_16")
    return buf.getvalue()

def predict_emotion_distribution(audio_path: Path, endpoint_env="SAGEMAKER_SER_ENDPOINT_NAME") -> List[Dict[str, Any]]:
    endpoint_name = os.getenv(endpoint_env, "whisper-ser-endpoint")
    if not endpoint_name:
        raise RuntimeError("Set SAGEMAKER_SER_ENDPOINT_NAME in env")

    # Normalize to WAV PCM16 mono @16k to avoid "Malformed soundfile" at endpoint
    try:
        payload = _to_wav_pcm16_mono_16k_bytes(audio_path)
    except Exception:
        # Fallback to raw bytes if conversion somehow fails
        with audio_path.open("rb") as f:
            payload = f.read()

    try:
        result = _invoke_bytes(endpoint_name, payload)
    except Exception as e:
        print(f"[SER] invoke error: {e}")
        return [{"label": "neutral", "score": 0.5}]  # graceful fallback

    if isinstance(result, list):
        items = result
    elif isinstance(result, dict) and "predictions" in result:
        items = result["predictions"]
    else:
        items = []

    out: List[Dict[str, Any]] = []
    for it in items:
        if isinstance(it, dict):
            lab = str(it.get("label", "")).strip().lower()
            sc = float(it.get("score", 0.0))
            if lab:
                out.append({"label": lab, "score": sc})

    # ensure all labels present
    seen = {o["label"] for o in out}
    for bl in BASE_LABELS:
        if bl not in seen:
            out.append({"label": bl, "score": 0.0})

    out.sort(key=lambda x: x["score"], reverse=True)
    return out

def predict_emotion_hf_audio(audio_path: Path) -> Tuple[str, float]:
    items = predict_emotion_distribution(audio_path)
    top = items[0] if items else {"label": "neutral", "score": 0.5}
    return _title_label(top["label"]), float(top["score"])
