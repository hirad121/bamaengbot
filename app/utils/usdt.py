from telegram.helpers import escape_markdown
from app.config.settings import KIMDI_PER_USDT, MODE

from decimal import Decimal


if MODE == 'pro':
    from app.config.log import logger


if MODE == 'dev':
    import logging
    logger = logging.getLogger("uvicorn")
    logger.setLevel(logging.INFO)



def format_usdt_reward_message(user_id: int, amount: float, age: int | None = None) -> str:
    # Fire level
    if amount < 0.0005:
        fires = ""
    elif amount < 0.002:
        fires = "🔥"
    elif amount < 0.009:
        fires = "🔥🔥"
    elif amount < 0.015:
        fires = "🔥🔥🔥"
    elif amount < 0.4:
        fires = "🔥🔥🔥🔥"
    else:
        fires = "🔥🔥🔥🔥🔥🔥🔥🔥🔥🔥🔥🔥"

    usdt_str = escape_markdown(f"{amount:.4f}", version=2)
    usdt_text = f"   \\+ {usdt_str}   USDT"
    kimdi_text = ""

    if age is not None and 6 <= age <= 15:
        kimdi_reward = Decimal(str(amount)) * KIMDI_PER_USDT
        kimdi_str = escape_markdown(f"{kimdi_reward:.4f}", version=2)
        kimdi_text = f"\\={' '*3}\\+{kimdi_str}{' '*3}Kimdi"

    logger.info(f"{fires} User {user_id} Rewarded {amount} USDT")
    return f"\n{fires} *Reward:\n\n {usdt_text}\n{kimdi_text}*\n\n"
