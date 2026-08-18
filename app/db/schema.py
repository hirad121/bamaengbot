# db/schema.py
import asyncio
import pathlib
import random
import asyncpg
import traceback
from app.config.settings import MODE, DB_TYPE, DB_DSN


if MODE == 'pro':
    from app.config.log import logger

if MODE == 'dev':
    import logging
    logger = logging.getLogger("uvicorn")
    logger.setLevel(logging.INFO)

BASE_DIR = pathlib.Path(__file__).parent

# ___________________________DEVELOPMENT__________________________

if MODE == 'dev':

    async def init_db():
        if DB_TYPE == "postgres":

            max_retries = 10
            delay = 3  # seconds

            for attempt in range(1, max_retries + 1):
                try:
                    logger.info(f"🔌 Connecting to PostgreSQL (attempt {attempt})...")
                    conn = await asyncpg.connect(dsn=DB_DSN)
                    logger.info("✅ Connected to PostgreSQL successfully!")

                    # Load and apply schema
                    schema_path = BASE_DIR / "schema_postgres.sql"
                    index_path = BASE_DIR / "index_postgres.sql"

                    async with conn.transaction():
                        with open(schema_path, "r", encoding="utf-8") as f:
                            schema_sql = f.read()
                        await conn.execute(schema_sql)

                        with open(index_path, "r", encoding="utf-8") as f:
                            index_sql = f.read()
                        await conn.execute(index_sql)

                        # Insert default app_limits row
                        await conn.execute("""
                            INSERT INTO app_limits (id, usdt_to_tooman, max_members, max_users)
                            VALUES (1, 120000, 3, 3)
                            ON CONFLICT (id) DO NOTHING;
                        """)

                    await conn.close()
                    logger.info("🗄️ Database schema and indexes applied successfully.")
                    break

                except Exception as e:
                    logger.warning(f"⚠️ Database not ready (attempt {attempt}/{max_retries}): {e}")
                    if attempt == max_retries:
                        logger.error("❌ Failed to connect to PostgreSQL after multiple attempts.")
                        raise
                    await asyncio.sleep(delay)

        else:
            raise ValueError(f"Unsupported DB_TYPE: {DB_TYPE}")


# ___________________________PRODUCTION___________________________

if MODE == 'pro':

    async def init_db():
        if DB_TYPE == "postgres":
            conn = None
            max_retries = 10
            base_delay = 2  # seconds

            for attempt in range(1, max_retries + 1):
                try:
                    print(f"🔌 Connecting to Cloud SQL (attempt {attempt}/{max_retries}) DSN: {DB_DSN}")
                    conn = await asyncpg.connect(dsn=DB_DSN)
                    print("✅ Connected to Cloud SQL")

                    # ── Check for known table ──
                    known_table = "app_limits"
                    table_exists = await conn.fetchval("SELECT to_regclass($1);", known_table)

                    async with conn.transaction():
                        # ── Apply schema if missing ──
                        if not table_exists:
                            print(f"⚙️  '{known_table}' table not found — applying schema...")
                            schema_path = BASE_DIR / "schema_postgres.sql"
                            if schema_path.is_file():
                                schema_sql = schema_path.read_text(encoding="utf-8").strip()
                                if schema_sql:
                                    await conn.execute(schema_sql)
                                    print("📦 Schema created successfully.")
                                else:
                                    print("⚠️ Schema file is empty — skipping creation.")
                            else:
                                print("⚠️ Schema file not found — skipping creation.")
                        else:
                            print("📦 Schema already exists — skipping creation.")

                        # ── Apply indexes (safe if already exist) ──
                        index_path = BASE_DIR / "index_postgres.sql"
                        if index_path.is_file():
                            index_sql = index_path.read_text(encoding="utf-8").strip()
                            if index_sql:
                                await conn.execute(index_sql)
                                print("📈 Indexes ensured.")
                            else:
                                print("⚠️ Index file is empty — skipping index setup.")
                        else:
                            print("⚠️ Index file not found — skipping index setup.")

                        # ── Ensure default configuration row ──
                        await conn.execute("""
                            INSERT INTO app_limits (id, usdt_to_tooman, max_members, max_users)
                            VALUES (1, 120000, 3, 6)
                            ON CONFLICT (id) DO NOTHING;
                        """)
                        print("✅ Default data ensured in app_limits table.")

                    print("🗄️ Database initialization completed successfully.")
                    break  # ✅ success → exit retry loop

                except Exception as e:
                    print(f"⚠️ Database init attempt {attempt} failed:", e)
                    traceback.print_exc()

                    if attempt == max_retries:
                        print("❌ Database initialization failed after maximum retries.")
                        raise

                    # Exponential backoff with jitter (max 15s)
                    delay = min(base_delay * (2 ** (attempt - 1)) + random.uniform(0, 0.5), 15)
                    print(f"⏳ Retrying in {delay:.1f}s...")
                    await asyncio.sleep(delay)

                finally:
                    if conn:
                        try:
                            await conn.close()
                        except Exception:
                            pass

            print("🔒 Connection closed after initialization.")

        else:
            raise ValueError(f"Unsupported DB_TYPE: {DB_TYPE}")
