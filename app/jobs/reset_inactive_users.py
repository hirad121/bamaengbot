
from telegram.ext import ContextTypes
from app.config.settings import MODE
from datetime import datetime, timedelta, timezone

from app.db.database_helper import execute


if MODE == 'pro':
    from app.config.log import logger


if MODE == 'dev':
    import logging
    logger = logging.getLogger("uvicorn")
    logger.setLevel(logging.INFO)

async def reset_inactive_users(context: ContextTypes.DEFAULT_TYPE):

    # Get current time in bot's zone
    now = datetime.now(tz=timezone.utc)

    # Subtract 30 days
    cutoff = now - timedelta(days=30)

    # update user_stats
    await execute(
        """
        UPDATE user_stats
        SET has_started = ?,
            has_completed_count = 0
        WHERE DATE(last_activity) < ?
        AND correct < 90
        """, 
        (False, cutoff),
    )
    # logger.info("\n------211------ reset_inactive_users UPDATE user_stats\n")

    # update quiz_user_progress for matching users
    await execute(
        """
        UPDATE quiz_user_progress
        SET current_usdt_amount = 0
        WHERE user_id IN (
            SELECT user_id FROM user_stats
            WHERE DATE(last_activity) < ?
            AND correct < 90
        )
        """, 
        (cutoff,),
    )
    # logger.info("\n------212------ reset_inactive_users update quiz_user_progress for matching users\n")
    logger.info("🔁🟠 Inactive user found and set to 0")
