"""Ommaviy yuborish: an audience of one bot's users becomes rows in the outbox.

Users who have blocked the bot are always left out. The outbox worker sends at
the rate Telegram allows and awaits FloodWaits, so a campaign never fails just
because it is large.
"""
import json
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter()


class Audience(BaseModel):
    kind: Literal["all", "tag", "active", "users"]
    tag: str | None = Field(None, max_length=32)
    days: int | None = Field(None, ge=1, le=365)
    user_ids: list[str] | None = Field(None, max_length=10000)


class Preview(BaseModel):
    bot: str
    audience: Audience


class NewBroadcast(Preview):
    text: str = Field(min_length=1, max_length=4096)


def audience_where(bot_id, audience):
    where, params = ["u.bot_id = ?", "u.blocked_at IS NULL"], [bot_id]
    if audience.kind == "tag":
        where.append("u.user_id IN (SELECT user_id FROM tags WHERE tag = ?)")
        params.append(audience.tag or "")
    elif audience.kind == "active":
        where.append("""EXISTS (SELECT 1 FROM messages AS m WHERE m.bot_id = u.bot_id AND m.user_id = u.user_id
                        AND m.direction = 'in' AND datetime(m.received_at) >= datetime('now', ?))""")
        params.append(f"-{audience.days or 30} days")
    elif audience.kind == "users":
        ids = [i for i in (audience.user_ids or []) if i.isdigit()]
        where.append(f"u.user_id IN ({','.join('?' * len(ids)) or 'NULL'})")
        params.extend(ids)
    return " AND ".join(where), params


def need_bot(store, bot_id):
    if not store.one("SELECT 1 FROM bots WHERE id=?", bot_id):
        raise HTTPException(404, "Bot topilmadi")


def count(store, bot_id, audience):
    where, params = audience_where(bot_id, audience)
    return store.one(f"SELECT COUNT(*) AS n FROM users AS u WHERE {where}", *params)["n"]


@router.post("/broadcasts/preview")
async def preview(request: Request, data: Preview):
    store = request.app.state.store
    need_bot(store, data.bot)
    return {"count": count(store, data.bot, data.audience)}


@router.post("/broadcasts", status_code=201)
async def create(request: Request, data: NewBroadcast):
    store = request.app.state.store
    need_bot(store, data.bot)
    if not data.text.strip():
        raise HTTPException(400, "Xabar matnini kiriting")
    where, params = audience_where(data.bot, data.audience)
    if not count(store, data.bot, data.audience):
        raise HTTPException(400, "Tanlangan auditoriyada qabul qiluvchi yo‘q")
    with store.db:
        campaign = store.db.execute(
            "INSERT INTO campaigns (bot_id, text, audience_json) VALUES (?, ?, ?) RETURNING id",
            (data.bot, data.text, data.audience.model_dump_json())).fetchone()[0]
        total = store.db.execute(f"""
            INSERT INTO outbox (bot_id, user_id, text, campaign_id)
            SELECT u.bot_id, u.user_id, ?, ? FROM users AS u WHERE {where} ORDER BY u.user_id
        """, (data.text, campaign, *params)).rowcount
        store.db.execute("UPDATE campaigns SET total=? WHERE id=?", (total, campaign))
    request.app.state.listeners.wake(data.bot)
    return {"id": campaign, "total": total}


@router.get("/broadcasts")
async def listing(request: Request):
    rows = request.app.state.store.all("""
        SELECT c.id, c.bot_id, b.name AS bot_name, c.text, c.total, c.cancelled, c.created_at, c.audience_json,
               COUNT(o.id) FILTER (WHERE o.status = 'sent') AS sent,
               COUNT(o.id) FILTER (WHERE o.status = 'failed') AS failed,
               COUNT(o.id) FILTER (WHERE o.status = 'queued') AS queued,
               COUNT(o.id) FILTER (WHERE o.status = 'cancelled') AS cancelled_count,
               MAX(o.sent_at) AS last_sent_at
        FROM campaigns AS c JOIN bots AS b ON b.id = c.bot_id
        LEFT JOIN outbox AS o ON o.campaign_id = c.id
        GROUP BY c.id, b.name ORDER BY c.id DESC LIMIT 50
    """)
    for row in rows:
        row["status"] = "cancelled" if row["cancelled"] else ("done" if row["queued"] == 0 else "running")
        row["audience"] = json.loads(row.pop("audience_json"))
    return rows


@router.post("/broadcasts/{campaign_id}/cancel")
async def cancel(request: Request, campaign_id: int):
    store = request.app.state.store
    with store.db:
        if not store.db.execute("UPDATE campaigns SET cancelled=1 WHERE id=?", (campaign_id,)).rowcount:
            raise HTTPException(404, "Yuborish topilmadi")
        store.db.execute("UPDATE outbox SET status='cancelled' WHERE campaign_id=? AND status='queued'", (campaign_id,))
    return {"ok": True}


@router.get("/broadcasts/{campaign_id}/failures")
async def failures(request: Request, campaign_id: int):
    return request.app.state.store.all("""
        SELECT o.user_id, o.error, u.username, u.first_name, u.last_name
        FROM outbox AS o LEFT JOIN users AS u ON u.bot_id = o.bot_id AND u.user_id = o.user_id
        WHERE o.campaign_id = ? AND o.status = 'failed' ORDER BY o.id LIMIT 200
    """, campaign_id)
