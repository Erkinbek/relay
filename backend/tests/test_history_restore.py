import asyncio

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


async def test_failure_rolls_back_the_checkpoint_and_partial_rows(store, writer, monkeypatch):
    from message_sync import save_private

    store.write("INSERT INTO history_restore(bot_id, upper_id, next_id, state) VALUES ('b', 2, 2, 'running')")
    batch = types.messages.Messages(messages=[msg(2, 7), msg(1, 8)], topics=[], chats=[], users=[])

    def fail_last(conn, bot, message, contact):
        if message.id == 1:
            raise RuntimeError("interrupted")
        save_private(conn, bot, message, contact)

    monkeypatch.setattr("history_restore.save_private", fail_last)
    with pytest.raises(RuntimeError):
        await writer.submit(lambda c: save_batch(c, "b", 2, 1, batch))
    assert status(store, "b")["next_id"] == 2
    assert store.one("SELECT COUNT(*) AS n FROM messages")["n"] == 0
