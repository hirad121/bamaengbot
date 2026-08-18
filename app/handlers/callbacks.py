import asyncio
from decimal import Decimal
import re

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
from telegram.constants import ParseMode
from telegram.helpers import escape_markdown
from telegram.error import BadRequest, TimedOut, NetworkError

from datetime import datetime, timezone

from app.config.settings import MODE
from app.handlers.commands import start, save_user_age
from app.utils.command_utils import is_user_blocked, sync_username, handle_grammar_answer, ensure_g_progress_row, show_random_g_question
from app.handlers.text_input_handlers import continue_membership_flow
from app.utils.text_utils import normalize_username
from app.utils.telegram_retry import safe_telegram_call
from app.features.quiz.flow import quiz_show_mode_selection, quiz_show_topic_buttons, quiz_show_next_question, quiz_get_catalog_topics, handle_quiz_answer

from app.db.database_helper import fetch_one, fetch_val, execute

if MODE == 'pro':
    from app.config.log import logger



if MODE == 'dev':
    import logging
    logger = logging.getLogger("uvicorn")
    logger.setLevel(logging.INFO)


async def quiz_handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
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


    if await is_user_blocked(user_id):
        return
    
    # if not await check_request_limit(update, context, user_id, user.username):
    #     return

    logger.info(f"🎯 Quiz started by user_id={user_id}, SOURCE={context.user_data.get('quiz_source')}, TYPE={context.user_data.get('quiz_type')}")

    # ───────── Step 0: Entry from /start buttons
    if query.data in ["quiz_words_random", "quiz_sentences_random"]:
        context.user_data["quiz_type"] = "words" if "words" in query.data else "sentences"
        context.user_data["quiz_source"] = "random"
        await safe_telegram_call(
            lambda: query.edit_message_text(
                f"*🌐 Choose quiz direction:*",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🇬🇧 EN → FA", callback_data="mode_en_fa")],
                    [InlineKeyboardButton("🇮🇷 FA → EN", callback_data="mode_fa_en")],
                    [InlineKeyboardButton("🧠 EN → EN", callback_data="mode_en_en")],
                ]),
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )
        return

    # ───────── Step 1: Catalog (show folders immediately)
    if query.data == "start_catalog":
        topics = quiz_get_catalog_topics()
        if not topics:
            await safe_telegram_call(
             lambda:query.edit_message_text(
                 "⚠️ No topics found under"
                 )
            )
            return
        await quiz_show_topic_buttons(query, topics)

    # ───────── Step 2: After user selects a topic (travel, migrate...)
    elif query.data.startswith("catalog_topic_"):
        topic = query.data.replace("catalog_topic_", "")
        context.user_data["catalog_topic"] = topic
        context.user_data["quiz_source"] = "catalogs"

        await safe_telegram_call(
            lambda:query.edit_message_text(
                f"🗂 *{topic.title()}* \\- Choose quiz type:",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("📖 Words", callback_data="catalog_words")],
                    [InlineKeyboardButton("📝 Sentences", callback_data="catalog_sentences")]
                ]),
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )

    # ───────── Step 3: Words or Sentences (both catalog + random)
    elif query.data in ["catalog_words", "catalog_sentences", "random_words", "random_sentences"]:
        if query.data.startswith("catalog_"):
            context.user_data["quiz_source"] = "catalogs"
        else:
            context.user_data["quiz_source"] = "random"

        context.user_data["quiz_type"] = "words" if "words" in query.data else "sentences"
        icon = "📚" if context.user_data["quiz_source"] == "catalogs" else "🎲"
        await quiz_show_mode_selection(query, f"{icon} *{context.user_data['quiz_type'].capitalize()} Quiz*\n\n")

    # ───────── Step 4: Direction (EN → FA or FA → EN)
    elif query.data in ["mode_en_fa", "mode_fa_en", "mode_en_en"]:
        logger.info(f"🎯 Quiz started by user_id={user_id}, MODE={query.data}")
        context.user_data["mode"] = query.data

        # ───────── Fetch and show quiz progress summary ─────────
        topic = context.user_data.get("catalog_topic", "random")

        # Determine current level column
        if topic == "random":
            level_col = "level_random"
        else:
            catalog_topics = quiz_get_catalog_topics()
            index = catalog_topics.index(topic) + 1 if topic in catalog_topics else 1
            level_col = f"level_catalog_{index}"

        # Fetch current level from quiz_user_progress
        q_row = await fetch_one(
            f"SELECT {level_col} FROM quiz_user_progress WHERE user_id = ?",
            (user_id,),
        )
        current_level = q_row[0] if q_row and q_row[0] else 1

        # ───────── Count correct & incorrect answers for this topic and level ─────────
        s_row = await fetch_one(
            """
            SELECT 
                COALESCE(SUM(correct_word_count + correct_sentence_count + correct_en_count), 0) AS correct_total,
                COALESCE(SUM(incorrect_word_count + incorrect_sentence_count + incorrect_en_count), 0) AS incorrect_total,
                COALESCE(SUM(
                    CASE 
                        WHEN is_completed_word OR is_completed_sentence THEN 1 
                        ELSE 0 
                    END
                ), 0) AS completed_total
            FROM quiz_user_question_stats
            WHERE user_id = ? AND topic = ? AND level = ?
            """,
            (user_id, topic, current_level),
        )

        correct = s_row[0] if s_row and s_row[0] is not None else 0
        incorrect = s_row[1] if s_row and s_row[1] is not None else 0
        completed = s_row[2] if s_row and s_row[2] is not None else 0

        total_questions_per_level = 21  # fixed for every level

        # Clean topic name for display
        display_topic = re.sub(r"^\d+_", "", topic).replace("_", " ").title()

        progress_text = (
            f"📘 *Vocab Progress*\n\n"
            f"• Topic: *{display_topic}*\n"
            f"• Level: *{current_level}*\n\n"
            f"✅ Correct: *{correct}*\n"
            f"❌ Incorrect: *{incorrect}*\n\n"
            f"*{completed}/{total_questions_per_level}*"
        )

        # Edit the existing message (no new message object returned)
        await safe_telegram_call(
            lambda: query.edit_message_text(
                text=progress_text,
                parse_mode=ParseMode.MARKDOWN_V2,
            )
        )

        # Store info for later updates
        context.user_data["progress_message_id"] = query.message.message_id
        context.user_data["progress_chat_id"] = query.message.chat_id

        await asyncio.sleep(1)

        # ───────── Send a NEW message for the quiz question ─────────
        new_message = await safe_telegram_call(
            lambda: context.bot.send_message(
                chat_id=query.message.chat_id,
                text="⏳"
            )
        )

        await asyncio.sleep(2)

        context.user_data["user_id"] = update.effective_user.id
        # Pass that new Message object as target
        if new_message:
            user_id = update.effective_user.id
            await quiz_show_next_question(new_message, context, user_id)


    # ───────── Step 5: Answer selected
    elif query.data.startswith("answer_"):
        await handle_quiz_answer(update, query, context)

    # ───────── Entry point for Random quiz
    elif query.data == "start_random":
        context.user_data["quiz_source"] = "random"
        await safe_telegram_call(
            lambda: query.edit_message_text(
                f" 🎲 Choose type for Random Quiz: ",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("📖 Words", callback_data="random_words")],
                    [InlineKeyboardButton("📝 Sentences", callback_data="random_sentences")]
                ]),
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )

    elif query.data == "start_quiz":
        await safe_telegram_call(
            lambda:query.edit_message_text(
                f"   *🎓 Welcome to Vocabulary Quiz\\!*\n\nChoose a quiz source to begin",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("📁 Catalog", callback_data="start_catalog")],
                    [InlineKeyboardButton("🎲 Random", callback_data="start_random")]
                ]),
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )
    else:
        await safe_telegram_call(
            lambda:query.edit_message_text(
                "⚠️ Unknown quiz action.\nTry /start to begin again."
            )
        )

#___________________________________________________________________________________________

async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):

    user = update.effective_user
    user_id = user.id
    username = user.username or user.full_name or str(user_id)

    # sync the latest username
    await sync_username(user)

    if await is_user_blocked(user_id):
        return

    # if not await check_request_limit(update, context, user_id, username):
    #     return

    query = update.callback_query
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
        logger.warning(f"⚠️  Timeout when answering callback for user {user_id} \\- continuing without ack")
    except NetworkError as e:
        logger.warning(f"⚠️  Network error answering callback for user {user_id}: {e}")


    logger.info(
        f"➡️ Callback from {query.from_user.id} | data='{query.data}' | "
        f"message='{(query.message.text[:30] if query.message and query.message.text else '')}'"
    )


    if query.data == "next_question":
        await quiz_show_next_question(update.callback_query, context, user_id)

    elif query.data.startswith("answer_"):
        await handle_quiz_answer(update, query, context)
            
    elif query.data.startswith("grammar_answer_"):
        try:
            selected_idx = int(query.data.split("_")[-1])
        except (ValueError, IndexError) as e:
            logger.warning(f"⚠️ Invalid grammar_answer callback: {query.data} ({e})")
            await safe_telegram_call(
                lambda: query.edit_message_text("⚠️ Invalid grammar answer")
            )
            return

        try:
            await handle_grammar_answer(update, query, context, selected_idx)
        except Exception as e:
            logger.exception(f"❌ Error in handle_grammar_answer: {e}")
            await safe_telegram_call(
                lambda: query.edit_message_text("⚠️ An error occurred while processing your answer\nPress /grammar to start agian")
            )

    elif query.data == "grammar_next_level":
        user_id = update.effective_user.id

        # Re-sync current topic/level from grammar_user_progress
        topic, level = await ensure_g_progress_row(user_id)

        logger.info(f"➡️ grammar_next_level pressed → user={user_id}, topic={topic}, level={level}")

        # Move user into next level/topic questions
        await show_random_g_question(update, user_id, topic, level, query, context)


    elif query.data.startswith("mode_"):
        context.user_data["mode"] = query.data
        await quiz_show_next_question(query, context, user_id)

    elif query.data == "next_level":
        await quiz_handle_next_level(update, update.callback_query, context)

    elif query.data == "become_member":
        user_id = update.effective_user.id

        # 1. Count current members
        row = await fetch_one(
            """
            SELECT COUNT(*) FROM user_stats
            WHERE member_stat IN ('gold/pending', 'gold member', 'diamond member')
            """
        )
        # logger.info("\n------99------ membership_plans SELECT to check member_stat and membership_expiry\n")
        total_members = row[0] if row else 0
        

        # 2. Fetch max_members from app_limits
        row = await fetch_one("SELECT max_members FROM app_limits WHERE id = 1")
        max_memberss = row[0] if row else 1

        # 3. If limit reached, show message
        if total_members >= max_memberss:
            await safe_telegram_call(
                lambda:query.edit_message_text(
                    "⏱️ We're currently at full capacity for new members\n\n"
                    "✨ Please check back later",
                    parse_mode=ParseMode.MARKDOWN_V2
                )
            )

            # Add to notify queue with date_requested
            now = datetime.now(tz=timezone.utc)

            await execute(
                """
                INSERT INTO notify_new_member (user_id, username, count, date_requested)
                VALUES (?, ?, 3, ?)
                ON CONFLICT (user_id) DO NOTHING
                """, 
                (user_id, username, now),
            )
            # logger.info("\n------100------ membership_plans Add to notify queue with date_requested\n")

            return
        
        context.user_data["flow"] = "membership"
        await continue_membership_flow(update, context)

        

    elif query.data in ["member_next_step", "renew_membership"]:
        
        context.user_data["awaiting_receipt_upload"] = True
        upload_text = "📸 Please upload a *clear image* of your payment receipt:\n\n📤 لطفاً *عکس واضح* از رسید پرداخت خود آپلود کنید"
        if query.data == "renew_membership":
            context.user_data["membership_action"] = "renew"
            upload_text += "\nThis will renew your current membership"
        else:
            context.user_data["membership_action"] = "new"

        await safe_telegram_call(
            lambda:query.edit_message_text(
                upload_text,
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )

    elif query.data == "skip_age":

        await save_user_age(user_id, 0)  # Save skipped age as 0, not entered as 1
        context.user_data.pop("awaiting_age_input", None)
        await start(update, context, from_callback=True)

    elif query.data == "kimdi_yes":
        context.user_data.pop("awaiting_kimdi_response", None)

        await execute(
            "UPDATE quiz_user_progress SET kimdi = True WHERE user_id = ?", 
            (user_id,),
        )
        # logger.info("\n------186------ call_back kimdi_yes UPDATE quiz_user_progress SET kimdi = True\n")


        # Only go back into start if flow came from /start
        if context.user_data.pop("from_start_flow", False):
            await start(update, context, from_callback=True)

    elif query.data == "kimdi_no":
        context.user_data.pop("awaiting_kimdi_response", None)

        await execute(
            "UPDATE quiz_user_progress SET kimdi = False WHERE user_id = ?", 
            (user_id,),
        )
        # logger.info("\n------187------ call_back kimdi_no UPDATE quiz_user_progress SET kimdi = False\n")

        await safe_telegram_call(
            lambda:query.edit_message_text(
                "👍 Got it! You can continue now"
            )
        )

        await asyncio.sleep(3)

        # Only go back into start if flow came from /start
        if context.user_data.pop("from_start_flow", False):
            await start(update, context, from_callback=True)


    elif query.data == "edit_full_name":

        row = await fetch_one(
            """
            SELECT user_full_name FROM user_stats WHERE user_id = ?
            """, (user_id,),
        )
        # logger.info("\n------164------ profile edit_full_name SELECT user_full_name FROM user_stats\n")
        full_name = row[0] if row and row[0] else "Not Set"

        escaped_name = escape_markdown(full_name, version=2)
        context.user_data["awaiting_profile_name_edit"] = True

        await safe_telegram_call(
            lambda:query.edit_message_text(
                f"👤 Your current full name is:\n\n{escaped_name}\n\n"
                "✏️ Please enter your *new full name* in Farsi:",
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )

    elif query.data == "edit_card_number":


        row = await fetch_one(
            "SELECT card_number FROM user_stats WHERE user_id = ?", 
            (user_id,),
        )
        # logger.info("\n------160------ profile edit_card_number SELECT card_number FROM user_stats\n")

        card = row[0] if row and row[0] else "Not Set"

        formatted = ' '.join([card[i:i+4] for i in range(0, len(card), 4)]) if card.isdigit() else card
        escaped_card = escape_markdown(formatted, version=2)
        context.user_data["awaiting_profile_card_edit"] = True

        await safe_telegram_call(
            lambda:query.edit_message_text(
                f"💳 Your current card number is:\n\n`{escaped_card}`\n\n"
                "✏️ Please enter your *new 16\\-digit card number*:",
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )

    
    elif query.data =="edit_bank":

        row = await fetch_one(
            "SELECT bank_name FROM user_stats WHERE user_id = ?",
            (user_id,),
        )
        # logger.info("\n------162------ profile edit_bank SELECT bank_name FROM user_stats\n")
        bank_name = row[0] if row and row[0] else "Not Set"

        escaped_bank = escape_markdown(bank_name, version=2)
        context.user_data["awaiting_profile_bank_edit"] = True

        await safe_telegram_call(
            lambda:query.edit_message_text(
                f"🏦 Your current bank name is:\n\n`{escaped_bank}`\n\n"
                "✏️ Please enter your *new bank name*: ",
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )


    elif query.data == "edit_age":

        row = await fetch_one(
            "SELECT Age FROM user_stats WHERE user_id = ?", 
            (user_id,),
        )
        # logger.info("\n------170------ profile edit_age SELECT Age FROM user_stats\n")
        age = row[0]
        age = "Not Set" if not age or age == 1 else age

        context.user_data["awaiting_profile_age_edit"] = True
        await safe_telegram_call(
            lambda:query.edit_message_text(
                f"🎂 You entered: `{escape_markdown(str(age), version=2)}`\n\n"
                "✏️ Please enter your age:",
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )
    
    elif query.data == "edit_kimdi":
        # Show current Kimdi status and buttons
        row = await fetch_one(
            "SELECT kimdi FROM quiz_user_progress WHERE user_id = ?", 
            (user_id,),
        )
        # logger.info("\n------168------ profile edit_kimdi SELECT kimdi FROM quiz_user_progress\n")
        current_kimdi = bool(row[0]) if row else False

        kimdi_status = "✅ Yes" if current_kimdi else "❌ No"
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Yes", callback_data="kimdi_yes")],
            [InlineKeyboardButton("❌ No", callback_data="kimdi_no")]
        ])

        await safe_telegram_call(
            lambda: query.edit_message_text(
                f"🧒 Your current Kimdi status: *{kimdi_status}*\n\n"
                "🃏 Do you like *Kimdi*  ?",
                reply_markup=keyboard,
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )

    elif query.data == "edit_email":
            
        row = await fetch_one(
            "SELECT user_email FROM user_stats WHERE user_id = ?",
            (user_id,),
        )
        # logger.info("\n------166------ profile edit_email SELECT user_email FROM user_stats\n")

        email = row[0] if row and row[0] else "Not Set"

        escaped_email = escape_markdown(email, version=2)
        context.user_data["awaiting_profile_email_edit"] = True

        await safe_telegram_call(
            lambda:query.edit_message_text(
                f"📧 Your current email is:\n\n`{escaped_email}`\n\n"
                "✏️ Please enter your *new email address*:",
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )

    elif query.data == "agreement_accept":
        user_id = query.from_user.id
        raw_username = query.from_user.username or query.from_user.full_name or str(user_id)
        normalized_username = normalize_username(raw_username)


        await execute(
            """
            INSERT INTO user_stats (user_id, username, agreement_accepted, has_started, blocked_due_to_max_users)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = excluded.username,
                agreement_accepted = True,
                has_started = True,
                blocked_due_to_max_users = False
            """, 
            (user_id, normalized_username, True, True, False),
        )
        # logger.info("\n------22------ Callback agreement_accept INSERT INTO user_stats\n")

        # Thank you message
        await safe_telegram_call(
            lambda: query.edit_message_text(
                "✅ ممنون\\! شما با قوانین باما‌ بات موافقت کردید\n\n",
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )
        await asyncio.sleep(2)


        # Short guide message
        guide_text = (
            "  وقتی /start رو بزنی\n\n "
            "1️⃣ میتونی نوع سوالات رو انتخاب کنی \\(کلمات یا جملات\\)\n"
            " 2️⃣ بعد میتونی زبان سوالات رو مشخص کنی\n\n 🇮🇷 فارسی→انگلیسی  \n 🇬🇧 انگلیسی→فارسی \n 🇬🇧 انگلیسی→انگلیسی \n\n\n" 
        )

        await safe_telegram_call(
            lambda: query.edit_message_text(
                guide_text,
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )

        # Decrement request counters by 1 due to calling /start again and incrementing 
        await execute(
            """
            UPDATE user_stats
            SET 
                request_count = CASE WHEN request_count > 0 THEN request_count - 1 ELSE 0 END,
                total_requests = CASE WHEN total_requests > 0 THEN total_requests - 1 ELSE 0 END
            WHERE user_id = ?
            """,
            (user_id,),
        )

        # logger.info("\n------22.1------ Callback UPDATE user_stats Decrement request counters by 1\n")


        await asyncio.sleep(6)

        # Move to start
        await start(update, context, from_callback=True)

#___________________________________________________________________________________________

async def handle_referral_buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = query.from_user.id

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

    if query.data == "referral_invite":

        context.user_data["awaiting_referral_input"] = True
        await safe_telegram_call(
            lambda:query.edit_message_text(
                "✏️ Please send the @usernames of people you want to invite\\.\nOne per line\\.\n\nEx\\.\n@john\n@Sarah"
                "\n\n Invitation is only allowed with Telegram username",
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )

#___________________________________________________________________________________________

async def quiz_handle_next_level(update: Update, query, context: ContextTypes.DEFAULT_TYPE):
    user_id = query.from_user.id
    topic = context.user_data.get("catalog_topic") or "random"

    # Determine level column based on topic
    if topic == "random":
        col = "level_random"
    else:
        catalog_topics = quiz_get_catalog_topics()
        try:
            index = catalog_topics.index(topic) + 1
            col = f"level_catalog_{index}"
        except ValueError:
            col = "level_random"


    # Get current level
    row = await fetch_one(f"SELECT {col} FROM quiz_user_progress WHERE user_id = ?", (user_id,))
    logger.info("\n------192------ quiz_handle_next_level Get current level\n")

    level = row[0] if row else 1

    # Check if next level exists in quiz_vocab
    count = await fetch_val(
        """
        SELECT COUNT(*) FROM quiz_vocab
        WHERE topic = ? AND level = ?
        """, 
        (topic, level + 1),
    ) 
    logger.info("\n------193------ quiz_handle_next_level Check if next level exists in quiz_vocab\n")

    if count == 0:
        await safe_telegram_call(
            lambda:query.edit_message_text(
                f"🎓 You've completed all available levels for *{topic}*\\! 🧠✨",
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )
        logger.info(f"🎓🚫 User {user_id} has completed all the levels in {topic}")
        return

    # Promote to next level
    await execute(
        f"""
        UPDATE quiz_user_progress SET {col} = ?
        WHERE user_id = ?
        """, 
        (level + 1, user_id),
    )
    logger.info("\n------194------ quiz_handle_next_level Promote to next level\n")

    await safe_telegram_call(
        lambda:query.edit_message_text(
            f"🚀 Welcome to *Level {level + 1}* of *{topic}*\\!",
            parse_mode=ParseMode.MARKDOWN_V2
        )
    )
    logger.info(f"🧠 User {user_id}  moved to next level in {topic}")

    await asyncio.sleep(2)
    user_id = update.effective_user.id
    await quiz_show_next_question(query, context, user_id)

#___________________________________________________________________________________________

async def interest_lock_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = query.from_user.id
    chosen = float(query.data.split("_")[-1])

    # Check balance
    row = await fetch_one(
        "SELECT current_usdt_amount FROM quiz_user_progress WHERE user_id = ?",
        (user_id,),
    )
    # logger.info("\n------177------ interest_command  SELECT amount_locked, unlock_in_days FROM interest\n")
    current_usdt = row[0] if row else 0

    if current_usdt < chosen:
        await safe_telegram_call(lambda: query.edit_message_text("⚠️ Not enough USDT to lock"))
        return
    
    # Add to notify queue with date_requested
    now = datetime.now(tz=timezone.utc)

    # Deduct from quiz_user_progress
    await execute(
        """
        UPDATE quiz_user_progress
        SET current_usdt_amount = current_usdt_amount - ?
        WHERE user_id = ?
        """, 
        (chosen, user_id),
    )
    # logger.info("\n------178------ interest_command  UPDATE quiz_user_progress current_usdt_amount--\n")

    # Insert/Update interest row
    await execute("""
        INSERT INTO interest (user_id, amount_locked, unlock_in_days, last_locked, locked_counter)
        VALUES (?, ?, 30, ?, 1)
        ON CONFLICT(user_id) DO UPDATE SET
            amount_locked = excluded.amount_locked,
            unlock_in_days = 30,
            last_locked = excluded.last_locked
        """,
        (user_id, chosen, now),
    )
    # logger.info("\n------179------ interest_command  Insert/Update interest row\n")


    await safe_telegram_call(lambda: query.edit_message_text(
        f"✅ You locked {chosen} USDT for 30 days\n💵 You’ll earn 5% interest"
    ))

#___________________________________________________________________________________________

async def interest_redeem_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = query.from_user.id

    
    row = await fetch_one(
        """
        SELECT amount_locked FROM interest
        WHERE user_id = ? AND unlock_in_days=0 AND amount_locked>0
        """, 
        (user_id,),
    )
    logger.info("\n------181------ interest_redeem_callback  SELECT amount_locked FROM interest\n")

    if not row:
        await safe_telegram_call(lambda: query.edit_message_text("⚠️ Nothing to redeem"))
        logger.info(f"❌ Failed to fetch interest redeem")
        return

    amt = row[0]
    interest_gain = round(amt * Decimal(0.05), 8)
    total = amt + interest_gain

    now = datetime.now(tz=timezone.utc)

    # Update interest table
    await execute(
        """
        UPDATE interest
        SET amount_locked = 0,
            total_interest = COALESCE(total_interest, 0) + ?,
            locked_counter = interest.locked_counter + 1,
            redeemed_date = ?
        WHERE user_id = ?
        """, 
        (interest_gain, now, user_id),
    )
    logger.info("\n------182------ interest_redeem_callback  Update interest\n")

    # Update balance
    await execute(
        """
        UPDATE quiz_user_progress
        SET current_usdt_amount = COALESCE(current_usdt_amount, 0) + ?,
            total_usdt_earned = COALESCE(total_usdt_earned, 0) + ?,
            today_usdt_amount = COALESCE(today_usdt_amount, 0) + ?
        WHERE user_id = ?
        """,
        (total, interest_gain, interest_gain, user_id),
    )
    logger.info("\n------183------ interest_redeem_callback  Update quiz_user_progress for balance\n")


    await safe_telegram_call(lambda: query.edit_message_text(
        f"✅ Redeemed {total:.3f} USDT\n💵 Balance updated with your 5% interest"
    ))

#___________________________________________________________________________________________

