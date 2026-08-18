# app/jobs/notifier.py
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from telegram.constants import ParseMode
from telegram.ext import ContextTypes
from app.config.settings import MODE
from app.utils.telegram_retry import safe_telegram_call

from app.db.database_helper import fetch_one, fetch_all, execute



if MODE == 'pro':
    from app.config.log import logger


if MODE == 'dev':
    import logging
    logger = logging.getLogger("uvicorn")
    logger.setLevel(logging.INFO)


async def reset_usdt_limit_notifications(context: ContextTypes.DEFAULT_TYPE):

    await execute(
        """
        UPDATE quiz_user_progress
        SET usdt_limit_notified = ?
        WHERE usdt_limit_notified = ?
        """,
        (False, True),
    )
    # logger.info("\n------204------ reset_usdt_limit_notifications UPDATE quiz_user_progress\n")
        
    logger.info("🔄 Reset usdt_limit_notified for all users")

#___________________________________________________________________________________________

async def reset_max_users_message_counts(context: ContextTypes.DEFAULT_TYPE):

    await execute(
        """
        UPDATE user_stats
        SET max_users_message_count = 0
        WHERE max_users_message_count > 0
        """
    )
    # logger.info("\n------206------ reset_max_users_message_counts UPDATE user_stats\n")
    logger.info("🔄 Reset max_users_message_count for all users")

#___________________________________________________________________________________________


async def reset_request_counts(context: ContextTypes.DEFAULT_TYPE):
    now = datetime.now(timezone.utc)  # calculate fresh timestamp at runtime

    affected = await execute(
        """
        UPDATE user_stats
        SET request_count = 0,
            last_request_date = ?
        """,
        (now,),
    )
    # logger.info("\n------207------ reset_request_counts UPDATE user_stats\n")
    logger.info("🔄 Reset request_count and last_request_date (affected %s users)", affected)

#___________________________________________________________________________________________

async def decrement_extra_requests(context):
    """
    Decrement extra_requests by 1 for all users who:
      - have extra_requests > 1
      - and limit_reached = TRUE
    Runs once per day
    """

    affected_rows = await execute(
        """
        UPDATE user_stats
        SET extra_requests = extra_requests - 1
        WHERE extra_requests > 1
            AND limit_reached = TRUE
        """
    )
    # logger.info("\n------205------ decrement_extra_requests UPDATE user_stats extra_requests --\n")

    logger.info(f"✅ Daily decrement_extra_requests executed (affected {affected_rows} users)")

#___________________________________________________________________________________________

async def notify_new_waitlist_users(context: ContextTypes.DEFAULT_TYPE):

    # 1. Check members status
    row = await fetch_one(
        """
        SELECT COUNT(*) FROM user_stats
        WHERE member_stat IN ('gold/pending', 'gold member', 'diamond member')
        """
    )
    # logger.info("\n------195------ notify_new_waitlist_users Check members status\n")
    current_members = row[0] if row else 0

    # 2. Check notify queue
    notify_rows = await fetch_all(
        "SELECT user_id, username, count FROM notify_new_member"
    )
    # logger.info("\n------196------ notify_new_waitlist_users Check notify queue\n")
        

    if not notify_rows:
        logger.info("📭 No users in notify_new_member to notify")
        return
    
    # 3. Fetch max_members from app_limits
    row = await fetch_one(
        "SELECT max_members FROM app_limits WHERE id = 1"
    )
    logger.info("\n------197------ notify_new_waitlist_users Fetch max_members from app_limits\n")
    max_memberss = row[0] if row else 1

    if current_members + 10 >= max_memberss:
        logger.info("🚫 Not notifying: not enough room for new members")
        return

    # Notify all users
    for user_id, username, count in notify_rows:
        try:
            await safe_telegram_call(
                lambda: context.bot.send_message(
                    chat_id=user_id,
                    text=(
                        "🎉 A spot just opened up for gold Membership\\!\n"
                        "Use /membership to upgrade before it fills again 💎"
                    ),
                    parse_mode=ParseMode.MARKDOWN_V2
                )
            )

            # 4. Decrement count
            await execute(
                """
                UPDATE notify_new_member
                SET count = count - 1
                WHERE user_id = ?
                """, 
                (user_id,),
            )
            logger.info("\n------198------ notify_new_waitlist_users Decrement count\n")

            # 5. Remove row if count reaches 0
            await execute(
                """
                DELETE FROM notify_new_member
                WHERE user_id = ? AND count <= 0
                """, 
                (user_id,),
            )
            logger.info("\n------199------ notify_new_waitlist_users Remove row if count reaches 0\n")

        except Exception as e:
            logger.warning(f"⚠️ Could not notify waitlisted user {user_id}: {e}")

    logger.info(f"✅ Notified {len(notify_rows)} user(s) from notify_new_member queue")

#___________________________________________________________________________________________

async def reset_today_usdt_amount(context: ContextTypes.DEFAULT_TYPE):
    await execute(
        """
        UPDATE quiz_user_progress
        SET today_usdt_amount = 0.0
        """
    )
    # logger.info("\n------209------ reset_today_usdt_amount UPDATE quiz_user_progress\n")
    logger.info("🔄 Reset today_usdt_amount for all users")

#___________________________________________________________________________________________

async def decrement_interest_days(context: ContextTypes.DEFAULT_TYPE):
    await execute(
        """
        UPDATE interest
        SET unlock_in_days = unlock_in_days - 1
        WHERE amount_locked > 0 AND unlock_in_days > 0
        """
    )
    # logger.info("\n------208------ decrement_interest_days UPDATE interest\n")
    logger.info("⏳ Daily interest unlock_in_days decremented")

#___________________________________________________________________________________________