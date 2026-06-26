import asyncio
from pathlib import Path
from openai import AsyncOpenAI
from api.config import OPENAI_API_KEY
from api.transcription import sanitize_text, sanitize_token_text

async def main():
    client = AsyncOpenAI(api_key=OPENAI_API_KEY)
    audio_file_path = Path("./fuel-docs/Empire/Iyer Lakshmi call.wav")
    with open(audio_file_path, "rb") as audio_file:
        transcript = await client.audio.transcriptions.create(
            file=audio_file,
            model="whisper-1",
            response_format="verbose_json",
            timestamp_granularities=["segment"]
        )
    print(f"Whisper segments: {len(transcript.segments)}")
    if transcript.segments:
        print(f"Whisper duration: {transcript.segments[-1].end}")

if __name__ == "__main__":
    asyncio.run(main())
