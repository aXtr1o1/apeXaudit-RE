import asyncio
from pathlib import Path
from api.transcription_stream import stream_transcribe_audio

async def main():
    async for event in stream_transcribe_audio(Path("./fuel-docs/Empire/Iyer Lakshmi call.wav")):
        if event.get("event") == "transcript_complete":
            print(f"Stream duration: {event['duration']}")
            print(f"Stream segments: {len(event['speaker_segments'])}")

if __name__ == "__main__":
    asyncio.run(main())
