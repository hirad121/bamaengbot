from dotenv import load_dotenv
from pathlib import Path
from decimal import Decimal
import os


# Import Google Cloud Secret Manager client
from google.cloud import secretmanager


# Local .env support (for dev)
load_dotenv()

# ──────── MODE SETUP ────────
MODE = os.getenv("MODE", "dev")  # "dev" or "pro"
DB_TYPE = os.getenv("DB_TYPE", "postgres")


# ──────── Key Vault Setup ────────
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
KEYVAULT_NAME = os.getenv("KEYVAULT_NAME")  # Set this via App Settings in Azure
OPENAI_API_KEY=os.getenv("OPENAI_API_KEY")
DB_DSN = os.getenv("DB_DSN")
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY")
WEBHOOK_URL = os.getenv("WEBHOOK_URL")
DB_PATH = os.getenv("DB_PATH", "./data/database.db")
BUCKET_NAME=os.getenv("BUCKET_NAME", "bama-telegrambot-prod-receipts")


# ──────── Google Cloud Secret Manager Fallback (optional) ────────
# If secrets not found in env (local dev or direct access)
try:
    if not TELEGRAM_BOT_TOKEN or not DB_DSN:
        client = secretmanager.SecretManagerServiceClient()
        project_id = os.getenv("PROJECT_ID")  # set in Cloud Run or .env
        if project_id:
            def access_secret(secret_id: str) -> str:
                name = f"projects/{project_id}/secrets/{secret_id}/versions/latest"
                response = client.access_secret_version(request={"name": name})
                return response.payload.data.decode("UTF-8").strip()

            # Read secrets one by one if needed
            TELEGRAM_BOT_TOKEN = (TELEGRAM_BOT_TOKEN or access_secret("TELEGRAM_BOT_TOKEN")).strip()
            OPENAI_API_KEY = (OPENAI_API_KEY or access_secret("OPENAI_API_KEY")).strip()
            WEBHOOK_URL = (WEBHOOK_URL or access_secret("WEBHOOK_URL")).strip()
            DB_DSN = (DB_DSN or access_secret("DB_DSN")).strip()
            ELEVENLABS_API_KEY = (ELEVENLABS_API_KEY or access_secret("ELEVENLABS_API_KEY")).strip()

except Exception as e:
    print(f"⚠️ Secret Manager fallback failed: {e}")


# ──────── Info (Optional for Logging) ────────
print(f"✅ Loaded settings in {MODE.upper()} mode | DB={DB_TYPE} | Secrets Loaded={'yes' if TELEGRAM_BOT_TOKEN else 'no'}")



# ──────── Static Paths and Config ────────

BASE_DIR = Path(__file__).resolve().parent.parent.parent
QUESTIONS_DIR = Path(os.getenv("QUESTIONS_DIR", str(BASE_DIR / "questions"))).resolve()
VOICES_DIR = Path(os.getenv("VOICES_DIR", str(BASE_DIR / "voices"))).resolve()
REPORT_DIR = BASE_DIR / "app/report"


# Request limits
NONE_MEMBER_LIMIT = 30
GOLD_MEMBER_LIMIT = 100
DIAMOND_MEMBER_LIMIT = 200

MAX_RETRIES = 3
RETRY_DELAY = 10

KIMDI_PER_USDT = Decimal("3.0")
REFERRAL_REWARD = Decimal("0.3")
USDT_LEVEL = Decimal("0.006")
USDT_COMPLETED_WORD = Decimal("0.003")
USDT_CORRECT_SENTENCE = Decimal("0.001")
USDT_CORRECT_GRAMMAR = Decimal("0.001")
USDT_COMPLETED_EN_3 = Decimal("0.007")
MAX_FREE_USDT = Decimal("0.2")  # Cap for non-members

REFERRAL_STEP = Decimal("1.0")
REFERRAL_USDT_EARNED_REWARD = Decimal("0.01")

