# main.py

import os
import asyncio
from zoneinfo import ZoneInfo

import telegram.error
from telegram import Update
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters
)

from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from dotenv import load_dotenv
from datetime import datetime
import ipaddress
from fastapi import HTTPException


# ──────── App Imports ────────
from app.db.schema import init_db
from app.jobs.scheduler import register_scheduled_jobs
from app.config.settings import MAX_RETRIES, RETRY_DELAY, MODE
from app.handlers.membership import handle_photo_upload, membership_plans
from app.handlers.callbacks import handle_callback, handle_referral_buttons, quiz_handle_callback, interest_lock_callback, interest_redeem_callback
from app.utils.telegram_retry import safe_telegram_call, safe_telegram_operation
from app.utils.voice_utils import sync_voices_with_questions
from app.handlers.speech_handlers import speech
from app.handlers.commands import (
    start, handle_text_input, balance, cashout,
    handle_cashout_method, help_command, referrals,
    profile, quiz_command, grammar_command, agreement_command,
    farsi_chat
)



if MODE == 'pro':
    from app.config.log import logger

if MODE == 'dev':
    import logging
    logger = logging.getLogger("uvicorn")
    logger.setLevel(logging.INFO)
    load_dotenv()



# ──────── Telegram Init ────────
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
telegram_app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()


# ──────── Telegram Handlers Registration ────────
def register_handlers(app: Application):
    # Commands
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("membership", membership_plans))
    app.add_handler(CommandHandler("cashout", cashout))
    app.add_handler(CommandHandler("referrals", referrals))
    app.add_handler(CommandHandler("profile", profile))
    app.add_handler(CommandHandler("speech", speech))
    app.add_handler(CommandHandler("quiz", quiz_command))
    app.add_handler(CommandHandler("balance", balance))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("agreement", agreement_command))
    app.add_handler(CommandHandler("grammar", grammar_command))
    app.add_handler(CommandHandler("chat", farsi_chat))
    

    # Callback buttons
    quiz_pattern = r"^(start_quiz|start_catalog|start_random|catalog_topic_.*|catalog_.*|random_.*|quiz_words_.*|quiz_sentences_.*|mode_.*|answer_.*|next_level|next_question)$"
    app.add_handler(CallbackQueryHandler(quiz_handle_callback, pattern=quiz_pattern))
    app.add_handler(CallbackQueryHandler(handle_cashout_method, pattern="^cashout_|^usdt_final_confirm$"))
    app.add_handler(CallbackQueryHandler(handle_cashout_method, pattern="^toman_"))
    app.add_handler(CallbackQueryHandler(handle_referral_buttons, pattern="^referral_"))
    app.add_handler(CallbackQueryHandler(interest_lock_callback, pattern=r"^interest_lock_"))
    app.add_handler(CallbackQueryHandler(interest_redeem_callback, pattern=r"^interest_redeem_"))
    app.add_handler(CallbackQueryHandler(handle_callback))

    # Message inputs
    photo_or_image_filter = filters.PHOTO | (filters.Document.IMAGE & ~filters.COMMAND)
    app.add_handler(MessageHandler(photo_or_image_filter, handle_photo_upload))
    app.add_handler(MessageHandler(filters.CONTACT, handle_text_input))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_input))

# ──────── FastAPI App Lifecycle ────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    # with tracer.start_as_current_span("lifespan_startup"):
    await init_db()
    logger.info("🚀 FastAPI app started successfully on Google Cloud Run")

    # await sync_voices_with_questions(question_path="catalogs/IELTS", max_files=5)

    if telegram_app.job_queue:
        register_scheduled_jobs(telegram_app)
    else:
        logger.error("❌ JobQueue is not available. Make sure PTB is installed with [job-queue].")

    register_handlers(telegram_app)

    webhook_url = os.getenv("WEBHOOK_URL")
    # logger.info(f"📂 Using DB path: {DB_PATH}")

    if webhook_url:
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                logger.info(f"🚀 Initializing Telegram application (attempt {attempt})...")
                await telegram_app.initialize()
                await safe_telegram_call(lambda: telegram_app.bot.set_webhook(webhook_url))
                logger.info(f"✅ Webhook set at {webhook_url}")
                await telegram_app.start()
                now_str = datetime.now(ZoneInfo("Asia/Tehran")).strftime("%Y-%m-%d %H:%M")
                logger.info(f"✅ Telegram bot started at ------{now_str}------")
                break

            except telegram.error.TimedOut:
                logger.warning(f"⚠️ Telegram initialization timed out (attempt {attempt}).")
            except Exception as e:
                logger.exception(f"❌ Telegram startup error (attempt {attempt}): {e}")

            if attempt < MAX_RETRIES:
                logger.info(f"⏳ Retrying in {RETRY_DELAY} seconds...")
                await asyncio.sleep(RETRY_DELAY)
            else:
                logger.critical("❌ Max retries reached. Exiting.")
                raise SystemExit("Telegram bot failed to initialize after retries.")

    yield

    logger.info("🛑 Shutting down Telegram bot...")
    try:
        if getattr(telegram_app, "running", False):
            logger.info("🧩 Stopping Telegram application before shutdown...")
            try:
                await telegram_app.stop()
                logger.info("✅ Telegram app stopped successfully.")
            except Exception as e:
                logger.warning(f"⚠️ Telegram stop() raised during shutdown: {e}")

        try:
            await telegram_app.shutdown()
            logger.info("✅ Telegram bot shutdown complete.")
        except AttributeError as e:
            # Ignore AsyncIOExecutor cleanup race conditions
            if "_pending_futures" in str(e):
                logger.warning("⚠️ Ignored benign AsyncIOExecutor shutdown error.")
            else:
                raise

    except Exception as e:
        logger.error(f"❗ Unexpected Telegram shutdown error: {e}")




# FastAPI app with lifecycle
app = FastAPI(lifespan=lifespan)


# ──────── Telegram IP Filtering Middleware ────────
if MODE == "pro":
    TELEGRAM_IPS = [
        "91.108.4.0/22",
        "149.154.160.0/20",
    ]

    ALLOWED_INTERNAL_IPS = [
        "169.254.169.0/24",  # Cloud Run / Google internal metadata IP range
        "127.0.0.1",         # local loopback
    ]

    def is_allowed_ip(ip: str) -> bool:
        try:
            client_ip = ipaddress.ip_address(ip)
            for net in TELEGRAM_IPS + ALLOWED_INTERNAL_IPS:
                if client_ip in ipaddress.ip_network(net):
                    return True
            return False
        except ValueError:
            return False

    @app.middleware("http")
    async def verify_allowed_ip(request: Request, call_next):
        client_ip = request.client.host
        if not is_allowed_ip(client_ip):
            print(f"🚫 Blocked request from {client_ip}")
            raise HTTPException(status_code=403, detail="Forbidden")
        return await call_next(request)
else:
    # In dev mode, just log the IP — don't block
    @app.middleware("http")
    async def log_incoming_ip(request: Request, call_next):
        client_ip = request.client.host
        print(f"💡 [DEV] Incoming request from {client_ip}")
        return await call_next(request)
# ────────────────────────────────────────────────

# Health check endpoint
@app.get("/")
async def health_check():
    return {"status": "Bot is running"}

# Telegram webhook endpoint
@app.post("/webhook")
async def handle_webhook(request: Request):
    try:
        data = await request.json()
        update = Update.de_json(data, telegram_app.bot)
        await safe_telegram_operation(lambda: telegram_app.process_update(update), "process_update")
        return {"status": "ok"}
    except Exception as e:
        logger.exception("❗ Failed to process incoming update")
        return {"status": "error", "detail": str(e)}

