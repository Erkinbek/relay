import hashlib
import json
import re
import sqlite3
from collections.abc import Mapping

import psycopg

from telethon.tl import types

from media import describe

USER_UPSERT = """
    INSERT INTO users (bot_id, user_id, username, first_name, last_name, access_hash)
    VALUES (?, ?, ?, ?, ?, ?)
    ON CONFLICT(bot_id, user_id) DO UPDATE SET
        username = CASE WHEN ? THEN excluded.username ELSE users.username END,
        first_name = CASE WHEN ? THEN excluded.first_name ELSE users.first_name END,
        last_name = CASE WHEN ? THEN excluded.last_name ELSE users.last_name END,
        access_hash = COALESCE(excluded.access_hash, users.access_hash),
        updated_at = CURRENT_TIMESTAMP
"""

# One row per (bot, chat, message), whichever path saw it first. A later sighting
# only fills gaps; an admin send always wins, because getDifference may return the
# admin's message before the send endpoint records it.
MESSAGE_UPSERT = """
    INSERT INTO messages (bot_id, user_id, chat_id, message_id, text, received_at,
                          direction, media_type, sender, media_json, collected_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
    ON CONFLICT(bot_id, chat_id, message_id) DO UPDATE SET
        text = COALESCE(messages.text, excluded.text),
        direction = COALESCE(messages.direction, excluded.direction),
        media_type = COALESCE(messages.media_type, excluded.media_type),
        media_json = COALESCE(messages.media_json, excluded.media_json),
        sender = CASE WHEN excluded.sender = 'admin' THEN 'admin'
                      ELSE COALESCE(messages.sender, excluded.sender) END
"""


def upsert_message(conn, bot_id, user_id, message, direction, sender=None):
    if isinstance(message, types.MessageService):
        media = "service"
    else:
        media = type(message.media).__name__ if getattr(message, "media", None) else None
    details = describe(message)
    details = json.dumps(details, ensure_ascii=False, default=str) if details else None
    sender = sender or ("bot" if direction == "out" else "user")
    conn.execute(MESSAGE_UPSERT, (bot_id, user_id, user_id, str(message.id), getattr(message, "message", None) or "",
                                  message.date, direction, media, sender, details))


def upsert_private(conn, bot_id, user_id, user, access_hash, message, sender=None):
    known = user is not None
    conn.execute(USER_UPSERT, (bot_id, user_id, getattr(user, "username", None),
                               getattr(user, "first_name", None), getattr(user, "last_name", None),
                               str(access_hash) if access_hash is not None else None,
                               known, known, known))
    upsert_message(conn, bot_id, user_id, message, "out" if message.out else "in", sender)


def payload_hash(payload):
    """Identity of a raw update: the bytes start with the constructor id, so the kind is included."""
    return hashlib.sha256(payload).hexdigest()


def record_event(conn, bot_id, kind, detail=None):
    """One line of a bot's connection log (connected, flood_wait, error ...)."""
    conn.execute("INSERT INTO bot_events (bot_id, kind, detail) VALUES (?, ?, ?)", (bot_id, kind, detail))


class HybridRow(Mapping):
    """A PostgreSQL row with sqlite3.Row-style name and numeric access."""

    def __init__(self, names, values):
        self._names = tuple(names)
        self._values = tuple(values)
        self._by_name = dict(zip(self._names, self._values))

    def __getitem__(self, key):
        return self._by_name[key] if isinstance(key, str) else self._values[key]

    def __iter__(self):
        return iter(self._names)

    def __len__(self):
        return len(self._names)


def postgres_row_factory(cursor):
    # psycopg also calls the row factory for DDL and writes without RETURNING.
    if cursor.description is None:
        return tuple
    names = [column.name for column in cursor.description]
    return lambda values: HybridRow(names, values)


class PostgresConnection:
    """Small DB-API adapter keeping the existing store API on psycopg 3."""

    def __init__(self, connection):
        self._connection = connection
        self._transaction = None

    @staticmethod
    def _sql(sql):
        # The codebase uses SQLite's qmark parameters. Escape literal percent signs
        # first (notably in strftime masks), then translate the placeholders.
        sql = sql.replace("%", "%%")
        sql = re.sub(r"\?\s+IS\s+NULL", "%s::text IS NULL", sql, flags=re.IGNORECASE)
        return sql.replace("?", "%s")

    def execute(self, sql, parameters=()):
        return self._connection.execute(self._sql(sql), parameters)

    def executemany(self, sql, parameters):
        return self._connection.cursor().executemany(self._sql(sql), parameters)

    def __enter__(self):
        self._transaction = self._connection.transaction()
        self._transaction.__enter__()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        transaction, self._transaction = self._transaction, None
        return transaction.__exit__(exc_type, exc_value, traceback)

    def close(self):
        self._connection.close()


def is_postgres_dsn(path):
    return isinstance(path, str) and path.startswith(("postgresql://", "postgres://"))


def connect(path, check_same_thread=True):
    if is_postgres_dsn(path):
        conn = psycopg.connect(path, autocommit=True, row_factory=postgres_row_factory)
        return PostgresConnection(conn)
    conn = sqlite3.connect(path, check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


class Store:
    def __init__(self, path):
        self.path = path
        self.is_postgres = is_postgres_dsn(path)
        self.db = connect(path)
        if self.is_postgres:
            with self.db:
                self._initialize_postgres()
            return
        self.db.executescript("""
            PRAGMA journal_mode = WAL;
            CREATE TABLE IF NOT EXISTS history_restore (
                bot_id TEXT PRIMARY KEY, upper_id INTEGER NOT NULL, next_id INTEGER NOT NULL,
                state TEXT NOT NULL, added_users INTEGER NOT NULL DEFAULT 0,
                added_messages INTEGER NOT NULL DEFAULT 0, retry_at INTEGER NOT NULL DEFAULT 0,
                error TEXT
            );
            CREATE TABLE IF NOT EXISTS message_cursor (
                bot_id TEXT PRIMARY KEY, pts INTEGER NOT NULL, date INTEGER NOT NULL, qts INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS cursors (
                bot_id TEXT NOT NULL, scope TEXT NOT NULL, pts INTEGER NOT NULL, qts INTEGER NOT NULL,
                date INTEGER NOT NULL, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (bot_id, scope)
            );
            CREATE TABLE IF NOT EXISTS gaps (
                id INTEGER PRIMARY KEY, bot_id TEXT NOT NULL, scope TEXT NOT NULL,
                from_pts INTEGER, to_pts INTEGER, started_at TEXT DEFAULT CURRENT_TIMESTAMP,
                reason TEXT NOT NULL, recovered INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS bots (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, token_enc TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'stopped', session TEXT NOT NULL DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS users (
                bot_id TEXT NOT NULL, user_id TEXT NOT NULL, username TEXT,
                first_name TEXT, last_name TEXT, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (bot_id, user_id)
            );
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY, bot_id TEXT NOT NULL, user_id TEXT NOT NULL,
                message_id TEXT NOT NULL, text TEXT, received_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS messages_lookup ON messages(bot_id, user_id, received_at);
            CREATE INDEX IF NOT EXISTS messages_by_received_at ON messages(received_at);
            CREATE INDEX IF NOT EXISTS messages_by_bot_received_at ON messages(bot_id, received_at);
            CREATE INDEX IF NOT EXISTS messages_by_user_received_at ON messages(user_id, received_at);
            CREATE TABLE IF NOT EXISTS updates (
                id INTEGER PRIMARY KEY, bot_id TEXT NOT NULL, kind TEXT NOT NULL,
                payload BLOB NOT NULL, received_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS updates_by_bot ON updates(bot_id, id);
            CREATE TABLE IF NOT EXISTS campaigns (
                id INTEGER PRIMARY KEY, bot_id TEXT NOT NULL, text TEXT NOT NULL, audience_json TEXT NOT NULL,
                total INTEGER NOT NULL DEFAULT 0, cancelled INTEGER NOT NULL DEFAULT 0,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS outbox (
                id INTEGER PRIMARY KEY, bot_id TEXT NOT NULL, user_id TEXT NOT NULL, text TEXT NOT NULL,
                random_id INTEGER,
                campaign_id INTEGER, status TEXT NOT NULL DEFAULT 'queued', attempts INTEGER NOT NULL DEFAULT 0,
                not_before REAL NOT NULL DEFAULT 0, error TEXT, message_id INTEGER,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP, sent_at TEXT
            );
            CREATE INDEX IF NOT EXISTS outbox_queue ON outbox(bot_id, status, id);
            CREATE INDEX IF NOT EXISTS outbox_campaign ON outbox(campaign_id, status);
            CREATE TABLE IF NOT EXISTS tags (user_id TEXT NOT NULL, tag TEXT NOT NULL, PRIMARY KEY (user_id, tag));
            CREATE TABLE IF NOT EXISTS notes (user_id TEXT PRIMARY KEY, text TEXT NOT NULL, updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS conversation_state (
                bot_id TEXT NOT NULL, user_id TEXT NOT NULL, resolved_at TEXT, PRIMARY KEY (bot_id, user_id)
            );
            CREATE TABLE IF NOT EXISTS bot_events (
                id INTEGER PRIMARY KEY, bot_id TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT,
                at TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS bot_events_by_bot ON bot_events(bot_id, id);
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
        """)
        with self.db:
            self.add_column("bots", "telegram_id", "TEXT")
            self.add_column("bots", "last_error", "TEXT")
            self.add_column("users", "access_hash", "TEXT")
            self.add_column("messages", "direction", "TEXT")
            self.add_column("messages", "media_type", "TEXT")
            self.add_column("messages", "chat_id", "TEXT")
            self.add_column("messages", "sender", "TEXT")
            self.add_column("messages", "collected_at", "TEXT")
            self.add_column("messages", "media_json", "TEXT")
            self.add_column("users", "blocked_at", "TEXT")
            self.add_column("outbox", "random_id", "INTEGER")
            self.add_column("updates", "payload_json", "TEXT")
            # Update dedupe used to compare every stored payload of the bot, so each insert got
            # slower as the table grew. A hash with a unique index makes it one index lookup.
            if self.add_column("updates", "payload_hash", "TEXT"):
                self.db.create_function("sha256_hex", 1, payload_hash, deterministic=True)
                self.db.execute("UPDATE updates SET payload_hash = sha256_hex(payload)")
                self.db.execute("""
                    DELETE FROM updates WHERE id NOT IN (
                        SELECT MIN(id) FROM updates GROUP BY bot_id, payload_hash
                    )
                """)
            self.db.execute("CREATE UNIQUE INDEX IF NOT EXISTS updates_identity ON updates(bot_id, payload_hash)")
            self.db.execute("CREATE UNIQUE INDEX IF NOT EXISTS bots_telegram_id ON bots(telegram_id)")
            self.db.execute("""
                CREATE INDEX IF NOT EXISTS message_identity
                ON messages(bot_id, user_id, message_id)
            """)
            # Private chats only so far: the dialog is the user.
            self.db.execute("UPDATE messages SET chat_id = user_id WHERE chat_id IS NULL")
            self.db.execute("""
                DELETE FROM messages WHERE id NOT IN (
                    SELECT MIN(id) FROM messages GROUP BY bot_id, chat_id, message_id
                )
            """)
            self.db.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS messages_identity
                ON messages(bot_id, chat_id, message_id)
            """)
            self.db.execute("""
                INSERT OR IGNORE INTO cursors (bot_id, scope, pts, qts, date)
                SELECT bot_id, 'common', pts, qts, date FROM message_cursor
            """)

    def _initialize_postgres(self):
        schema = """
            CREATE TABLE IF NOT EXISTS history_restore (
                bot_id TEXT PRIMARY KEY, upper_id BIGINT NOT NULL, next_id BIGINT NOT NULL,
                state TEXT NOT NULL, added_users BIGINT NOT NULL DEFAULT 0,
                added_messages BIGINT NOT NULL DEFAULT 0, retry_at DOUBLE PRECISION NOT NULL DEFAULT 0,
                error TEXT
            );
            CREATE TABLE IF NOT EXISTS message_cursor (
                bot_id TEXT PRIMARY KEY, pts BIGINT NOT NULL, date BIGINT NOT NULL, qts BIGINT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS cursors (
                bot_id TEXT NOT NULL, scope TEXT NOT NULL, pts BIGINT NOT NULL, qts BIGINT NOT NULL,
                date BIGINT NOT NULL, updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (bot_id, scope)
            );
            CREATE TABLE IF NOT EXISTS gaps (
                id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, bot_id TEXT NOT NULL, scope TEXT NOT NULL,
                from_pts BIGINT, to_pts BIGINT, started_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                reason TEXT NOT NULL, recovered INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS bots (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, token_enc TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'stopped', session TEXT NOT NULL DEFAULT '',
                created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP, telegram_id TEXT, last_error TEXT
            );
            CREATE TABLE IF NOT EXISTS users (
                bot_id TEXT NOT NULL, user_id TEXT NOT NULL, username TEXT,
                first_name TEXT, last_name TEXT, updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                access_hash TEXT, blocked_at TIMESTAMPTZ,
                PRIMARY KEY (bot_id, user_id)
            );
            CREATE TABLE IF NOT EXISTS messages (
                id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, bot_id TEXT NOT NULL, user_id TEXT NOT NULL,
                message_id TEXT NOT NULL, text TEXT, received_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                direction TEXT, media_type TEXT, chat_id TEXT, sender TEXT, collected_at TIMESTAMPTZ, media_json TEXT
            );
            CREATE INDEX IF NOT EXISTS messages_lookup ON messages(bot_id, user_id, received_at);
            CREATE INDEX IF NOT EXISTS messages_by_received_at ON messages(received_at);
            CREATE INDEX IF NOT EXISTS messages_by_bot_received_at ON messages(bot_id, received_at);
            CREATE INDEX IF NOT EXISTS messages_by_user_received_at ON messages(user_id, received_at);
            CREATE TABLE IF NOT EXISTS updates (
                id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, bot_id TEXT NOT NULL, kind TEXT NOT NULL,
                payload BYTEA NOT NULL, received_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                payload_json TEXT, payload_hash TEXT
            );
            CREATE INDEX IF NOT EXISTS updates_by_bot ON updates(bot_id, id);
            CREATE TABLE IF NOT EXISTS campaigns (
                id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, bot_id TEXT NOT NULL,
                text TEXT NOT NULL, audience_json TEXT NOT NULL, total BIGINT NOT NULL DEFAULT 0,
                cancelled INTEGER NOT NULL DEFAULT 0, created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS outbox (
                id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, bot_id TEXT NOT NULL,
                user_id TEXT NOT NULL, text TEXT NOT NULL, random_id BIGINT, campaign_id BIGINT,
                status TEXT NOT NULL DEFAULT 'queued', attempts INTEGER NOT NULL DEFAULT 0,
                not_before DOUBLE PRECISION NOT NULL DEFAULT 0, error TEXT, message_id BIGINT,
                created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP, sent_at TIMESTAMPTZ
            );
            CREATE INDEX IF NOT EXISTS outbox_queue ON outbox(bot_id, status, id);
            CREATE INDEX IF NOT EXISTS outbox_campaign ON outbox(campaign_id, status);
            CREATE TABLE IF NOT EXISTS tags (user_id TEXT NOT NULL, tag TEXT NOT NULL, PRIMARY KEY (user_id, tag));
            CREATE TABLE IF NOT EXISTS notes (
                user_id TEXT PRIMARY KEY, text TEXT NOT NULL, updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS conversation_state (
                bot_id TEXT NOT NULL, user_id TEXT NOT NULL, resolved_at TIMESTAMPTZ,
                PRIMARY KEY (bot_id, user_id)
            );
            CREATE TABLE IF NOT EXISTS bot_events (
                id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, bot_id TEXT NOT NULL,
                kind TEXT NOT NULL, detail TEXT, at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS bot_events_by_bot ON bot_events(bot_id, id);
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            );
        """
        for statement in schema.split(";"):
            if statement.strip():
                self.db.execute(statement)

        # SQLite-compatible date helpers used by the reporting queries.
        for statement in (
            """CREATE OR REPLACE FUNCTION datetime(v text) RETURNS TIMESTAMPTZ
               LANGUAGE SQL STABLE AS $$ SELECT CASE WHEN v = 'now' THEN CURRENT_TIMESTAMP
                                                      ELSE v::timestamptz END $$""",
            """CREATE OR REPLACE FUNCTION datetime(v timestamptz) RETURNS TIMESTAMPTZ
               LANGUAGE SQL IMMUTABLE AS $$ SELECT v $$""",
            """CREATE OR REPLACE FUNCTION datetime(v text, modifier text) RETURNS TIMESTAMPTZ
               LANGUAGE SQL STABLE AS $$ SELECT datetime(v) + modifier::interval $$""",
            """CREATE OR REPLACE FUNCTION datetime(v timestamptz, modifier text) RETURNS TIMESTAMPTZ
               LANGUAGE SQL IMMUTABLE AS $$ SELECT v + modifier::interval $$""",
            """CREATE OR REPLACE FUNCTION julianday(v timestamptz) RETURNS NUMERIC
               LANGUAGE SQL IMMUTABLE AS $$
                   SELECT EXTRACT(EPOCH FROM v)::numeric / 86400 + 2440587.5::numeric
               $$""",
            """CREATE OR REPLACE FUNCTION strftime(fmt text, v timestamptz) RETURNS TEXT
               LANGUAGE SQL IMMUTABLE AS $$
                   SELECT to_char(v AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:00:00"Z"')
               $$""",
        ):
            self.db.execute(statement)

        for statement in (
            "ALTER TABLE bots ADD COLUMN IF NOT EXISTS telegram_id TEXT",
            "ALTER TABLE bots ADD COLUMN IF NOT EXISTS last_error TEXT",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS access_hash TEXT",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS blocked_at TIMESTAMPTZ",
            "ALTER TABLE outbox ADD COLUMN IF NOT EXISTS random_id BIGINT",
            "ALTER TABLE messages ADD COLUMN IF NOT EXISTS direction TEXT",
            "ALTER TABLE messages ADD COLUMN IF NOT EXISTS media_type TEXT",
            "ALTER TABLE messages ADD COLUMN IF NOT EXISTS chat_id TEXT",
            "ALTER TABLE messages ADD COLUMN IF NOT EXISTS sender TEXT",
            "ALTER TABLE messages ADD COLUMN IF NOT EXISTS collected_at TIMESTAMPTZ",
            "ALTER TABLE messages ADD COLUMN IF NOT EXISTS media_json TEXT",
            "ALTER TABLE updates ADD COLUMN IF NOT EXISTS payload_json TEXT",
            "ALTER TABLE updates ADD COLUMN IF NOT EXISTS payload_hash TEXT",
        ):
            self.db.execute(statement)

        # Complete in-place migrations for PostgreSQL installations created by an
        # earlier Relay build.
        rows = self.db.execute("SELECT id, payload FROM updates WHERE payload_hash IS NULL").fetchall()
        for row in rows:
            self.db.execute("UPDATE updates SET payload_hash=? WHERE id=?", (payload_hash(row["payload"]), row["id"]))
        self._ensure_postgres_identity("updates", "bot_id, payload_hash")
        self.db.execute("CREATE UNIQUE INDEX IF NOT EXISTS bots_telegram_id ON bots(telegram_id)")
        self.db.execute("""CREATE INDEX IF NOT EXISTS message_identity
                           ON messages(bot_id, user_id, message_id)""")
        self.db.execute("UPDATE messages SET chat_id = user_id WHERE chat_id IS NULL")
        self._ensure_postgres_identity("messages", "bot_id, chat_id, message_id")
        self.db.execute("""INSERT INTO cursors (bot_id, scope, pts, qts, date)
                           SELECT bot_id, 'common', pts, qts, date FROM message_cursor
                           ON CONFLICT DO NOTHING""")

    def _ensure_postgres_identity(self, table, keys):
        # Only legacy tables need deduplication. A large NOT IN subquery can
        # rescan the entire result per message while startup holds table locks.
        index = f"{table}_identity"
        if self.db.execute("SELECT to_regclass(?) IS NOT NULL", (index,)).fetchone()[0]:
            return
        self.db.execute(f"""
            DELETE FROM {table} AS target USING (
                SELECT id, row_number() OVER (PARTITION BY {keys} ORDER BY id) AS position
                FROM {table}
            ) AS ranked
            WHERE target.id = ranked.id AND ranked.position > 1
        """)
        self.db.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS {index} ON {table}({keys})")

    def add_column(self, table, name, definition):
        columns = self.db.execute(f"PRAGMA table_info({table})")
        if all(row["name"] != name for row in columns):
            self.db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
            return True
        return False

    def open_writer(self):
        return connect(self.path, check_same_thread=False)

    def write(self, sql, *values):
        with self.db:
            self.db.execute(sql, values)

    def one(self, sql, *values):
        return self.db.execute(sql, values).fetchone()

    def all(self, sql, *values):
        return [dict(row) for row in self.db.execute(sql, values)]

    def status(self, bot_id, status, error=None):
        self.write("UPDATE bots SET status=?, last_error=? WHERE id=?", status, error, bot_id)

    def message(self, bot_id, user_id, message, direction, sender=None):
        upsert_message(self.db, bot_id, user_id, message, direction, sender)

    def private_message(self, bot_id, user_id, user, access_hash, message):
        upsert_private(self.db, bot_id, user_id, user, access_hash, message)
