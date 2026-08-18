from telegram.helpers import escape_markdown

from datetime import datetime, timezone
from decimal import Decimal

from app.config.settings import REFERRAL_REWARD, REFERRAL_STEP, REFERRAL_USDT_EARNED_REWARD, MODE
from app.utils.text_utils import  normalize_username
from app.utils.telegram_retry import safe_telegram_call
from app.utils.command_utils import auto_block_if_flagged_too_much
from app.db.database_helper import fetch_one, execute, fetch_all


if MODE == 'pro':
    from app.config.log import logger

if MODE == 'dev':
    import logging
    logger = logging.getLogger("uvicorn")
    logger.setLevel(logging.INFO)


async def save_referrals(
    referrer_id: int,
    usernames: list[str],
    referrer_username: str | None = None
) -> tuple[list[str], list[str]]:
    added = []
    skipped = []

    now_dt = datetime.now(tz=timezone.utc)

    # Update referrer's username in user_stats
    if referrer_username:
        referrer_username = normalize_username(referrer_username)
        await execute(
            """
            INSERT INTO user_stats (user_id, username)
            VALUES (?, ?)
            ON CONFLICT(user_id) DO UPDATE SET username = excluded.username
            """, 
            (referrer_id, referrer_username),
        )
        # logger.info("\n------88------ save_referrals Update referrer's username in user_stats\n")


    for username in usernames:
        username = normalize_username(username)

        # Skip if this username is already referred (by anyone)
        already_referred = await fetch_one(
            """
            SELECT 1 FROM referrals
            WHERE referred_username = ?
            """, 
            (username,),
        )
        # logger.info("\n------89------ save_referrals SELECT FROM referrals see if we need to skip (already referred)\n")

        if already_referred:
            skipped.append(username)
            continue

        # Insert new referral
        await execute(
            """
            INSERT INTO referrals (referrer_username, referrer_id, referred_username, created_at)
            VALUES (?, ?, ?, ?)
            """, 
            (referrer_username, referrer_id, username, now_dt),
        )
        # logger.info("\n------90------ save_referrals INSERT INTO referrals new referral\n")

        added.append(username)

    return added, skipped

#___________________________________________________________________________________________

async def link_referred_user(user_id: int, username: str) -> tuple[int, str] | None:
    referred_username = normalize_username(username)

    # Don't allow referral if this user was already referred
    already_linked = await fetch_one(
        "SELECT 1 FROM referrals WHERE referred_user_id = ?", 
        (user_id,),
    )
    # logger.info("\n------23.1------ link_referred_user  SELECT referred_user_id referrals\n")

    if already_linked:
        return None  # User already linked to a referrer

    # Look for an open referral by username
    row = await fetch_one(
        """
        SELECT referrer_id FROM referrals
        WHERE referred_username = ? AND referred_user_id IS NULL
        """, 
        (referred_username,),
    )
    # logger.info("\n------24------ link_referred_user  SELECT referrer_id referrals\n")

    if not row:
        return None

    referrer_id = row[0]

    # Get referrer's username
    ref_row = await fetch_one(
        "SELECT username FROM user_stats WHERE user_id = ?", 
        (referrer_id,),
    )
    # logger.info("\n------25------ link_referred_user  SELECT username user_stats\n")

    referrer_username = ref_row[0] if ref_row and ref_row[0] else None

    # Prevent self-referral
    if referrer_id == user_id:
        logger.warning(f"⛔ Self-referral prevented for user_id={user_id}")
        
        # Log flag for self-referral
        now = datetime.now(tz=timezone.utc)
        await execute(
            """
            INSERT INTO user_flags (user_id, username, reason, created_at)
            VALUES (?, ?, ?, ?)
            """, 
            (user_id, username, "Tried to refer themselves", now),
        )
        logger.info("\n------26------ link_referred_user  INSERT user_flags self-referral\n")
    
        
        logger.info(f"🚩 Flag + for user_id {user_id} - Self-referral ")

        was_blocked = await auto_block_if_flagged_too_much(user_id)
        if was_blocked:
            logger.info(f"⛔⛔ User {user_id} was blocked after 5 flags!")
            return None

        return None

    # Link this user to the referral
    await execute(
        """
        UPDATE referrals
        SET referred_user_id = ?
        WHERE referrer_id = ? AND referred_username = ? AND referred_user_id IS NULL
        """, 
        (user_id, referrer_id, referred_username),
    )
    # logger.info("\n------27------ link_referred_user  UPDATE referrals Link user to the referral\n")

    return referrer_id, referrer_username or "Unknown"

#___________________________________________________________________________________________

async def reward_referrer_if_applicable(referred_user_id: int):
    if not isinstance(referred_user_id, int):
        raise TypeError(f"❌ referred_user_id must be int, got {type(referred_user_id)} → {referred_user_id!r}")

    # Find referral
    row = await fetch_one(
        """
        SELECT referrer_id FROM referrals
        WHERE referred_user_id = ? AND reward_given = FALSE
        """, 
        (referred_user_id,),
    ) 
    # logger.info("\n------188------ reward_referrer_if_applicable  SELECT referrer_id FROM referrals\n")

    if not row:
        return None

    referrer_id = row[0]

    # Ensure quiz_user_progress exists
    await execute(
        """
        INSERT INTO quiz_user_progress (user_id)
        SELECT ? WHERE NOT EXISTS (
            SELECT 1 FROM quiz_user_progress WHERE user_id = ?
        )
        """, 
        (referrer_id, referrer_id),
    )
    logger.info("\n------189------ reward_referrer_if_applicable SELECT referrer_id FROM referrals\n")

    # Add USDT to referrer AND increment usdt_referral count
    await execute(
        """
        UPDATE quiz_user_progress
        SET 
            current_usdt_amount = current_usdt_amount + ?,
            today_usdt_amount = today_usdt_amount + ?,
            total_usdt_earned = total_usdt_earned + ?,
            usdt_referral = COALESCE(usdt_referral, 0) + 1
        WHERE user_id = ?
        """, 
        (
            float(REFERRAL_REWARD), float(REFERRAL_REWARD), float(REFERRAL_REWARD), referrer_id
        ),
    )
    logger.info("\n------190------ reward_referrer_if_applicable Add USDT to referrer AND increment usdt_referral count\n")

    # Mark reward given
    await execute(
        """
        UPDATE referrals
        SET reward_given = TRUE
        WHERE referred_user_id = ?
        """, 
        (referred_user_id,),
    )
    logger.info("\n------191------ reward_referrer_if_applicable UPDATE referrals  Mark reward given\n")

    return referrer_id

#___________________________________________________________________________________________

async def get_user_referrals(referrer_id: int) -> list[tuple[str, bool]]:
    """
    Returns a list of (username, is_gold_member) for each referred user.
    """
    rows = await fetch_all(
        """
        SELECT referred_username, reward_given
        FROM referrals
        WHERE referrer_id = ?
        """, 
        (referrer_id,),
    )
    # logger.info("\n------87------ get_user_referrals SELECT referred_username, reward_given\n")
    return rows or []

#___________________________________________________________________________________________

async def reward_referrer_for_usdt_progress(referred_user_id: int, bot=None):
    if not isinstance(referred_user_id, int):
        raise TypeError(f"❌ referred_user_id must be int, got {type(referred_user_id)} → {referred_user_id!r}")


    # 1. Get referred user's USDT & referral info
    row = await fetch_one(
        """
        SELECT qp.total_usdt_earned, r.referrer_id, r.referred_earned_reward, r.referred_username
        FROM quiz_user_progress qp
        JOIN referrals r ON r.referred_user_id = qp.user_id
        WHERE qp.user_id = ?
        """, 
        (referred_user_id,),
    )
    # logger.info("\n------81------ reward_referrer_for_usdt_progress SELECT referred user's USDT & referral info\n")

    if not row:
        return None  # No referrer

    total_usdt, referrer_id, already_rewarded, referred_username = row
    total_usdt = Decimal(str(total_usdt or 0))
    already_rewarded = Decimal(str(already_rewarded or 0))


    # 2. Check if the referred user is a gold member
    status_row = await fetch_one(
        "SELECT member_stat FROM user_stats WHERE user_id = ?", 
        (referred_user_id,),
    )
    # logger.info("\n------82------ reward_referrer_for_usdt_progress Check if the referred user is a gold member\n")

    if not status_row or (status_row[0] != "gold member" and status_row[0] != "diamond member"):
        return None  # Not a gold member, no reward


    # 3. Check USDT milestones
    milestones_achieved = int(total_usdt / REFERRAL_STEP)
    eligible_rewarded_up_to = REFERRAL_STEP * milestones_achieved

    if eligible_rewarded_up_to <= already_rewarded:
        return None

    new_milestones = int((eligible_rewarded_up_to - already_rewarded) / REFERRAL_STEP)
    reward_amount = new_milestones * REFERRAL_USDT_EARNED_REWARD

    # 4. Ensure quiz_user_progress exists
    await execute(
        """
        INSERT INTO quiz_user_progress (user_id)
        SELECT ? WHERE NOT EXISTS (
            SELECT 1 FROM quiz_user_progress WHERE user_id = ?
        )
        """, 
        (referrer_id, referrer_id),
    )
    logger.info("\n------83------ reward_referrer_for_usdt_progress Ensure quiz_user_progress exists\n")

    # 5. Update USDT amounts
    await execute(
        """
        UPDATE quiz_user_progress
        SET 
            current_usdt_amount = COALESCE(current_usdt_amount, 0) + ?,
            today_usdt_amount = COALESCE(today_usdt_amount, 0) + ?,
            total_usdt_earned = COALESCE(total_usdt_earned, 0) + ?,
            usdt_referral_progress = COALESCE(usdt_referral_progress, 0) + ?
        WHERE user_id = ?
        """, 
        (
            float(reward_amount),
            float(reward_amount),
            float(reward_amount),
            new_milestones,
            referrer_id
        ),
    )
    logger.info("\n------84------ reward_referrer_for_usdt_progress Update USDT amounts\n")

    logger.info(f"🔥🔥 User {referrer_id} rewarded for referred {referred_username} activity")

    # 6. Update referral progress
    await execute(
        """
        UPDATE referrals
        SET referred_earned_reward = ?
        WHERE referred_user_id = ?
        """, 
        (str(eligible_rewarded_up_to), referred_user_id),
    )
    logger.info("\n------85------ reward_referrer_for_usdt_progress Update referral progress\n")


    # 7. Send Telegram message to referrer
    if bot:
        try:
            clean_referral_name = f"@{referred_username}" if referred_username else "your referral"
            escaped_amount = escape_markdown(f"{reward_amount:.4f}", version=2)

            await safe_telegram_call(
                lambda: bot.send_message(
                    chat_id=referrer_id,
                    text=(
                        f"💸 You earned *\\+{escaped_amount}* USDT\n"
                        f"🎉 Thanks to {clean_referral_name}'s activity\\!"
                    ),
                    parse_mode="MarkdownV2"
                )
            )
        except Exception as e:
            logger.warning(f"❌ Failed to notify referrer {referrer_id}: {e}")


    return referrer_id
    
#___________________________________________________________________________________________

