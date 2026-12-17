"""Manually started historical import, independent of the live update cursor."""
import asyncio
import logging
import time

import psycopg
from telethon import errors, functions, types

from message_sync import save_private

log = logging.getLogger(__name__)


def status(store, bot_id):
    return store.one("SELECT * FROM history_restore WHERE bot_id=?", bot_id)


def begin(store, bot_id):
    row = status(store, bot_id)
    if row is None:
        upper = store.one("""
            SELECT MAX(CAST(message_id AS BIGINT)) AS upper FROM messages WHERE bot_id=?
        """, bot_id)["upper"]
        if not upper:
            raise ValueError("Avval botga bitta shaxsiy xabar yuboring. Tiklash uchun xabar ID’si kerak.")
        store.write("""
            INSERT INTO history_restore(bot_id, upper_id, next_id, state) VALUES (?, ?, ?, 'running')
        """, bot_id, upper, upper)
    elif row["state"] in ("paused", "error"):
        store.write("UPDATE history_restore SET state='running', error=NULL WHERE bot_id=?", bot_id)
    return status(store, bot_id)


def pause(store, bot_id):
    row = status(store, bot_id)
    if row is None or row["state"] not in ("running", "paused"):
        raise ValueError("Faqat davom etayotgan tiklashni pauzaga qo‘yish mumkin.")
    store.write("UPDATE history_restore SET state='paused' WHERE bot_id=? AND state='running'", bot_id)
    return status(store, bot_id)


def save_batch(conn, bot_id, high, low, result):
    # Claim the checkpoint before saving any rows. This update locks the job
    # until the writer commits the messages and counters in the same transaction.
    claimed = conn.execute("""
        UPDATE history_restore SET next_id=?, state=?, retry_at=0
        WHERE bot_id=? AND state='running' AND next_id=?
    """, (low - 1, "complete" if low == 1 else "running", bot_id, high))
    if not claimed.rowcount:
        return

    messages = {
        (str(m.peer_id.user_id), str(m.id)): m for m in result.messages
        if isinstance(m, (types.Message, types.MessageService)) and isinstance(m.peer_id, types.PeerUser)
    }
    if not messages:
        return

    # At most 200 keys, fetched together instead of two SELECTs per message.
    pairs = ",".join("(?, ?)" for _ in messages)
    existing = conn.execute(f"""
        WITH batch(chat_id, message_id) AS (VALUES {pairs})
        SELECT m.chat_id, m.message_id FROM batch AS b
        JOIN messages AS m ON m.bot_id=? AND m.chat_id=b.chat_id AND m.message_id=b.message_id
    """, (*[part for key in messages for part in key], bot_id))
    for row in existing:
        messages.pop((row["chat_id"], row["message_id"]))
    if not messages:
        return

    users = {uid for uid, _ in messages}
    marks = ",".join("?" for _ in users)
    known = conn.execute(f"SELECT user_id FROM users WHERE bot_id=? AND user_id IN ({marks})",
                         (bot_id, *users))
    users.difference_update(row["user_id"] for row in known)
    contacts = {user.id: user for user in result.users}
    for message in messages.values():
        save_private(conn, bot_id, message, contacts.get(message.peer_id.user_id))
    conn.execute("""
        UPDATE history_restore SET added_users=added_users+?, added_messages=added_messages+?
        WHERE bot_id=?
    """, (len(users), len(messages), bot_id))


async def restore(client, store, bot_id, writer, sleep=asyncio.sleep):
    """Advance only after a complete batch and its contacts are committed."""
    while True:
        row = await asyncio.to_thread(status, store, bot_id)
        if not row or row["state"] != "running":
            await sleep(2)
            continue
        remaining_wait = row["retry_at"] - time.time()
        if remaining_wait > 0:
            await sleep(remaining_wait)
            continue
        high = row["next_id"]
        low = max(1, high - 199)
        try:
            result = await client(functions.messages.GetMessagesRequest(
                [types.InputMessageID(i) for i in range(low, high + 1)]
            ))
            await writer.submit(lambda conn: save_batch(conn, bot_id, high, low, result))
        except errors.FloodWaitError as exc:
            await asyncio.to_thread(store.write, "UPDATE history_restore SET retry_at=? WHERE bot_id=? AND next_id=?",
                                    int(time.time()) + exc.seconds + 1, bot_id, high)
        except (psycopg.OperationalError, psycopg.InterfaceError):
            # The supervisor will reopen the job at its committed checkpoint.
            raise
        except Exception as exc:
            log.warning("History restore paused for %s (%s)", bot_id, type(exc).__name__)
            await asyncio.to_thread(store.write, """
                UPDATE history_restore SET state='error', error=?
                WHERE bot_id=? AND state='running' AND next_id=?
            """, type(exc).__name__, bot_id, high)
        await sleep(1)
