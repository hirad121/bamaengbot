
import asyncio
import json
import random
import time
import re

from telegram import User, Update, BotCommand, BotCommandScopeChat, InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery, Message
from telegram.constants import ParseMode
from telegram.ext import ContextTypes
from telegram.helpers import escape_markdown

from app.config.settings import MODE, QUESTIONS_DIR, USDT_CORRECT_GRAMMAR
from app.db.user_stats import increment_request_count, get_user_request_limit
from app.utils.telegram_retry import safe_telegram_call, safe_telegram_fetch
from app.utils.text_utils import  normalize_username
from app.utils.usdt import format_usdt_reward_message
from app.db.usdt_rewards import quiz_notify_usdt_limit_reached, quiz_eligible_for_reward
from app.db.database_helper import execute, fetch_all, fetch_one, fetch_val
from app.features.unlock.unlock_manager import check_task_completion


from datetime import datetime, timezone

GRAMMAR_DIR = QUESTIONS_DIR / "grammar"

if MODE == 'pro':
    from app.config.log import logger


if MODE == 'dev':
    import logging
    logger = logging.getLogger("uvicorn")
    logger.setLevel(logging.INFO)


async def update_user_commands(bot, user_id: int, member_stat: str):
    
    row = await fetch_one(
        "SELECT correct, incorrect, has_completed_count FROM user_stats WHERE user_id = ?", 
        (user_id,),
    )
    # logger.info("\n------29------ update_user_commands  SELECT correct, incorrect, has_completed_count  user_stats\n")

    if not row:
        return  # user not found, nothing to do

    correct, incorrect, has_completed_count = row

    # If user hasn’t answered anything → only show /start
    if (correct == 0 and incorrect == 0 and has_completed_count == 0):
        await safe_telegram_call(
            lambda: bot.set_my_commands(
                [BotCommand("start", "Start the vocabulary quiz")],
                scope=BotCommandScopeChat(chat_id=user_id)
            )
        )
        return

    # Base commands
    commands = [BotCommand("start", "Start the vocabulary quiz")]
    commands.append(BotCommand("agreement", "View the most recent version of our agreement"))

    # Unlock progressively by completion count
    if has_completed_count >= 6:
       commands.append(BotCommand("quiz", "Begin Vocab Quiz"))
    if has_completed_count >= 9:
        commands.append(BotCommand("grammar", "Practice Grammar questions anytime"))
    if has_completed_count >= 12:
        commands.append(BotCommand("balance", "Check your USDT balance"))
    if has_completed_count >= 15:
        commands.append(BotCommand("membership", "View membership plans"))
    if has_completed_count >= 18:
        commands.append(BotCommand("cashout", "Request USDT payout"))
    if has_completed_count >= 21:
        commands.append(BotCommand("referrals", "View and refer users"))
    if has_completed_count >= 24:
        commands.append(BotCommand("help", "Get help and contact support"))
    if has_completed_count >= 27:
        commands.append(BotCommand("speech", "Type text in English, get .mp3 speech"))
    if has_completed_count >= 30:
        commands.append(BotCommand("chat", "Chat with us if you have any questions"))

    # Member-only commands
    if member_stat in ("gold/pending", "gold member", "diamond member"):
        commands.append(BotCommand("profile", "View your membership info"))
        # if has_completed_count >= 33:
        #     commands.append(BotCommand("interest", "Lock USDT earn 5% monthly interest"))

    # Set final command list
    await safe_telegram_call(
        lambda: bot.set_my_commands(
            commands,
            scope=BotCommandScopeChat(chat_id=user_id)
        )
    )

#___________________________________________________________________________________________

async def check_request_limit(update: Update, context, user_id: int, username: str) -> bool:

    await ensure_user_exists(user_id, username)

    # Check if user limit_reached
    allowed = await increment_request_count(user_id, username)

    if allowed:

        # reset limit_reached if previously limit_reached set to 1
        await execute(
            "UPDATE user_stats SET limit_reached = ? WHERE user_id = ?", 
            (False, user_id),
        )
        # logger.info("\n------17------ check_request_limit  reset limit_reached if user allowed \n")
        return True


    # User not allowed: limit_reached & notify (only once per day)
    await execute(
        "UPDATE user_stats SET limit_reached = ? WHERE user_id = ?", 
        (True, user_id),
    )
    # logger.info("\n------18------ check_request_limit  UPDATE user_stats limit_reached = True\n")

    # Fetch membership status
    row = await fetch_one(
        "SELECT member_stat FROM user_stats WHERE user_id = ?",
        (user_id,),
    )
    member_stat = row[0].lower() if row and row[0] else "none"

    if member_stat == "none":
        message_text = (
            "⏱️ You’ve reached your *daily limit*\\!\n\n"
            "💎 Upgrade to *Gold Membership* using /membership\n"
            "for higher daily limits, more *USDT rewards*, "
            "and more frequent *cashout opportunities*"
            "\n\n\n"
            "⏱️ به سقف روزانه خود رسیدی\\!\n\n"
            "💎 با استفاده از دستور /membership عضو *طلایی* شو\n"
            "تا سقف روزانه بیشتر، پاداش‌ USDT بیشتر و برداشت‌های بیشتری داشته باشی"
        )
    else:
        message_text = (
            "⏱️ You’ve reached your daily limit\n"
            "Please come back tomorrow\\!"
            "\n\n\n"
            "⏱️ به سقف روزانه خود رسیدی\\!\n"
            "لطفاً فردا دوباره برگرد 🌅"
        )

    if update.callback_query:
        result = await safe_telegram_fetch(
            lambda: update.callback_query.edit_message_text(
                text=message_text,
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )
        if result is None and update.callback_query.message:
            # fallback if edit fails
            await safe_send_message(update, message_text)
    elif update.message:
        await safe_send_message(update, message_text)

    return False

#___________________________________________________________________________________________

async def is_first_time_user(user_id: int) -> bool:
    row = await fetch_one(
        "SELECT correct, incorrect FROM user_stats WHERE user_id = ?",
        (user_id,),
    )
    # logger.info("\n------95------ is_first_time_user SELECT correct, incorrect\n")

    if not row:
        return True  # user not found → treat as first-time

    correct, incorrect = row
    total_answers = (correct or 0) + (incorrect or 0)

    # Return True if total ≤ 6 → first-time user
    return total_answers <= 6
        
#___________________________________________________________________________________________

async def is_user_blocked(user_id: int) -> bool:
    row = await fetch_one(
        "SELECT blocked FROM user_stats WHERE user_id = ?",
        (user_id,),
    )
    # logger.info("\n------4------ is_user_blocked\n")
    return row is not None and (row[0] == 1 or row[0] is True)
        
#___________________________________________________________________________________________

async def auto_block_if_flagged_too_much(user_id: int):
    row = await fetch_one(
        """
        SELECT COUNT(*) FROM user_flags WHERE user_id = ?
        """, 
        (user_id,),
    ) 
    # logger.info("\n------121------ auto_block_if_flagged_too_much SELECT all the rows of user's user_flags\n")
    flag_count = row[0] if row else 0

    if flag_count >= 5:
        await execute(
            """
            UPDATE user_stats SET blocked = True WHERE user_id = ?
            """, 
            (user_id,),
        )
        logger.info("\n------122------ auto_block_if_flagged_too_much UPDATE user_stats SET blocked = True\n")
        return True  # Indicate user was blocked

    return False  # Not blocked

#___________________________________________________________________________________________

async def safe_send_message(update: Update, text: str, reply_markup=None, parse_mode=ParseMode.MARKDOWN_V2):
    if not text:
        logger.warning("⚠️ Tried to send empty message.")
        return

    try:
        target = (
            update.message
            if update.message else
            update.callback_query.message if update.callback_query else None
        )

        if target:
            await safe_telegram_fetch(
                lambda: target.reply_text(
                    text,
                    parse_mode=parse_mode,
                    reply_markup=reply_markup
                )
            )
        else:
            logger.warning("⚠️ No valid message target in update.")

    except Exception as e:
        logger.exception(f"❗ Failed in safe_send_message: {e}")

#___________________________________________________________________________________________

async def is_recent(context, update: Update, user_id, max_age_sec=30) -> bool:
    # Case 1: Quiz answer (has question_sent_at)
    if "question_sent_at" in context.user_data:
        sent_time = context.user_data["question_sent_at"]
    # Case 2: Command like /start - fallback to Telegram message date
    elif update.message and update.message.date:
        sent_time = update.message.date.replace(tzinfo=timezone.utc)
    else:
        return False    

    # Make sure both datetimes are in the same tz
    if sent_time.tzinfo is None:
        sent_time = sent_time.replace(tzinfo=timezone.utc)
        logger.info("❌ Different time zone")
    else:
        sent_time = sent_time.astimezone(timezone.utc)

    now = datetime.now(tz=timezone.utc)
    age = (now - sent_time).total_seconds()
    return age <= max_age_sec

#___________________________________________________________________________________________

async def handle_max_users_limit(update, context, user_id: int) -> bool:
    user = update.effective_user
    username = user.username or user.full_name or str(user_id)

    await ensure_user_exists(user_id, username)

    # Step 1: Check if user has already started
    row = await fetch_one(
        "SELECT has_started FROM user_stats WHERE user_id = ?", 
        (user_id,),
    )
    # logger.info("\n------5------ handle_max_users_limit  has_started\n")
    has_started = row[0] if row else 0

    if has_started == 1:
        return False  # Already started → allow

    # 2. Count how many users have started
    total_started_users = await fetch_val(
        "SELECT COUNT(*) FROM user_stats WHERE has_started = TRUE"
    )
    logger.info("\n------6------ handle_max_users_limit  total_started_users\n")

    # 3. Fetch max_users from app_limits
    row = await fetch_one(
        "SELECT max_users FROM app_limits WHERE id = 1"
    )
    logger.info("\n------7------ handle_max_users_limit  max_users\n")
    max_users = row[0] if row else 1

    if total_started_users >= max_users:
        # Step 3: Check user's block message count
        user_row = await fetch_one(
            """
            SELECT max_users_message_count, blocked_due_to_max_users
            FROM user_stats WHERE user_id = ?
            """,
            (user_id,),
        )
        logger.info("\n------8------ handle_max_users_limit  total_started_users >= max_users\n")
        count = user_row[0] if user_row and user_row[0] is not None else 0
        

        # Step 4: Show block message if under threshold
        if count < 3:
            text = (
                "🙏 Sorry, we’ve reached maximum capacity for now\\.\n\n"
                "Please try again later\\!\n\n"
                "🚧 We're working to expand our limits\\!"
            )

            target = (
                update.message
                if update.message else
                update.callback_query.message if update.callback_query and update.callback_query.message else None
            )

            if target:
                await safe_telegram_call(lambda: target.reply_text(text, parse_mode=ParseMode.MARKDOWN_V2))
                logger.info(f"🚧 User {user_id} Notified max capacity reached ")

            # Update block flags and count
            await execute(
                """
                UPDATE user_stats
                SET 
                    max_users_message_count = ?,
                    blocked_due_to_max_users = CASE 
                        WHEN blocked_due_to_max_users = FALSE THEN TRUE
                        ELSE blocked_due_to_max_users
                    END
                WHERE user_id = ?
                """,
                (count + 1, user_id),
            )
            logger.info("\n------9------ handle_max_users_limit  max_users_message_count + 1\n")
            
        return True  # Blocked

    return False  # Let them pass

#___________________________________________________________________________________________


# Utility to clear all input flags
def clear_input_flags(context):
    for key in list(context.user_data.keys()):
        if (
            key.startswith("awaiting_") or
            key.startswith("pending_") or
            key.endswith("_mode") or
            key.startswith("registering_") or
            key.startswith("next_") or
            key.startswith("referral_") or
            key.startswith("quiz_") or
            key.startswith("profile_") or
            key == "flow"
        ):
            context.user_data.pop(key, None)

#___________________________________________________________________________________________

async def ensure_user_is_referred(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    user = update.effective_user
    user_id = user.id
    username = user.username or user.full_name or str(user_id)
    username = username.lower()

    now_dt = datetime.now(tz=timezone.utc)

    row = await fetch_one(
        "SELECT 1 FROM referrals WHERE referred_username = ?",
        (username,),
    )
    # logger.info("\n------2------ ensure_user_is_referred\n")

    is_referred = row is not None

    if not is_referred:
        logger.info(f"user_id: {user_id}")

        await execute(
            """
            INSERT INTO user_need_referral (user_id, username, created_at)
            VALUES (?, ?, ?)
            ON CONFLICT (user_id) DO NOTHING
            """, 
            (user_id, username, now_dt),
        )
        # logger.info("\n------3------ ensure_user_is_referred  USER IS NOT REFERRED\n")

        await safe_send_message(
            update,
            "⏱️  This bot is currently invite\\-only\n"
            "در حال حاضر این ربات فقط با دعوت قابل استفاده است"
        )
        return False  # Not referred

    return True  # User is referred

#___________________________________________________________________________________________

async def sync_username(user: User):
    username = user.username or user.full_name or str(user.id)
    username = normalize_username(username)
    
    await execute("""
        INSERT INTO user_stats (user_id, username)
        VALUES (?, ?)
        ON CONFLICT(user_id) DO UPDATE SET username = excluded.username
        """, 
        (user.id, username),
    )
    # logger.info("\n------19------ sync_username  INSERT user_stats\n")

#___________________________________________________________________________________________

async def ensure_user_exists(user_id: int, username: str) -> None:
    now_dt = datetime.now(tz=timezone.utc)

    row = await fetch_one(
        "SELECT 1 FROM user_stats WHERE user_id = ?",
        (user_id,),
    )
    # logger.info("\n------10------ ensure_user_exists  SELECT 1 FROM user_stats \n")
    exists = row is not None

    if not exists:

        # Insert new user
        await execute(
            """
            INSERT INTO user_stats (
                user_id, username, question_number, last_request_date, 
                last_activity, request_count, total_requests, join_date, member_stat,
                max_users_message_count, blocked_due_to_max_users, characters_left
            )
            VALUES (?, ?, 1, ?, ?, 1, 1, ?, 'none', 0, ?, 50)
            """, 
            (user_id, username, now_dt, now_dt, now_dt, False),
        )
        # logger.info("\n------11------ ensure_user_exists  INSERT user_stats if not exists \n")

        # Ensure user has a row in quiz_user_progress
        await execute(
            """
            INSERT INTO quiz_user_progress (user_id)
            VALUES (?)
            ON CONFLICT(user_id) DO NOTHING
            """,
            (user_id,),
        )
        # logger.info("\n------12------ ensure_user_exists  INSERT quiz_user_progress \n")

#___________________________________________________________________________________________

async def _edit_box(target, text, reply_markup=None):
    """Edit a message box whether it's from /grammar (Message) or a CallbackQuery."""
    if isinstance(target, CallbackQuery):
        await safe_telegram_call(
            lambda: target.edit_message_text(text, reply_markup=reply_markup, parse_mode=ParseMode.MARKDOWN_V2)
        )
    elif isinstance(target, Message):
        await safe_telegram_call(
            lambda: target.edit_text(text, reply_markup=reply_markup, parse_mode=ParseMode.MARKDOWN_V2)
        )
    else:
        logger.error(f"⚠️ Unsupported target type in _edit_box: {type(target)}")

#___________________________________________________________________________________________

async def ensure_g_progress_row(user_id: int):
    """Ensure grammar_user_progress row exists for the user."""

    row = await fetch_one(
        """
        SELECT current_topic, current_level
        FROM grammar_user_progress
        WHERE user_id = ?
        """, 
        (user_id,),
    )
    # logger.info("\n------135------ ensure_g_progress_row SELECT current_topic, current_level FROM grammar_user_progress\n")

    if row:
        return row  # (topic, level)

    # Insert defaults
    topic, level = "01_to_be_present_simple", 1
    await execute(
        """
        INSERT INTO grammar_user_progress
        (user_id, current_topic, current_level, completed_levels, total_grammar_usdt_earned)
        VALUES (?, ?, ?, 0, 0)
        """, 
        (user_id, topic, level),
    )
    # logger.info("\n------136------ ensure_g_progress_row Insert defaults\n")


    logger.info(f"🆕 Seeded grammar_user_progress → user={user_id}, topic={topic}, level={level}")
    return topic, level

#___________________________________________________________________________________________

def _level_file(topic: str, level: int):
    return GRAMMAR_DIR / topic / f"level_{level:02}.json"

async def import_current_level_questions(user_id: int, topic: str, level: int):
    """Seed grammar_user_question_stats for the user if not already seeded."""
    file_path = _level_file(topic, level)
    if not file_path.exists():
        logger.warning(f"⚠️ Missing grammar file {file_path}")
        return []
    


    with open(file_path, encoding="utf-8") as f:
        questions = json.load(f)

    # 1. Check if this level already has uncompleted questions
    row = await fetch_one(
        """
        SELECT 1
        FROM grammar_user_question_stats
        WHERE user_id = ? AND topic = ? AND level = ? AND is_completed_grammar = ?
        LIMIT 1
        """,
        (user_id, topic, level, False),
    )
    if row:
        logger.info(f"🔎 Level {level} already seeded for {user_id}, has incomplete Qs → skipping reseed")
        return questions

    
    # 2. If not, seed fresh stats
    for i in range(len(questions)):
        await execute(
            """
            INSERT INTO grammar_user_question_stats
            (user_id, question_id, topic, level, correct_count, incorrect_count, is_completed_grammar)
            VALUES (?, ?, ?, ?, 0, 0, ?)
            ON CONFLICT(user_id, question_id, topic, level) DO NOTHING
            """, 
            (user_id, i, topic, level, False),
        )
        # logger.info("\n------156------ import_current_level_questions INSERT INTO grammar_user_question_stats\n")

    logger.info(f"💾 Seeded {len(questions)} Qs → user={user_id}, {topic} L{level}")
    return questions

#___________________________________________________________________________________________

async def show_random_g_question(update, user_id: int, topic: str, level: int, target, context):
    questions = await import_current_level_questions(user_id, topic, level)

    if not questions:
        await _edit_box(target, "✅🎉 You have completed all the grammar questions\nPlease come back later")    
        return

    # Get incomplete QIDs
    incomplete_rows = await fetch_all(
        """
        SELECT question_id
        FROM grammar_user_question_stats
        WHERE user_id = ? AND topic = ? AND level = ? AND is_completed_grammar = ?
        """, 
        (user_id, topic, level, False),
    )
    # logger.info("\n------137------ show_random_g_question Get incomplete QIDs\n")
    # Flatten into list of IDs
    incomplete_ids = [row[0] for row in incomplete_rows]

    if not incomplete_ids:
        logger.info(f"✅ All questions completed for {topic} L{level} → user={user_id}")
        # Mark level complete
        await level_up(update, user_id, target, context, topic, level)
        
        # Update progress summary message live
        await update_grammar_progress_message(context, user_id)
        return

    qid = random.choice(incomplete_ids)
    q = questions[qid]

    options = [q["correct"]] + q["distractors"]
    random.shuffle(options)

    # Fetch current request_count
    row = await fetch_one(
        "SELECT request_count FROM user_stats WHERE user_id = ?",
        (user_id,)
    )
    request_count = row[0] if row else 0

    limit = await get_user_request_limit(user_id)

    context.user_data["grammar_question"] = (topic, level, qid, q)
    context.user_data["grammar_options"] = options
    context.user_data["grammar_question_sent_at"] = time.time()

    grammar_point = escape_markdown(q.get("grammar_point", ""), version=2)
    fa_sentence   = escape_markdown(q.get("fa_sentence", ""), version=2)
    en_question   = escape_markdown(q["en_question"], version=2)

    text = (
        f"    {request_count} / {limit}\n"
        f"📘  _*{grammar_point}*_\n\n"
        f"🧠  *Choose the correct answer:*\n\n"
        f"{fa_sentence}\n\n"
        f"✨ {en_question} ✨"
    )
    buttons = [[InlineKeyboardButton(opt, callback_data=f"grammar_answer_{i}")]
               for i, opt in enumerate(options)]

    await _edit_box(target, text, InlineKeyboardMarkup(buttons))
    logger.info(f"📝 Showing Q{qid} → user={user_id}, {topic} L{level}")

#___________________________________________________________________________________________

async def handle_grammar_answer(update, query, context, selected_idx: int):
    user_id = query.from_user.id
    user = update.effective_user
    topic, level, qid, q = context.user_data.get("grammar_question")
    options = context.user_data["grammar_options"]

    sent_at = context.user_data.get("grammar_question_sent_at", 0)
    elapsed = round(time.time() - sent_at, 3)
    feedback_note = " "

    # Expiry check (20 seconds)
    if time.time() - sent_at > 30:
        await _edit_box
        (
            query, 
            "⌛ This question has expired\nHit /grammar to start again"
            "\n\n"
            "⌛ زمان این سوال تمام شده است\nبا /grammar دوباره شروع کن"
        )
        logger.info(f"⏰ Expired Q{qid} for user={user_id}, {topic} L{level}")
        return
    
    if not await check_request_limit(update, context, user_id, user.username):
        return

    chosen = options[selected_idx]
    correct = (chosen == q["correct"])

    # Default rewards
    reward_amount = float(USDT_CORRECT_GRAMMAR)

    # Increment counters
    await execute(
        """
        UPDATE grammar_user_progress
        SET grammar_q_number = COALESCE(grammar_q_number, 0) + 1,
            total_grammar_time = COALESCE(total_grammar_time, 0) + ?
        WHERE user_id = ?
        """, 
        (elapsed, user_id),
    )
    # logger.info("\n------138------ handle_grammar_answer Increment counters for time\n")

    # Recompute average time
    await execute(
        """
        UPDATE grammar_user_progress
        SET average_grammar_time = total_grammar_time * 1.0 / grammar_q_number
        WHERE user_id = ? AND grammar_q_number > 0
        """, 
        (user_id,),
    )
    # logger.info("\n------139------ handle_grammar_answer Recompute average time\n")

    if correct:
        await execute(
            """
            UPDATE grammar_user_question_stats
            SET correct_count = correct_count + 1
            WHERE user_id = ? AND topic = ? AND level = ? AND question_id = ?
            """, 
            (user_id, topic, level, qid),
        )
        # logger.info("\n------140------ handle_grammar_answer Correct UPDATE grammar_user_question_stats correct_count++\n")

        await execute("""
            UPDATE grammar_user_progress
            SET correct_grammar = correct_grammar + 1
            WHERE user_id = ?
            """,
            (user_id,),
        )
        # logger.info("\n------141------ handle_grammar_answer Correct UPDATE grammar_user_progress correct_grammar++\n")

        await execute(
            """
            UPDATE user_stats
            SET correct = correct + 1
            WHERE user_id = ?
            """, (user_id,),
        )
        # logger.info("\n------142------ handle_grammar_answer Correct UPDATE user_stats correct++\n")

    else:
        await execute(
            """
            UPDATE grammar_user_question_stats
            SET incorrect_count = incorrect_count + 1
            WHERE user_id = ? AND topic = ? AND level = ? AND question_id = ?
            """, 
            (user_id, topic, level, qid),
        )
        # logger.info("\n------143------ handle_grammar_answer Incorrect UPDATE grammar_user_question_stats incorrect_count++\n")

        await execute(
            """
            UPDATE grammar_user_progress
            SET incorrect_grammar = incorrect_grammar + 1
            WHERE user_id = ?
            """, 
            (user_id,),
        )
        # logger.info("\n------144------ handle_grammar_answer Incorrect UPDATE grammar_user_progress incorrect_grammar++\n")

        await execute(
            """
            UPDATE user_stats
            SET incorrect = incorrect + 1
            WHERE user_id = ?
            """, 
            (user_id,),
        )
        # logger.info("\n------145------ handle_grammar_answer Incorrect UPDATE user_stats incorrect++\n")


    # Mark complete rule (2 correct & correct ≥ 2x incorrect)
    row = await fetch_one(
        """
        SELECT correct_count, incorrect_count
        FROM grammar_user_question_stats
        WHERE user_id = ? AND topic = ? AND level = ? AND question_id = ?
        """, 
        (user_id, topic, level, qid),
    )
    # logger.info("\n------146------ handle_grammar_answer SELECT correct_count, incorrect_count to check if completed\n")

    g_correct, g_incorrect = row if row else (0, 0)

    if g_correct >= 2 and g_incorrect * 2 <= g_correct:
        await execute(
            """
            UPDATE grammar_user_question_stats
            SET is_completed_grammar = ?
            WHERE user_id = ? AND topic = ? AND level = ? AND question_id = ?
            """, 
            (True, user_id, topic, level, qid),
        )
        # logger.info("\n------147------ handle_grammar_answer Completed UPDATE grammar_user_question_stats\n")

        await execute("""
            UPDATE grammar_user_progress
            SET grammer_completed_counter = grammer_completed_counter + 1
            WHERE user_id = ?
            """, (user_id,),
        )
        # logger.info("\n------148------ handle_grammar_answer Completed UPDATE grammar_user_progress grammer_completed_counter++\n")

        await execute(
            """
            UPDATE user_stats
            SET has_completed_count = has_completed_count + 1
            WHERE user_id = ?
            """, 
            (user_id,),
        )
        # logger.info("\n------149------ handle_grammar_answer Completed UPDATE user_stats has_completed_count++\n")


    # Rewards: only if eligible
    eligible = await quiz_eligible_for_reward(user_id)
    logger.info(eligible)
    if eligible:
        await execute(
            """
            UPDATE grammar_user_progress
            SET total_grammar_usdt_earned = total_grammar_usdt_earned + ?
            WHERE user_id = ?
            """, 
            (reward_amount, user_id),
        )
        # logger.info("\n------150------ handle_grammar_answer Eligible UPDATE grammar_user_progress total_grammar_usdt_earned\n")

        if correct:
            await execute(
                """
                UPDATE quiz_user_progress
                SET usdt_correct_grammar = COALESCE(usdt_correct_grammar, 0) + 1,
                    current_usdt_amount = COALESCE(current_usdt_amount, 0) + ?,
                    today_usdt_amount = COALESCE(today_usdt_amount, 0) + ?,
                    total_usdt_earned = COALESCE(total_usdt_earned, 0) + ?
                WHERE user_id = ?
                """, 
                (reward_amount, reward_amount, reward_amount, user_id),
            )
            # logger.info("\n------151------ handle_grammar_answer Correct UPDATE quiz_user_progress\n")


    else:
        if reward_amount > 0:
            # Mark missed grammar reward
            if correct:
                await execute(
                    """
                    INSERT INTO quiz_missed_usdt (user_id, usdt_correct_grammar)
                    VALUES (?, 1)
                    ON CONFLICT(user_id) DO UPDATE
                    SET usdt_correct_grammar = quiz_missed_usdt.usdt_correct_grammar + 1
                    """, 
                    (user_id,),
                )
                # logger.info("\n------153------ handle_grammar_answer Correct Not Eligibale INSERT INTO quiz_missed_usdt\n")

            feedback_note = await quiz_notify_usdt_limit_reached(
                user_id, context, reward_amount
            )


    # Feedback message
    en_question = escape_markdown(q.get("en_question", ""), version=2)
    correct_answer = escape_markdown(q["correct"], version=2)

    if correct:
        feedback = (
            f"✅ *Correct\\!*\n\n"
            f"📘 Question:\n  *{en_question}*\n\n"
            f"✅ Answer:\n  *{correct_answer}*\n"
        )
    else:
        feedback = (
            f"❌ *Incorrect\\!*\n\n"
            f"📘 Question:\n  *{en_question}*\n\n"
            f" Correct answer:\n  *{correct_answer}*\n"
        )

    # Fetch user age from user_stats
    age = await fetch_val(
        "SELECT age FROM user_stats WHERE user_id = ?", 
        (user_id,),
    )

    age = age or 0 

    if eligible:
        feedback += format_usdt_reward_message(user_id, reward_amount, age)
    else:
        if reward_amount > 0:
            feedback += feedback_note or ""

    # Unified unlock logic
    next_hint = await check_task_completion(user_id, context, context.bot)

    if next_hint:
        feedback += f"\n{next_hint}" 

    await _edit_box(query, feedback)

    # Update progress summary message live
    await update_grammar_progress_message(context, user_id)

    await asyncio.sleep(3)
    await show_random_g_question(update, user_id, topic, level, query.message, context)

#___________________________________________________________________________________________

async def level_up(update: Update, user_id: int, target, context, topic: str, level: int):
    """Advance the user to the next level or topic, if available."""
    # Check next level first
    next_file = _level_file(topic, level + 1)
    if next_file.exists():
        await execute(
            """
            UPDATE grammar_user_progress
            SET current_level = current_level + 1,
                completed_levels = completed_levels + 1
            WHERE user_id = ?
            """, 
            (user_id,),
        )
        # logger.info("\n------155------ level_up Level Completed UPDATE grammar_user_progress current_level++ completed_levels++\n")

        await import_current_level_questions(user_id, topic, level + 1)

        # Don’t auto-call show_random_g_question → just show button
        await _edit_box(
            target,
            f"🎉 Level {level} completed\\!\n\nPress below to continue with Level {level+1} in *{topic[3:].replace('_',' ')}*",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("➡️ Next Level", callback_data="grammar_next_level")]
            ])
        )
        return

    # Otherwise check next topic
    topics = sorted([p.name for p in GRAMMAR_DIR.iterdir() if p.is_dir()])
    try:
        idx = topics.index(topic)
    except ValueError:
        idx = -1

    if idx != -1 and idx + 1 < len(topics):
        next_topic = topics[idx + 1]

        await execute(
            """
            UPDATE grammar_user_progress
            SET current_topic = ?, current_level=1,
                completed_levels = completed_levels + 1
            WHERE user_id = ?
            """, 
            (next_topic, user_id),
        )
        logger.info("\n------157------ level_up Topic Completed UPDATE grammar_user_progress completed_levels++\n")

        await import_current_level_questions(user_id, next_topic, 1)
        await _edit_box(
            target,
            f"🎉 Topic completed\\!\n\nPress below to continue with next topic: *{next_topic[3:].replace('_',' ')}*",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("➡️ Next Topic", callback_data="grammar_next_level")]
            ])
        )
        return

    # Nothing left
    await _edit_box(target, "🏆 Congratulations\\! You have completed *all* grammar topics 🎓")
    logger.info(f"🏁 All topics done → user={user_id}")
    return

#___________________________________________________________________________________________

def normalize_phone_number(phone: str) -> str:
    """
    Normalize phone numbers to a consistent digit-only format:
    - Remove '+', spaces, dashes, parentheses
    - Ensure Iran numbers start with '98...'
    - Ensure US/Canada numbers start with '1...'
    """
    if not phone:
        return ""

    # Remove non-digit characters (handles +, spaces, -, (), etc.)
    digits = "".join(c for c in phone if c.isdigit())

    # Iran (leading 0) → convert to country code
    if digits.startswith("0") and len(digits) == 11:
        # Example: 09121234567 → 989121234567
        digits = "98" + digits[1:]

    # Already Iran format (starts with 98, 12 digits total)
    elif digits.startswith("98") and len(digits) == 12:
        pass  # keep as is

    # US/Canada (country code 1, 11 digits total)
    elif digits.startswith("1") and len(digits) == 11:
        pass  

    # If number is too short or doesn’t match known patterns → leave as-is
    return digits

#___________________________________________________________________________________________

def clean_markdown_symbols(text: str) -> str:
    # Remove common Markdown symbols used by OpenAI
    return re.sub(r'[*_`#>\[\]()~\-]', '', text)

#___________________________________________________________________________________________

async def check_chat_limits(update, user_id: int):

    # --- Fetch member status and total chat_characters_used ---
    row = await fetch_one(
        """
        SELECT member_stat, chat_char_used, chat_count_used
        FROM user_stats
        WHERE user_id = ?
        """,
        (user_id,),
    )

    member_stat, used_chars, used_count = row if row else ("none", 0, 0)
    status = (member_stat or "none").lower()
    logger.info(f"💬 Chat usage for {user_id}: {used_chars} chars, {used_count} messages")

    # --- Limits ---
    limit_char_free = 6000
    limit_char_member = 20000
    limit_count_free = 50
    limit_count_member = 150

    # --- Free user check ---
    if status in ("none", "free", "free member") and (
        used_chars >= limit_char_free or used_count >= limit_count_free
    ):
        await safe_send_message(
            update,
            "⏱️ You’ve reached your *free chat limit*\n\n"
            "✨ Upgrade to *Gold Member* for higher chat limit\nUse /membership to upgrade",
        )
        return False

    # --- Gold user check ---
    if status in ("gold member", "gold/pending", "diamond member") and (
        used_chars >= limit_char_member or used_count >= limit_count_member
    ):
        await safe_send_message(
            update,
            "⏱️ You’ve reached your *chat limit* for this month\n",
        )
        return False

    return True
#___________________________________________________________________________________________

async def get_user_chat_context(user_id: int) -> str:
    """
    Fetch combined user stats and quiz progress for contextual chat.
    Returns a short formatted summary string for OpenAI.
    """

    row = await fetch_one(
        """
        SELECT
            us.member_stat,
            us.user_full_name,
            us.correct,
            us.incorrect,
            us.has_completed_count,
            us.chat_char_used,
            us.chat_count_used,
            qp.level_random,
            qp.level_catalog_1,
            qp.level_catalog_2,
            qp.level_catalog_3,
            qp.current_usdt_amount,
            qp.total_usdt_earned,
            qp.today_usdt_amount,
            qp.usdt_completed_word,
            qp.usdt_correct_sentence,
            qp.usdt_completed_en_3,
            qp.usdt_level,
            qp.usdt_referral,
            gp.current_topic,
            gp.current_level,
            gp.completed_levels,
            gp.correct_grammar,
            gp.incorrect_grammar,
            gp.total_grammar_usdt_earned
        FROM user_stats AS us
        LEFT JOIN quiz_user_progress AS qp ON us.user_id = qp.user_id
        LEFT JOIN grammar_user_progress AS gp ON us.user_id = gp.user_id
        WHERE us.user_id = ?
        """,
        (user_id,),
    )

    if not row:
        logger.info(f"📊 No progress found for user {user_id}")
        return "User info: no user data found for this user yet"

    (
        member_stat,
        user_full_name,
        correct,
        incorrect,
        completed,
        chat_chars,
        chat_count,
        level_random,
        level_catalog_1,
        level_catalog_2,
        level_catalog_3,
        current_usdt,
        total_usdt,
        today_usdt,
        completed_words,
        correct_sentences,
        completed_en_3,
        usdt_level,
        usdt_referral,
        current_topic,
        current_level,
        completed_levels,
        correct_grammar,
        incorrect_grammar,
        total_grammar_usdt_earned,
    ) = row

    # Normalize empty/nulls
    member_stat = member_stat or "none"
    user_full_name = user_full_name or "not entered"
    correct = correct or 0
    incorrect = incorrect or 0
    completed = completed or 0
    chat_chars = chat_chars or 0
    chat_count = chat_count or 0
    level_random = level_random or 1
    level_catalog_1 = level_catalog_1 or 1
    level_catalog_2 = level_catalog_2 or 1
    level_catalog_3 = level_catalog_3 or 1
    current_usdt = current_usdt or 0
    total_usdt = total_usdt or 0
    today_usdt = today_usdt or 0
    completed_words = completed_words or 0
    correct_sentences = correct_sentences or 0
    completed_en_3 = completed_en_3 or 0
    usdt_level = usdt_level or 0
    usdt_referral = usdt_referral or 0
    current_topic = current_topic or "01_to_be_present_simple"
    current_level = current_level or 1
    completed_levels = completed_levels or 0
    correct_grammar = correct_grammar or 0
    incorrect_grammar = incorrect_grammar or 0
    total_grammar_usdt_earned = total_grammar_usdt_earned or 0

    # Build a clean context summary
    user_context = (
        f"User info:\n"
        f"- User full name: {user_full_name}\n"
        f"- Membership: {member_stat}\n"
        f"- Total Questions Completed: {completed}\n"
        f"- Correct: {correct}, Incorrect: {incorrect}\n"
        f"- Random Quiz Level: {level_random}\n"
        f"- Business Catalog Level: {level_catalog_1}\n"
        f"- Migration Catalog Level: {level_catalog_2}\n"
        f"- Travel Catalog Level: {level_catalog_3}\n"
        f"- Completed Words: {completed_words}, Correct Sentences: {correct_sentences}, Completed English to English 3 times: {completed_en_3}\n"
        f"- USDT Earned (total): {total_usdt:.6f}, Current Balance: {current_usdt:.6f}, Today: {today_usdt:.6f}\n"
        f"- USDT from Levels: {usdt_level:.6f}, Referrals: {usdt_referral:.6f}\n"
        f"- Chat Used: {chat_count} messages, {chat_chars} characters\n"
        f"- Grammar Topic: {current_topic}\n"
        f"- Grammar Level: {current_level}\n"
        f"- Grammar Levels Completed: {completed_levels}\n"
        f"- Grammar Correct: {correct_grammar}, Incorrect: {incorrect_grammar}\n"
        f"- Grammar USDT Earned: {total_grammar_usdt_earned:.6f}\n"

    )

    return user_context

#___________________________________________________________________________________________

async def update_grammar_progress_message(context, user_id: int):
    chat_id = context.user_data.get("grammar_progress_chat_id")
    message_id = context.user_data.get("grammar_progress_message_id")

    if not chat_id or not message_id:
        return  # Nothing to update yet

    # ───────── Fetch current grammar progress ─────────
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

    # ───────── Count correct, incorrect, and completed ─────────
    stats_row = await fetch_one(
        """
        SELECT 
            COALESCE(SUM(correct_count), 0),
            COALESCE(SUM(incorrect_count), 0),
            COALESCE(SUM(CASE WHEN is_completed_grammar THEN 1 ELSE 0 END), 0)
        FROM grammar_user_question_stats
        WHERE user_id = ? AND topic = ? AND level = ?
        """,
        (user_id, current_topic, current_level),
    )

    correct_grammar = stats_row[0] if stats_row else 0
    incorrect_grammar = stats_row[1] if stats_row else 0
    completed_grammar = stats_row[2] if stats_row else 0

    total_questions_per_level = 6

    # Format topic
    readable_topic = re.sub(r"^\d+_", "", current_topic).replace("_", " ").capitalize()

    progress_text = (
        f"📘 *Grammar Progress*\n\n"
        f"• Topic: *{escape_markdown(readable_topic, version=2)}*\n"
        f"• Level: *{current_level}*\n\n"
        f"✅ Correct: *{correct_grammar}*\n"
        f"❌ Incorrect: *{incorrect_grammar}*\n\n"
        f"*{completed_grammar}/{total_questions_per_level}* Completed in this level"
    )

    await safe_telegram_call(
        lambda: context.bot.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=progress_text,
            parse_mode=ParseMode.MARKDOWN_V2,
        )
    )
