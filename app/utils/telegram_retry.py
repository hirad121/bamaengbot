import asyncio
from app.config.settings import MODE
from telegram.error import RetryAfter, TimedOut, NetworkError, TelegramError


if MODE == 'pro':
    from app.config.log import logger

if MODE == 'dev':
    import logging
    logger = logging.getLogger("uvicorn")
    logger.setLevel(logging.INFO)


async def safe_telegram_call(call_func, retries=2, delay=2):
    for attempt in range(retries):
        try:
            return await call_func()
        except RetryAfter as e:
            wait_time = e.retry_after or delay
            logger.warning(f"⏳ RetryAfter: sleeping {wait_time} seconds")
            await asyncio.sleep(wait_time)

        except (TimedOut, NetworkError) as e:
            wait_time = min(delay * (3 ** attempt), 10)
            logger.warning(f"⚠️ Network/Timeout on attempt {attempt + 1}: {e} - retrying in {wait_time} seconds")
            await asyncio.sleep(wait_time)

        except TelegramError as e:
            logger.error(f"❌ TelegramError: {e} - not retrying further")
            break

        except Exception as e:
            logger.exception(f"❌ Unexpected exception during Telegram call: {e}")
            break

#___________________________________________________________________________________________

async def safe_telegram_operation(coro_func, description="operation"):
    try:
        return await coro_func()
    except Exception as e:
        logger.exception(f"❗ Failed during Telegram {description}: {e}")
        return None

#___________________________________________________________________________________________

async def safe_telegram_fetch(fetch_func, retries=2, delay=2):
    for attempt in range(retries):
        try:
            return await fetch_func()
        except RetryAfter as e:
            wait_time = e.retry_after or delay
            logger.warning(f"⏳ RetryAfter: sleeping {wait_time} seconds")
            await asyncio.sleep(wait_time)

        except (TimedOut, NetworkError) as e:
            wait_time = min(delay * (3 ** attempt), 10)
            logger.warning(f"⚠️ Network/Timeout on attempt {attempt + 1}: {e} - retrying in {wait_time} seconds")
            await asyncio.sleep(wait_time)

        except TelegramError as e:
            logger.error(f"❌ TelegramError: {e} - not retrying further")
            break

        except Exception as e:
            logger.exception(f"❌ Unexpected exception during Telegram fetch: {e}")
            break
    logger.error("❗ Failed to fetch data after retries.")
    return None

#___________________________________________________________________________________________