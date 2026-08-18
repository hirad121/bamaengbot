from app.config.settings import MODE
import logging
import sys

# ______________ DEVELOPMENT ______________
if MODE == 'dev':
    logger = logging.getLogger("uvicorn")
    logger.setLevel(logging.INFO)

    # Log to console (visible in local dev terminal)
    handler = logging.StreamHandler(sys.stdout)
    formatter = logging.Formatter("[%(asctime)s] [%(levelname)s] %(message)s")
    handler.setFormatter(formatter)
    logger.addHandler(handler)


# ______________ PRODUCTION ______________

if MODE == 'pro':
    # Cloud Run automatically captures stdout/stderr logs → Cloud Logging
    logger = logging.getLogger("gcp-logger")
    logger.setLevel(logging.INFO)

    handler = logging.StreamHandler(sys.stdout)
    formatter = logging.Formatter(
        '{"severity": "%(levelname)s", "message": "%(message)s"}'
    )
    handler.setFormatter(formatter)
    logger.addHandler(handler)

    # Stub to avoid ImportError in other modules
    def log_user_event(event_name: str, **kwargs):
        logger.info(f"[UserEvent] {event_name} | Data: {kwargs}")
