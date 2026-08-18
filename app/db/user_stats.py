# db/user_stats.py
from datetime import datetime, timedelta, timezone
from app.config.settings import DIAMOND_MEMBER_LIMIT, GOLD_MEMBER_LIMIT, NONE_MEMBER_LIMIT, MODE
from app.db.database_helper import execute, fetch_one

if MODE == 'pro':
    from app.config.log import logger



if MODE == 'dev':
    import logging
    logger = logging.getLogger("uvicorn")
    logger.setLevel(logging.INFO)



async def quiz_update_user_score(user_id: int, username: str, correct: bool):
    now = datetime.now(tz=timezone.utc)

    if correct:
        await execute(
            """
            INSERT INTO user_stats (user_id, username, correct, question_number, last_activity)
            VALUES (?, ?, 1, 1, ?)
            ON CONFLICT(user_id) DO UPDATE SET 
                username = excluded.username,
                correct = user_stats.correct + 1,
                question_number = user_stats.question_number + 1,
                last_activity = excluded.last_activity
            """, 
            (user_id, username, now),
        )
        # logger.info("\n------41------ quiz_update_user_score  INSERT user_stats correct, question_number, last_activity\n")
    else:
        await execute(
            """
            INSERT INTO user_stats (user_id, username, incorrect, question_number, last_activity)
            VALUES (?, ?, 1, 1, ?)
            ON CONFLICT(user_id) DO UPDATE SET 
                username = excluded.username,
                incorrect = user_stats.incorrect + 1,
                question_number = user_stats.question_number + 1,
                last_activity = excluded.last_activity
            """, 
            (user_id, username, now),
        )
        # logger.info("\n------42------ quiz_update_user_score  INSERT user_stats incorrect, question_number, last_activity\n")

        # Bonus logic: every 5 incorrect → 1 extra request
        row = await fetch_one(
            """
            SELECT incorrect, request_count, bonus_given_for_5x_incorrect
            FROM user_stats
            WHERE user_id = ?
            """, 
            (user_id,),
        )
        # logger.info("\n------43------ quiz_update_user_score  SELECT incorrect, request_count, bonus_given_for_5x_incorrect\n")

        if row:
            incorrect, request_count, bonus_given = row
            bonus_milestone = incorrect // 5

            if incorrect >= 5 and bonus_milestone > bonus_given:
                new_request_count = max(0, request_count - 1)
                await execute("""
                    UPDATE user_stats
                    SET request_count = ?, bonus_given_for_5x_incorrect = ?
                    WHERE user_id = ?
                    """, 
                    (new_request_count, bonus_milestone, user_id),
                )
                # logger.info("\n------44------ quiz_update_user_score  UPDATE user_stats SET request_count, bonus_given_for_5x_incorrect\n")

#___________________________________________________________________________________________

async def increment_request_count(user_id: int, username: str) -> bool:
    """Increment request counters and enforce user-specific daily limit."""
    now = datetime.now(tz=timezone.utc)

    # Fetch current user stats
    row = await fetch_one(
        """
        SELECT request_count, has_completed_count, total_requests
        FROM user_stats
        WHERE user_id = ?
        """,
        (user_id,),
    )
    # logger.info("\n------13------ increment_request_count  SELECT user_stats \n")

    if not row:
        logger.warning(f"⚠️ No user found with user_id={user_id}")
        return False

    request_count, has_completed_count, total_requests = row

    # Get dynamic limit from shared helper
    limit = await get_user_request_limit(user_id)

    logger.info(
        f"📊 increment_request_count → user={user_id}, "
        f"count={request_count}/{limit}, completed={has_completed_count}, total={total_requests}"
    )

    # record enforce limit
    if request_count >= limit:
        await execute(
            """
            UPDATE user_stats
            SET
                username = ?,
                extra_requests = extra_requests + 1,
                last_request_date = ?
            WHERE user_id = ?
            """, 
            (username, now, user_id),
        )
        # logger.info("\n------14------ increment_request_count  UPDATE user_stats extra_requests + 1\n")
        return False

    # increment request counts
    await execute(
        """
        UPDATE user_stats
        SET
            username = ?,
            request_count = request_count + 1,
            total_requests = total_requests + 1,
            last_activity = ?,
            last_request_date = ?
        WHERE user_id = ?
        """, 
        (username, now, now, user_id),
    )
    # logger.info("\n------15------ increment_request_count  UPDATE  request_count + 1\n")

    return True


#___________________________________________________________________________________________

async def get_user_request_limit(user_id: int) -> int:
    """Compute the current daily request limit for the user."""
    now = datetime.now(tz=timezone.utc)

    row = await fetch_one(
        """
        SELECT member_stat, member_since, has_completed_count, total_requests
        FROM user_stats
        WHERE user_id = ?
        """,
        (user_id,),
    )

    if not row:
        return NONE_MEMBER_LIMIT  # fallback

    member_stat, member_since, has_completed_count, total_requests = row

    # Starter users (under certain thresholds)
    if (has_completed_count < 36) and (total_requests < 300):
        return 100

    # Membership-based limits
    if member_stat == "diamond member":
        return DIAMOND_MEMBER_LIMIT
    elif member_stat in ("gold member", "gold/pending"):
        try:
            if member_since:
                if isinstance(member_since, datetime):
                    member_since_date = member_since.date()
                else:
                    member_since_date = datetime.strptime(member_since, "%Y-%m-%d %H:%M").date()

                days_since = (now.date() - member_since_date).days
                if days_since < 3:
                    return 120  # bonus for first 3 days
        except Exception:
            pass
        return GOLD_MEMBER_LIMIT

    return NONE_MEMBER_LIMIT

#___________________________________________________________________________________________

