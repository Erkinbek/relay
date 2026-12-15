import sqlite3

from store import Store, upsert_private
from tests.tl import msg


def test_migration_dedupes_and_backfills(tmp_path):
    p = tmp_path / "old.sqlite"
    db = sqlite3.connect(p)
    db.executescript("""
        CREATE TABLE messages (id INTEGER PRIMARY KEY, bot_id TEXT NOT NULL,
            user_id TEXT NOT NULL, message_id TEXT NOT NULL, text TEXT, received_at TEXT);
        CREATE TABLE message_cursor (bot_id TEXT PRIMARY KEY, pts INTEGER, date INTEGER, qts INTEGER);
        INSERT INTO messages (bot_id, user_id, message_id, text) VALUES ('b','7','10','a'), ('b','7','10','a');
        INSERT INTO message_cursor VALUES ('b', 500, 1700000000, 0);
    """)
    db.commit()
    db.close()
    s = Store(p)
    assert s.all("SELECT chat_id FROM messages") == [{"chat_id": "7"}]
    assert s.one("SELECT pts FROM cursors WHERE bot_id='b' AND scope='common'")["pts"] == 500
    s.db.close()


def test_upsert_is_idempotent(store):
    m = msg(5, 7, "hi")
    upsert_private(store.db, "b", "7", None, None, m)
    upsert_private(store.db, "b", "7", None, None, m)
    assert store.one("SELECT COUNT(*) c FROM messages")["c"] == 1


def test_admin_sender_wins_even_if_fetched_first(store):
    m = msg(9, 7, "javob", out=True)
    upsert_private(store.db, "b", "7", None, None, m)
    upsert_private(store.db, "b", "7", None, None, m, sender="admin")
    assert store.one("SELECT sender FROM messages")["sender"] == "admin"


def test_media_details_are_stored(store):
    from telethon.tl import types
    from tests.tl import NOW
    m = types.Message(id=12, peer_id=types.PeerUser(7), date=NOW, message="",
                      media=types.MessageMediaContact(phone_number="1", first_name="A", last_name="", vcard="", user_id=0))
    upsert_private(store.db, "b", "7", None, None, m)
    row = store.one("SELECT media_type, media_json FROM messages")
    assert row["media_type"] == "MessageMediaContact" and '"type": "contact"' in row["media_json"]


def test_service_messages_are_stored(store):
    from telethon.tl import types
    from tests.tl import NOW
    m = types.MessageService(id=13, peer_id=types.PeerUser(7), date=NOW, out=False, action=types.MessageActionScreenshotTaken())
    upsert_private(store.db, "b", "7", None, None, m)
    row = store.one("SELECT media_type, media_json FROM messages")
    assert row["media_type"] == "service" and "MessageActionScreenshotTaken" in row["media_json"]
