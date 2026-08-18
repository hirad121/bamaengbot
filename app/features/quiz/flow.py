from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InputFile, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest, TimedOut, NetworkError
from datetime import datetime, timezone
import asyncio
import random
import time
import os
import re

from app.config.settings import MODE, VOICES_DIR
from app.db.user_stats import quiz_update_user_score, get_user_request_limit
from app.utils.import_questions import quiz_load_question_from_level, quiz_get_catalog_topics
from app.db.usdt_rewards import (
    quiz_reward_correct_sentence, 
    quiz_reward_completed_word,
    quiz_reward_completed_en_triples, 
    quiz_reward_level_completion,
    quiz_notify_usdt_limit_reached,
    quiz_eligible_for_reward
    )

from app.utils.text_utils import clean
from app.utils.usdt import format_usdt_reward_message
from app.utils.command_utils import is_recent, check_request_limit
from app.utils.telegram_retry import safe_telegram_call
from app.db.referrals import reward_referrer_for_usdt_progress
from app.db.database_helper import fetch_val, fetch_one, execute
from app.features.unlock.unlock_manager import check_task_completion


if MODE == 'pro':
    from app.config.log import logger


if MODE == 'dev':
    import logging
    logger = logging.getLogger("uvicorn")
    logger.setLevel(logging.INFO)


active_quiz_tracker = {}

async def quiz_show_topic_buttons(query, topics: list[str]):
    buttons = [
        [InlineKeyboardButton(name.title(), callback_data=f"catalog_topic_{name}")]
        for name in topics
    ]
    await safe_telegram_call(
        lambda: query.edit_message_text(
            text="📁 Choose a topic to begin:",
            reply_markup=InlineKeyboardMarkup(buttons),
            parse_mode=ParseMode.MARKDOWN_V2
        )
    )

#___________________________________________________________________________________________

async def quiz_show_mode_selection(query, label):
    await safe_telegram_call(
        lambda: query.edit_message_text(
            f"{label} Choose direction:",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🇬🇧 EN → FA", callback_data="mode_en_fa")],
                [InlineKeyboardButton("🇮🇷 FA → EN", callback_data="mode_fa_en")],
                [InlineKeyboardButton("🇬🇧 EN → EN", callback_data="mode_en_en")]
            ]),
            parse_mode=ParseMode.MARKDOWN_V2
        )
    )

#___________________________________________________________________________________________

async def quiz_show_feedback(update: Update, query, context, selected_idx: int):
    start_time = time.perf_counter()

    user = query.from_user
    user_id = getattr(user, "id", None)
    username = user.username or user.full_name or str(user_id)
    chat_id = query.message.chat_id

    level_up_message = ""
    reward_message = ""
    unlock_text = ""

    # Prevent double processing if Telegram resends or user double-taps
    if context.user_data.get("is_processing_feedback"):
        logger.warning(f"⚠️ Duplicate quiz feedback skipped for user {user_id}")
        return
    context.user_data["is_processing_feedback"] = True
    try:
        # Catch expired callback query error early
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
            raise
        except TimedOut:
            logger.warning(f"⚠️ Timeout when answering callback for user {user_id} \\- continuing without ack")
        except NetworkError as e:
            logger.warning(f"⚠️ Network error answering callback for user {user_id}: {e}")
        
        # Validate critical context keys
        if "options" not in context.user_data or "correct_answer" not in context.user_data:
            await safe_telegram_call(
                lambda: query.edit_message_text(
                    "⚠️ Question expired\nPlease use /start to begin again"
                    "\n\n"
                    "⚠️ زمان سوال تمام شده است\nلطفاً با /start دوباره شروع کن"
                )
            )
            logger.info(f"⚠️  Question expired")
            return


        # Timeout check
        if not await is_recent(context, query, user_id):
            expired_time = context.user_data.pop("question_sent_at", None)
            

            await safe_telegram_call(
                lambda: query.edit_message_text(
                    "⏱️ *Sorry, this question timed out\\!*\n"
                    "Please type /start to begin a new quiz"
                    "\n\n"
                    "⏱️ *متاسفم، زمان این سوال به پایان رسید\\!*\n"
                    "برای شروع آزمون جدید /start رو بزن",
                    parse_mode=ParseMode.MARKDOWN_V2
                )
            )
            await delete_old_audio(context, chat_id)
            logger.info(f"⏱️ User {user_id} Timed Out! Question was sent at {expired_time}")
            return

        # Active quiz check
        current_id = query.message.message_id
        active_id = active_quiz_tracker.get(user_id)
        if active_id and current_id != active_id:
            await safe_telegram_call(lambda: query.edit_message_text(
                "⚠️ This quiz question is no longer active\\.\nPlease type /start to begin a new quiz\\.",
                parse_mode=ParseMode.MARKDOWN_V2
            ))
            return

        # Parse selected answer safely
        try:
            options = context.user_data["options"]
            selected = options[selected_idx]
        except (ValueError, IndexError):
            await safe_telegram_call(lambda: query.edit_message_text(
                "⚠️ Invalid selection, please try again."
            ))
            return

        correct = context.user_data.get("correct_answer")
        question = context.user_data.get("current_question")
        question_id = context.user_data.get("question_id")
        eng_word = context.user_data.get("eng_word")
        quiz_source = context.user_data.get("quiz_source")
        quiz_type = context.user_data.get("quiz_type")
        mode = context.user_data.get("mode")
        topic = context.user_data.get("catalog_topic") if quiz_source == "catalogs" else "random"
        sent_at = context.user_data.pop("question_sent_at", None)


        # Cache user age if not already loaded
        if "user_age" not in context.user_data:
            row = await fetch_one(
                "SELECT age FROM user_stats WHERE user_id = ?",
                (user_id,),
            )
            # logger.info("\n------37------ quiz_show_feedback  SELECT age FROM user_stats\n")

            context.user_data["user_age"] = row[0] if row else None
        age = context.user_data.get("user_age")


        if sent_at:
            now = datetime.now(tz=timezone.utc)
            elapsed_sec = round((now - sent_at).total_seconds(), 2)
            logger.info(f"⏱️  User {user_id} took {elapsed_sec:.2f} seconds to answer")

            await execute(
                """
                INSERT INTO quiz_user_answer_times (user_id, question_id, response_time, answered_at)
                VALUES (?, ?, ?, ?)
                """, 
                (user_id, question_id, elapsed_sec, now),
            )
            # logger.info("\n------38------ quiz_show_feedback  INSERT quiz_user_answer_times response_time, answered_at\n")

            # Keep only 20 most recent
            await execute(
                """
                DELETE FROM quiz_user_answer_times
                WHERE user_id = ?
                AND id NOT IN (
                    SELECT id FROM quiz_user_answer_times
                    WHERE user_id = ?
                    ORDER BY id DESC
                    LIMIT 30
                )
                """, 
                (user_id, user_id),
            )
            # logger.info("\n------39------ quiz_show_feedback  DELETE quiz_user_answer_times Keep 20 most recent\n")

            await execute(
                """
                UPDATE user_stats
                SET 
                    total_vocab_time = COALESCE(total_vocab_time, 0) + ?,
                    average_vocab_time = CASE
                        WHEN question_number > 0
                        THEN ROUND((COALESCE(total_vocab_time, 0) + ?) / question_number, 2)
                        ELSE 0
                    END
                WHERE user_id = ?
                """,
                (elapsed_sec, elapsed_sec, user_id),
            )
            # logger.info("\n------40------ quiz_show_feedback  UPDATE user_stats  SET total_vocab_time\n")


        # Correct/Incorrect check
        is_correct = selected == correct
        logger.info(f"{'🟢 Correct' if is_correct else '🔴 Incorrect'} answer from User {user_id}")

        if not await check_request_limit(update, context, user_id, user.username):
            return

        # Update score
        await quiz_update_user_score(user_id, username, is_correct)

        # Determine progress column
        if topic == "random":
            col = "level_random"
        elif topic:
            catalog_topics = quiz_get_catalog_topics()
            col = f"level_catalog_{catalog_topics.index(topic) + 1}" if topic in catalog_topics else "level_catalog_1"
        else:
            col = "level_random"

        # Determine counters
        if mode == "mode_en_en":
            correct_col, incorrect_col, is_completed_col = "correct_en_count", "incorrect_en_count", "is_completed_en"
        elif quiz_type == "sentences":
            correct_col, incorrect_col, is_completed_col = "correct_sentence_count", "incorrect_sentence_count", "is_completed_sentence"
        else:
            correct_col, incorrect_col, is_completed_col = "correct_word_count", "incorrect_word_count", "is_completed_word"

        mid_time = time.perf_counter()
        logger.info(f"⏱ First half took {mid_time - start_time:.4f} seconds")

        # Fetch current stats
        row = await fetch_one(
            f"""
            SELECT 
                (SELECT {col} FROM quiz_user_progress WHERE user_id = ?) AS level,
                (SELECT {correct_col} FROM quiz_user_question_stats WHERE user_id = ? AND question_id = ? AND mode = ?) AS correct_count,
                (SELECT {incorrect_col} FROM quiz_user_question_stats WHERE user_id = ? AND question_id = ? AND mode = ?) AS incorrect_count
            """, 
            (user_id, user_id, question_id, mode, user_id, question_id, mode),
        )
        # logger.info("\n------45------ quiz_show_feedback  SELECT FROM quiz_user_progress, quiz_user_question_stats, quiz_user_question_stats\n")

        level, correct_count, incorrect_count = row if row else (1, 0, 0)

        level = level or 1
        correct_count = (correct_count or 0) + int(is_correct)
        incorrect_count = (incorrect_count or 0) + int(not is_correct)

        # Use easier threshold for lower levels
        threshold = 2 if level < 9 else 3
        is_completed = int(correct_count >= threshold and correct_count >= 2 * incorrect_count)

        # Update question stats
        await execute(
            f"""
            INSERT INTO quiz_user_question_stats (
                user_id, question_id, level, eng_word, eng_sentence,
                {correct_col}, {incorrect_col}, {is_completed_col}, topic, mode
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, question_id, mode) DO UPDATE SET
                level = excluded.level,
                {correct_col} = excluded.{correct_col},
                {incorrect_col} = excluded.{incorrect_col},
                {is_completed_col} = excluded.{is_completed_col},
                topic = excluded.topic,
                mode = excluded.mode,
                eng_sentence = excluded.eng_sentence
            """, 
            (
                user_id, question_id, level, eng_word, context.user_data.get("eng_sentence"),
                correct_count, incorrect_count, is_completed, topic, mode
            ),
        )
        # logger.info("\n------46------ quiz_show_feedback  INSERT INTO quiz_user_question_stats update question stats\n")
        
        # Update vocab stats
        await execute(
            f"""
            UPDATE quiz_vocab
            SET {('correct' if is_correct else 'incorrect')}_count =
                COALESCE({('correct' if is_correct else 'incorrect')}_count, 0) + 1
            WHERE id = ?
            """, 
            (question_id,),
        )
        # logger.info("\n------47------ quiz_show_feedback  UPDATE quiz_vocab update vocab stats\n")

        # Level-up
        if is_completed:
            # Increment user's global completed counter
            await execute(
                """
                UPDATE user_stats
                SET has_completed_count = COALESCE(has_completed_count, 0) + 1
                WHERE user_id = ?
                """, 
                (user_id,),
            )
            # logger.info("\n------48------ quiz_show_feedback UPDATE user_stats SET has_completed_count\n")

            row = await fetch_one(
                "SELECT has_completed_count FROM user_stats WHERE user_id = ?", 
                (user_id,),
            )
            # logger.info("\n------49------ quiz_show_feedback SELECT has_completed_count FROM user_stats\n")

            new_count = row[0] if row else 0
            logger.info(f"🔎 User {user_id} current has_completed_count = {new_count}")

            # Check if user completed all questions in current level for this topic
            row = await fetch_one(
                f"""
                SELECT 
                    (SELECT COUNT(*) FROM quiz_vocab WHERE level = ? AND topic = ?) AS total_qs,
                    (SELECT COUNT(*) FROM quiz_user_question_stats q
                        JOIN quiz_vocab v ON q.question_id = v.id
                        WHERE q.user_id = ? AND q.topic = ? 
                        AND q.{is_completed_col} = ?
                        AND v.level = ?) AS completed_qs
                """, 
                (level, topic, user_id, topic, True, level),
            )
            # logger.info("\n------52------ quiz_show_feedback SELECT total_qs, completed_qs FROM quiz_vocab, quiz_user_question_stats\n")

            total_qs, completed_qs = row if row else (0,0)

            if total_qs > 0 and completed_qs >= total_qs:
                await execute(
                    f"""
                    UPDATE quiz_user_progress 
                    SET {col} = {col} + 1
                    WHERE user_id = ?
                    """, 
                    (user_id,),
                )
                # logger.info("\n------53------ quiz_show_feedback UPDATE quiz_user_progress +level if total_qs > 0 and completed_qs >= total_qs\n")

                level_up_message = (
                    f"🎉 You've completed *Level {level}*\nin *{topic}* topic\\!\n"
                    
                )
                
                # feedback_text = level_up_message.strip()

        # Rewards
        eligible = await quiz_eligible_for_reward(user_id)
        rewards_to_check = []
        if quiz_type == "words":
            rewards_to_check.append(quiz_reward_completed_word)
            if mode == "mode_en_en":
                rewards_to_check.append(quiz_reward_completed_en_triples)
        elif quiz_type == "sentences":
            rewards_to_check.append(quiz_reward_correct_sentence)
        rewards_to_check.extend([quiz_reward_level_completion])

        rewards_results = {}
        for func in rewards_to_check:
            rewards_results[func.__name__] = await func(user_id, eligible)

        word_reward = rewards_results.get("quiz_reward_completed_word", 0)
        sentence_reward = rewards_results.get("quiz_reward_correct_sentence", 0)
        en_3_reward = rewards_results.get("quiz_reward_completed_en_triples", 0)
        level_reward = rewards_results.get("quiz_reward_level_completion", 0)

        notify_msg = None

        if not eligible:
            missed_usdt = sum([word_reward, sentence_reward,
                                en_3_reward, level_reward])
            if missed_usdt > 0:
                notify_msg = await quiz_notify_usdt_limit_reached(user_id, context, missed_usdt)
        else:
            reward_parts = [
                format_usdt_reward_message(user_id, reward, age)
                for reward in [
                    word_reward, sentence_reward,
                    en_3_reward, level_reward
                ]
                if reward > 0
            ]
            reward_message = "".join(reward_parts)

            if reward_message:
                await reward_referrer_for_usdt_progress(user_id, bot=context.bot)

        # Build final feedback text
        text = (
            f"✅ *Correct\\!* ✅\n\n📘 Question:\n*{clean(question)}*\n\n🟢 Your answer:\n*{clean(selected)}*\n\n"
            if is_correct else
            f"❌ *Incorrect\\!* ❌\n\n📘 Question:\n*{clean(question)}*\n\n🔴 Your answer:\n{clean(selected)}\n\n✅ Correct answer:\n*{clean(correct)}*\n\n"
        )
        if level_up_message:
            text += "\n" + level_up_message
        if reward_message:
            text += "\n" + reward_message.strip()
        if notify_msg:
            text += "\n\n" + notify_msg

        # Delete previous English voice only if one was sent
        if mode in ("mode_en_fa", "mode_en_en"):
            await delete_old_audio(context, chat_id)
        
        # Unified unlock logic
        next_hint = await check_task_completion(user_id, context, context.bot)

        if next_hint:
            text += f"\n{next_hint}"
        
        await safe_telegram_call(
            lambda: query.edit_message_text(text, parse_mode=ParseMode.MARKDOWN_V2)
        )

        end_time = time.perf_counter()
        logger.info(f"⏱ Second half took {end_time - mid_time:.4f} seconds")
        logger.info(f"⏱ Total quiz_show_feedback time: {end_time - start_time:.4f} seconds")

        # Get user's completed count
        has_completed_count = await fetch_val(
            "SELECT has_completed_count FROM user_stats WHERE user_id = ?",
            (user_id,),
        ) or 0

        logger.info(f" User completed {has_completed_count} Questions")

        # Determine delay dynamically
        if has_completed_count < 3:
            delay = 6
        elif notify_msg or level_up_message:
            delay = 6
        elif not is_correct:
            delay = 6
        elif reward_message:
            delay = 3
        else:
            delay = random.choice([2, 2, 2, 3])

        # Apply delay to prevent flooding
        await asyncio.sleep(delay)

        if "progress_message_id" in context.user_data:
            await quiz_update_progress_message(
                context=context,
                user_id=update.effective_user.id,
                chat_id=context.user_data["progress_chat_id"],
                message_id=context.user_data["progress_message_id"],
                topic=context.user_data.get("catalog_topic", "random"),
            )

        # Show next question
        await quiz_show_next_question(query, context)

    finally:
        # 🧹 Always clear flag even if an exception happens
        context.user_data["is_processing_feedback"] = False

#___________________________________________________________________________________________

async def quiz_show_next_question(query, context, user_id=None):
    quiz_source = context.user_data.get("quiz_source")
    quiz_type = context.user_data.get("quiz_type")
    mode = context.user_data.get("mode")

    if quiz_source not in ["catalogs", "random"]:
        await query.message.reply_text("⚠️ Unknown quiz source!\nUse /start to begin...")
        return

    # ───────── Resolve the true user_id safely ─────────
    if user_id:
        pass  # use the explicitly provided real user ID
    elif hasattr(query, "from_user") and query.from_user:
        user_id = query.from_user.id
    elif hasattr(query, "message") and query.message and query.message.from_user:
        user_id = query.message.from_user.id
    else:
        user_id = context.user_data.get("user_id")

    topic = context.user_data.get("catalog_topic") if quiz_source == "catalogs" else "random"


    await execute(
        """
        INSERT INTO quiz_user_progress (user_id)
        VALUES (?)
        ON CONFLICT(user_id) DO NOTHING
        """,
        (user_id,),
    )
    # logger.info("\n------30------ quiz_show_next_question  INSERT quiz_user_progress\n")


    qdata = await quiz_load_question_from_level(user_id, quiz_type, mode, topic)


    # Handle when all questions are completed
    if not qdata:
        display_topic = re.sub(r"^\d+_", "", topic).replace("_", " ").title()

        # Notify user nicely
        await safe_telegram_call(
            lambda: context.bot.send_message(
                chat_id=user_id,
                text=(
                    f"🎉 *Congratulations\\!* You’ve completed all questions in *{display_topic}* 🎯\n\n"
                    "🏆 Use /quiz to start a new topic or move to the next level"
                ),
                parse_mode=ParseMode.MARKDOWN_V2,
            )
        )

        logger.info(f"✅ All questions completed for user {user_id} in topic={topic}")
        return  # Stop here — don’t continue to build qdata logic

    voice_path = ""
    filename = ""
    safe_word = qdata["eng_word"].lower().replace(" ", "_")

    # Determine correct folder
    if topic == "random":
        base_voice_dir = VOICES_DIR / "random"
    else:
        base_voice_dir = VOICES_DIR / "catalogs" / topic

    level_folder = f"level_{int(qdata['level']):02d}"

    # Build voice path depending on quiz type & mode
    if quiz_type == "words" and mode in ("mode_en_fa", "mode_en_en"):
        voice_path = str(base_voice_dir / level_folder / f"{safe_word}.mp3")

    elif quiz_type == "sentences" and mode == "mode_en_fa":
        voice_path = str(base_voice_dir / level_folder / f"{safe_word}_sen.mp3")

    elif quiz_type == "sentences" and mode == "mode_en_en":
        voice_path = str(base_voice_dir / level_folder / f"{safe_word}_mean.mp3")


    if not qdata or not all(k in qdata for k in ["correct", "options", "question", "question_id", "eng_word"]):
        topic = context.user_data.get("catalog_topic") if quiz_source == "catalogs" else "random"
        label = f"*{topic.title()}*" if topic != "random" else "*Random Quiz*"

        await query.message.reply_text(
            f"✅ You’ve learned all available questions in {label}\\!\n\n"
            f"Use /quiz to try a different topic or quiz mode",
            parse_mode=ParseMode.MARKDOWN_V2,
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔁 Try another quiz", callback_data="start_quiz")]
            ])
        )

        return

    # Fetch current request_count
    row = await fetch_one(
        "SELECT request_count FROM user_stats WHERE user_id = ?",
        (user_id,)
    )
    request_count = row[0] if row else 0

    limit = await get_user_request_limit(user_id)

    context.user_data["correct_answer"] = qdata["correct"]
    context.user_data["options"] = qdata["options"]
    context.user_data["current_question"] = qdata["question"]
    context.user_data["question_id"] = qdata["question_id"]
    context.user_data["eng_word"] = qdata["eng_word"]
    context.user_data["eng_sentence"] = qdata["eng_sentence"]

    buttons = [
        [InlineKeyboardButton(text=opt, callback_data=f"answer_{i}")]
        for i, opt in enumerate(qdata["options"])
    ]

    # Store timestamp when question is generated
    context.user_data["question_sent_at"] = datetime.now(tz=timezone.utc)

    # ───────── Edit quiz question text safely for both CallbackQuery and Message ─────────
    if hasattr(query, "edit_message_text"):
        # It’s a CallbackQuery
        await safe_telegram_call(
            lambda: query.edit_message_text(
                f"    {request_count} / {limit}\n"
                f" * 🧠  Choose the correct meaning: * \n\n  ✨  *{clean(qdata['question'])}*  ✨  ",
                reply_markup=InlineKeyboardMarkup(buttons),
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )
    elif hasattr(query, "message_id"):
        # It’s a Message (bot-sent)
        await safe_telegram_call(
            lambda: context.bot.edit_message_text(
                chat_id=query.chat_id,
                message_id=query.message_id,
                text=(
                    f"    {request_count} / {limit}\n"
                    f" * 🧠  Choose the correct meaning: * \n\n  ✨  *{clean(qdata['question'])}*  ✨  "
                ),
                reply_markup=InlineKeyboardMarkup(buttons),
                parse_mode=ParseMode.MARKDOWN_V2
            )
        )

    try:
        # ───────── Determine chat_id safely ─────────
        if hasattr(query, "message") and query.message:
            chat_id = query.message.chat_id
        else:
            chat_id = getattr(query, "chat_id", None)

        # --- Step 0: check completions ---
        completed_count = await fetch_val(
            "SELECT COALESCE(SUM(has_completed_count), 0) FROM user_stats WHERE user_id = ?",
            (user_id,),
        )
        # logger.info("\n------36------ quiz_show_next_question  SELECT user_stats Check user completion\n")

        if completed_count < 3:
            return
        
        # Check if user reached daily limit
        limit_row = await fetch_one(
            "SELECT limit_reached FROM user_stats WHERE user_id = ?",
            (user_id,),
        )

        limit_reached = bool(limit_row and limit_row[0])
        if limit_reached:
            return

        
        # --- Step 1: send audio depending on quiz_type/mode ---
        should_have_audio = (
            (quiz_type == "words" and mode in ("mode_en_fa", "mode_en_en")) or
            (quiz_type == "sentences" and mode in ("mode_en_fa", "mode_en_en"))
        )

        if should_have_audio and os.path.exists(voice_path):
            filename = os.path.basename(voice_path)

            # Choose performer title dynamically
            if quiz_type == "words" and mode in ("mode_en_fa", "mode_en_en"):
                performer = "📢 Word Pronunciation"
            elif quiz_type == "sentences" and mode == "mode_en_fa":
                performer = "📢 Sentence Pronunciation"
            elif quiz_type == "sentences" and mode == "mode_en_en":
                performer = "📢 Meaning Pronunciation"
            else:
                performer = "📢 Pronunciation"

            try:
                with open(voice_path, "rb") as f:
                    sent = await context.bot.send_audio(
                        chat_id=chat_id,
                        audio=InputFile(f, filename=filename),
                        title="BaMaEng_bot",
                        performer=performer,
                    )
                context.user_data["last_audio_id"] = sent.message_id

            except Exception as e:
                logger.warning(f"⚠️ Could not send audio for {voice_path}: {e}")

        elif should_have_audio:
            # Warn only if audio was expected but missing
            logger.warning(f"⚠️ Expected audio file not found: {voice_path}")
        else:
            # No audio needed for this quiz type/mode — stay silent
            pass

    except Exception as e:
        logger.warning(
            f"❌ Failed to send audio for {qdata['eng_word']} (quiz_type={quiz_type}, mode={mode}): {e}"
        )

    logger.info(f"⏱️  Question sent at {context.user_data['question_sent_at']} for user {user_id}")

#___________________________________________________________________________________________

async def delete_old_audio(context, chat_id):
    old_audio_id = context.user_data.get("last_audio_id")
    if old_audio_id:
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=old_audio_id)
        except Exception as e:
            logger.warning(f"⚠️ Could not delete old audio: {e}")

#___________________________________________________________________________________________

async def quiz_update_progress_message(context, user_id: int, chat_id: int, message_id: int, topic: str):
    # ───────── Determine current level column ─────────
    if topic == "random":
        level_col = "level_random"
    else:
        catalog_topics = quiz_get_catalog_topics()
        index = catalog_topics.index(topic) + 1 if topic in catalog_topics else 1
        level_col = f"level_catalog_{index}"

    # ───────── Fetch current level ─────────
    q_row = await fetch_one(f"SELECT {level_col} FROM quiz_user_progress WHERE user_id = ?", (user_id,))
    current_level = q_row[0] if q_row and q_row[0] else 1

    # ───────── Fetch correct/incorrect/completed stats ─────────
    s_row = await fetch_one(
        """
        SELECT 
            COALESCE(SUM(correct_word_count + correct_sentence_count + correct_en_count), 0),
            COALESCE(SUM(incorrect_word_count + incorrect_sentence_count + incorrect_en_count), 0),
            COALESCE(SUM(
                CASE WHEN is_completed_word OR is_completed_sentence OR is_completed_en THEN 1 ELSE 0 END
            ), 0)
        FROM quiz_user_question_stats
        WHERE user_id = ? AND topic = ? AND level = ?
        """,
        (user_id, topic, current_level),
    )

    correct = s_row[0] if s_row and s_row[0] is not None else 0
    incorrect = s_row[1] if s_row and s_row[1] is not None else 0
    completed = s_row[2] if s_row and s_row[2] is not None else 0

    display_topic = re.sub(r"^\d+_", "", topic).replace("_", " ").title()
    total_questions_per_level = 21

    # ───────── Build progress text ─────────
    text = (
        f"📘 *Vocab Progress*\n\n"
        f"• Topic: *{display_topic}*\n"
        f"• Level: *{current_level}*\n\n"
        f"✅ Correct: *{correct}*\n"
        f"❌ Incorrect: *{incorrect}*\n\n"
        f"*{completed}/{total_questions_per_level}*"
    )

    # ───────── Prevent redundant edits ─────────
    last_text = context.user_data.get("last_progress_text")
    if last_text == text:
        logger.debug("ℹ️ Progress message unchanged — skipping edit to avoid 'Message is not modified'")
        return

    context.user_data["last_progress_text"] = text

    # ───────── Safe Telegram update ─────────
    try:
        await safe_telegram_call(
            lambda: context.bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text=text,
                parse_mode=ParseMode.MARKDOWN_V2,
            )
        )
    except Exception as e:
        # Only log warnings for harmless errors
        if "Message is not modified" in str(e):
            logger.debug("ℹ️ Telegram: message already up-to-date")
        else:
            logger.warning(f"⚠️ Could not update progress message: {e}")



# app/features/quiz/flow.py
async def handle_quiz_answer(update, query, context):
    """
    Unified handler for answer callbacks from quiz buttons.
    Extracts selected index safely and delegates to quiz_show_feedback().
    """
    data = query.data
    user = query.from_user
    user_id = user.id

    # Parse selected option safely
    try:
        selected_idx = int(data.split("_", 1)[-1])
    except (ValueError, IndexError):
        await safe_telegram_call(
            lambda: query.edit_message_text(
                "⚠️ Invalid answer format\n Please try again"
            )
        )
        logger.warning(f"⚠️ Invalid answer callback data from user {user_id}: {data}")
        return

    # Prevent duplicate or old messages being re-processed
    if not hasattr(query, "message") or not query.message:
        logger.warning(f"⚠️ No active message found for user {user_id}")
        return

    # Call the main feedback logic
    await quiz_show_feedback(update, query, context, selected_idx)
