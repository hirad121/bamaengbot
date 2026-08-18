# db/usdt_rewards.py

from telegram.helpers import escape_markdown

from app.db.database_helper import fetch_val, execute, fetch_one
from app.config.settings import USDT_LEVEL, USDT_COMPLETED_WORD, USDT_CORRECT_SENTENCE, MAX_FREE_USDT, USDT_COMPLETED_EN_3, MODE

from decimal import Decimal, ROUND_DOWN



if MODE == 'pro':
    from app.config.log import logger


if MODE == 'dev':
    import logging
    logger = logging.getLogger("uvicorn")
    logger.setLevel(logging.INFO)




async def quiz_eligible_for_reward(user_id: int) -> bool:
    row = await fetch_one(
        """
        SELECT member_stat, current_usdt_amount
        FROM user_stats
        JOIN quiz_user_progress USING (user_id)
        WHERE user_id = ?
        """, 
        (user_id,),
    )
    # logger.info("\n------54------ quiz_eligible_for_reward SELECT member_stat, current_usdt_amount\n")


    if not row:
        return False  # User not found or data issue

    member_stat, current_usdt = row
    current_usdt = current_usdt or 0.0

    logger.info(f" User current_usdt = {current_usdt:.2f} ------ MAX_FREE_USDT = {MAX_FREE_USDT} ------ {member_stat}")
    if member_stat in ("gold/pending", "gold member", "diamond member"):
        return True  # Paid members always eligible
    
    return current_usdt < float(MAX_FREE_USDT)  # Free users eligible only under limit

#___________________________________________________________________________________________

async def quiz_notify_usdt_limit_reached(user_id: int, context, missed_usdt: float):

    notified = await fetch_val(
        "SELECT usdt_limit_notified FROM quiz_user_progress WHERE user_id = ?",
        (user_id,),
    ) or 0
    # logger.info("\n------79------ quiz_notify_usdt_limit_reached SELECT usdt_limit_notified FROM quiz_user_progress\n")

    if notified:
        return None  # Already notified

    # Mark as notified
    await execute(
        "UPDATE quiz_user_progress SET usdt_limit_notified = ? WHERE user_id = ?",
        (True, user_id),
    )
    # logger.info("\n------80------ quiz_notify_usdt_limit_reached UPDATE quiz_user_progress SET usdt_limit_notified\n")

    missed_str = escape_markdown(f"{missed_usdt:.4f}", version=2)

    return (
        escape_markdown("\n⏱️ You’ve reached the free USDT reward limit", version=2) + "\n" +
        escape_markdown("Use /membership and upgrade to gold to keep earning!", version=2) + "\n\n" +
        f"💸 *Total missed USDT:* `{missed_str}` USDT"
        "\n\n\n"
        "⏱️ شما به سقف پاداش رایگان USDT رسیده‌اید\n"
        "برای ادامه کسب پاداش، با /membership عضویت خود را به سطح طلایی ارتقا دهید 💎"
    )

#___________________________________________________________________________________________

async def quiz_reward_level_completion(user_id: int, eligible: bool) -> float:

    # Sum all level_* columns to calculate total levels completed
    row = await fetch_one(
        """
        SELECT 
            level_random,
            level_catalog_1,
            level_catalog_2,
            level_catalog_3,
            level_catalog_4,
            level_catalog_5
        FROM quiz_user_progress
        WHERE user_id = ?
        """, 
        (user_id,),
    )
    # logger.info("\n------71------ quiz_reward_level_completion Sum all level_* columns to calculate total_level_ups\n")

    if not row:
        return 0.0

    total_level_ups = sum((level or 1) - 1 for level in row)

    # Get previously rewarded level count
    prev_rewarded_levels = await fetch_val(
        """
        SELECT usdt_level FROM quiz_user_progress
        WHERE user_id = ?
        """, (user_id,),
    ) or 0
    # logger.info("\n------72------ quiz_reward_level_completion SELECT previously level rewarded  count\n")

    delta = total_level_ups - prev_rewarded_levels
    if delta <= 0:
        return 0.0

    reward = USDT_LEVEL * delta
    reward = reward.quantize(Decimal("0.0001"), rounding=ROUND_DOWN)

    # check if eligible, if true then update current_usdt_amount
    if eligible:
        # Update progress table
        await execute(
            """
            UPDATE quiz_user_progress
            SET 
                usdt_level = ?, 
                current_usdt_amount = COALESCE(current_usdt_amount, 0) + ?,
                today_usdt_amount = COALESCE(today_usdt_amount, 0) + ?,
                total_usdt_earned = COALESCE(total_usdt_earned, 0) + ?
            WHERE user_id = ?
            """, 
            (
                total_level_ups, float(reward), 
                float(reward), float(reward), user_id
            ),
        )
        # logger.info("\n------73------ quiz_reward_level_completion reward eligible UPDATE quiz_user_progress\n")
    else:
        await execute(
            """
            INSERT INTO quiz_missed_usdt (user_id, usdt_level)
            VALUES (?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
            usdt_level = quiz_missed_usdt.usdt_level + EXCLUDED.usdt_level
            """, 
            (user_id, delta),
        )
        # logger.info("\n------74------ quiz_reward_level_completion not eligible INSERT INTO quiz_missed_usdt\n")

    return float(reward)

#___________________________________________________________________________________________

async def quiz_reward_completed_en_triples(user_id: int, eligible: bool) -> float:

    # 1. Count how many EN→EN questions are completed
    completed_en_count = await fetch_val(
        """
        SELECT COUNT(*) FROM quiz_user_question_stats
        WHERE user_id = ? AND is_completed_en = ?
        """, 
        (user_id, True),
    ) or 0
    # logger.info("\n------59------ quiz_reward_completed_en_triples SELECT all completed_en_count from quiz_user_question_stats\n")

    rewardable_triples = completed_en_count // 3

    # 2. Get previously rewarded triple sets
    prev_rewarded = await fetch_val(
        """
        SELECT usdt_completed_en_3 FROM quiz_user_progress
        WHERE user_id = ?
        """, 
        (user_id,),
    ) or 0
    # logger.info("\n------60------ quiz_reward_completed_en_triples SELECT quiz_user_progress prev_rewarded\n")

    delta = rewardable_triples - prev_rewarded
    if delta <= 0:
        return 0.0

    reward = USDT_COMPLETED_EN_3 * delta
    reward = reward.quantize(Decimal("0.0001"), rounding=ROUND_DOWN)

    # check if eligible, if true then update current_usdt_amount
    if eligible:
        # Update DB
        await execute(
            """
            UPDATE quiz_user_progress
            SET 
                usdt_completed_en_3 = ?, 
                current_usdt_amount = COALESCE(current_usdt_amount, 0) + ?,
                today_usdt_amount = COALESCE(today_usdt_amount, 0) + ?,
                total_usdt_earned = COALESCE(total_usdt_earned, 0) + ?
            WHERE user_id = ?
            """, 
            (
                rewardable_triples, float(reward), 
                float(reward), float(reward), user_id
            ),
        )
        # logger.info("\n------61------ quiz_reward_completed_en_triples eligible UPDATE quiz_user_progress\n")
    else:
        await execute(
            """
            INSERT INTO quiz_missed_usdt (user_id, usdt_completed_en_3)
            VALUES (?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
            usdt_completed_en_3 = quiz_missed_usdt.usdt_completed_en_3 + EXCLUDED.usdt_completed_en_3
            """, 
            (user_id, delta),
        )
        # logger.info("\n------62------ quiz_reward_completed_en_triples Not eligible INSERT INTO quiz_missed_usdt\n")

    return float(reward)

#___________________________________________________________________________________________


async def quiz_reward_correct_sentence(user_id: int, eligible: bool) -> float:
    # 1. Count correct sentences from stats
    new_count = await fetch_val(
        """
        SELECT COALESCE(SUM(correct_sentence_count), 0)
        FROM quiz_user_question_stats
        WHERE user_id = ?
        """, 
        (user_id,),
    ) or 0
    # logger.info("\n------63------ quiz_reward_correct_sentence SELECT total correct_sentence_count\n")

    # 2. Get previously rewarded count
    prev_count = await fetch_val(
        """
        SELECT usdt_correct_sentence FROM quiz_user_progress
        WHERE user_id = ?
        """, 
        (user_id,),
    ) or 0
    # logger.info("\n------64------ quiz_reward_correct_sentence Get previously rewarded count\n")

    delta = new_count - prev_count
    if delta <= 0:
        return 0.0  # No new reward

    reward = USDT_CORRECT_SENTENCE * delta
    reward = reward.quantize(Decimal("0.0001"), rounding=ROUND_DOWN)  # round to 8 decimals

    # 3. Update rewards or missed USDT based on eligibility
    if eligible:
        await execute(
            """
            UPDATE quiz_user_progress
            SET 
                usdt_correct_sentence = ?, 
                current_usdt_amount = COALESCE(current_usdt_amount, 0) + ?,
                today_usdt_amount = COALESCE(today_usdt_amount, 0) + ?,
                total_usdt_earned = COALESCE(total_usdt_earned, 0) + ?
            WHERE user_id = ?
            """, 
            (
                new_count, float(reward), float(reward), 
                float(reward), user_id
            ),
        )
        # logger.info("\n------65------ quiz_reward_correct_sentence eligible reward UPDATE quiz_user_progress\n")
    else:
        await execute(
            """
            INSERT INTO quiz_missed_usdt (user_id, usdt_correct_sentence)
            VALUES (?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
            usdt_correct_sentence = quiz_missed_usdt.usdt_correct_sentence + EXCLUDED.usdt_correct_sentence
            """, 
            (user_id, delta),
        )
        # logger.info("\n------66------ quiz_reward_correct_sentence not eligible INSERT INTO quiz_missed_usdt\n")

    # No commit here \\- the outer transaction in quiz_show_feedback will handle it
    return float(reward)


#___________________________________________________________________________________________

# Sample function for USDT reward calculation (Step 1: is_completed_word)
async def quiz_reward_completed_word(user_id: int, eligible: bool):

    # 1. Get number of questions completed (is_completed_word = 1)
    new_completed_word_count = await fetch_val(
        """
        SELECT COUNT(*) FROM quiz_user_question_stats
        WHERE user_id = ? AND is_completed_word = ?
        """, 
        (user_id, True),
    ) or 0
    # logger.info("\n------55------ quiz_reward_completed_word Get number of questions completed\n")

    # 2. Get previously rewarded count from quiz_user_progress
    prev_rewarded_word_count = await fetch_val(
        """
        SELECT usdt_completed_word FROM quiz_user_progress
        WHERE user_id = ?
        """, 
        (user_id,),
    ) or 0
    # logger.info("\n------56------ quiz_reward_completed_word Get previously rewarded count from quiz_user_progress\n")


    delta = new_completed_word_count - prev_rewarded_word_count
    if delta <= 0:
        return 0.0  # no new reward

    reward = USDT_COMPLETED_WORD * delta
    reward = reward.quantize(Decimal("0.0001"), rounding=ROUND_DOWN)

    # check if eligible, if true then update current_usdt_amount
    if eligible:
        # 3. Update progress table with new reward and count
        await execute(
            """
            UPDATE quiz_user_progress
            SET 
                usdt_completed_word = ?,
                current_usdt_amount = COALESCE(current_usdt_amount, 0) + ?,
                today_usdt_amount = COALESCE(today_usdt_amount, 0) + ?,
                total_usdt_earned = COALESCE(total_usdt_earned, 0) + ?
            WHERE user_id = ?
            """, 
            (   
                new_completed_word_count, float(reward), 
                float(reward), float(reward), user_id
            ),
        )
        # logger.info("\n------57------ quiz_reward_completed_word UPDATE quiz_user_progress new reward and count\n")

    else:
        await execute(
            """
            INSERT INTO quiz_missed_usdt (user_id, usdt_completed_word)
            VALUES (?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                usdt_completed_word = quiz_missed_usdt.usdt_completed_word + EXCLUDED.usdt_completed_word
            """, 
            (user_id, delta),
        )
        # logger.info("\n------58------ quiz_reward_completed_word INSERT INTO quiz_missed_usdt\n")

    return float(reward)
    
#___________________________________________________________________________________________
