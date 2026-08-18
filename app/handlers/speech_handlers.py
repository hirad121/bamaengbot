import asyncio
from io import BytesIO
import httpx
import random
from telegram import InputFile, Update
from telegram.error import TelegramError
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from app.config.settings import ELEVENLABS_API_KEY
from app.utils.command_utils import safe_send_message, safe_telegram_call, sync_username, is_user_blocked, handle_max_users_limit, check_request_limit, is_first_time_user, clear_input_flags
from app.config.log import logger

from app.db.database_helper import fetch_one, execute

# List of candidate voice IDs
VOICE_IDS = [
    "e5WNhrdI30aXpS2RSGm1",
    "WZlYpi1yf6zJhNWXih74",
    "ZthjuvLPty3kTMaNKVKb"
]


async def handle_speech_text(update, context, text: str):
    user_id = update.effective_user.id

    # Fetch current quota
    row = await fetch_one(
        "SELECT characters_left FROM user_stats WHERE user_id = ?",
        (user_id,),
    )
    logger.info("\n------112------ handle_speech_text SELECT characters_left FROM user_stats\n")

    if not row:
        await safe_send_message(update, "⚠️ User not found")
        return

    characters_left = row[0] or 0
    if len(text) > characters_left:
        await safe_send_message(
            update,
            f"⚠️ You only have {characters_left} characters left\nPress /speech and try shorter text"
        )
        return

    # Step 1: Temporary wait message
    wait_msg = await safe_telegram_call(
        lambda: context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="⏳ Please wait ..."
        )
    )
    
    chosen_voice_id = random.choice(VOICE_IDS)

    # Step 2: Generate voice
    headers = {
        "xi-api-key": ELEVENLABS_API_KEY,
        "accept": "audio/mpeg",
        "Content-Type": "application/json"
    }
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{chosen_voice_id}"
    payload = {
        "text": text,
        "model_id": "eleven_multilingual_v2",
        "voice_settings": {"stability": 0.6, "similarity_boost": 0.75, "speed": 0.8}
    }

    
    audio_bytes = None
    for attempt in range(1, 4):
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                r = await client.post(url, headers=headers, json=payload)
                r.raise_for_status()
                audio_bytes = r.content
                logger.info(f"✅ Voice generated on attempt {attempt}")
                break
        except Exception as e:
            logger.warning(f"⚠️ Attempt {attempt} failed: {e}")
            await asyncio.sleep(3 * attempt)  # backoff: 3s, 6s, 9s

    # Step 3: Delete wait message
    try:
        await context.bot.delete_message(
            chat_id=update.effective_chat.id,
            message_id=wait_msg.message_id
        )
    except Exception as e:
        logger.warning(f"⚠️ Could not delete wait message: {e}")

    if not audio_bytes:
        await safe_send_message(update, "❌ Failed to generate voice\nPlease try agian later")
        return

    # Step 4: Send audio
    audio_file = BytesIO(audio_bytes)
    audio_file.name = "BaMaEng_bot-speech.mp3"

    try:
        await context.bot.send_audio(
            chat_id=update.effective_chat.id,
            audio=InputFile(audio_file),
            title="BaMaEng_bot",
            performer="🎧 Text to Speech",
        )
    except TelegramError as e:
        await safe_send_message(update, "⚠️ Could not send audio")
        return

    # Step 5: Deduct quota
    new_left = characters_left - len(text)
    await execute(
        "UPDATE user_stats SET characters_left = ? WHERE user_id = ?",
        (new_left, user_id),
    )
    # logger.info("\n------113------ handle_speech_text UPDATE user_stats SET characters_left\n")

    confirm_msg = await safe_telegram_call(
        lambda: context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=f"✅ Done\\! You now have {new_left} characters left",
            parse_mode=ParseMode.MARKDOWN_V2,
        )
    )

    await asyncio.sleep(4)
    try:
        await context.bot.delete_message(
            chat_id=update.effective_chat.id,
            message_id=confirm_msg.message_id
        )
    except Exception as e:
        logger.warning(f"⚠️ Could not delete confirmation message: {e}")

#___________________________________________________________________________________________

async def speech(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    user_id = user.id

    # sync the latest username
    await sync_username(user)

    clear_input_flags(context)

    if await is_user_blocked(user_id):
        return
    
    if await handle_max_users_limit(update, context, user_id):
        return
    
    # if not await check_request_limit(update, context, user_id, user.username):
    #     return

    if await is_first_time_user(user_id):
        await safe_send_message(update,"🔒 Please type /start to begin using the bot")
        return
    
    # Check has_completed_count threshold for /speech
    row = await fetch_one(
        "SELECT has_completed_count FROM user_stats WHERE user_id = ?",
        (user_id,),
    ) 

    if not row or row[0] < 27:
        return


    row = await fetch_one(
        "SELECT member_stat, characters_left FROM user_stats WHERE user_id = ?",
        (user_id,),
    )
    # logger.info("\n------111------ speech SELECT member_stat, characters_left FROM user_stats\n")

    if not row:
        return
    
    logger.info(f"🎯 User {user_id} entered speech")

    characters_left = row[1] or 0
    if characters_left <= 0:
        await safe_send_message(update, "⚠️ You have no characters left for speech")
        return

    context.user_data["awaiting_speech_text"] = True
    await safe_send_message(
        update,
        f"🗣️ Please enter English text \\(max {characters_left} characters\\): "
    )

#___________________________________________________________________________________________
