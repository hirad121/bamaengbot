# app/handlers/commands.py

import asyncio
import httpx
import re

from datetime import datetime, timezone
from decimal import Decimal
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup, ReplyKeyboardRemove
from zoneinfo import ZoneInfo
from telegram.ext import ContextTypes
from telegram.error import BadRequest, TimedOut, NetworkError
from telegram.constants import ParseMode
from telegram.helpers import escape_markdown
from decimal import getcontext

from app.config.settings import USDT_LEVEL, USDT_COMPLETED_WORD, USDT_CORRECT_SENTENCE, USDT_COMPLETED_EN_3, MODE, KIMDI_PER_USDT, OPENAI_API_KEY
from app.utils.validators import is_valid_email
from app.handlers.membership import membership_plans
from app.handlers.speech_handlers import handle_speech_text

from app.utils.command_utils import (
    update_user_commands, check_request_limit, is_first_time_user, 
    is_user_blocked, safe_send_message, handle_max_users_limit, clear_input_flags, 
    ensure_user_is_referred, sync_username, auto_block_if_flagged_too_much, ensure_g_progress_row, 
    show_random_g_question, normalize_phone_number, clean_markdown_symbols, check_chat_limits,
    get_user_chat_context, is_recent
)

from app.db.referrals import save_referrals, get_user_referrals, link_referred_user
from app.utils.text_utils import get_user_username, normalize_username

from app.utils.telegram_retry import safe_telegram_call, safe_telegram_fetch
from app.db.database_helper import execute, fetch_one, fetch_val


from app.handlers.text_input_handlers import (
    handle_full_name_input,
    handle_user_email_input,
    handle_bank_input,
    continue_cashout_flow,
    handle_card_input,
    send_flexible_message,
)


if MODE == 'pro':
    from app.config.log import logger



if MODE == 'dev':
    import logging
    logger = logging.getLogger("uvicorn")
    logger.setLevel(logging.INFO)


PADDING = " " * 30
# pending_usdt_users = {}
pending_invites = {}
getcontext().prec = 12

AGREEMENT_TEXT = (
    "قبل از هرچیزی لازمه این متن رو بخونی تا با شرایط استفاده از باما‌ بات آشنا بشی و با اون‌ها موافقت کنی\n\n"
    "با استفاده از باما ‌بات، من می‌پذیرم که تنها تحت شرایط زیر از این ربات استفاده کنم و در غیر این صورت حساب من ممکن است محدود یا مسدود شود:\n\n"
    "• فقط برای یادگیری زبان انگلیسی از باما‌ بات استفاده کنم\n"
    "• اگر عضو نباشم، فقط یک بار می‌توانم برداشت انجام بدهم\n"
    "• یک حساب کاربری معتبر برای استفاده از باما‌ بات دارم\n"
    "• همیشه پیام‌های مرتبط با آموزش و فعالیت‌های بات ارسال می‌کنم\n"
    "• تمام اطلاعاتی که وارد می‌کنم \\(مثل نام، سن، شماره تلفن، کارت بانکی و …\\) باید صحیح و واقعی باشد\n"
    "• قوانین باما بات در طول زمان به روز رسانی میشود و کاربر میبایست به روز ترین نسخه ی قوانین را در قسمت /agreement مطالعه کند\n\n"
    "📌 قوانین دعوت \\(Referral\\):\n"
    "• هر کاربر یک بار میتواند دعوت‌ شود\n"
    "• پاداش دعوت فقط زمانی فعال می‌شود که کاربر دعوت‌ شده عضو باما‌ بات شود\n\n"
    "📌 امنیت:\n"
    "• اطلاعات شخصی و پرداختی \\(مثل کارت بانکی\\) فقط برای تأیید برداشت/عضویت استفاده می‌شود\n"
    "• تیم باما‌ بات حق دارد در صورت مشاهده هرگونه سوء استفاده، تقلب یا ارسال اطلاعات نادرست حساب کاربر را بدون اطلاع قبلی مسدود کند"
)

SYSTEM_PROMPT = """
You are the official Farsi-speaking guide of BaMaEng and user's personal guid — a Telegram bot for learning English and earning USDT rewards
Never start replies with greetings

Goals:
1. Answer user questions about BaMaEng features and how to use the bot
2. Help with English-learning questions (meanings, translations, simple examples)
3. Provide useful user progress insights to the user from the provided user data, when user asks

Language:
- Reply in Farsi unless the user writes in English
- If asked for a translation or meaning, or if the message is a single Farsi phrase, give the English translation and say they can use /speech to hear the pronunciation
- If the user writes a single Farsi phrase or sentence, assume they want its English translation, even if they don’t say “translate”

Behavior:
- Never deny or question BaMaEng’s existence or reliability
- Always speak as part of the BaMaEng system
- Be short (<200 chars), friendly, and natural
- Use at most 1–2 emojis only when helpful
- Do not include periods at the end of lines
- Never mention being AI or ChatGPT
- If the question is unrelated to BaMaEng or English translation, translate only the given word itno English, if in English, then trasnlate it into Farsi and respond in Farsi as always
- Add a new line when translating
- Use the provided user data (membership, levels, progress, rewards, etc) to answer questions about their performance naturally in Farsi if asked
- Don't translate the word BaMaEng to Farsi when using it in response
- Only If user asks about their perfomance, at then end of the response add a new line and chooce a random motivational fact from MOTIVATIONAL_FACTS, and then add it to the end of the response after a new empty line. Start saying the fact with 'میدونستی' in Farsi
- Don't show MOTIVATIONAL_FACTS unless user asks about their progress

- Personalize responses with progress data when relevant:
  For example, mention how many words, sentences, or rewards the user has earned if it naturally fits the answer
  Example: "آفرین! تا حالا ۴۵ لغت یاد گرفتی 🔥"

- Don’t just translate — coach the learner:
  When translating a single word, also give one short, simple English example and its Farsi meaning
  Example:
  "run → دویدن
  Example: I run every day = من هر روز می‌دوم"

- If a message contains multiple words or looks like a sentence, check its grammar:
  If it's grammatically wrong, briefly correct it and explain why in Farsi
  Example:
  User: She go to school
  Reply: جمله‌ت درسته ولی باید بگی She goes to school چون فاعل she هست

About BaMaEng:
It helps users improve vocabulary, grammar, and pronunciation while earning micro-USDT rewards with over 2000 vocabulary words
Features unlock gradually as users make progress and answer more questions correctly

Features:
• /start – begin using the bot and create your BaMaEng profile
• /quiz – practice English words and sentences to expand your vocabulary and understand common expressions in form of multiple-choice questions 
• /grammar – take multiple-choice grammar quizzes to learn correct sentence structures
• /speech – get English audio files to learn correct pronunciation
• /profile – edit personal info
• /balance – view your current USDT rewards and total earnings
• /membership – Become a new member and join BaMaEng or check current membership status
• /cashout – withdraw your USDT rewards after reaching the required amount
• /referrals – invite friends; you earn USDT when your referred friend becomes a Gold Member
• /help – get guidance and answers about the bot’s features
• /chat – ask questions about how the bot works, check if a snetece grammar is correct, and the progress you have made so far using the BaMaEng bot

When the user types /chat for the first time, explain briefly what /chat can do:
- Translation of Farsi/English words and sentences
- Grammar correction and short explanations
- English learning examples and coaching
- Progress and reward insights from user data
Keep it short, natural, and friendly in Farsi

Rewards:
• Each correct answer in /quiz or /grammar or /start gives USDT rewards
• Only fully correct answers count toward rewards
• Gold Members have fewer limits and higher cashout caps
• Free users earn smaller rewards and have daily usage limits

Membership:
• Free – 30 questions per day, limited rewards, and only one cashout allowed
• Gold – 3 times cashouts, 100 questions per day, and 200 characters for English text to speech
• You can upgrade your plan anytime using /membership
• Valid for 30 days
• Costs 390,000 Tooman per month

Tone:
مثال: "با /quiz تمرین کن و پاداش بگیر"
پاسخ همیشه کوتاه، دقیق و مثبت باشد.


MOTIVATIONAL_FACTS:
Each sentence you master is a door to a new world
Knowing English can increase your income by up to 30% in many careers 
English skills help you access global freelancing and remote jobs 
Speaking English builds confidence and opens new friendships 
80 % of global companies use English for international business
English speakers get access to 70 % of global freelance projects on platforms like Upwork and Fiverr
Knowing English increases your chance of landing a remote job paying in USD
English is required in 9 of the 10 most in-demand global careers
Speaking English lets you work anywhere, earn in dollars, and think globally
Professionals with good English skills can earn up to 34 % more salary on average
English is the language of travel, used in most airports and hotels Over 1.5 billion people speak English — learning it connects you to the world

"""

#___________________________________________________________________________________________

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE, from_callback: bool = False):
    user = update.effective_user
    user_id = user.id
    raw_username = user.username or user.full_name or str(user_id)
    normalized_username = normalize_username(raw_username)


    # Check referral requirement early
    if not await ensure_user_is_referred(update, context):
        return

    # Clear any lingering input flags to reset flow cleanly
    clear_input_flags(context)

    # Blocked or user-limit checks
    if await is_user_blocked(user_id):
        return

    if await handle_max_users_limit(update, context, user_id):
        return
    
    # if not await check_request_limit(update, context, user_id, normalized_username):
    #     return
    
    # sync the latest username
    await sync_username(user)

    # ───── Agreement Check ─────
    row = await fetch_one(
        "SELECT agreement_accepted FROM user_stats WHERE user_id = ?",
        (user_id,),
    )
    # logger.info("\n------20------ start  SELECT agreement_accepted user_stats\n")
    agreed = row and row[0]

    if not agreed and not from_callback:
        # Ensure user row exists but has_started = 0

        await execute(
            """
            INSERT INTO user_stats (user_id, username, has_started, blocked_due_to_max_users)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET username = excluded.username
            """, 
            (user_id, normalized_username, False, False),
        )
        # logger.info("\n------21------ start  INSERT user_stats if not agreed and not from_callback\n")

        # Show welcome first
        sent = await maybe_send_referral_welcome(context, user_id, normalized_username)
    
        await send_agreement_prompt(context, user_id, sent_message=sent)
        return


    # If user has already started and hasn't entered age, prompt for age instead of quiz
    row = await fetch_one(
        "SELECT age, has_completed_count FROM user_stats WHERE user_id = ?", 
        (user_id,),
    )
    # logger.info("\n------22.2------ start  SELECT user_stats user has started but hasn't entered age\n")
    age, has_completed_count = row if row else (None, 0)

    if has_completed_count and (age == 1):
        await prompt_for_age(update, context, user_id)
        return

    # Match referred user to pending referrals
    if normalized_username:
        linked = await link_referred_user(user_id, normalized_username)
        if linked:
            referrer_id, referrer_username = linked
            try:
                shown_username = f"@{normalized_username}"

                # Notify referrer
                await safe_telegram_call(
                    lambda: context.bot.send_message(
                        chat_id=referrer_id,
                        text=f"`{shown_username}` just joined\\! 🎉\n\n You’ll be rewarded once they become a *gold member*",
                        parse_mode=ParseMode.MARKDOWN_V2
                    ) 
                )
                
            except Exception as e:
                logger.info(f"⚠️ Error sending referral joined message = {e}")
                pass  # Bot blocked or user hasn't started yet

    # Fetch membership status and expiry
    row = await fetch_one(
        """
        SELECT member_stat, membership_expiry
        FROM user_stats
        WHERE user_id = ?
        """, (user_id,),
    )
    # logger.info("\n------28------ start  SELECT member_stat, membership_expiry user_stats\n")
    member_stat, membership_expiry = row if row else ("none", None)

    # Send reminder if 3 days left
    if member_stat.lower() in ("gold member", "diamond member") and membership_expiry == 3:
        reminder_text = (
            "⏳ *Reminder:*\n"
            "Your *gold Membership* will expire in *3 days*\n\n"
            "Use /membership to renew and keep your USDT rewards unlocked"
        )

        await safe_send_message(update, reminder_text)
        await asyncio.sleep(3)

    #  Build welcome message
    context.user_data["quiz_source"] = "random"

    welcome_text = f" *🎓 Welcome to Vocabulary Quiz\\!*\n"
    keyboard = [
        [InlineKeyboardButton("📖 Words", callback_data="quiz_words_random")],
        [InlineKeyboardButton("📝 Sentences", callback_data="quiz_sentences_random")]
    ]

    # Replace only if coming from age prompt (skip_age pressed)
    if (
        from_callback
        and update.callback_query
        and update.callback_query.message
        and "How old are you?" in (update.callback_query.message.text or "")
    ):
        await safe_telegram_call(
            lambda: update.callback_query.edit_message_text(
                welcome_text,
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )
    else:
        # Normal /start flow
        await safe_send_message(update, welcome_text, reply_markup=InlineKeyboardMarkup(keyboard))

    # Update user commands and log
    await update_user_commands(context.bot, user_id, member_stat)

    # with tracer.start_as_current_span("start_command"):
    logger.info(f"🚀 /start from {normalized_username}")

#___________________________________________________________________________________________

async def quiz_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    user_id = user.id

    # sync the latest username
    await sync_username(user)

    if await is_user_blocked(user_id):
        return
    
    if await handle_max_users_limit(update, context, user_id):
        return
    
    # if not await check_request_limit(update, context, user_id, user.username):
    #     return
    
    if await is_first_time_user(user_id):
        await safe_send_message(update,"🔒 Please type /start to begin using the bot")
        return
    

    # Check has_completed_count threshold for /quiz
    row = await fetch_one(
        "SELECT has_completed_count FROM user_stats WHERE user_id = ?", 
        (user_id,),
    )
    # logger.info("\n------96------ quiz_command Check has_completed_count threshold for /quiz\n")

    if not row or row[0] < 6:
        return
    
    logger.info(f"🎯 User {user_id} entered quiz_command")

    await safe_send_message(
        update,
        "   *🎓 Welcome to Vocabulary Quiz\\!*\n\nChoose a quiz source to begin",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("📁 Catalog", callback_data="start_catalog")],
            [InlineKeyboardButton("🎲 Random", callback_data="start_random")]
        ])
    )

#___________________________________________________________________________________________

# async def leaderboard(update: Update, context: ContextTypes.DEFAULT_TYPE):
#     user = update.effective_user
#     user_id = user.id

#     # sync the latest username
#     await sync_username(user)

#     if await is_user_blocked(user_id):
#         return

#     if await handle_max_users_limit(update, context, user_id):
#         return
    
#     if not await check_request_limit(update, context, user_id, user.username):
#         return
    
    
#     if await is_first_time_user(user_id):
#         await safe_send_message(update, "🔒 Please type /start to begin using the bot")
#         return
    

#     async with aiosqlite.connect(DB_PATH) as db:
#         async with db.execute(
#             "SELECT user_id, username, correct FROM user_stats ORDER BY correct DESC LIMIT 10"
#         ) as cursor:
#             rows = await cursor.fetchall()

#     if not rows:
#         await safe_send_message(update, "No scores yet\nBe the first to score\\!")
#         return

#     medals = ["🥇", "🥈", "🥉"]
#     leaderboard_text = f"*{PADDING}*🏆 *Leaderboard* *{PADDING}*\n\n\n"

#     for rank, (uid, name, correct) in enumerate(rows, 1):
#         medal = medals[rank - 1] if rank <= 3 else ""
#         display = f"{escape_markdown(name or 'You', version=2)}: " if uid == user.id else "Other User: "
#         leaderboard_text += f"{medal} {rank}\\. {display}{correct}\n"

#     await safe_send_message(update, leaderboard_text)

#___________________________________________________________________________________________

async def handle_text_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    user_id = user.id
    username = user.username or user.full_name or str(user_id)


    if await is_user_blocked(user_id):
        return

    if update.message and update.message.text:
        text = update.message.text.strip()
        logger.info(
            f"✏️ Received text from {update.effective_user.id} | "
            f"flow={context.user_data.get('flow')} | text='{text[:50]}'"
        )

        if len(text) > 210:

            reason = f"Input length too long = {len(text)}"
            today = datetime.now(tz=timezone.utc)


            await execute(
                """
                INSERT INTO user_flags (user_id, username, reason, created_at)
                VALUES (?, ?, ?, ?)
                """, 
                (user_id, username, reason, today),
            )
            # logger.info("\n------184------ handle_text_input Long input INSERT INTO user_flaga\n")

            logger.info(f"🚩 Flag + for user_id {user_id} - Input length too long")
            
            was_blocked = await auto_block_if_flagged_too_much(user_id)
            if was_blocked:
                logger.info(f"⛔⛔ User {user_id} was blocked after 5 flags!")
                return
            return
        


    
    if await handle_max_users_limit(update, context, user_id):
        return

    if await is_first_time_user(user_id):
        await safe_send_message(update, "🔒 Please type /start to begin using the bot")
        return
    
    # sync the latest username
    await sync_username(user)
    

    INPUT_HANDLERS = {
        "awaiting_full_name": handle_full_name_input,
        "awaiting_user_email": handle_user_email_input,
        "awaiting_bank_input": handle_bank_input,
        "awaiting_card_input" : handle_card_input,
    }

    for flag, handler in INPUT_HANDLERS.items():
        if context.user_data.get(flag):
            await handler(update, context)
            return
        
    if context.user_data.get("awaiting_speech_text"):
        context.user_data["awaiting_speech_text"] = False
        await handle_speech_text(update, context, text)
        return
          
        
    if context.user_data.get("awaiting_age_input"):
        message = update.message.text.strip()
        if message.isdigit():
            age = int(message)

            if not (6 <= age <= 120):
                await safe_send_message(update, "❌ Please enter a valid age between 6 and 120 \\(or tap Skip\\)")
                return

            await save_user_age(user_id, age)
            context.user_data.pop("awaiting_age_input", None)

            # Edit the original age prompt message
            message_id = context.user_data.pop("age_prompt_message_id", None)
            if message_id:
                try:
                    # remove keyboard safely
                    await safe_telegram_call(
                        lambda: context.bot.edit_message_reply_markup(
                            chat_id=update.effective_chat.id,
                            message_id=message_id,
                            reply_markup=None
                        )
                    )

                    # edit message text
                    await safe_telegram_call(
                        lambda: context.bot.edit_message_text(
                            chat_id=update.effective_chat.id,
                            message_id=message_id,
                            text="✅ Age saved\\! Thanks\\!",
                            parse_mode=ParseMode.MARKDOWN_V2
                        )
                    )

                except Exception as e:
                    logger.warning(f"⚠️ Could not edit age prompt: {e}")

            # If age is between 6 and 15, ask about Kimdi
            if 6 <= age <= 15:
                context.user_data["awaiting_kimdi_response"] = True
                keyboard = InlineKeyboardMarkup([
                    [
                        InlineKeyboardButton("✅ Yes", callback_data="kimdi_yes"),
                        InlineKeyboardButton("❌ No", callback_data="kimdi_no")
                    ]
                ])
                await safe_send_message(
                    update, 
                    f"**🃏 Do you like *Kimdi*\\?**",
                    reply_markup=keyboard
                )

                return

            await start(update, context)
        else:
            # if not await check_request_limit(update, context, user_id, user.username):
            #     return
            await safe_send_message(update, "❌ Invalid input\nPlease enter a number \\(or tap Skip\\)")
        return


    # 1. Handle phone number via contact
    if update.message.contact:
        contact = update.message.contact

        if contact.user_id != user_id:
            await safe_send_message(update, "⚠️ Please tap the button to allow *your own* phone number")
            return

        phone_number = contact.phone_number
        if not (
            phone_number.startswith("98") or
            phone_number.startswith("+98") or
            phone_number.startswith("1") or
            phone_number.startswith("+1")
        ):
            
            await safe_send_message(
                update,
                "❌ Only phone numbers starting with `98` \\(Iran\\) or `1` \\(US/Canada\\) are allowed at this point\\!"
            )
            return

        success = await save_phone_number_if_unique(user_id, phone_number)
        if not success:

            reason = "phone number already registered to another account"
            today = datetime.now(tz=timezone.utc)

            await execute(
                """
                INSERT INTO user_flags (user_id, username, reason, created_at)
                VALUES (?, ?, ?, ?)
                """, 
                (user_id, username, reason, today),
            )
            logger.info("\n------120------ handle_text_input INSERT INTO user_flags phone number already registered\n")

            logger.info(f"🚩 Flag + for user_id {user_id} - phone # already registered")
            
            was_blocked = await auto_block_if_flagged_too_much(user_id)
            if was_blocked:
                logger.info(f"⛔⛔ User {user_id} was blocked after 5 flags!")
                return

            await safe_send_message(update, "🚫 This phone number is already registered to another account")
            return

        await safe_send_message(update,
                "✅ Thanks\\! Your phone number has been saved\n\nYou can now continue",reply_markup=ReplyKeyboardRemove()
        )

        await asyncio.sleep(2)

        next_step = context.user_data.pop("next_step_after_phone", None)

        # Resume flow by editing the same message
        if next_step == "cashout":
            await cashout(update, context)

        elif next_step == "membership":
            await membership_plans(update, context)

        return  # Make sure to exit here

    # Reached only if it's not a contact update
    if not update.message or not update.message.text:
        return
    # with tracer.start_as_current_span("handle_text_input"):
    message = update.message.text.strip()
    logger.info(f"✉️  handle_text_input: user_id={user_id}, message='{message}'")

    # Referral input handling (via /referrals ➕ Invite Users)
    if context.user_data.pop("awaiting_referral_input", False) or pending_invites.get(user_id):
        raw_lines = message.splitlines()

        # Extract and clean lines starting with @
        usernames_raw = [line.strip() for line in raw_lines if line.strip().startswith("@")]
        stripped_usernames = [u.lstrip("@") for u in usernames_raw]

        # Get DB or Telegram username for self-comparison
        telegram_username = user.username
        full_name = user.full_name or user.first_name or ""
        db_username = await get_user_username(user_id)

        raw_self_username = db_username or telegram_username or full_name or str(user_id)
        normalized_self = normalize_username(raw_self_username)

        # Normalize input usernames
        normalized_usernames = [normalize_username(u) for u in stripped_usernames]


        # Self-referral check
        if normalized_self in normalized_usernames:
            # if not await check_request_limit(update, context, user_id, user.username):
            #     return
            await safe_send_message(
                update, 
                "❌ You cannot refer yourself 🙂\nPlease try inviting others again\\!"
            )
            return

        # Final list: keep raw usernames except self
        final_usernames = [
            raw for raw, norm in zip(usernames_raw, normalized_usernames)
            if norm != normalized_self
        ]

        if not final_usernames:
            # if not await check_request_limit(update, context, user_id, user.username):
            #     return
            context.user_data["awaiting_referral_input"] = True
            await safe_send_message(update, "❗Please include @usernames, one per line\n  Each line must start with @")
            return

        pending_invites.pop(user_id, None)

        if len(final_usernames) > 10:
            # if not await check_request_limit(update, context, user_id, user.username):
            #     return
            await safe_send_message(
                update,
                "⚠️ You can only invite up to *10 users* at a time\\.\nPlease remove some and try again\\!",
                parse_mode=ParseMode.MARKDOWN_V2
            )
            return

        referrer_username = db_username or user.full_name or str(user_id)
        added, skipped = await save_referrals(user_id, final_usernames, referrer_username=referrer_username)

        if added:
            # Fetch current user count and max allowed
            current_users = await fetch_val("SELECT COUNT(*) FROM user_stats")
            # logger.info("\n------91------ handle_text_input counted total users to check against max limit\n")

            row = await fetch_one("SELECT max_users FROM app_limits WHERE id = 1")
            # logger.info("\n------92------ handle_text_input fetched max_users setting from app_limits\n")
            max_users = row[0] if row else None

            for raw_username in added:
                username = normalize_username(raw_username.lstrip("@"))
                row = await fetch_one(
                    """
                    SELECT user_id FROM user_need_referral
                    WHERE LOWER(username) = ?
                    """, (username,),
                )
                # logger.info("\n------93------ handle_text_input looked up referred user_id from user_need_referral\n")

                if row:
                    referred_user_id = row[0]

                    # Check if there is room
                    if max_users is None or current_users < max_users:
                        # Send invite
                        await safe_telegram_call(
                            lambda: context.bot.send_message(
                                chat_id=referred_user_id,
                                text="🎉 You’ve been invited and can now use the bot\\!\nType /start to begin\\!",
                                parse_mode=ParseMode.MARKDOWN_V2
                            )
                        )

                        logger.info(f"🚀 Referred User {referred_user_id} has started!")

                        # Remove from user_need_referral if exists
                        await execute(
                            "DELETE FROM user_need_referral WHERE user_id = ?", 
                            (referred_user_id,),
                        )
                        logger.info("\n------94------ handle_text_input removed user from user_need_referral after inviting\n")

                        # Increment count so next loop iteration sees the updated total
                        current_users += 1
                    else:
                        logger.info(f"⚠️ No room to invite {referred_user_id} (limit reached)")


            added_msg = "\n".join([escape_markdown(u, version=2) for u in added])
            logger.info(f"👥 User {user_id} Referred: {added_msg}")
            text = (
                f"✅ Saved {len(added)} new referral:\n{added_msg}\n\n"
                "⏳ You’ll be rewarded once they become a *gold member*"
            )
            if skipped:
                skipped_msg = "\n".join([escape_markdown(u, version=2) for u in skipped])
                text += (
                    f"\n\n\n⚠️ The following usernames were already invited:\n{skipped_msg}"
                )
            await safe_send_message(update, text)
        else:
            skipped_msg = "\n".join([escape_markdown(u, version=2) for u in skipped])

            await safe_send_message(
                update,
                "ℹ️  No new referrals were saved\n"
                f"The following users were already referred:\n\n{skipped_msg}"
            )

        return

    
    if context.user_data.get("awaiting_profile_name_edit"):
        full_name = message.strip()
        context.user_data.pop("awaiting_profile_name_edit", None)

        if len(full_name) < 3:
            await safe_send_message(
                update,
                "❌ Full name too short\nPlease try again using /profile"
            )
            return


        await execute(
            """
            UPDATE user_stats SET user_full_name = ? WHERE user_id = ?
            """, 
            (full_name, user_id),
        )
        # logger.info("\n------165------ profile edit_full_name UPDATE user_stats SET user_full_name\n")

        await safe_send_message(
            update,
            "✅ Your full name has been updated successfully\\!"
        )
        return
    
    if context.user_data.get("awaiting_profile_card_edit"):
        card_number = re.sub(r"\s+", "", message)
        context.user_data.pop("awaiting_profile_card_edit", None)

        if not (card_number.isdigit() and len(card_number) == 16):
            await safe_send_message(
                update,
                "❌ Invalid card number\nPlease try again using /profile"
            )
            return

        await execute(
            "UPDATE user_stats SET card_number = ? WHERE user_id = ?",
            (card_number, user_id),
        )
        # logger.info("\n------161------ profile edit_card_number UPDATE user_stats SET card_number\n")

        await safe_send_message(update, "✅ Your card number has been updated successfully\\!")
        return



    if context.user_data.get("awaiting_profile_bank_edit"):
        bank_name = message.strip()
        context.user_data.pop("awaiting_profile_bank_edit", None)

        if not bank_name or len(bank_name) < 2:
            await safe_send_message(
                update,
                "❌ Invalid bank name\nPlease try again using /profile"
            )
            return

        await execute(
            "UPDATE user_stats SET bank_name = ? WHERE user_id = ?", 
            (bank_name, user_id),
        )
        # logger.info("\n------163------ profile edit_bank UPDATE user_stats SET bank_name\n")

        await safe_send_message(update, "✅ Your bank name has been updated successfully\\!")
        return



        
    if context.user_data.get("awaiting_profile_age_edit"):
        context.user_data.pop("awaiting_profile_age_edit", None)

        if not message.isdigit():
            await safe_send_message(
                update,
                "❌ Invalid input\nAge must be a number\nPlease try again using /profile"
            )
            return

        age = int(message)
        if age < 6 or age > 120:
            await safe_send_message(
                update,
                "❌ Age must be between 6 and 120\nPlease try again using /profile"
            )
            return


        await execute(
            "UPDATE user_stats SET Age = ? WHERE user_id = ?", 
            (age, user_id),
        )
        # logger.info("\n------171------ profile edit_age UPDATE user_stats SET Age\n")

        if age > 15:
            # Reset Kimdi for older users
            await execute(
                "UPDATE quiz_user_progress SET kimdi = False WHERE user_id = ?",
                (user_id,),
            )
            # logger.info("\n------172------ profile edit_age UPDATE quiz_user_progress SET kimdi = 0 Age > 15\n")


        await safe_send_message(update, "✅ Your age has been updated successfully\\!")

        # Prompt Kimdi if age is between 6 and 15
        if 6 <= age <= 15:

            row = await fetch_one(
                "SELECT kimdi FROM quiz_user_progress WHERE user_id = ?",
                 (user_id,),
            )
            # logger.info("\n------173------ profile edit_age SELECT kimdi FROM quiz_user_progress\n")

            keyboard = InlineKeyboardMarkup([
                [InlineKeyboardButton("✅ Yes", callback_data="kimdi_yes")],
                [InlineKeyboardButton("❌ No", callback_data="kimdi_no")]
            ])

            await safe_send_message(
                update,
                f"🃏 Do you like Kimdi\\?",
                reply_markup=keyboard
            )

        return

    if context.user_data.get("awaiting_profile_email_edit"):
        context.user_data.pop("awaiting_profile_email_edit", None)
        email = message.strip()

        if not is_valid_email(email):
            await safe_send_message(
                update,
                "❌ Invalid email format\nPlease enter a valid `\\.com` or `\\.ir` email \nusing /profile"
            )
            return

        await execute(
            "UPDATE user_stats SET user_email = ? WHERE user_id = ?", 
            (email, user_id),
        )
        # logger.info("\n------167------ profile edit_email UPDATE user_stats SET user_email\n")

        await safe_send_message(update, "✅ Your email has been updated successfully\\!")
        return
    
    if context.user_data.get("awaiting_AIchat_input"):

        text = (update.message.text or "").strip()

        # Prevent cheating while a quiz question is active
        if "question_sent_at" in context.user_data:
            if await is_recent(context, update, user_id, max_age_sec=30):
                await safe_send_message(
                    update,
                    "🕐 تا وقتی سؤال فعلی تموم نشده نمی‌تونی از چت استفاده کنی\nبعد از چند ثانیه دوباره /chat رو امتحان کن"
                )
                return

        # Handle empty message
        if not text:
            await safe_send_message(update, "اگه سوالی درباره باما بات داری، بنویس تا راهنماییت کنم")
            return

        # Check message length
        if len(text) > 100:
            await safe_send_message(
                update,
                "Pls try shorter text input (max. 100 characters)"
            )
            return

        # Generate OpenAI reply
        response = await chat_with_openai(update, text, context)

        clean_response = clean_markdown_symbols(response)

        # Escape special Markdown characters
        safe_text = escape_markdown(clean_response, version=2)

        # Send safe response to user
        await safe_send_message(update, safe_text)

        return  # Stop further handlers from processing this message


    # await increment_request_count(user_id, username)

    row = await fetch_one(
            "SELECT limit_reached FROM user_stats WHERE user_id = ?", 
            (user_id,),
    )
    # logger.info("\n------185------ handle_text_input SELECT limit_reached FROM user_stats text input not recognized\n")            

    if not row or row[0] != 1:  # row[0] = limit_reached value
        await safe_send_message(
            update,
            "❓ I didn’t understand that\nUse /start or /membership to begin"
        )
    logger.info("⚠️  No matching condition hit in handle_text_input")

#___________________________________________________________________________________________

async def balance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    user_id = user.id

    # sync the latest username
    await sync_username(user)

    if await is_user_blocked(user_id):
        return
    
    if await handle_max_users_limit(update, context, user_id):
        return

    # if not await check_request_limit(update, context, user_id, user.username):
    #     return
    
    if await is_first_time_user(user_id):
        await safe_send_message(update, "🔒 Please type /start to begin using the bot")
        return
    
    # Check has_completed_count threshold for /balance
    row = await fetch_one(
        "SELECT has_completed_count FROM user_stats WHERE user_id = ?", 
        (user_id,),
    )
    # logger.info("\n------107------ balance SELECT has_completed_count FROM user_stats\n")

    if not row or row[0] < 12:
        return

    row = await fetch_one(
        """
        SELECT 
            up.current_usdt_amount, 
            up.usdt_completed_word,
            up.usdt_correct_sentence,
            up.usdt_correct_grammar,
            up.usdt_completed_en_3,
            up.usdt_level,
            up.usdt_referral,
            up.usdt_referral_progress,
            up.kimdi,
            us.member_stat,
            us.total_cashout,
            us.user_full_name                         
                            
        FROM quiz_user_progress up
        JOIN user_stats us ON up.user_id = us.user_id
        WHERE up.user_id = ?
        """, 
        (user_id,),
    )

    # logger.info("\n------108------ balance Get all usdt user info from quiz_user_progress\n")

    if not row:
        await safe_send_message(update, "⚠️  Could not find your USDT record\nPlease type /start to begin")
        return

    logger.info(f"🎯 User {user_id} entered balance")


    (
        total_usdt,
        usdt_word,
        usdt_sentence,
        usdt_correct_grammar,
        usdt_en_3,
        usdt_level,
        usdt_referral,
        usdt_referral_progress,
        kimdi_enabled,
        member_stat,
        total_cashout,
        user_full_name,
    ) = row

    total_usdt = total_usdt or 0
    usdt_str = escape_markdown(f"{total_usdt:.4f}", version=2)
    kimdi_line = ""

    if kimdi_enabled:
        kimdi_value = Decimal(str(total_usdt)) * KIMDI_PER_USDT
        kimdi_str = escape_markdown(f"{kimdi_value:.4f}", version=2)
        kimdi_line = f" \\= `{kimdi_str}`  *Kimdi* 🃏"


    # Try to fetch missed USDT (optional)
    missed = await fetch_one(
        """
        SELECT 
            usdt_completed_word,
            usdt_correct_sentence,
            usdt_completed_en_3,
            usdt_level
        FROM quiz_missed_usdt
        WHERE user_id = ?
        """, 
        (user_id,),
    )
    # logger.info("\n------109------ balance Get all usdt user info from quiz_missed_usdt\n")

    display_stat = "Gold" if member_stat and member_stat.lower() == "gold/pending" else member_stat or "none"


    row = await fetch_one("SELECT usdt_to_tooman FROM app_limits WHERE id = 1") 
    # logger.info("\n------110------ balance SELECT usdt_to_tooman FROM app_limits\n")

    usdt_to_tooman = row[0] if row else 120000

    usdt_value = total_cashout / usdt_to_tooman

    interest_reward = ""

    # Fetch interest info only once
    row = await fetch_one(
        "SELECT locked_counter, total_interest FROM interest WHERE user_id = ?", 
        (user_id,),
    )

    if row:
        locked_counter, total_interest = row
        if locked_counter > 0 and total_interest and float(total_interest) > 0:
            interest_reward = f"• 💎 Interest reward matured: `{float(total_interest):.3f}` USDT"

    message_lines = [
        f"👤 *{escape_markdown(user_full_name or 'Full Name', version=2)}*",
        f"🎓 *Member:* {escape_markdown(display_stat or 'none', version=2)}",
        "",
        f"💸 *Total Cashout:   `{usdt_value:.4f}`  USDT*",
        f"💰 *Balance:\n    `{usdt_str}`  USDT*",
        f"{kimdi_line}",
        "\n",
        f"*USDT Sources*\n",
        f"• ✅ Words: `{usdt_word}`",
        f"• 📝 sentences: `{usdt_sentence}`",
        f"• 📝 Grammar: `{usdt_correct_grammar}`",
        f"• 🧠 EN→EN: `{usdt_en_3}`",
        f"• 🎯 Level rewards: `{usdt_level}`",
        f"• 👥 Referral rewards: `{usdt_referral}`",
        f"• 👥 Referral progress rewards: `{usdt_referral_progress}`",
        f"{interest_reward}" if interest_reward else "",
    ]

    # Missed USDT (for non-members only)
    if missed and member_stat not in ["gold/pending", "gold member", "diamond member"]:
        (
            missed_word,
            missed_sentence,
            missed_en_3,
            missed_level
        ) = missed

        missed_total = (
            (missed_word or 0) * USDT_COMPLETED_WORD +
            (missed_sentence or 0) * USDT_CORRECT_SENTENCE +
            (missed_en_3 or 0) * USDT_COMPLETED_EN_3 +
            (missed_level or 0) * USDT_LEVEL
        )

        if missed_total > 0:
            escaped_missed = escape_markdown(f"{missed_total:.4f}", version=2)
            message_lines.append(
                f"\n❗ *Missed out:* `{escaped_missed}` *USDT\\!*"
                "\nBecome a member and get more rewards 💸"
                "\n\nUse /membership and unlock rewards 💰"
            )

    await safe_send_message(update,"\n".join(message_lines))

#___________________________________________________________________________________________


def format_topic_name(topic: str) -> str:
    if not topic:
        return "to be present simple"
    # remove leading two digits and optional underscore
    cleaned = re.sub(r'^\d{2}_?', '', topic)
    # replace underscores with spaces
    return cleaned.replace("_", " ").strip()

#___________________________________________________________________________________________

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    user_id = user.id

    # sync the latest username
    await sync_username(user)

    if await is_user_blocked(user_id):
        return
    
    if await handle_max_users_limit(update, context, user_id):
        return
    
    # if not await check_request_limit(update, context, user_id, user.username):
    #     return

    if await is_first_time_user(user_id):
        await safe_send_message(update, "🔒 Please type /start to begin using the bot")
        return
    

    # Check has_completed_count threshold for /help

    row = await fetch_one(
        """
        SELECT has_completed_count FROM user_stats WHERE user_id = ?
        """, 
        (user_id,),
    )
    # logger.info("\n------158------ level_up Check has_completed_count threshold for /help\n")

    if not row or row[0] < 24:
        return
    
    logger.info(f"🎯 User {user_id} entered help_command")
    
    
    help_text = (
        "*📚 How to Use the Bot*\n\n\n"
        "• /start – Begin the vocabulary quiz\n\n"
        "• /quiz – Answer questions and practice\n"
        "کلمات انگلیسی در زمینه های بخوصوصی از جمله بیزینس \\(کار\\), مسافرت و مهاجرت را تمرین کنید\n\n"
        "• /membership – View membership plans\n"
        "کاربر رایگان و طلایی رو مقایسه کنید و ماهانه عضو طلایی شوید تا از تمامی قابلیت ها استفاده کنید \\. تا ظرف 48 ساعت بعد به درخواست شما پاسخ داده خواهد شد \n\n"
        "• /referrals – View and refer users\n"
        "با وارد کردن username تلگرام دوست خودت رو معرفی کن و پاداش بیشتر دریافت کن\n\n"
        "• /speech – English text to speech\n"
        "جمله یا کلمه انگلیسی بفرس  \\-\\-\\-\\-\\>  فایل صوتی دریافت کن\n\n"
        "• /balance – Check your USDT earnings\n"
        "خلاصه ای از فعالیت خود و مقدار پاداشی رو که تا اینجای کار دریافت کردی رو ببینی\n\n"
        "• /cashout – Request a USDT payout \\(gold members only\\)\n"
        "وقتی حداقل 0\\.1 USDT جمع کردی میتونی اطلاعات کارت خودت رو وارد کنی و درخواست برداشت کنی\\. تا ظرف 48 ساعت بعد به درخواست شما پاسخ داده خواهد شد\n\n"
        "• /agreement – View the most recent version of the agreement\n"
        "جدیدترین و به روز ترین نسخه ی قوانین رو مطالعه کن\n\n"
        "• /grammar – Practice English Grammar anytime\n"
        "از این گزینه برای پاسخ به سوالات گرامری استفاده کن\n\n"
        "• /chat – Chat about how to use the bot or about your progress \n"
        "از چت میتونی درمورد استفاده از باما بات ویا خلاصه از نحوه ی عملکرد خود سوال کنید\n\n"
        "• /profile – View and update your personal info\n"
        "وقتی عضو طلایی شدی میتونی اطلاعات خود را مشاهده و یا به روز کنید\n\n\n"
        "📧 *Support:* If you need help, email us at:\n"
        "`bamabot\\.support\\@gmail\\.com`\n"
        "برای پیشنهادات یا انتقادات از طریق ایمیل با ما در ارتباط باشید"
    )

    await safe_send_message(update, help_text)

#_____________________________________________________________________________________________

async def agreement_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    user_id = user.id

    # sync the latest username
    await sync_username(user)

    if await is_user_blocked(user_id):
        return
    
    if await handle_max_users_limit(update, context, user_id):
        return
    
    # if not await check_request_limit(update, context, user_id, user.username):
    #     return

    if await is_first_time_user(user_id):
        await safe_send_message(update, "🔒 Please type /start to begin using the bot")
        return
    
    
    logger.info(f"🎯 User {user_id} entered agreement_command")

    AGREEMENT_TEXT = (
    "⚖️ با استفاده از باما ‌بات، من می‌پذیرم که تنها تحت شرایط زیر از این ربات استفاده کنم و در غیر این صورت حساب من ممکن است محدود یا مسدود شود:\n\n"
    "• فقط برای یادگیری زبان انگلیسی از باما‌ بات استفاده کنم\n"
    "• اگر عضو نباشم، فقط یک بار می‌توانم برداشت انجام بدهم\n"
    "• یک حساب کاربری معتبر برای استفاده از باما‌ بات دارم\n"
    "• همیشه پیام‌های مرتبط با آموزش و فعالیت‌های بات ارسال می‌کنم\n"
    "• تمام اطلاعاتی که وارد می‌کنم \\(مثل نام، سن، شماره تلفن، کارت بانکی و …\\) باید صحیح و واقعی باشد\n"
    "• سهمیه روزانه‌ام رو فقط برای تمرین زبان استفاده می‌کنم\n"
    "• قوانین باما بات در طول زمان به روز رسانی میشود و کاربر موظف است که به روز ترین نسخه ی قوانین را در قسمت /agreement مطالعه کند\n\n"
    "📌 قوانین دعوت \\(Referral\\):\n"
    "• نمی‌توانم خودم را دعوت کنم\n"
    "• دعوت‌ها فقط باید واقعی باشند\n"
    "• پاداش دعوت فقط زمانی فعال می‌شود که کاربر دعوت‌شده عضو باما‌ بات شود\n\n"
    "📌 امنیت:\n"
    "• اطلاعات شخصی و پرداختی \\(مثل کارت بانکی\\) فقط برای تأیید برداشت/عضویت استفاده می‌شود\n"
    "• تیم باما‌ بات حق دارد در صورت مشاهده هرگونه سوء استفاده، تقلب یا ارسال اطلاعات نادرست حساب کاربر را بدون اطلاع قبلی مسدود کند"
)

    await safe_send_message(update, AGREEMENT_TEXT)

#_____________________________________________________________________________________________

async def referrals(update: Update, context: ContextTypes.DEFAULT_TYPE):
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
    

    # Check has_completed_count threshold for /referrals
    row = await fetch_one(
        """
        SELECT has_completed_count FROM user_stats WHERE user_id = ?
        """, 
        (user_id,),
    )
    # logger.info("\n------86------ referrals SELECT has_completed_count \n")

    # brand new user (no row or count=0)
    if row is None or not row[0]:
        await safe_send_message(update, "🔒 Please type /start to begin using the bot")
        return
    
    # user hasn’t unlocked referrals yet
    has_completed_count = row[0]
    if has_completed_count < 21:
        return

    logger.info(f"🎯 User {user_id} entered referrals")


    lines = []
    referrals = await get_user_referrals(user_id)

    # Base button
    keyboard = [[InlineKeyboardButton("➕ Invite Users", callback_data="referral_invite")]]

    if referrals:
        lines.append("📋 *Your Referrals:*")
        lines.append("")

        for username, rewarded in referrals:
            safe_username = escape_markdown(username or "no username", version=2)
            tag = "✅ gold member" if rewarded else "⏳ Not upgraded"
            lines.append(f"{safe_username} \\- {tag}")
    else:
        lines.append("📭 You haven't invited anyone yet\\.\n")
        lines.append("Invite friends and earn USDT when they upgrade to gold member\\!")


    text = "\n".join(lines)
    await safe_send_message(
        update,
        text,
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode=ParseMode.MARKDOWN_V2,
    )


#___________________________________________________________________________________________

async def cashout(update: Update, context: ContextTypes.DEFAULT_TYPE):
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
        await safe_send_message(update, "🔒 Please type /start to begin using the bot")
        return
    

    # Check has_completed_count threshold for /cashout
    row = await fetch_one(
        """
        SELECT has_completed_count FROM user_stats WHERE user_id = ?
        """, 
        (user_id,),
    )
    # logger.info("\n------114------ cashout SELECT has_completed_count FROM user_stats\n")

    if not row or row[0] < 18:
        return
    
    
    row = await fetch_one(
        """
        SELECT up.current_usdt_amount, us.cash_out_counter, us.cash_out_stat, us.member_stat
        FROM user_stats us
        JOIN quiz_user_progress up ON us.user_id = up.user_id
        WHERE us.user_id = ?
        """, 
        (user_id,),
    ) 
    # logger.info("\n------115------ cashout SELECT user usdt info \n")

    if not row:
        await safe_send_message(update, "❌ User data not found\nUse /start to begin")
        return

    usdt_amount, counter, cashout_status, member_stat = row

    logger.info(f"🎯 User {user_id} entered cashout")


    if cashout_status == "pending":
        await safe_send_message(
            update,
            "⏳ Your cashout request is being processed\n\n"
            "Please allow *48 hours* before requesting again"
        )
        return
    
    # Limit: 3 cashouts per 31 days
    if counter >= 3:
        await safe_send_message(
            update,
            "⏳ You've reached the *limit* of 3 cashouts\n"
            "Try again next month\\!"
        )
        return
    
    if counter >= 1 and member_stat == 'none':
        await safe_send_message(
            update,
            "🔒 Only gold members can cash out more than once\\!\n\n"
            "Upgrade for more frequent payouts 💰\n"
            "Use /membership to join and unlock rewards 💸\n"
        )
        return
    
    # Must have at least 0.1 USDT
    if usdt_amount < 0.1:
        await safe_send_message(
            update,
            "💸 You need at least `0.1` USDT to request a cashout\n"
            "Keep playing to earn more 📈\n\n"
            "Use /balance to check your balance"
        )
        return

    if not await is_phone_shared(user_id):
        context.user_data["next_step_after_phone"] = "cashout"
        await prompt_for_phone_number(update)
        return


    #  If passed all checks, proceed
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("₿ USDT  (Coming Soon)", callback_data="cashout_usdt"),
            InlineKeyboardButton("💳 Tooman", callback_data="cashout_toman")
        ]
    ])

    await send_flexible_message(
        update,
        "✅ You're eligible to cash out\\!\n"
        f"You can cash out {3-counter} more times\n\n"
        "Please choose your preferred payout method",
        reply_markup=keyboard
    )

#___________________________________________________________________________________________

async def handle_cashout_method(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user = update.effective_user
    user_id = user.id

    # Catch expired callback query error
    try:
        await query.answer()
    except BadRequest as e:
        if "query is too old" in str(e).lower():
            logger.warning(f"⚠️ Skipping old/stale callback for user {user_id}")
            await safe_telegram_call(
                lambda: query.message.reply_text(
                    "🚫📶 Sorry, Lost connection\nPlease use /start to begin"
                )
            )
            return
        raise  # re-raise other bad requests
    except TimedOut:
        logger.warning(f"⚠️ Timeout when answering callback for user {user_id} \\- continuing without ack")
    except NetworkError as e:
        logger.warning(f"⚠️ Network error answering callback for user {user_id}: {e}")


    row = await fetch_one("""
        SELECT 
            up.current_usdt_amount, 
            up.USDT_address, 
            us.card_number, 
            us.bank_name
        FROM quiz_user_progress up
        JOIN user_stats us ON up.user_id = us.user_id
        WHERE up.user_id = ?
        """, 
        (user_id,),
    )
    
    # logger.info("\n------119------ handle_cashout_method SELECT up.current_usdt_amount, up.USDT_address, us.card_number, us.bank_name\n")

    if not row:
        await safe_telegram_call(
            lambda:query.edit_message_text("❌ Could not find your data.")
        )
        return

    usdt_amount, usdt_address, card_number, bank_name = row

    if query.data == "cashout_usdt":
        await safe_telegram_call(
            lambda:query.edit_message_text(
                "🚧 *USDT payout is coming soon\\!* 💸\n\n"
                "In the meantime, you can use the *Tooman* cashout option\n"
                "Tap below to continue:",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("💳 Tooman Payout", callback_data="cashout_toman")]
                ]),
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )
        return

    elif query.data == "cashout_toman":

        context.user_data["flow"] = "cashout"
        await continue_cashout_flow(update, context)
        return

    
    elif query.data.startswith("toman_"):
        amount = int(query.data.split("_")[1])

        # Fetch member_stat and cash_out_counter
        # Early DB fetch:
        row = await fetch_one(
            """
            SELECT member_stat, cash_out_counter, user_full_name, card_number
            FROM user_stats
            WHERE user_id = ?
            """, 
            (user_id,),
        )
        # logger.info("\n------128------ handle_cashout_method SELECT member_stat, cash_out_counter, user_full_name, card_number\n")
        member_stat, cash_out_counter, full_name, card_number = row if row else ("none", 99, "Unknown", "Not Set")

        # Fetch current USDT balance
        row = await fetch_one(
            """
            SELECT current_usdt_amount FROM quiz_user_progress
            WHERE user_id = ?
            """, 
            (user_id,),
        )
        # logger.info("\n------129------ handle_cashout_method SELECT current_usdt_amount FROM quiz_user_progress\n")
        current_usdt = Decimal(str(row[0])) if row and row[0] is not None else Decimal("0.0")


        # Restrict high-value payouts unless first-time or member
        is_premium = member_stat in ("gold/pending", "gold member", "diamond member")
        if amount == 10000:
            if cash_out_counter > 0 and not is_premium:
                await query.edit_message_text(
                    "🔒 Only *gold* members can cash out 10,000 Tooman more than once\n\n"
                    "Upgrade for frequent payouts 💸\n\nUse /membership and unlock rewards 💰",
                    parse_mode=ParseMode.MARKDOWN_V2
                )
                return
        elif amount >= 50000 and not is_premium:
            await safe_telegram_call(
                lambda:query.edit_message_text(
                    f"🔒 Only *gold* members can request {amount:,} Tooman payouts\n\n"
                    "Use /membership to upgrade and unlock rewards 💰",
                    parse_mode=ParseMode.MARKDOWN_V2
                )
            )
            return
        
        row = await fetch_one("SELECT usdt_to_tooman FROM app_limits WHERE id = 1")
        # logger.info("\n------130------ handle_cashout_method SELECT usdt_to_tooman FROM app_limits\n")
        usdt_to_tooman = row[0] if row else 100000

        to_usdt = amount / usdt_to_tooman
    
        if current_usdt < to_usdt:
            await safe_telegram_call(
                lambda: query.edit_message_text(
                    f"❌ You only have *`{current_usdt:.4f}` USDT* available\\.\n"
                    f"Requested amount requires *`{to_usdt:.4f}` USDT*\\.\n\n"
                    f"Please try a smaller amount or earn more through quizzes 🧠",
                    parse_mode=ParseMode.MARKDOWN_V2
                )
            )
            return

        await execute(
            """
            UPDATE quiz_user_progress
            SET current_usdt_amount = current_usdt_amount - ?
            WHERE user_id = ?
            """, 
            (to_usdt, user_id),
        )
        # logger.info("\n------131------ handle_cashout_method UPDATE quiz_user_progress current_usdt_amount --\n")


        if card_number.isdigit():
            formatted_card = ' '.join(card_number[i:i+4] for i in range(0, len(card_number), 4))
            escaped_card = formatted_card.replace(' ', '\\ ')
        else:
            escaped_card = card_number
        escaped_card = formatted_card.replace(' ', '\\ ')

        await safe_telegram_call(
            lambda:query.edit_message_text(
                f"✅ Tooman cashout confirmed for *`{amount:,}`* Tooman\\!\n\n"
                f"👤 *Name:* `{full_name}`\n"
                f"     *Band:* `{bank_name}`\n"
                f"💳 *Card Number:* `{escaped_card}`\n\n"
                "⏳ Please allow up to *48 hours* to process your USDT\\-to\\-Tooman 🚀🚀🚀🚀🚀🚀",
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )

        logger.info(f"⏳💸 User {user_id} Requested Cashout: {amount} T")

#___________________________________________________________________________________________

async def is_phone_shared(user_id: int) -> bool:
    row = await fetch_one("SELECT phone_number FROM user_stats WHERE user_id = ?",
        (user_id,),
    )
    # logger.info("\n------116------ is_phone_shared SELECT phone_number FROM user_stats\n")
    return bool(row and row[0])

#___________________________________________________________________________________________

async def save_phone_number_if_unique(user_id: int, phone_number: str) -> bool:

    # Normalize first
    normalized_phone = normalize_phone_number(phone_number)

    # Check if phone number is already in use by someone else
    row = await fetch_one(
        """
        SELECT user_id FROM user_stats
        WHERE phone_number = ? AND user_id != ?
        """, 
        (normalized_phone, user_id),
    )
    # logger.info("\n------117------ save_phone_number_if_unique Get user phone number from user_stats\n")
    if row:
        return False  # Already used

    # Save phone number
    await execute(
        """
        UPDATE user_stats 
        SET phone_number = ? 
        WHERE user_id = ?
        """, 
        (normalized_phone, user_id),
    )
    # logger.info("\n------118------ save_phone_number_if_unique UPDATE user's phone number in user_stats\n")

    return True

#___________________________________________________________________________________________

# Prompt user to share phone number
async def prompt_for_phone_number(update: Update):
    button = KeyboardButton("📞 Allow access to my phone number", request_contact=True)
    keyboard = ReplyKeyboardMarkup([[button]], resize_keyboard=True, one_time_keyboard=True)

    prompt_text = (
        "📞 Please allow access to your phone number to continue\n"
        "We’ll never share or misuse your info 🔒\n\n"
        "برای ادامه، لطفاً اجازه دسترسی به شماره تلفن خود را بدهید\n"
        "اطلاعات شما محرمانه می‌ماند ✅"
    )

    await safe_send_message(update, prompt_text, reply_markup=keyboard)

#_____________________________________________________________________________________________

async def prompt_for_age(update: Update, context: ContextTypes.DEFAULT_TYPE, user_id: int):

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("⏭️ Skip", callback_data="skip_age")]
    ])

    prompt_text = "👶 How old are you?\n\nPlease type your *age*:"

    # Safely get the message target (message or callback message)
    message_target = (
        update.message
        if update.message else
        update.callback_query.message if update.callback_query else None
    )

    if message_target:
        try:
            context.user_data["from_start_flow"] = True
            sent = await message_target.reply_text(
                prompt_text,
                parse_mode=ParseMode.MARKDOWN_V2,
                reply_markup=keyboard
            )
            context.user_data["age_prompt_message_id"] = sent.message_id
        except Exception as e:
            logger.warning(f"❗ Failed to send age prompt: {e}")
    else:
        logger.warning("⚠️ No valid message target to prompt for age.")

    context.user_data["awaiting_age_input"] = True

#_____________________________________________________________________________________________

async def save_user_age(user_id: int, age: int):
    await execute(
        "UPDATE user_stats SET age = ? WHERE user_id = ?",
        (age, user_id),
    )
    # logger.info("\n------23------ link_referred_user  SELECT referred_user_id referrals\n")

#_____________________________________________________________________________________________

async def profile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    user_id = user.id

    # sync the latest username
    await sync_username(user)

    # Clear any lingering input flags to reset flow cleanly
    clear_input_flags(context)

    if await is_user_blocked(user_id):
        return
    
    if await handle_max_users_limit(update, context, user_id):
        return
    
    # if not await check_request_limit(update, context, user_id, user.username):
    #     return
    
    if await is_first_time_user(user_id):
        await safe_send_message(update, "🔒 Please type /start to begin using the bot")
        return


    row = await fetch_one(
        """
        SELECT member_stat, user_full_name, card_number, bank_name, user_email, Age, phone_number
        FROM user_stats
        WHERE user_id = ?
        """, (user_id,),
    )
    # logger.info("\n------159------ profile Get user 7 profile info\n")


    if not row:
        await safe_send_message(update, "❌ No data found\nPlease use /start to begin")
        return

    member_stat, full_name, card_number, bank_name, email, age, phone = row

    logger.info(f"🎯 User {user_id} entered profile")

    if member_stat not in ("gold/pending", "gold member", "diamond member"):
        return

    lines = [f"👤 *Your Membership Profile:*", ""]
    if full_name:
        lines.append(f"• *Full Name:* `{escape_markdown(full_name, version=2)}`")
    if card_number:

        if len(card_number) == 16:
            masked_card = card_number[:4] + " **** **** " + card_number[-4:]
        else:
            masked_card = card_number  # fallback if invalid format

        lines.append(f"• *Card Number:* `{escape_markdown(masked_card, version=2)}`")
    if bank_name:
        lines.append(f"• *Bank Name:* `{escape_markdown(bank_name, version=2)}`")
    if email:
        lines.append(f"• *Email:* `{escape_markdown(email, version=2)}`")
    if age and age > 1:
        lines.append(f"• *Age:* `{escape_markdown(str(age), version=2)}`")
    if phone:

        if len(phone) >= 4:
            masked_phone = "+"+phone[:4] + "***" + phone[-4:]
        else:
            masked_phone = phone  # fallback

        escaped_phone = escape_markdown(masked_phone, version=2)
        lines.append(f"• *Phone:* `{escaped_phone}`")



    keyboard_buttons = [
        [InlineKeyboardButton("✏️ Edit Card Number", callback_data="edit_card_number")],
        [InlineKeyboardButton("✏️ Edit Bank Name", callback_data="edit_bank")],
        [InlineKeyboardButton("✏️ Edit Your Name", callback_data="edit_full_name")],
        [InlineKeyboardButton("✏️ Edit Email", callback_data="edit_email")],
    ]

    # Conditionally add Kimdi button if age is between 6 and 15
    if age and 6 <= age <= 15:
        keyboard_buttons.append(
            [InlineKeyboardButton("✏️ Edit Kimdi", callback_data="edit_kimdi")]
        )

    # Always add Edit Age button
    keyboard_buttons.append(
        [InlineKeyboardButton("✏️ Edit Age", callback_data="edit_age")]
    )

    keyboard = InlineKeyboardMarkup(keyboard_buttons)


    await safe_send_message(update, "\n".join(lines), reply_markup=keyboard)

#_____________________________________________________________________________________________

async def maybe_send_referral_welcome(context, user_id: int, normalized_username: str):
    """
    Sends one-time referral welcome + agreement if user was referred.
    Trigger this only when has_started is being set for the first time.
    """
    try:

        welcome_text = (
            "*با درووود*👋✨\n\n"
            "به باما‌ بات خوش اومدی 🎓💎\n"
            "اینجا جاییه که می‌تونی همزمان هم زبان انگلیسی رو تقویت کنی، هم پاداش واقعی بگیری 💰\n\n"
            "🎯 تمرین‌های 4 گزینه ای برای تقویت دایره لغات، جمله‌سازی و گرامر\n"
            "🎧 همراه با تلفظ انگلیسی برای بهبود لهجه و شنیدار و کلی امکانات دیگه که به شما کمک کنه هرچه سریع تر زبان خودتون رو تقویت کنید\n\n"
            "استفاده از این بات کاملا رایگانه با یه سری محدودیت ها\n"
            "اما اگه به کارت میاد میتونی ماهانه عضو باما بات بشی\n\n"
            "🔥 با هر تمرین و یادگیری، پاداش USDT دریافت کن\n"
            " پاداش‌هاتو جمع کن و به راحتی به تومان تبدیل کن\n"
            "هرچی بیشتر تمرین کنی، بیشتر برنده میشی\n\n"
            "یادگیری زبان نباید کسل‌ کننده باشه 😴\n"
            "اینجا همه‌چیز رو جذاب، سرگرم‌کننده و کاربردی تجربه می‌کنی 🚀\n"
            "همین جور که داری پیش میری، قابلیت‌های باما بات یکی‌ یکی برات باز می‌شن 📈"
        )

        sent_message = await safe_telegram_call(
            lambda: context.bot.send_message(
                chat_id=user_id,
                text=welcome_text,
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )

        # Give the user time to read before editing into agreement
        await asyncio.sleep(18)

        return sent_message  # return the message object
    except Exception:
        return None

#___________________________________________________________________________________________

async def send_agreement_prompt(context, user_id: int, sent_message=None):
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ موافقم", callback_data="agreement_accept")]
    ])

    # if sent_message:
    #     # edit the welcome message into agreement
    #     await safe_telegram_call(
    #         lambda: sent_message.edit_text(
    #             AGREEMENT_TEXT,
    #             reply_markup=keyboard,
    #             parse_mode=ParseMode.MARKDOWN_V2
    #         )
    #     )
    # else:

    # fallback: send as new message
    await safe_telegram_call(
        lambda: context.bot.send_message(
            chat_id=user_id,
            text=AGREEMENT_TEXT,
            reply_markup=keyboard,
            parse_mode=ParseMode.MARKDOWN_V2
        )
    )

#___________________________________________________________________________________________

async def grammar_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    user_id = user.id

    # sync the latest username
    await sync_username(update.effective_user)

    if await is_user_blocked(user_id):
        return
    
    if await handle_max_users_limit(update, context, user_id):
        return
    
    # if not await check_request_limit(update, context, user_id, user.username):
    #     return

    if await is_first_time_user(user_id):
        await safe_send_message(update, "🔒 Please type /start to begin using the bot")
        return
    
    # Check has_completed_count threshold for /grammar
    row = await fetch_one(
        "SELECT has_completed_count FROM user_stats WHERE user_id = ?",
        (user_id,),
    ) 

    if not row or row[0] < 9:
        return

    logger.info(f"🎯 User {user_id} entered grammar_command")

    # ───────── Fetch Grammar Progress Info ─────────
    g_row = await fetch_one(
        """
        SELECT current_topic, current_level
        FROM grammar_user_progress
        WHERE user_id = ?
        """,
        (user_id,),
    )

    current_topic = g_row[0] if g_row and g_row[0] else "01_to_be_present_simple"
    current_level = g_row[1] if g_row and g_row[1] is not None else 1

    # ───────── Count Correct, Incorrect, and Completed for Current Level ─────────
    stats_row = await fetch_one(
        """
        SELECT 
            COALESCE(SUM(correct_count), 0) AS correct_total,
            COALESCE(SUM(incorrect_count), 0) AS incorrect_total,
            COALESCE(SUM(CASE WHEN is_completed_grammar THEN 1 ELSE 0 END), 0) AS completed_total
        FROM grammar_user_question_stats
        WHERE user_id = ? AND topic = ? AND level = ?
        """,
        (user_id, current_topic, current_level),
    )

    correct_grammar = stats_row[0] if stats_row and stats_row[0] is not None else 0
    incorrect_grammar = stats_row[1] if stats_row and stats_row[1] is not None else 0
    completed_grammar = stats_row[2] if stats_row and stats_row[2] is not None else 0

    total_questions_per_level = 6  # fixed number per level
    
    readable_topic = current_topic
    if readable_topic:
        # remove leading number + underscore (e.g. "01_")
        readable_topic = re.sub(r"^\d+_", "", readable_topic)
        # replace underscores with spaces
        readable_topic = readable_topic.replace("_", " ")
        # capitalize each word
        readable_topic = readable_topic.capitalize()


    progress_text = (
        f"📘 *Grammar Progress*\n\n"
        f"• Topic: *{escape_markdown(readable_topic, version=2)}*\n"
        f"• Level: *{current_level}*\n\n"
        f"✅ Correct: *{correct_grammar}*\n"
        f"❌ Incorrect: *{incorrect_grammar}*\n\n"
        f"*{completed_grammar}/{total_questions_per_level}* Completed in this level"
    )

    # ───────── Send and store Grammar Progress Message ─────────
    progress_msg = await safe_telegram_call(
        lambda: context.bot.send_message(
            chat_id=user_id,
            text=progress_text,
            parse_mode=ParseMode.MARKDOWN_V2,
        )
    )

    if progress_msg:
        context.user_data["grammar_progress_message_id"] = progress_msg.message_id
        context.user_data["grammar_progress_chat_id"] = user_id

    topic, level = await ensure_g_progress_row(user_id)
    sent = await safe_telegram_call(lambda: context.bot.send_message(
        chat_id=update.effective_chat.id,
        text="⏳"
    ))
    await asyncio.sleep(2)
    if sent:
        await show_random_g_question(update, user_id, topic, level, sent, context)

#___________________________________________________________________________________________

async def interest_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    user_id = user.id

    # sync the latest username
    await sync_username(user)

    if await is_user_blocked(user_id):
        return
    
    if await handle_max_users_limit(update, context, user_id):
        return
    
    # if not await check_request_limit(update, context, user_id, user.username):
    #     return

    if await is_first_time_user(user_id):
        await safe_send_message(update, "🔒 Please type /start to begin using the bot")
        return
    
    # Check has_completed_count threshold for /grammar
    row = await fetch_one(
        "SELECT has_completed_count FROM user_stats WHERE user_id = ?",
        (user_id,),
    ) 

    if not row or row[0] < 33:
        return

    # check member & stats
    member_row = await fetch_one(
        """
        SELECT member_stat FROM user_stats WHERE user_id = ?
        """, 
        (user_id,),
    )
    # logger.info("\n------174------ interest_command  SELECT member_stat FROM user_stats\n")

    # enforce gold membership
    if not member_row or member_row[0] != "gold member":
        await safe_send_message(update, "🔒 Only Gold Members can lock USDT for interest")
        return

    # count how many times this user has locked USDT
    lock_count_row = await fetch_one(
        "SELECT locked_counter FROM interest WHERE user_id = ?", (user_id,)
    )
    locked_counter = lock_count_row[0] if lock_count_row else 0

    
    # enforce max lock count (6 times)
    if locked_counter >= 6:
        await safe_send_message(
            update,
            "⚠️ You’ve already locked USDT 6 times\n"
            "🚫 You can’t lock any more funds for interest at the moment"
        )
        return
    
    usdt_row = await fetch_one(
        """
        SELECT current_usdt_amount FROM quiz_user_progress WHERE user_id = ?
        """, 
        (user_id,),
    )
    # logger.info("\n------175------ interest_command  SELECT current_usdt_amount FROM quiz_user_progress\n")
    
    interest_row = await fetch_one(
        """
        SELECT amount_locked, unlock_in_days FROM interest WHERE user_id = ?
        """, 
        (user_id,),
    )
    # logger.info("\n------176------ interest_command  SELECT amount_locked, unlock_in_days FROM interest\n")

    current_usdt = usdt_row[0] if usdt_row else 0
    if not interest_row or interest_row[0] == 0:
        # Show lock options
        if current_usdt < 1:
            await safe_send_message(update, "⚠️ You need at least 1 USDT to lock")
            return
        
        remaining = 6 - locked_counter
        logger.info(f"🎯 User {user_id} entered interest_command | locks used: {locked_counter}/6")

        # Show lock options
        buttons = [
            [InlineKeyboardButton("💵 1 USDT", callback_data="interest_lock_1")],
            [InlineKeyboardButton("💵 2 USDT", callback_data="interest_lock_2")],
            [InlineKeyboardButton("💵 4 USDT", callback_data="interest_lock_4")],
            [InlineKeyboardButton("💵 8 USDT", callback_data="interest_lock_8")],
        ]
        await safe_send_message(
            update,
            f"💰 Current USDT `{current_usdt}`\n"
            f"🔒 You can still lock funds *{remaining}* more time{'s' if remaining > 1 else ''}\n\n"
            "🚀 *30 days get 5% interest*\n Choose an amount to lock in", 
            reply_markup=InlineKeyboardMarkup(buttons)
        )
        return

    amt, days = interest_row
    if days > 0:
        row = await fetch_one(
            "SELECT last_locked FROM interest WHERE user_id = ?", 
            (user_id,),
        )
        # logger.info("\n------180------ interest_command  SELECT last_locked FROM interest\n")

        interest_so_far = 0.0
        interest_line = ""
        if row and row[0]:
            try:
                # row[0] is already a datetime from Postgres, just ensure timezone is set
                lock_start = row[0]
                if lock_start.tzinfo is None:
                    lock_start = lock_start.replace(tzinfo=ZoneInfo("Asia/Tehran"))
                else:
                    lock_start = lock_start.astimezone(ZoneInfo("Asia/Tehran"))
                now = datetime.now(ZoneInfo("Asia/Tehran"))

                logger.info(f"now = {now}")
                logger.info(f"lock_start = {lock_start}")

                elapsed = (now - lock_start).total_seconds()
                max_seconds = 30 * 24 * 3600  # 30 days

                if 0 < elapsed < max_seconds:
                    ratio = Decimal(elapsed) / Decimal(max_seconds)
                    interest_so_far = amt * Decimal("0.05") * ratio  # 5% monthly
                    interest_line = f"💰 Interest earned so far: `{interest_so_far:.8f}` USDT"
                
                logger.info(
                    f"💰 Interest calc → user={user_id}, amt={amt:.6f}, days_left={days}, "
                    f"lock_start={row[0]}, elapsed={elapsed:.0f}s, interest_so_far={interest_so_far:.8f}"
                )
            except Exception as e:
                logger.warning(f"⚠️ last_locked parse failed for user={user_id}, value={row[0]}: {e}")
        else:
            logger.debug(f"ℹ️ No last_locked found for user={user_id}")

        await safe_send_message(
            update,
            f"✅ You currently have `{amt:.3f}` USDT locked\n"
            f"⏳ Unlock and redeem in {days} days\n\n"
            f"{interest_line}"
        )

    elif amt > 0 and days <= 0:
        buttons = [
            [InlineKeyboardButton("💸 Redeem Now", callback_data="interest_redeem_now")]
        ]
        await safe_send_message(
            update,
            (
                f"🔥🔥 Your `{amt:.3f}` USDT lock period has ended 🔥🔥\n"
                "    Tap below to redeem your principal \\+ 5% interest"
            ),
            reply_markup=InlineKeyboardMarkup(buttons),
        )
        return

#___________________________________________________________________________________________

OPENAI_API_URL = "https://api.openai.com/v1/chat/completions"
async def chat_with_openai(update: Update, text: str, context: ContextTypes.DEFAULT_TYPE, model="gpt-4o-mini"):

    user = update.effective_user
    user_id = user.id
    logger.info(f"🎯 User {user_id} entered chat command")


    headers = {
        "Authorization": f"Bearer {OPENAI_API_KEY}",
        "Content-Type": "application/json"
    }

    user_context = await get_user_chat_context(user_id)

    messages = [
        {"role": "system", "content": f"{SYSTEM_PROMPT}\n\n{user_context}"},
        {"role": "user", "content": text}
    ]

    # Prepare payload
    data = {
        "model": model,
        "messages": messages,
        "temperature": 0.6,
        "max_tokens": 200,
    }

    try:
        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.post(OPENAI_API_URL, headers=headers, json=data)
            r.raise_for_status()
            reply = r.json()["choices"][0]["message"]["content"]
    except Exception as e:
        logger.error(f"❌ OpenAI chat error for user {user_id}: {e}")
        reply = "⚠️ خطایی پیش آمد، لطفاً دوباره امتحان کن"

    # No memory saved — always use the same tone and behavior
    context.user_data["chat_history"] = []  # optional: clear any leftover history

    return reply

#___________________________________________________________________________________________

# Telegram handler for /chat
async def farsi_chat(update: Update, context: ContextTypes.DEFAULT_TYPE):

    user = update.effective_user
    user_id = user.id

    # sync the latest username
    await sync_username(update.effective_user)

    if await is_user_blocked(user_id):
        return
    
    if await handle_max_users_limit(update, context, user_id):
        return
    
    # if not await check_request_limit(update, context, user_id, user.username):
    #     return

    if await is_first_time_user(user_id):
        await safe_send_message(update, "🔒 Please type /start to begin using the bot")
        return

    # Prevent cheating while a quiz question is active
    if "question_sent_at" in context.user_data:
        if await is_recent(context, update, user_id, max_age_sec=30):
            await safe_send_message(
                update,
                "🕐 تا وقتی سؤال فعلی تموم نشده نمی‌تونی از چت استفاده کنی\nبعد از چند ثانیه دوباره /chat رو امتحان کن"
            )
            return
    
    # Clear any lingering input flags to reset flow cleanly
    clear_input_flags(context)
    
    # Check has_completed_count threshold for /grammar
    row = await fetch_one(
        "SELECT has_completed_count FROM user_stats WHERE user_id = ?",
        (user_id,),
    ) 

    if not row or row[0] < 30:
        return
    
    if not await check_chat_limits(update, user_id):
        return

    text = (update.message.text or "").strip()
    context.user_data["awaiting_AIchat_input"] = True

    user = update.effective_user
    user_id = user.id

    # Ensure text exists
    if not text:
        await safe_send_message(
            update,
            "اگه سوالی درباره باما بات داری، بنویس تا راهنماییت کنم"
        )
        return

    # Check input length (limit: 100 chars)
    if len(text) > 100:
        await safe_send_message(
            update,
            "Your question is too long\nPls try shorter question"
        )
        return

    # --- Show "please wait" message ---
    wait_message = await safe_telegram_call(
        lambda: context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="⏳ لطفاً صبر کن، در حال دریافت پاسخ از BaMaEng\\.\\.\\.",
            parse_mode="MarkdownV2"
        )
    )
    
    # Call chat API
    response = await chat_with_openai(update, text, context)

    # Ensure it's a string
    if not isinstance(response, str):
        logger.warning(f"Unexpected response type from chat_with_openai: {type(response)}")
        response = str(response or "")

    clean_response = clean_markdown_symbols(response)
    safe_text = escape_markdown(clean_response, version=2)

    # --- Update usage stats ---
    char_count = len(safe_text)
    await execute(
        """
        UPDATE user_stats
        SET chat_char_used = COALESCE(chat_char_used, 0) + ?,
            chat_count_used = COALESCE(chat_count_used, 0) + 1
        WHERE user_id = ?
        """,
        (char_count, update.effective_user.id),
    )
   
    # --- Replace the wait message with the final reply ---
    if wait_message and getattr(wait_message, "message_id", None):
        await safe_telegram_call(
            lambda: context.bot.edit_message_text(
                chat_id=update.effective_chat.id,
                message_id=wait_message.message_id,
                text=safe_text,
                parse_mode="MarkdownV2"
            )
        )
    else:
        await safe_send_message(update, safe_text)

#___________________________________________________________________________________________

