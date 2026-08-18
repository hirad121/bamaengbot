from PIL import Image
import io
from telegram import Update
from telegram.ext import ContextTypes
from telegram.constants import ParseMode
import asyncio
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from app.config.settings import MODE
from datetime import datetime, timezone
from app.utils.command_utils import check_request_limit, update_user_commands, is_first_time_user, is_user_blocked, sync_username, handle_max_users_limit
from app.db.referrals import reward_referrer_if_applicable
from app.utils.command_utils import safe_send_message, clear_input_flags
from app.utils.telegram_retry import safe_telegram_call
from app.db.database_helper import fetch_one, execute, fetch_all



if MODE == 'pro':
    from app.config.log import logger


if MODE == 'dev':
    import logging
    logger = logging.getLogger("uvicorn")
    logger.setLevel(logging.INFO)


PADDING = " " * 30  # Adjust as needed for layout


async def membership_plans(update: Update, context: ContextTypes.DEFAULT_TYPE):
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
    
    # Check has_completed_count threshold for /membership
    row = await fetch_one(
        "SELECT has_completed_count FROM user_stats WHERE user_id = ?",
        (user_id,),
    ) 
    # logger.info("\n------97------ membership_plans Check has_completed_count threshold for /membership\n")

    if not row or row[0] < 15:
        return
    
    logger.info(f"🎯 User {user_id} entered membership_plans")

    row = await fetch_one(
        "SELECT member_stat, membership_expiry FROM user_stats WHERE user_id = ?", 
        (user_id,),
    )
    # logger.info("\n------98------ membership_plans SELECT to check member_stat and membership_expiry\n")

    member_stat, membership_expiry = row if row else ("none", None)

    # Refresh user command menu
    await update_user_commands(context.bot, user_id, member_stat)

    member_stat_lower = member_stat.lower()

    if member_stat_lower == "pending" or member_stat_lower == "gold/pending":
        await safe_send_message(
            update,
            "⏳ Your payment is under review\n\n"
            "We'll notify you within the next *48 hours* once your gold Membership is activated"
        )
        return

    # Handle active members
    if member_stat_lower in ["gold member", "diamond member"]:
        text = (
            f"💎 You are already a *{member_stat}*\n"
            f"⏰ Days left: *{membership_expiry}*"
        )

        keyboard = []

        # Offer Renew button if < 3 days left
        if isinstance(membership_expiry, int) and membership_expiry <= 3:
            text += (
                "\n\n🔁 Your membership is about to expire\n"
                "Would you like to renew?"
            )
            keyboard = [[InlineKeyboardButton("🔄 Renew Membership", callback_data="renew_membership")]]

        await safe_send_message(
            update,
            text,
            reply_markup=InlineKeyboardMarkup(keyboard) if keyboard else None
        )
        return

    # Free user
    text = (
        "\n"
        " 🆓 *Free Plan \\(Current\\)*\n\n"
        "  • 🎓 Vocabulary Quiz\n"
        "  • 🧠 Grammar Quiz\n"
        "  • 🎧 Pronunciation Audio\n"
        "  • 📉 30 Questions/day\n"
        "  • 💬 50 Chat Questions\n"
        "  • ➖ Limited USDT rewards\n"
        "  • 👥 Refer Frineds for More USDT\n"
        "  • 🗣️ 50 characters for English text to speech\n"
        "  • 🔒 cash out once\n\n\n"
        " ⭐ *gold member \\(Paid Monthly\\)*\n\n"
        "  • 🎓 Vocabulary Quiz\n"
        "  • 🧠 Grammar Quiz\n"
        "  • 🎧 Pronunciation Audio\n"
        "  • 📈 100 Questions/day\n"
        "  • 💬 150 Chat Questions\n"
        "  • 🏆 USDT Rewards\n"
        "  • 👥 Refer Frineds for More USDT\n"
        "  • 🗣️ 200 characters for English text to speech\n"
        # "  • 🔒 Lock your earned USDT for a month to get 5% interest\n"
        "  • 💸 *Cash Out* 3 times\n\n"
        "  • 💳 *Price:* 390,000 Toman per month\n"
        "  • 🏦 *Payment Method:* Card transfer"
        "\n\n\n\n"
        "*کاربر رایگان \\(حال حاضر\\)*\n\n"
        "  • 🎓 آزمون کمات\n"
        "  • 🧠 آزمون گرامر\n"
        "  • 🎧 فایل صوتی تلفظ کلمات و جملات\n"
        "  • 💬 50 سوال از چت\n"
        "  • 📉 در روز 30 سوال\n" 
        "  • ➖ پاداش محدود \n"
        "  • 👥 دعوت دوستان و پاداش بیشتر \n"
        "  • 🗣️ 50 حروف برای تبدیل نوشته انگلیسی به فایل صوتی\n"
        "  • 🔒 برداشت پاداش 1 مرتبه\n\n\n"
        "⭐ *عضو طلایی \\(پرداخت ماهانه\\)*\n\n"
        "  • 🎓 آزمون کمات\n"
        "  • 🧠 آزمون گرامر\n"
        "  • 🎧 فایل صوتی تلفظ کلمات و جملات\n"
        "  • 💬 150 سوال از چت\n"
        "  • 📈 در روز 100 سوال\n"
        "  • 🏆 پاداش USDT\n"
        "  • 👥 دعوت دوستان و پاداش بیشتر\n"
        "  • 🗣️ 200 حروف برای تبدیل نوشته انگلیسی به فایل صوتی\n"
        # "  • 🔒 پاداش های به دست آورده ی USDT رو 1 ماه قفل کن و روش صود 5% بگیر\n"
        "  • 💸 برداشت پاداش* 3 مرتبه*\n\n"
        "  • 💳 قیمت* 390,000 هزار تومان برای 1 ماه*\n"
        "  • 🏦 پرداخت* کارت به کارت*\n"
    )

    keyboard = [
        [InlineKeyboardButton("⭐ Become a gold member", callback_data="become_member")]
    ]

    await safe_send_message(
        update,
        text,
        reply_markup=InlineKeyboardMarkup(keyboard)
    )

#___________________________________________________________________________________________

async def handle_photo_upload(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    user_id = user.id

    # sync the latest username
    await sync_username(user)

    if await is_user_blocked(user_id):
        return
    
    if await handle_max_users_limit(update, context, user_id):
        return
    
    if await is_first_time_user(user_id):
        await safe_send_message(update, "🔒 Please type /start to begin using the bot")
        return

    if not context.user_data.get("awaiting_receipt_upload"):
        await safe_send_message(update, "❓ I didn’t understand that\nUse /start or /membership to begin")
        return
    
    if update.message.document:
        await safe_send_message(
            update,
            "⚠️ Please upload the receipt as an *image*, not as a document\n"
            "📌 Tip: On Telegram Desktop, mark *Compress the image* before sending\\!"
        )
        return

    if not update.message.photo:
        await safe_send_message(update, "❌ No photo found\nPlease upload a clear image of your receipt")
        return

    photo = update.message.photo[-1]  # Get highest resolution version
    file_id = photo.file_id

    logger.info(
        f"🧾 Receipt uploaded by {user_id} | file_id={photo.file_id} | "
        f"size={photo.file_size/1024:.1f} KB | action={context.user_data.get('membership_action')}"
    )

    context.user_data.pop("awaiting_receipt_upload", None)

    # Accept either photo or image document
    tg_file = None
    file_size = 0
    if update.message.photo:
        photo = update.message.photo[-1]
        tg_file = await photo.get_file()
        file_size = photo.file_size
    elif update.message.document and update.message.document.mime_type.startswith("image/"):
        tg_file = await update.message.document.get_file()
        file_size = update.message.document.file_size
    else:
        await safe_send_message(update, "❌ Please upload a valid image file:")
        return

    # File size validation
    if file_size < 20_000:
        context.user_data["awaiting_receipt_upload"] = True
        await safe_send_message(update, "❌ Image too small\nPlease upload a clearer receipt \\(at least 20KB\\):")
        return

    if file_size > 60_000:
        context.user_data["awaiting_receipt_upload"] = True
        await safe_send_message(update, "❌ Image too large\nPlease upload a receipt photo smaller than 60KB:")
        return

    # Resolution validation
    image_byte_array = await tg_file.download_as_bytearray()
    try:
        image = Image.open(io.BytesIO(image_byte_array))
        width, height = image.size
        if width < 300 or height < 700:
            context.user_data["awaiting_receipt_upload"] = True
            await safe_send_message(update, "❌ Image resolution too low\nPlease upload a taller and clearer receipt:")
            return
    except Exception:
        context.user_data["awaiting_receipt_upload"] = True
        await safe_send_message(update, "❌ Couldn't read image\nPlease try uploading a different receipt photo:")
        return

    row = await fetch_one(
        """
        SELECT user_full_name, join_date FROM user_stats WHERE user_id = ?
        """, (user_id,),
    ) 
    if row:
        full_name, join_date = row

    action = context.user_data.pop("membership_action", "new")
    membership_type = (
        "🔁💥 *Renewal Request*" if action == "renew"
        else "🆕 *New Membership Request*"
    )

    now_dt = datetime.now(tz=timezone.utc)

    # Fetch current member_stat
    row = await fetch_one(
        """
        SELECT member_stat FROM user_stats WHERE user_id = ?
        """, 
        (user_id,),
    )

    current_status = row[0].lower() if row and row[0] else "none"
    # logger.info("\n------105------ handle_photo_upload Get user current stat\n")

    # Decide new status
    if current_status == "gold member":
        new_status = "gold/pending"
    else:
        new_status = "pending"

    # Update status + member_requested
    await execute(
        """
        UPDATE user_stats 
        SET member_stat = ?, member_requested = ?
        WHERE user_id = ?
        """, 
        (new_status, now_dt, user_id),
    )
    logger.info("\n------106------ handle_photo_upload Update status + member_requested\n")

    await safe_send_message(
        update,
        "✅ Receipt received\\!\nWe'll review it and activate your membership soon\n\n"
        "✅ رسید شما دریافت شد\\!\nبه زودی بررسی می‌شود و عضویت شما فعال خواهد شد"
    )


    logger.info(f"💥💥💥 User {user_id} Requested to Join!")

#___________________________________________________________________________________________

# Membership Expiry Job 
async def decrement_membership_expiry(context: ContextTypes.DEFAULT_TYPE):
    three_day_ids = []
    ended_ids = []


    # 1) Decrement remaining days for active members
    await execute(
        """
        UPDATE user_stats
        SET membership_expiry = membership_expiry - 1
        WHERE member_stat != 'none' AND membership_expiry > 0
        """
    )
    # logger.info("\n------200------ decrement_membership_expiry Decrement remaining days for active members\n")

    # 2) Capture users who now have exactly 3 days left
    rows = await fetch_all(
        """
        SELECT user_id FROM user_stats
        WHERE member_stat != 'none' AND membership_expiry = ?
        """,
        (3,),
    )
    # logger.info("\n------201------ decrement_membership_expiry Capture users who now have exactly 3 days left\n")
    three_day_ids = [row[0] for row in rows]

    # 3) Capture users whose membership just reached 0 (about to end)
    rows = await fetch_all(
        """
        SELECT user_id FROM user_stats
        WHERE member_stat != 'none' AND membership_expiry = ?
        """,
        (0,),
    )
    # logger.info("\n------202------ decrement_membership_expiry Capture users whose membership just reached 0 (about to end)\n")
    ended_ids = [row[0] for row in rows]

    # 4) Flip ended memberships to none + clear fields
    await execute(
        """
        UPDATE user_stats
        SET member_stat = 'none',
            membership_expiry = 0,
            member_since = NULL
        WHERE membership_expiry <= 0
        """
    )
    # logger.info("\n------203------ decrement_membership_expiry Flip ended memberships to none + clear fields\n")

    # ────────── Notifications ──────────

    # A) 3-days-left reminder
    logger.info(f"📉 Membership expiry job ran - {len(three_day_ids)} users have 3 days left")
    for user_id in three_day_ids:
        try:
            await safe_telegram_call(
                lambda: context.bot.send_message(
                    chat_id=user_id,
                    text=(
                        "⏳ *Reminder:*\n"
                        "Your *Gold Membership* will expire in *3 days*\n\n"
                        "To renew and continue earning USDT rewards, use /membership and unlock rewards 💰"
                    ),
                    parse_mode=ParseMode.MARKDOWN_V2
                )
            )
            logger.info(f"⏰ User {user_id} notified: 3 days left")
        except Exception as e:
            logger.warning(f"⚠️ Could not notify user {user_id} (3 days left): {e}")
        await asyncio.sleep(0.1)

    # B) Membership ended notice
    logger.info(f"🔚 {len(ended_ids)} memberships ended today")
    for user_id in ended_ids:
        try:
            # Let the user know their membership ended
            await safe_telegram_call(
                lambda: context.bot.send_message(
                    chat_id=user_id,
                    text=(
                        "🔚 *Membership Ended*\n\n"
                        "Your *Gold Membership* has ended\n"
                        "You can still use the free plan, but some rewards and features are locked\n\n"
                        "Use /membership anytime to rejoin 💳"
                    ),
                    parse_mode=ParseMode.MARKDOWN_V2
                )
            )

            # Update their command menu (remove member-only commands)
            try:
                await update_user_commands(context.bot, user_id, "none")
            except Exception as e:
                logger.warning(f"❌ Failed to refresh commands for user {user_id}: {e}")

            logger.info(f"✅ User {user_id} notified: membership ended")
        except Exception as e:
            logger.warning(f"⚠️ Could not notify user {user_id} (ended): {e}")
        await asyncio.sleep(0.1)

#___________________________________________________________________________________________
