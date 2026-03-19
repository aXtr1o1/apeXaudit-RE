import os
import io
import json
import base64
import numpy as np
import librosa
from transformers import pipeline

def model_fn(model_dir):
    model_id ="firdhokk/speech-emotion-recognition-with-openai-whisper-large-v3"

    pipe = pipeline(
        task="audio-classification",
        model=model_id
    )

    return {"pipeline": pipe}

def input_fn(request_body, request_content_type):
    if request_content_type != "application/json":
        raise ValueError(f"Unsupported content type: {request_content_type}")
    return json.loads(request_body)

def predict_fn(data, context):
    pipe = context["pipeline"]

    if "audio" in data:
        audio_bytes = base64.b64decode(data["audio"])
        audio_arr, sr = librosa.load(io.BytesIO(audio_bytes), sr=16000, mono=True)
        audio_arr = np.asarray(audio_arr, dtype=np.float32)

    elif "inputs" in data and "raw" in data["inputs"] and "sampling_rate" in data["inputs"]:
        audio_arr = np.asarray(data["inputs"]["raw"], dtype=np.float32)
        sr = int(data["inputs"]["sampling_rate"])

    elif "raw" in data and "sampling_rate" in data:
        audio_arr = np.asarray(data["raw"], dtype=np.float32)
        sr = int(data["sampling_rate"])

    else:
        raise ValueError("Expected either 'audio' base64 or 'raw' + 'sampling_rate'")

    if audio_arr.ndim != 1:
        raise ValueError(f"Expected 1D mono waveform, got shape {audio_arr.shape}")

    result = pipe({
        "raw": audio_arr,
        "sampling_rate": sr
    })

    return result

def output_fn(prediction, accept):
    return json.dumps(prediction)