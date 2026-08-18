# app/features/unlock/unlock_manager.py
import asyncio
from datetime import datetime, timezone
from app.db.database_helper import fetch_val, fetch_all, execute
from app.utils.telegram_retry import safe_telegram_call
from telegram.constants import ParseMode
from app.config.settings import MODE


if MODE == 'pro':
    from app.config.log import logger


if MODE == 'dev':
    import logging
    logger = logging.getLogger("uvicorn")
    logger.setLevel(logging.INFO)

# ───── Configurable thresholds ─────

UNLOCK_MESSAGES = {
    1:  "🔊 *Voice unlocked\\!* \n"
        "You can now listen and learn the pronunciation of each English word or sentence\\!\n\n"
        "✅ شما اولین قابلیت رو باز کردید و از این پس می‌تونی بعد از هر سوال فایل صوتی رو گوش بدی یا دانلود کنی "
        "و تلفظ درست کلمات و جملات انگلیسی رو یاد بگیری 🔊",

    2:  "🧠 *Quiz unlocked\\!* \n"
        "Use /quiz anytime to practice vocabulary from different topics like Business, Travel, and Migration\\!\n\n"
        "✅ تبریک\\!\n شما از این پس می‌تونی کلمات انگلیسی در زمینه‌های مختلف از جمله بیزینس \\(کار\\)، مسافرت و مهاجرت را تمرین کنی 🧠",

    3:  "📘 *Grammar unlocked\\!* \n"
        "Practice grammar questions anytime using /grammar\\!\n\n"
        "✅ از این پس می‌تونی برای تقویت گرامر از /grammar استفاده کنی 📘",

    4:  "💰 *Balance unlocked\\!* \n"
        "Track your USDT earnings anytime with /balance\\!\n\n"
        "✅ تبریک برای فعال کردن قسمت بالانس\\!\n وقتی /balance رو انتخاب می‌کنی، می‌تونی خلاصه‌ای از فعالیت‌ها و مقدار پاداش‌هایی که تا اینجا دریافت کردی رو ببینی 💰",

    5:  "💎 *Membership unlocked\\!* \n"
        "View membership plans and upgrade anytime using /membership\\!\n\n"
        "✅ از این پس می‌تونی ماهانه عضو طلایی بشی و از تمامی قابلیت‌ها استفاده کنی 💎\n"
        "برای اطلاعات بیشتر گزینه‌ی /membership رو انتخاب کن",

    6:  "💵 *Cashout unlocked\\!* \n"
        "Withdraw your rewards anytime with /cashout\\!\n\n"
        "✅ رسیدیم به قسمت جذاب داستان\\!\\!\n وقتی حداقل 0\\.1 USDT جمع کردی، می‌تونی اطلاعات کارت خودت رو وارد کنی و درخواست برداشت بدی 💵\n"
        "تا ظرف 48 ساعت بعد به درخواست شما پاسخ خواهد داده شد",

    7:  "👥 *Referrals unlocked\\!* \n"
        "Invite friends using /referrals and earn extra rewards together\\!\n\n"
        "✅ قابلیت دعوت دوستان برای دریافت پاداش بیشتر فعال شد 👥\n"
        "روی گزینه‌ی /referrals بزن و username دوستت رو که می‌خواد زبان یاد بگیره وارد کن",

    8:  "❓ *Help unlocked\\!* \n"
        "Access help anytime using /help to see what each command does\\!\n\n"
        "❓ برای راهنما می‌تونی قسمت /help رو مشاهده کنی",

    9:  "🎤 *Speech unlocked\\!* \n"
        "Turn text into speech anytime using /speech\\!\n\n"
        "✅ از این پس می‌تونی از /speech استفاده کنی 🎤\n"
        "به انگلیسی جمله‌ای تایپ کن و فایل صوتی دریافت کن",

    10: "💬 *Chat unlocked\\!* \n"
         "Ask anything about BaMaEng Bot or English learning using /chat\\!\n\n"
         "✅ از این پس می‌تونی از /chat استفاده کنی 💬\n"
         "سؤالات خودت درباره باما بات یا یادگیری انگلیسی رو بپرس",


    # 11: "🟢⚪️ map unlocked\\! You can complete specific tasks to earn more USDT rewards using /map"
    #     "\n\n"
    #     "🟢⚪️  از این به بعد می‌تونی تمرین های بخصوصی انجام بدی و پس از کامل کردن هر تمرین پاداش بیشتری دریافت کنی "
}


CONDITION_PRIORITY = [ 
    "correct", "correct_word", "correct_sentence_fa_en", "correct_sentence_en_en_business"
]

MILESTONE_CONFIG = {
    f"{CONDITION_PRIORITY[0]}": {
        "thresholds": [1, 2],
        "messages": UNLOCK_MESSAGES  # global messages
    },
    f"{CONDITION_PRIORITY[1]}": {
        "thresholds": [3, 4, 5],
        "messages": UNLOCK_MESSAGES
    },
    f"{CONDITION_PRIORITY[2]}": {
        "thresholds": [6, 8, 10],
        "messages": UNLOCK_MESSAGES
    },
    f"{CONDITION_PRIORITY[3]}": {
        "thresholds": [3, 6, 9],
        "messages": UNLOCK_MESSAGES
    },
}


# ─────────────────────────────────────────────────────────────

# ─── Generate a human-friendly label for the condition ───
def format_condition_key(condition_key: str) -> str:
    parts = condition_key.replace("correct_", "").split("_")
    text_parts = []

    # Detect quiz type
    if "word" in parts:
        text_parts.append("*Words*")
    elif "sentence" in parts:
        text_parts.append("*Sentences*")

    # Detect mode
    if "fa" in parts and "en" in parts:
        if parts.index("fa") < parts.index("en"):
            text_parts.append("*FA → EN*")
        else:
            text_parts.append("*EN → FA*")
    elif parts.count("en") == 2:
        text_parts.append("*EN → EN*")

    # Detect topic/catalog
    topics = {"business", "travel", "migrate", "ielts", "random"}
    found_topic = next((p for p in parts if p in topics), None)
    if found_topic:
        text_parts.append(f"catalog *{found_topic.capitalize()}*")

    if not text_parts:
        return "overall progress"
    return " ".join(text_parts)

# ─────────────────────────────────────────────────────────────

async def check_task_completion(user_id: int, context, bot):
    """
    Called right after each feedback message.
    Checks all milestone conditions independently.
    """
    next_hint = None

    for condition_key in CONDITION_PRIORITY:
        config = MILESTONE_CONFIG.get(condition_key)
        if not config:
            logger.warning(f"⚠️ No milestone config for {condition_key}")
            continue

        thresholds = config["thresholds"]
        messages = config["messages"]
        sql_query = get_sql_for_condition(condition_key)

        progress_value = await fetch_val(sql_query, (user_id,)) or 0

        unlocked_rows = await fetch_all(
            "SELECT threshold FROM user_unlocks WHERE user_id = ? AND condition_key = ?",
            (user_id, condition_key),
        )
        unlocked_set = {r[0] for r in unlocked_rows}

        # Check thresholds and unlock
        for milestone in thresholds:
            if progress_value >= milestone and milestone not in unlocked_set:
                unlock_text = messages.get(milestone, "✨ *New milestone reached* ✨")
                await notify_global_milestone(user_id, bot, milestone, unlock_text, condition_key)
                await record_user_unlock(user_id, condition_key, milestone)
                break

        # Determine next milestone
        next_milestone = next((m for m in thresholds if m > progress_value), None)
        if next_milestone:
            remaining = next_milestone - progress_value
            pretty_condition = format_condition_key(condition_key)
            next_hint = (
                # f"🎯 *Milestone {current_milestone}/{total_milestones}*\n"
                f"🎯 Get *{remaining}* more *correct* answer{'s' if remaining > 1 else ''}\n"
                f"  in {pretty_condition} to unlock the next feature\\!"
            )
            logger.info(
                f"🪜 User {user_id} ({condition_key}) progress={progress_value} → "
                f"next milestone={next_milestone} | needs +{remaining}"
            )
            return next_hint # Return early once the most relevant hint is found
        
        else:
            logger.info(f"🏁 User {user_id} fully completed ({condition_key}) ({progress_value})")

    return next_hint


# ─────────────────────────────────────────────────────────────

async def record_user_unlock(user_id: int, condition_key: str, milestone: int):
    """Insert a record in user_unlocks for this specific condition and milestone."""
    now = datetime.now(tz=timezone.utc)
    await execute(
        """
        INSERT INTO user_unlocks (user_id, condition_key, threshold, unlocked_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (user_id, condition_key, threshold) DO NOTHING
        """,
        (user_id, condition_key, milestone, now),
    )
    logger.info(f"🎯 User {user_id} unlocked {condition_key} milestone {milestone}")

# ─────────────────────────────────────────────────────────────

async def notify_global_milestone(user_id, bot, milestone, unlock_text, condition_key):
    TOTAL_CIRCLES = 6  # fixed progress bar length

    thresholds = MILESTONE_CONFIG.get(condition_key, {}).get("thresholds", [])
    if thresholds:
        # Determine progress position relative to thresholds
        reached_index = min(len([t for t in thresholds if t <= milestone]), TOTAL_CIRCLES)
    else:
        reached_index = min(milestone, TOTAL_CIRCLES)

    progress_bar = " ".join(
        ["🟢" if i < reached_index else "⚪" for i in range(TOTAL_CIRCLES)]
    )

    text = (
        f"{unlock_text}\n\n\n"
        f"{progress_bar} 🏆"
    )

    await asyncio.sleep(2)
    await safe_telegram_call(
        lambda: bot.send_message(
            chat_id=user_id,
            text=text,
            parse_mode=ParseMode.MARKDOWN_V2,
        )
    )

    logger.info(
        f"🎯 User {user_id} unlocked {condition_key} milestone {milestone} "
        f"({reached_index}/{TOTAL_CIRCLES})"
    )



# ─────────────────────────────────────────────────────────────

async def notify_task_completed(user_id, bot, task_key):
    text = (
        f"🎉 You completed *{task_key.replace('_',' ')}* with 20 correct answers 🎉\n"
        f"You’ve earned a USDT reward 💰\n\n"
        f"شما پاداش USDT دریافت کردید 💰"
    )

    await asyncio.sleep(3)
    sent_msg = await safe_telegram_call(
        lambda: bot.send_message(
            chat_id=user_id,
            text=text,
            parse_mode=ParseMode.MARKDOWN_V2,
        )
    )

    if sent_msg:
        async def delete_later():
            await asyncio.sleep(15)
            try:
                await safe_telegram_call(lambda: bot.delete_message(user_id, sent_msg.message_id))
            except Exception as e:
                logger.warning(f"⚠️ Could not delete task unlock message for {user_id}: {e}")

        asyncio.create_task(delete_later())

    logger.info(f"🎯 User {user_id} unlocked task key {task_key.replace('_',' ')}")

# ─────────────────────────────────────────────────────────────

def get_sql_for_condition(condition_key: str) -> str:
    MILESTONE_CONDITIONS = {
        f"{CONDITION_PRIORITY[0]}": """
            SELECT 
                COALESCE(SUM(correct_word_count),0)
              + COALESCE(SUM(correct_sentence_count),0)
              + COALESCE(SUM(correct_en_count),0)
            FROM quiz_user_question_stats
            WHERE user_id = ?
        """,
        f"{CONDITION_PRIORITY[1]}": """
            SELECT COALESCE(SUM(correct_word_count),0)
            FROM quiz_user_question_stats
            WHERE user_id = ?
        """,
        f"{CONDITION_PRIORITY[2]}": """
            SELECT COALESCE(SUM(correct_sentence_count),0)
            FROM quiz_user_question_stats
            WHERE user_id = ?
              AND mode = 'mode_fa_en'
        """,
        f"{CONDITION_PRIORITY[3]}": """
            SELECT COALESCE(SUM(correct_sentence_count),0)
            FROM quiz_user_question_stats
            WHERE user_id = ?
              AND topic = 'business'
                AND mode = 'mode_en_en'
        """,
    }
    return MILESTONE_CONDITIONS.get(condition_key, MILESTONE_CONDITIONS["correct"])


# ─────────────────────────────────────────────────────────────
