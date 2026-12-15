"""Read-only views for the admin panel: across bots, not one bot at a time."""
from fastapi import APIRouter, HTTPException, Query, Request

router = APIRouter()

LAST_MESSAGE = """
    SELECT r.id FROM messages AS r
    WHERE r.bot_id = u.bot_id AND r.user_id = u.user_id
    ORDER BY datetime(r.received_at) DESC, CAST(r.message_id AS INTEGER) DESC LIMIT 1
"""


def db(request):
    return request.app.state.store


@router.get("/overview")
async def overview(request: Request, hours: int = Query(24, ge=1, le=168)):
    store, since = db(request), f"-{hours} hours"
    bots = store.all("""
        SELECT b.id, b.name, b.status, b.last_error, b.telegram_id,
               (SELECT COUNT(*) FROM users AS u WHERE u.bot_id = b.id) AS users,
               (SELECT COUNT(*) FROM messages AS m WHERE m.bot_id = b.id
                  AND datetime(m.received_at) >= datetime('now', ?)) AS messages,
               c.pts, c.updated_at AS cursor_updated_at,
               (SELECT COUNT(*) FROM gaps AS g WHERE g.bot_id = b.id) AS gaps
        FROM bots AS b LEFT JOIN cursors AS c ON c.bot_id = b.id AND c.scope = 'common'
        ORDER BY b.created_at
    """, since)
    active = store.one("""
        SELECT COUNT(DISTINCT bot_id || ':' || user_id) AS n FROM messages
        WHERE direction = 'in' AND datetime(received_at) >= datetime('now', ?)
    """, since)["n"]
    gaps = store.one("SELECT COUNT(*) AS n FROM gaps WHERE datetime(started_at) >= datetime('now', ?)",
                     since)["n"]
    activity = store.all("""
        SELECT strftime('%Y-%m-%dT%H:00:00Z', received_at) AS hour,
               SUM(direction = 'in') AS inn, SUM(direction = 'out') AS out
        FROM messages WHERE datetime(received_at) >= datetime('now', ?)
        GROUP BY hour ORDER BY hour
    """, since)
    return {
        "totals": {
            "messages": sum(b["messages"] for b in bots),
            "active_users": active,
            "gaps": gaps,
            "bots": len(bots),
            "running": sum(b["status"] == "running" for b in bots),
        },
        "bots": bots,
        "activity": activity,
    }


@router.get("/conversations")
async def conversations(request: Request, bot: str | None = None,
                        filter: str = Query("all", pattern="^(all|unanswered)$"),
                        q: str | None = Query(None, max_length=100),
                        limit: int = Query(200, ge=1, le=500)):
    needle = f"%{q.strip().lower()}%" if q and q.strip() else None
    return db(request).all(f"""
        SELECT u.bot_id, b.name AS bot_name, u.user_id, u.username, u.first_name, u.last_name,
               COALESCE(NULLIF(substr(m.text, 1, 120), ''), m.media_type) AS preview,
               m.received_at AS last_message_at, m.direction AS last_direction, m.sender AS last_sender,
               m.media_json AS last_media_json
        FROM users AS u
        JOIN bots AS b ON b.id = u.bot_id
        JOIN messages AS m ON m.id = ({LAST_MESSAGE})
        WHERE (? IS NULL OR u.bot_id = ?)
          AND (? = 'all' OR m.direction = 'in')
          AND (? IS NULL OR lower(COALESCE(u.first_name, '') || ' ' || COALESCE(u.last_name, '') || ' '
                                  || COALESCE(u.username, '') || ' ' || u.user_id) LIKE ?)
        ORDER BY datetime(m.received_at) DESC LIMIT ?
    """, bot, bot, filter, needle, needle, limit)


@router.get("/users/{user_id}")
async def user_profile(request: Request, user_id: str):
    store = db(request)
    person = store.one("""
        SELECT user_id, username, first_name, last_name FROM users
        WHERE user_id = ? ORDER BY updated_at DESC LIMIT 1
    """, user_id)
    if not person:
        raise HTTPException(404, "Foydalanuvchi topilmadi")
    stats = store.one("""
        SELECT COUNT(*) AS messages, MIN(datetime(received_at)) AS first_seen,
               MAX(datetime(received_at)) AS last_seen
        FROM messages WHERE user_id = ?
    """, user_id)
    bots = store.all("""
        SELECT u.bot_id, b.name AS bot_name,
               (SELECT COUNT(*) FROM messages AS m WHERE m.bot_id = u.bot_id AND m.user_id = u.user_id) AS messages
        FROM users AS u JOIN bots AS b ON b.id = u.bot_id WHERE u.user_id = ? ORDER BY messages DESC
    """, user_id)
    return {**dict(person), **dict(stats), "bots": bots}


@router.get("/events")
async def events(request: Request, bot: str | None = None, kind: str | None = Query(None, max_length=64),
                 before: str | None = Query(None, max_length=32), limit: int = Query(100, ge=1, le=500)):
    return db(request).all("""
        SELECT * FROM (
            SELECT 'message' AS source, m.id, m.bot_id, b.name AS bot_name,
                   CASE WHEN m.direction = 'in' THEN 'message'
                        WHEN m.sender = 'admin' THEN 'admin_reply' ELSE 'bot_reply' END AS kind,
                   datetime(m.received_at) AS at, m.user_id,
                   TRIM(COALESCE(u.first_name, '') || ' ' || COALESCE(u.last_name, '')) AS user_name,
                   u.username, COALESCE(NULLIF(m.text, ''), m.media_type) AS text,
                   NULL AS payload_json, m.message_id, m.media_type, m.media_json
            FROM messages AS m JOIN bots AS b ON b.id = m.bot_id
            LEFT JOIN users AS u ON u.bot_id = m.bot_id AND u.user_id = m.user_id
            UNION ALL
            SELECT 'update', x.id, x.bot_id, b.name, x.kind, datetime(x.received_at), NULL, NULL, NULL,
                   NULL, x.payload_json, NULL, NULL, NULL
            FROM updates AS x JOIN bots AS b ON b.id = x.bot_id
            -- Push-era copies of messages: the messages table already has them.
            WHERE x.kind NOT IN ('UpdateNewMessage', 'UpdateShortMessage')
            UNION ALL
            SELECT 'gap', g.id, g.bot_id, b.name, 'gap', datetime(g.started_at), NULL, NULL, NULL,
                   'pts ' || g.from_pts || '–' || g.to_pts || ' · ' || g.reason, NULL, NULL, NULL, NULL
            FROM gaps AS g JOIN bots AS b ON b.id = g.bot_id
        )
        WHERE (? IS NULL OR bot_id = ?) AND (? IS NULL OR kind = ?) AND (? IS NULL OR at < ?)
        ORDER BY at DESC, id DESC LIMIT ?
    """, bot, bot, kind, kind, before, before, limit)


@router.get("/bots/{bot_id}/health")
async def health(request: Request, bot_id: str):
    row = db(request).one("""
        SELECT b.status, b.last_error, c.pts, c.updated_at AS cursor_updated_at,
               (SELECT COUNT(*) FROM gaps AS g WHERE g.bot_id = b.id) AS gaps
        FROM bots AS b LEFT JOIN cursors AS c ON c.bot_id = b.id AND c.scope = 'common'
        WHERE b.id = ?
    """, bot_id)
    if not row:
        raise HTTPException(404, "Bot topilmadi")
    return dict(row)
