import os
import json
import httpx
import random
import asyncio
import shutil
from pathlib import Path
from pydub import AudioSegment


from app.config.settings import MODE, ELEVENLABS_API_KEY, VOICES_DIR, QUESTIONS_DIR

# Logging setup
if MODE == 'pro':
    from app.config.log import logger
else:
    import logging
    logger = logging.getLogger("uvicorn")
    logger.setLevel(logging.INFO)

# Constants
VOICE_IDS = [
    "e5WNhrdI30aXpS2RSGm1",
    "WZlYpi1yf6zJhNWXih74",
    "ZthjuvLPty3kTMaNKVKb"
]

# Helpers
def find_existing_voice(filename: str) -> Path | None:
    """Search recursively in VOICES_DIR for a file with the same filename"""
    for root, _, files in os.walk(VOICES_DIR):
        if filename in files:
            return Path(root) / filename
    return None


def ensure_voice_structure():
    """Mirror the directory structure of `questions/` into `voices/`"""
    for root, _, _ in os.walk(QUESTIONS_DIR):
        rel_path = Path(root).relative_to(QUESTIONS_DIR)
        target_dir = VOICES_DIR / rel_path
        target_dir.mkdir(parents=True, exist_ok=True)



# Audio post-processing: repeat voice with pause
def repeat_voice_with_pause(filepath: str, pause_ms: int = 1000):
    """Duplicate the audio in-place with a short pause between repeats"""
    try:
        sound = AudioSegment.from_mp3(filepath)
        pause = AudioSegment.silent(duration=pause_ms)
        output = sound + pause + sound
        output.export(filepath, format="mp3")
        logger.info(f"🔁 Repeated voice with {pause_ms/1000:.1f}s pause → {filepath}")
    except Exception as e:
        logger.warning(f"⚠️ Could not repeat audio for {filepath}: {e}")


# ElevenLabs Voice Generation
async def generate_voice(text: str, filepath: Path):
    """Generate a voice file with ElevenLabs for given text if not exists"""
    if filepath.exists():
        return str(filepath)

    headers = {
        "xi-api-key": ELEVENLABS_API_KEY,
        "accept": "audio/mpeg",
        "Content-Type": "application/json"
    }

    chosen_voice_id = random.choice(VOICE_IDS)
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{chosen_voice_id}"

    payload = {
        "text": text,
        "model_id": "eleven_multilingual_v2",
        "voice_settings": {"stability": 0.6, "similarity_boost": 0.75, "speed": 0.8},
    }

    last_exc = None
    for attempt in range(1, 3):  # up to 2 attempts
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                r = await client.post(url, headers=headers, json=payload)
                r.raise_for_status()
                audio_bytes = r.content

            filepath.parent.mkdir(parents=True, exist_ok=True)
            with open(filepath, "wb") as f:
                f.write(audio_bytes)

            logger.info(f"🎤 Voice ------{os.path.basename(filepath)}------ generated successfully")
            return str(filepath)

        except Exception as e:
            last_exc = e
            logger.warning(
                f"⚠️ Attempt {attempt} failed to generate voice with {chosen_voice_id} --- {filepath.name} ---:\n {e}"
            )
            await asyncio.sleep(4 * attempt)  # backoff: 4s, 8s

    logger.error(f"❌ Failed to generate voice {filepath.name} after 2 attempts: {last_exc}")
    return str(filepath)


# Voice Builders (Word / Sentence / Meaning)
async def get_en_word_voice(en_word: str, topic: str = "random", level: int = 1) -> str:
    """Generate/fetch pronunciation for en_word (repeated twice via pydub)"""
    ensure_voice_structure()
    safe_word = en_word.lower().replace(" ", "_")
    folder = VOICES_DIR / topic / f"level_{level:02d}"
    folder.mkdir(parents=True, exist_ok=True)

    filename = f"{safe_word}.mp3"
    filepath = folder / filename

    # Check if file exists elsewhere
    existing = find_existing_voice(filename)
    if existing and not filepath.exists():
        logger.info(f"📦 Found {filename} in {existing}, copying to {filepath}")
        shutil.copy2(str(existing), filepath)
        return str(filepath)

    text = en_word
    await generate_voice(text, filepath)
    repeat_voice_with_pause(str(filepath))
    return str(filepath)


async def get_en_sentence_voice(en_word: str, en_sentence: str, topic: str = "random", level: int = 1) -> str:
    """Generate/fetch pronunciation for en_sentence (repeated twice via pydub)"""
    ensure_voice_structure()
    safe_word = en_word.lower().replace(" ", "_")
    folder = VOICES_DIR / topic / f"level_{level:02d}"
    folder.mkdir(parents=True, exist_ok=True)

    filename = f"{safe_word}_sen.mp3"
    filepath = folder / filename

    text = en_sentence
    await generate_voice(text, filepath)
    repeat_voice_with_pause(str(filepath))
    return str(filepath)


async def get_en_meaning_voice(en_word: str, en_meaning: str, topic: str = "random", level: int = 1) -> str:
    """Generate/fetch pronunciation for en_meaning (repeated twice via pydub)"""
    ensure_voice_structure()
    safe_word = en_word.lower().replace(" ", "_")
    folder = VOICES_DIR / topic / f"level_{level:02d}"
    folder.mkdir(parents=True, exist_ok=True)

    filename = f"{safe_word}_mean.mp3"
    filepath = folder / filename

    text = en_meaning
    await generate_voice(text, filepath)
    repeat_voice_with_pause(str(filepath))
    return str(filepath)


# Sync all voices with question JSON files
async def sync_voices_with_questions(
    question_path: Path | None = None,
    max_files: int | None = None,
):
    """
    Walk through JSON files in questions/ and ensure voices exist for en_word, en_sentence, en_meaning.
    """
    ensure_voice_structure()
    created, skipped = 0, 0
    base_path = QUESTIONS_DIR if question_path is None else QUESTIONS_DIR / question_path
    logger.info(f"🎯 Syncing voices in {base_path}")

    processed_files = 0

    for root, _, files in os.walk(base_path):
        for file in sorted(files):
            if not file.endswith(".json"):
                continue

            processed_files += 1
            if max_files and processed_files > max_files:
                logger.info(f"⏹️  Stopping after {max_files} files (limit reached)")
                logger.info(f"🎵 Voice sync complete: {created} created, {skipped} already existed")
                return

            rel_path = Path(root).relative_to(QUESTIONS_DIR)
            topic = str(rel_path) if rel_path.parts else "random"

            try:
                level_str = file.replace("level_", "").replace(".json", "")
                level = int(level_str.lstrip("0") or "0")
            except ValueError:
                level = 1

            json_path = Path(root) / file
            try:
                with open(json_path, encoding="utf-8") as f:
                    data = json.load(f)
            except Exception as e:
                logger.info(f"⚠️ Skipping {json_path}: {e}")
                continue

            logger.info(f"📂 Processing {json_path} with {len(data)} entries")

            for item in data:
                en_word = item.get("en_word")
                en_sentence = item.get("en_sentence")
                en_meaning = item.get("en_meaning")

                if not en_word:
                    continue

                safe_word = en_word.lower().replace(" ", "_")
                folder = VOICES_DIR / topic / f"level_{level:02d}"
                folder.mkdir(parents=True, exist_ok=True)

                # Word voice
                word_file = folder / f"{safe_word}.mp3"
                if word_file.exists():
                    skipped += 1
                else:
                    await get_en_word_voice(en_word, topic, level)
                    created += 1
                    await asyncio.sleep(0.3)

                # Sentence voice
                if en_sentence:
                    sen_file = folder / f"{safe_word}_sen.mp3"
                    if sen_file.exists():
                        skipped += 1
                    else:
                        await get_en_sentence_voice(en_word, en_sentence, topic, level)
                        created += 1
                        await asyncio.sleep(0.3)

                # Meaning voice
                if en_meaning:
                    mean_file = folder / f"{safe_word}_mean.mp3"
                    if mean_file.exists():
                        skipped += 1
                    else:
                        await get_en_meaning_voice(en_word, en_meaning, topic, level)
                        created += 1
                        await asyncio.sleep(0.3)

    logger.info(f"🎵 Voice sync complete: {created} created, {skipped} already existed")
