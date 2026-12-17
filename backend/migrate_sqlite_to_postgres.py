"""Copy an existing Relay SQLite database into an empty PostgreSQL database."""
import argparse
import hashlib
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from psycopg import sql

from store import Store

TABLES = (
    "bots", "users", "messages", "updates", "campaigns", "outbox", "tags", "notes",
    "conversation_state", "bot_events", "settings", "history_restore", "message_cursor",
    "cursors", "gaps",
)
IDENTITY_TABLES = ("gaps", "messages", "updates", "campaigns", "outbox", "bot_events")
TIMESTAMP_COLUMNS = {
    "created_at", "updated_at", "received_at", "started_at", "collected_at", "blocked_at",
    "sent_at", "resolved_at", "at",
}


def normalize_value(column, value):
    if column not in TIMESTAMP_COLUMNS or not isinstance(value, str) or not value:
        return value
    try:
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value


def assert_target_empty(database_url):
    """Refuse populated target tables before Store initialization can migrate them."""
    with psycopg.connect(database_url) as connection:
        existing = connection.execute("""
            SELECT table_schema, table_name
            FROM information_schema.tables
            WHERE table_schema = ANY(current_schemas(false))
              AND table_name = ANY(%s)
        """, (list(TABLES),)).fetchall()
        for schema, table in existing:
            count = connection.execute(
                sql.SQL("SELECT COUNT(*) FROM {}.{}").format(sql.Identifier(schema), sql.Identifier(table))
            ).fetchone()[0]
            if count:
                raise RuntimeError(f"PostgreSQL'dagi {table} jadvali bo'sh emas; migratsiya bekor qilindi.")


def migrate(source_path, database_url):
    source_path = Path(source_path)
    if not source_path.is_file():
        raise FileNotFoundError(f"SQLite bazasi topilmadi: {source_path}")

    source = sqlite3.connect(source_path)
    source.row_factory = sqlite3.Row
    target = None
    try:
        assert_target_empty(database_url)
        target = Store(database_url)
        for table in TABLES:
            existing = target.one(f"SELECT COUNT(*) AS n FROM {table}")["n"]
            if existing:
                raise RuntimeError(f"PostgreSQL'dagi {table} jadvali bo'sh emas; migratsiya bekor qilindi.")

        counts = {}
        with target.db:
            for table in TABLES:
                try:
                    columns = [row["name"] for row in source.execute(f"PRAGMA table_info({table})")]
                except sqlite3.OperationalError:
                    continue
                if not columns:
                    continue
                rows = source.execute(f"SELECT * FROM {table} ORDER BY id" if "id" in columns
                                      else f"SELECT * FROM {table}").fetchall()
                if not rows:
                    counts[table] = 0
                    continue
                records = []
                seen = set()
                if table == "messages" and "chat_id" not in columns:
                    columns.append("chat_id")
                if table == "updates" and "payload_hash" not in columns:
                    columns.append("payload_hash")
                for row in rows:
                    record = {column: row[column] for column in row.keys() if column in columns}
                    if table == "messages":
                        record["chat_id"] = record.get("chat_id") or record["user_id"]
                        identity = (record["bot_id"], record["chat_id"], record["message_id"])
                    elif table == "updates":
                        record["payload_hash"] = record.get("payload_hash") or hashlib.sha256(record["payload"]).hexdigest()
                        identity = (record["bot_id"], record["payload_hash"])
                    else:
                        identity = None
                    if identity is not None and identity in seen:
                        continue
                    if identity is not None:
                        seen.add(identity)
                    records.append(record)
                quoted_columns = ", ".join(f'"{column}"' for column in columns)
                placeholders = ", ".join(["?"] * len(columns))
                conflict = " ON CONFLICT DO NOTHING" if table == "cursors" else ""
                sql = f"INSERT INTO {table} ({quoted_columns}) VALUES ({placeholders}){conflict}"
                values = [tuple(normalize_value(column, record.get(column)) for column in columns)
                          for record in records]
                target.db.executemany(sql, values)
                counts[table] = len(records)

            target.db.execute("""INSERT INTO cursors (bot_id, scope, pts, qts, date)
                                  SELECT bot_id, 'common', pts, qts, date FROM message_cursor
                                  ON CONFLICT DO NOTHING""")
            for table in IDENTITY_TABLES:
                target.db.execute(
                    f"""SELECT setval(pg_get_serial_sequence('{table}', 'id'),
                               GREATEST(COALESCE(MAX(id), 1), 1), COUNT(*) > 0) FROM {table}"""
                )
        return counts
    finally:
        source.close()
        if target is not None:
            target.db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sqlite_file", help="SQLite fayl, masalan backend/data.sqlite")
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL"),
                        help="PostgreSQL URL (default: DATABASE_URL muhit o'zgaruvchisi)")
    args = parser.parse_args()
    if not args.database_url:
        parser.error("DATABASE_URL yoki --database-url berilishi kerak")
    result = migrate(args.sqlite_file, args.database_url)
    print("Migratsiya tugadi:")
    for table, count in result.items():
        print(f"  {table}: {count} qator")
