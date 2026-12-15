import asyncio

import pytest
from telethon.tl import types

from history_restore import restore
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
