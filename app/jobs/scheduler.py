
import random
import pytz

from datetime import time

from telegram.ext import Application

# from app.jobs.upload_to_Blob import upload_latest_report_to_blob, upload_database_to_blob
from app.jobs.notifier import (
    reset_usdt_limit_notifications, reset_max_users_message_counts,
    reset_request_counts, notify_new_waitlist_users, reset_today_usdt_amount,
    decrement_extra_requests, decrement_interest_days
)

from app.jobs.reset_inactive_users import reset_inactive_users
from app.handlers.membership import decrement_membership_expiry
# from app.jobs.generate_report import generate_excel_report



# ──────── Scheduled Jobs Registration ────────
def register_scheduled_jobs(app: Application):
    tz = pytz.timezone("Asia/Tehran")
    app.job_queue.scheduler.configure(timezone=tz)

    random_hour = random.randint(18, 21)
    random_minute = random.randint(0, 59)

    app.job_queue.run_daily(
        notify_new_waitlist_users,
        time=time(random_hour, random_minute),
        name="notify_new_waitlist_users"
    )

    app.job_queue.run_daily(
        decrement_membership_expiry,
        time=time(6, 3), # Set this to 6am
        name="decrement_membership_expiry"
    )

    app.job_queue.run_daily(
        reset_usdt_limit_notifications,
        time=time(0, 6),
        name="reset_usdt_limit_notifications"
    )

    app.job_queue.run_daily(
        decrement_extra_requests,
        time=time(0, 9),  
        name="decrement_extra_requests"
    )

    app.job_queue.run_daily(
        reset_max_users_message_counts,
        time=time(0, 12),
        name="reset_max_users_message_counts"
    )

    app.job_queue.run_daily(
        reset_request_counts,
        time=time(0, 15),
        name="reset_request_counts"
    )

    app.job_queue.run_daily(
        decrement_interest_days, 
        time=time(0, 18), 
        name="decrement_interest_days"
    )

    app.job_queue.run_daily(
        reset_today_usdt_amount,
        time=time(4, 39),
        name="reset_today_usdt_amount"
    )

    app.job_queue.run_daily(
        reset_inactive_users,
        time=time(4, 57),  # right after Excel upload
        name="reset_inactive_users"
    )
