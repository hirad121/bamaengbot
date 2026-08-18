from app.config.settings import DB_TYPE, DB_PATH, DB_DSN
from datetime import datetime, date

if DB_TYPE == "sqlite":
    import aiosqlite
elif DB_TYPE == "postgres":
    import asyncpg


class Database:
    def __init__(self):
        self.pool = None

    async def connect(self):
        if self.pool:
            return self.pool  # already connected

        if DB_TYPE == "sqlite":
            # Single connection is enough for SQLite
            self.pool = await aiosqlite.connect(DB_PATH)
            self.pool.row_factory = aiosqlite.Row
        elif DB_TYPE == "postgres":
            # Use a connection pool for Postgres
            self.pool = await asyncpg.create_pool(
                dsn=DB_DSN,
                min_size=1,
                max_size=10
            )
        else:
            raise ValueError(f"Unsupported DB_TYPE: {DB_TYPE}")

        return self.pool

    async def close(self):
        if self.pool:
            await self.pool.close()
            self.pool = None

        


# Singleton-ish instance
db = Database()


# ---------------- HELPER FUNCTIONS ---------------- #


def adapt_params(params: tuple) -> tuple:
    """
    Normalize parameters for DB differences:
    - Convert 0/1 → False/True for Postgres booleans
    - Keep datetime as datetime for Postgres
    - Convert datetime → str for SQLite
    """
    new_params = []
    for p in params:
        if DB_TYPE == "postgres":
            # Normalize ints used as booleans
            if isinstance(p, int) and p in (0, 1):
                new_params.append(bool(p))
            else:
                new_params.append(p)
        else:  # sqlite
            # SQLite doesn't know datetime, store as str
            if isinstance(p, (datetime, date)):
                new_params.append(p.strftime("%Y-%m-%d %H:%M"))
            else:
                new_params.append(p)
    return tuple(new_params)



def adapt_query_params(query: str, params: tuple = ()):
    """
    Convert SQLite-style '?' placeholders to Postgres-style $1, $2, etc.
    Also normalizes parameters.
    Only runs when DB_TYPE == 'postgres'.
    """
    if DB_TYPE == "postgres":
        new_query = ""
        counter = 1
        for ch in query:
            if ch == "?":
                new_query += f"${counter}"
                counter += 1
            else:
                new_query += ch
        return new_query, adapt_params(params)
    else:
        return query, params



async def fetch_one(query: str, params: tuple = ()):
    """Return a single row or None."""
    pool = await db.connect()
    query, params = adapt_query_params(query, params)

    if DB_TYPE == "sqlite":
        async with pool.execute(query, params) as cursor:
            row = await cursor.fetchone()
        return row
    else:  # postgres
        async with pool.acquire() as conn:
            return await conn.fetchrow(query, *params)


async def fetch_all(query: str, params: tuple = ()):
    """Return all rows."""
    pool = await db.connect()
    query, params = adapt_query_params(query, params)

    if DB_TYPE == "sqlite":
        async with pool.execute(query, params) as cursor:
            rows = await cursor.fetchall()
        return rows
    else:
        async with pool.acquire() as conn:
            return await conn.fetch(query, *params)


async def fetch_val(query: str, params: tuple = ()):
    """Return a single scalar value, e.g. COUNT(*)."""
    pool = await db.connect()
    query, params = adapt_query_params(query, params)

    if DB_TYPE == "sqlite":
        async with pool.execute(query, params) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else None
    else:
        async with pool.acquire() as conn:
            return await conn.fetchval(query, *params)


async def execute(query: str, params: tuple = ()):
    """Execute INSERT/UPDATE/DELETE. Commits if SQLite."""
    pool = await db.connect()
    query, params = adapt_query_params(query, params)

    if DB_TYPE == "sqlite":
        await pool.execute(query, params)
        await pool.commit()
    else:
        async with pool.acquire() as conn:
            await conn.execute(query, *params)


async def ensure_schema(conn: asyncpg.Connection, schema_sql_path: str):
    """Ensure required tables exist before the app runs."""
    known_table = "app_limits"
    result = await conn.fetchval("""
        SELECT to_regclass($1);
    """, known_table)

    if result is None:
        print(f"⚙️  Table '{known_table}' not found — applying schema...")
        with open(schema_sql_path, "r", encoding="utf-8") as f:
            schema_sql = f.read()
        await conn.execute(schema_sql)
        print("✅ Schema created successfully.")
    else:
        print("📦 Schema already exists — skipping creation.")

