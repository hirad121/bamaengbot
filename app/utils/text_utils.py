from telegram.helpers import escape_markdown
import unicodedata
import re
from app.db.database_helper import fetch_one

def clean(text: str) -> str:
    return escape_markdown(str(text), version=2)


def normalize_username(s: str) -> str:
    s = s.strip().lower()
    s = unicodedata.normalize("NFKC", s)
    s = re.sub(r"\s+", "", s)
    s = s.replace("\ufe0f", "")  # remove emoji variation selectors
    s = ''.join(c for c in s if unicodedata.category(c) != 'Cf')
    s = s.lstrip("@")
    return s

async def get_user_username(user_id: int) -> str:
    row = await fetch_one(
        "SELECT username FROM user_stats WHERE user_id = ?", 
        (user_id,),
    )
    db_username = row[0] if row and row[0] else ""
    return db_username.lstrip("@")


