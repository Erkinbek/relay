"""Manually started historical import, independent of the live update cursor."""
import asyncio
import logging
import time

from telethon import errors, functions, types

from message_sync import save_private

log = logging.getLogger(__name__)


def status(store, bot_id):
    return store.one("SELECT * FROM history_restore WHERE bot_id=?", bot_id)


def begin(store, bot_id):
    row = status(store, bot_id)
    if row is None:
        upper = store.one("""
            SELECT MAX(CAST(message_id AS INTEGER)) AS upper FROM messages WHERE bot_id=?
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
    store.write("UPDATE history_restore SET state='paused' WHERE bot_id=?", bot_id)
    return status(store, bot_id)


async def restore(client, store, bot_id, writer, sleep=asyncio.sleep):
    """Advance only after a complete batch and its contacts are committed."""
    while True:
        row = status(store, bot_id)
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
            # A pause can arrive while the RPC is in flight. Keep the full batch
            # pending so the saved cursor stays fixed until the user resumes.
            if status(store, bot_id)["state"] != "running":
                continue
            contacts = {user.id: user for user in result.users}

            def op(conn, messages=result.messages, low=low):
                added_users = added_messages = 0
                for message in messages:
                    if not isinstance(message, (types.Message, types.MessageService)) or not isinstance(message.peer_id, types.PeerUser):
                        continue
                    uid = str(message.peer_id.user_id)
                    if conn.execute("SELECT 1 FROM messages WHERE bot_id=? AND chat_id=? AND message_id=?",
                                    (bot_id, uid, str(message.id))).fetchone():
                        continue
                    if not conn.execute("SELECT 1 FROM users WHERE bot_id=? AND user_id=?",
                                        (bot_id, uid)).fetchone():
                        added_users += 1
                    save_private(conn, bot_id, message, contacts.get(message.peer_id.user_id))
                    added_messages += 1
                # A pause that landed while this batch was in flight keeps the cursor
                # where it was; the saved messages are skipped as duplicates on resume.
                conn.execute("""
                    UPDATE history_restore SET next_id=?, state=?, retry_at=0,
                        added_users=added_users+?, added_messages=added_messages+?
                    WHERE bot_id=? AND state='running'
                """, (low - 1, "complete" if low == 1 else "running", added_users, added_messages, bot_id))

            await writer.submit(op)
        except errors.FloodWaitError as exc:
            store.write("UPDATE history_restore SET retry_at=? WHERE bot_id=?",
                        int(time.time()) + exc.seconds + 1, bot_id)
        except Exception as exc:
            log.warning("History restore paused for %s (%s)", bot_id, type(exc).__name__)
            store.write("UPDATE history_restore SET state='error', error=? WHERE bot_id=? AND state='running'",
                        type(exc).__name__, bot_id)
        await sleep(1)
