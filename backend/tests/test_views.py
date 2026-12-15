from tests.tl import msg

AUTH = {"Authorization": "Bearer k"}


def seed(db):
    db.execute("INSERT INTO bots (id, name, token_enc, status) VALUES ('a','Do''kon','x','running'), ('c','Yordam','x','error')")
    db.execute("INSERT INTO users (bot_id, user_id, username, first_name) VALUES ('a','7','dilnoza','Dilnoza'), ('c','7','dilnoza','Dilnoza'), ('a','8',NULL,'Jasur')")
    rows = [
        ("a", "7", "1", "salom", "in", "user", "-30 minutes"),
        ("a", "7", "2", "javob", "out", "admin", "-20 minutes"),
        ("a", "8", "3", "yordam kerak", "in", "user", "-10 minutes"),
        ("c", "7", "4", "eski", "in", "user", "-3 days"),
    ]
    for bot, user, mid, text, direction, sender, age in rows:
        db.execute("""INSERT INTO messages (bot_id, user_id, chat_id, message_id, text, direction, sender, received_at)
                      VALUES (?, ?, ?, ?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now', ?))""",
                   (bot, user, user, mid, text, direction, sender, age))
    db.execute("INSERT INTO cursors (bot_id, scope, pts, qts, date) VALUES ('a','common',500,0,0)")
    db.execute("INSERT INTO gaps (bot_id, scope, from_pts, to_pts, reason) VALUES ('a','common',1,9,'DifferenceTooLong')")
    db.execute("INSERT INTO updates (bot_id, kind, payload, payload_json) VALUES ('a','UpdateBotCallbackQuery',x'00','{\"data\": \"x\"}')")
    # Push-era copy of a message that is already in `messages`.
    db.execute("INSERT INTO updates (bot_id, kind, payload) VALUES ('a','UpdateNewMessage',x'01')")


def test_overview_counts_last_24h_across_bots(client, db):
    seed(db)
    o = client.get("/api/overview", headers=AUTH).json()
    assert {k: o["totals"][k] for k in ("messages", "active_users", "gaps", "bots", "running")} == \
        {"messages": 3, "active_users": 2, "gaps": 1, "bots": 2, "running": 1}
    a = next(b for b in o["bots"] if b["id"] == "a")
    assert (a["messages"], a["users"], a["pts"], a["gaps"]) == (3, 2, 500, 1)
    assert sum(h["inn"] + h["out"] for h in o["activity"]) == 3


def test_conversations_span_bots_and_filter_unanswered(client, db):
    seed(db)
    rows = client.get("/api/conversations", headers=AUTH).json()
    assert [(r["bot_id"], r["user_id"]) for r in rows] == [("a", "8"), ("a", "7"), ("c", "7")]
    assert rows[0]["bot_name"] == "Do'kon"
    open_rows = client.get("/api/conversations?filter=unanswered", headers=AUTH).json()
    assert [(r["bot_id"], r["user_id"]) for r in open_rows] == [("a", "8"), ("c", "7")]
    only_c = client.get("/api/conversations?bot=c", headers=AUTH).json()
    assert [r["bot_id"] for r in only_c] == ["c"]
    found = client.get("/api/conversations?q=jasur", headers=AUTH).json()
    assert [r["user_id"] for r in found] == ["8"]


def test_user_profile_lists_every_bot(client, db):
    seed(db)
    u = client.get("/api/users/7", headers=AUTH).json()
    assert u["username"] == "dilnoza" and u["messages"] == 3
    assert sorted((b["bot_id"], b["messages"]) for b in u["bots"]) == [("a", 2), ("c", 1)]


def test_events_merge_messages_updates_and_gaps(client, db):
    seed(db)
    rows = client.get("/api/events", headers=AUTH).json()
    kinds = {r["kind"] for r in rows}
    assert {"message", "admin_reply", "UpdateBotCallbackQuery", "gap"} <= kinds
    assert "UpdateNewMessage" not in kinds
    assert all(r["bot_name"] for r in rows)
    only = client.get("/api/events?kind=admin_reply", headers=AUTH).json()
    assert [r["text"] for r in only] == ["javob"]


def test_messages_include_sender(client, db):
    seed(db)
    rows = client.get("/api/bots/a/messages?userId=7", headers=AUTH).json()
    assert {r["sender"] for r in rows} == {"user", "admin"}


def test_bot_health(client, db):
    seed(db)
    h = client.get("/api/bots/a/health", headers=AUTH).json()
    assert h["pts"] == 500 and h["gaps"] == 1 and h["cursor_updated_at"]
