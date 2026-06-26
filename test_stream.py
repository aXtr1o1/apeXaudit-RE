import asyncio
from pathlib import Path
from api.transcription_stream import stream_transcribe_audio

async def main():
    audio_path = Path("fuel-docs/Empire/Iyer Lakshmi call.wav")
    async for msg in stream_transcribe_audio(audio_path):
        if msg.get("event") == "transcript_complete":
            print(f"Final duration: {msg.get('duration')}")
            print(f"Final length: {len(msg.get('transcription', ''))}")
            break

asyncio.run(main())
