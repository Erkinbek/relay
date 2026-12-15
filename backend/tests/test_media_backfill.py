import asyncio

import pytest
from telethon.tl import types

from media_backfill import backfill_media
from tests.tl import NOW, FakeClient


async def test_backfill_fills_old_media_rows(store, writer):
    store.write("""INSERT INTO messages (bot_id, user_id, chat_id, message_id, text, media_type)
                   VALUES ('b','7','7','21','', 'MessageMediaContact'), ('b','7','7','22','', 'MessageMediaPhoto')""")
    contact = types.Message(id=21, peer_id=types.PeerUser(7), date=NOW, message="",
                            media=types.MessageMediaContact(phone_number="9", first_name="Z", last_name="", vcard="", user_id=0))
    batch = types.messages.Messages(messages=[contact, types.MessageEmpty(id=22, peer_id=types.PeerUser(7))], topics=[], chats=[], users=[])

    async def stop(_seconds):
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await backfill_media(FakeClient([batch]), store, writer, "b", sleep=stop)
    rows = {r["message_id"]: r["media_json"] for r in store.all("SELECT message_id, media_json FROM messages")}
    assert '"contact"' in rows["21"] and '"unavailable"' in rows["22"]
