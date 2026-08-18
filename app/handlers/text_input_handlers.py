# app/handlers/text_input_handlers.py

import asyncio
from telegram.constants import ParseMode
from telegram.helpers import escape_markdown
from telegram.error import TimedOut
from telegram import InlineKeyboardMarkup, InlineKeyboardButton
from app.config.settings import MODE
from app.utils.validators import is_valid_email
from app.utils.command_utils import safe_send_message
from app.utils.telegram_retry import safe_telegram_call, safe_telegram_fetch
from telegram.error import TimedOut

from app.db.database_helper import fetch_one, execute


if MODE == 'pro':
    from app.config.log import logger


if MODE == 'dev':
    import logging
    logger = logging.getLogger("uvicorn")
    logger.setLevel(logging.INFO)

 

# Helper for temporary message display
async def reply_with_temporary_message(update, context, text: str, duration: int = 3):
    if not text:
        logger.warning("⚠️ Tried to send empty temporary message.")
        return

    try:
        sent = None

        if update.callback_query:
            sent = await safe_telegram_fetch(
                lambda: update.callback_query.edit_message_text(
                    text=text,
                    parse_mode=ParseMode.MARKDOWN_V2
                )
            )
        elif update.message:
            sent = await safe_telegram_fetch(
                lambda: update.message.reply_text(
                    text=text,
                    parse_mode=ParseMode.MARKDOWN_V2
                )
            )

        if sent:
            await asyncio.sleep(duration)
            await safe_telegram_call(lambda: sent.delete())

        else:
            # fallback: send new message without delete
            await safe_send_message(update, text)

    except TimedOut:
        logger.warning("❗ Timed out sending temporary message.")
    except Exception as e:
        logger.exception(f"❗ Failed to send temporary message: {e}")


#___________________________________________________________________________________________

# Flow continuation logic (membership only)
async def continue_membership_flow(update, context):
    user_id = update.effective_user.id

    row = await fetch_one(
        """
        SELECT user_full_name, user_email FROM user_stats WHERE user_id = ?
        """, (user_id,),
    )
    # logger.info("\n------101------ continue_membership_flow SELECT user_full_name, user_email FROM user_stats\n")
    full_name, email = row if row else (None, None)

    if not full_name or full_name.strip() == "":
        context.user_data["awaiting_full_name"] = True
        await send_flexible_message(
            update,
            "👤 Please type your *full name in Farsi* exactly as it appears on the payment:\n\n"
            "👤 لطفاً *نام کامل خود را به فارسی* دقیقاً مطابق با رسید پرداخت وارد کنید:",
            parse_mode=ParseMode.MARKDOWN_V2
        )
        return

    if not email or email.strip() == "":
        context.user_data["awaiting_user_email"] = True
        await send_flexible_message(
            update,
            "📧 Please enter your *email address*:\n\n"
            "📧 لطفاً *آدرس ایمیل* خود را وارد کنید:",
            parse_mode=ParseMode.MARKDOWN_V2
        )
        return



    await send_flexible_message(
        update,
        "🔥 *Upgrade to Gold Member* 🔥\n\n"
        "1️⃣💳 Send *390\\,000* Toman to:\n\n"
        "`6037-9916-2345-6789`\n"
        "Bank Name: *سامان*\n"
        "Name: *ه پ*\n\n"
        "2️⃣📸 Take a screenshot of your payment, then click *Next* to continue \\.\\.\\.\\.\n\n"
        "🔥 *ارتقا به عضویت طلایی* 🔥\n\n"
        "1️⃣💳 مبلغ *۳۹۰٬۰۰۰* تومان را به شماره کارت زیر واریز کنید:\n\n"
        "`6037-9916-2345-6789`\n"
        "بانک: *سامان*\n"
        "نام: *ه پ*\n\n"
        "2️⃣📸 از رسید پرداخت خود اسکرین بگیرید و سپس روی *Next* کلیک کنید تا ادامه دهید \\.\\.\\.\\.",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("➡️ Next", callback_data="member_next_step")]
        ]),
        parse_mode=ParseMode.MARKDOWN_V2
    )

#___________________________________________________________________________________________

# Flow continuation logic (cashout only)
async def continue_cashout_flow(update, context):
    user_id = update.effective_user.id

    target = update.message or (update.callback_query.message if update.callback_query else None)
    if not target:
        return  # nothing to respond to
    
    row = await fetch_one(
        """
        SELECT user_full_name, bank_name, card_number, user_email FROM user_stats WHERE user_id = ?
        """, 
        (user_id,),
    )        
    # logger.info("\n------123------ continue_cashout_flow SELECT user_full_name, bank_name, card_number, user_email\n")
    full_name, bank_name, card_number, email = row if row else (None, None, None, None)
            

    if not full_name or full_name.strip() == "":
        context.user_data["awaiting_full_name"] = True
        await send_flexible_message(
            update,
            "👤 Please enter your *full name* in Farsi as it appears on the card:\n\n"
            "👤 لطفاً *نام کامل خود را به فارسی* دقیقاً مطابق با کارت بانکی وارد کنید:",
            parse_mode=ParseMode.MARKDOWN_V2
        )
        return

    if not bank_name or bank_name.strip() == "":
        context.user_data["awaiting_bank_input"] = True
        await send_flexible_message(
            update,
            "🏦 Please enter your *bank name*:\n\n"
            "🏦 لطفاً *نام بانک* خود را وارد کنید:",
            parse_mode=ParseMode.MARKDOWN_V2
        )
        return

    if not card_number or not str(card_number).isdigit() or len(str(card_number)) != 16:
        context.user_data["awaiting_card_input"] = True
        await send_flexible_message(
            update,
            "💳 Please enter your *16\\-digit card number*:\n\n"
            "💳 لطفاً *شماره کارت ۱۶ رقمی* خود را وارد کنید:",
            parse_mode=ParseMode.MARKDOWN_V2
        )
        return

    if not email or email.strip() == "":
        context.user_data["awaiting_user_email"] = True
        await send_flexible_message(
            update,
            "📧 Please enter your *email address*:\n\n"
            "📧 لطفاً *آدرس ایمیل* خود را وارد کنید:",
            parse_mode=ParseMode.MARKDOWN_V2
        )
        return
    

    row = await fetch_one(
        """
        SELECT current_usdt_amount FROM quiz_user_progress WHERE user_id = ?
        """, 
        (user_id,),
    ) 
    # logger.info("\n------126------ handle_card_input SELECT current_usdt_amount FROM quiz_user_progress\n")
    usdt_amount = row[0] if row and row[0] else 0

    await show_toman_payout_options(update, context, user_id, full_name, card_number, usdt_amount)

#___________________________________________________________________________________________

# Full Name Handler
async def handle_full_name_input(update, context):
    user_id = update.effective_user.id
    message = update.message.text.strip()

    if len(message) < 3:
        await send_flexible_message(
            update,"❌ Full name too short\nPlease enter your full name:")
        return

    await execute(
        """
        UPDATE user_stats SET user_full_name = ? WHERE user_id = ?
        """, 
        (message, user_id),
    )

    # logger.info("\n------102------ handle_full_name_input UPDATE user_stats SET user_full_name = ?\n")

    context.user_data.pop("awaiting_full_name", None)
    await reply_with_temporary_message(update, context, f"✅ Full name saved as: *{escape_markdown(message, version=2)}*")

    if context.user_data.get("flow") == "cashout":
        await continue_cashout_flow(update, context)
    else:
        await continue_membership_flow(update, context)

#___________________________________________________________________________________________

# Email Handler
async def handle_user_email_input(update, context):
    user_id = update.effective_user.id
    email = update.message.text.strip()

    if not is_valid_email(email):
        await send_flexible_message(
            update,"❌ Invalid email\nPlease enter a *valid* \\.com or \\.ir email:", parse_mode=ParseMode.MARKDOWN_V2)
        return


    await execute(
        """
        UPDATE user_stats SET user_email = ? WHERE user_id = ?
        """, (email, user_id),
    )

    # logger.info("\n------103------ handle_user_email_input UPDATE user_stats SET user_email = ?\n")

    context.user_data.pop("awaiting_user_email", None)
    await reply_with_temporary_message(update, context, f"✅ Email saved: `{escape_markdown(email, version=2)}`")

    if context.user_data.get("flow") == "cashout":
        await continue_cashout_flow(update, context)
    else:
        await continue_membership_flow(update, context)

#___________________________________________________________________________________________

# Bank Name Handler
async def handle_bank_input(update, context):
    user = update.effective_user
    user_id = user.id
    bank_name = update.message.text.strip()

    if not bank_name:
        # if not await check_request_limit(update, context, user_id, user.username):
        #     return
        await send_flexible_message(
            update,"❌ Bank name cannot be empty\nPlease enter again:")
        return

    await execute(
        """
        UPDATE user_stats SET bank_name = ? WHERE user_id = ?
        """, 
        (bank_name, user_id),
    )
    # logger.info("\n------124------ handle_bank_input UPDATE user_stats SET bank_name\n")


    context.user_data.pop("awaiting_bank_input", None)
    await reply_with_temporary_message(update, context, f"🏛️ Bank name saved as: *{escape_markdown(bank_name, version=2)}*")

    if context.user_data.get("flow") == "cashout":
        await continue_cashout_flow(update, context)
    else:
        logger.info("❌ Wrong handle_bank_input flow")
        return

#___________________________________________________________________________________________

# Card Number Handler
async def handle_card_input(update, context):
    user = update.effective_user
    user_id = user.id
    card_number = update.message.text.strip().replace(" ", "") 

    if not card_number.isdigit() or len(card_number) != 16:
        # if not await check_request_limit(update, context, user_id, user.username):
        #     return
        await send_flexible_message(
            update,"❌ Invalid card number\nPlease enter a *16\\-digit* card number:", parse_mode=ParseMode.MARKDOWN_V2)
        return

    await execute(
        """
        UPDATE user_stats SET card_number = ? WHERE user_id = ?
        """, 
        (card_number, user_id),
    )
    # logger.info("\n------125------ handle_card_input UPDATE user_stats SET card_number\n")

    context.user_data.pop("awaiting_card_input", None)
    formatted = ' '.join(card_number[i:i+4] for i in range(0, len(card_number), 4))
    escaped = escape_markdown(formatted, version=2)

    await reply_with_temporary_message(
        update,
        context,
        f"✅ Card number saved: `{escaped}`"
    )

    if context.user_data.get("flow") == "cashout":
        await continue_cashout_flow(update, context)
    else:
        await continue_membership_flow(update, context)


#___________________________________________________________________________________________

async def show_toman_payout_options(update, context, user_id, full_name, card_number, usdt_amount):

    row = await fetch_one("SELECT usdt_to_tooman FROM app_limits WHERE id = 1")
    # logger.info("\n------127------ show_toman_payout_options SELECT usdt_to_tooman FROM app_limits\n")
    usdt_to_tooman = row[0] if row else 100000
    
    usdt_to_toman = int(usdt_amount * usdt_to_tooman)

    options = [
        InlineKeyboardButton("💵 10,000 Tooman", callback_data="toman_10000"),
        InlineKeyboardButton("💵 50,000 Tooman", callback_data="toman_50000"),
        InlineKeyboardButton("💵 100,000 Tooman", callback_data="toman_100000"),
        InlineKeyboardButton("💵 150,000 Tooman", callback_data="toman_150000")
    ]

    formatted_card = ' '.join([card_number[i:i+4] for i in range(0, len(card_number), 4)])
    escaped_card = formatted_card.replace(' ', '\\ ')
    escaped_name = escape_markdown(full_name, version=2)
    escaped_balance = escape_markdown(f"{usdt_to_toman:,}", version=2)

    keyboard = InlineKeyboardMarkup([[btn] for btn in options])
    await send_flexible_message(
        update,
        f"✅ Card saved for *`{escaped_name}`*: \n`{escaped_card}`\n\n"
        f"💵 Your USDT is worth \\~*{escaped_balance}* Tooman\n"
        "Please choose a payout amount below",
        reply_markup=keyboard
    )

#___________________________________________________________________________________________

async def send_flexible_message(update, text: str, reply_markup=None, parse_mode=ParseMode.MARKDOWN_V2):
    if not text:
        logger.warning("⚠️ Tried to send empty message.")
        return

    try:
        if update.callback_query:
            try:
                # Try editing the message text
                await safe_telegram_fetch(
                    lambda: update.callback_query.edit_message_text(
                        text=text,
                        reply_markup=reply_markup,
                        parse_mode=parse_mode
                    )
                )
            except Exception as e:
                logger.warning(f"❗ Failed to edit callback message: {e}")

                # Fallback to reply if original edit fails
                if update.callback_query.message:
                    await safe_telegram_fetch(
                        lambda: update.callback_query.message.reply_text(
                            text=text,
                            parse_mode=parse_mode,
                            reply_markup=reply_markup
                        )
                    )

        elif update.message:
            await safe_telegram_fetch(
                lambda: update.message.reply_text(
                    text=text,
                    parse_mode=parse_mode,
                    reply_markup=reply_markup
                )
            )

        else:
            logger.warning("⚠️ No valid message target found in update.")

    except TimedOut:
        logger.warning("⚠️ Timed out while sending or editing message.")
    except Exception as e:
        logger.exception(f"❗ Failed to send or edit message: {e}")


#___________________________________________________________________________________________

