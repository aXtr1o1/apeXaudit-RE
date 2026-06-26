import asyncio
from pathlib import Path
from api.transcription import transcribe_audio

async def main():
    result = await transcribe_audio(Path("./fuel-docs/Empire/Iyer Lakshmi call.wav"))
    print(f"Transcription duration: {result['duration']}")
    print(f"Number of segments: {len(result['speaker_segments'])}")

if __name__ == "__main__":
    asyncio.run(main())
