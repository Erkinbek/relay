import asyncio
import sqlite3

import pytest
from telethon.tl import types

from history_restore import begin, pause, restore, save_batch, status
from tests.tl import FakeClient, msg


async def test_restore_batch_goes_through_writer(store, writer):
    store.write("INSERT INTO history_restore(bot_id, upper_id, next_id, state) VALUES ('b', 3, 3, 'running')")
    batch = types.messages.Messages(messages=[msg(3, 7, "a"), msg(2, 7, "b", out=True)],
                                    topics=[], chats=[], users=[])

    async def stop(_seconds):
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await restore(FakeClient([batch]), store, "b", writer, sleep=stop)
    row = store.one("SELECT state, next_id, added_messages FROM history_restore")
    assert (row["state"], row["next_id"], row["added_messages"]) == ("complete", 0, 2)


async def test_pause_before_queued_write_preserves_rows_and_counts(store, writer):
    store.write("INSERT INTO history_restore(bot_id, upper_id, next_id, state) VALUES ('b', 3, 3, 'running')")
    batch = types.messages.Messages(messages=[msg(3, 7), msg(2, 7), msg(1, 8)], topics=[], chats=[], users=[])

    class PausingWriter:
        def submit(self, op):
            pause(store, "b")
            return writer.submit(op)

    async def stop(_seconds):
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await restore(FakeClient([batch]), store, "b", PausingWriter(), sleep=stop)
    row = status(store, "b")
    assert (row["state"], row["next_id"], row["added_messages"]) == ("paused", 3, 0)
    assert store.one("SELECT COUNT(*) AS n FROM messages")["n"] == 0

    begin(store, "b")
    with pytest.raises(asyncio.CancelledError):
        await restore(FakeClient([batch]), store, "b", writer, sleep=stop)
    row = status(store, "b")
    assert (row["state"], row["next_id"], row["added_messages"], row["added_users"]) == ("complete", 0, 3, 2)


async def test_batch_matches_composite_ids_and_rejects_stale_checkpoint(store, writer):
    store.write("INSERT INTO history_restore(bot_id, upper_id, next_id, state) VALUES ('b', 201, 201, 'running')")
    store.write("INSERT INTO users(bot_id,user_id) VALUES ('b','7')")
    store.write("INSERT INTO messages(bot_id,user_id,chat_id,message_id) VALUES ('b','7','7','3')")
    batch = types.messages.Messages(messages=[msg(3, 7), msg(3, 8), msg(2, 7), msg(2, 7)],
                                    topics=[], chats=[], users=[])
    await writer.submit(lambda c: save_batch(c, "b", 201, 2, batch))
    row = status(store, "b")
    assert (row["next_id"], row["added_messages"], row["added_users"]) == (1, 2, 1)
    batch.messages = [msg(4, 9)]
    await writer.submit(lambda c: save_batch(c, "b", 201, 2, batch))
    assert store.one("SELECT COUNT(*) AS n FROM messages")["n"] == 3
    assert status(store, "b")["added_messages"] == 2


async def test_failure_rolls_back_the_checkpoint_and_partial_rows(store, writer):
    store.write("INSERT INTO history_restore(bot_id, upper_id, next_id, state) VALUES ('b', 2, 2, 'running')")
    batch = types.messages.Messages(messages=[msg(2, 7), msg(1, 8)], topics=[], chats=[], users=[])

    store.write("""
        CREATE TRIGGER interrupt_import BEFORE INSERT ON messages WHEN NEW.message_id='1'
        BEGIN SELECT RAISE(ABORT, 'interrupted'); END
    """)
    with pytest.raises(sqlite3.IntegrityError, match="interrupted"):
        await writer.submit(lambda c: save_batch(c, "b", 2, 1, batch))
    assert status(store, "b")["next_id"] == 2
    assert store.one("SELECT COUNT(*) FROM users")[0] == 0
    assert store.one("SELECT COUNT(*) AS n FROM messages")["n"] == 0

async def test_bulk_import_preserves_block_flags_live_profiles_and_media(store, writer):
    from tests.tl import NOW

    store.write("INSERT INTO history_restore(bot_id, upper_id, next_id, state) VALUES ('b', 200, 200, 'running')")
    store.write("INSERT INTO users(bot_id,user_id,blocked_at) VALUES ('b','7',CURRENT_TIMESTAMP)")
    store.write("INSERT INTO users(bot_id,user_id,username,access_hash) VALUES ('b','8','live','123')")
    media = types.Message(id=200, peer_id=types.PeerUser(7), date=NOW, message="",
                          media=types.MessageMediaContact(phone_number="9", first_name="Z", last_name="",
                                                          vcard="", user_id=0))
    batch = types.messages.Messages(
        messages=[media, *[msg(i, i + 7, out=True) for i in range(1, 200)]], topics=[], chats=[],
        users=[types.User(id=7, first_name="Name"), types.User(id=8, username="archive", access_hash=99),
               types.User(id=9, min=True, access_hash=999)])
    await writer.submit(lambda conn: save_batch(conn, "b", 200, 1, batch))
    row = status(store, "b")
    assert (row["added_messages"], row["added_users"]) == (200, 198)
    assert store.one("SELECT first_name FROM users WHERE user_id='7' AND blocked_at IS NOT NULL")[0] == "Name"
    assert tuple(store.one("SELECT username,access_hash FROM users WHERE user_id='8'")) == ("live", "123")
    assert store.one("SELECT access_hash FROM users WHERE user_id='9'")[0] is None
    assert '"contact"' in store.one("SELECT media_json FROM messages WHERE message_id='200'")[0]
    assert store.one("SELECT COUNT(*) FROM messages WHERE direction='out' AND sender='bot'")[0] == 199
