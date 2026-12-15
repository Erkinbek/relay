"""Tajriba: Relay'ning pull-only sessiyasi botning polling'idan update o'g'irlaydimi?

FAQAT YANGI TEST BOT bilan ishlating — ishlab turgan bot bilan emas. Agar sessiya
update o'g'irlasa, tajriba paytida xabarlarning bir qismi botga yetib bormaydi.

    BOT_TOKEN=... API_ID=... API_HASH=... SENT=40 python tools/split_test.py

"Tayyor" yozuvi chiqqach, Telegram'da botga 1 dan 40 gacha raqamlarni alohida
xabar qilib yuboring. Bir vaqtning o'zida ikki iste'molchi ishlaydi:

- poller: oddiy Bot API getUpdates (sizning botlaringiz kabi). Har raqamga
  "ack <raqam>" deb javob beradi — bu botning o'z javobi.
- hub: Telethon, receive_updates=False, faqat updates.getDifference.

Oxirida JSON hisobot chiqadi. "verdict": "pass" — hub hech narsa o'g'irlamadi va
hammasini ko'rdi. "bot_replies_seen" — hub botning "ack" javoblaridan nechtasini ko'rdi.
"""
import asyncio
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request


def report(sent, polled, hub_in, hub_out):
    expected = set(range(1, sent + 1))
    polled_missing = sorted(expected - set(polled))
    hub_in_missing = sorted(expected - set(hub_in))
    if not expected:
        verdict = "no_data"
    elif polled_missing:
        verdict = "steals_updates"
    elif hub_in_missing:
        verdict = "hub_incomplete"
    else:
        verdict = "pass"
    return {
        "sent": sent,
        "polled_missing": polled_missing,
        "hub_in_missing": hub_in_missing,
        "bot_replies_seen": len(expected & set(hub_out)),
        "verdict": verdict,
    }


def bot_api(token, method, **params):
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = urllib.parse.urlencode(params).encode()
    with urllib.request.urlopen(url, data=data, timeout=40) as response:
        return json.load(response)


def poll(token, polled, stop, api=bot_api):
    try:
        api(token, "deleteWebhook")
    except OSError as exc:
        print(f"[poll] deleteWebhook o'tmadi: {exc}")
    offset = None
    while not stop.is_set():
        params = {"timeout": 20}
        if offset is not None:
            params["offset"] = offset
        try:
            result = api(token, "getUpdates", **params)
        except urllib.error.HTTPError as exc:
            print(f"[poll] HTTP {exc.code}: {exc.read().decode(errors='replace')}")
            time.sleep(2)
            continue
        except OSError as exc:
            print(f"[poll] tarmoq xatosi: {exc}")
            time.sleep(2)
            continue
        for update in result.get("result", []):
            offset = update["update_id"] + 1
            message = update.get("message") or {}
            text = (message.get("text") or "").strip()
            if text.isdigit():
                polled.add(int(text))
                print(f"[poll] {text}")
                try:
                    api(token, "sendMessage", chat_id=message["chat"]["id"], text=f"ack {text}")
                except OSError as exc:
                    # A failed reply must never stop polling: that would look like stealing.
                    print(f"[poll] javob yuborilmadi ({text}): {exc}")


async def hub(token, api_id, api_hash, hub_in, hub_out, duration):
    from telethon import TelegramClient, functions, types
    from telethon.sessions import StringSession

    client = TelegramClient(StringSession(), api_id, api_hash, receive_updates=False)
    await client.start(bot_token=token)
    state = await client(functions.updates.GetStateRequest())
    pts, qts, date = state.pts, state.qts, state.date
    print(f"\nTayyor. {duration} soniya ichida botga 1 dan 40 gacha raqamlarni alohida yuboring.\n")

    async def step(pts, qts, date):
        diff = await client(functions.updates.GetDifferenceRequest(pts=pts, date=date, qts=qts))
        if isinstance(diff, types.updates.DifferenceEmpty):
            return pts, qts, diff.date
        if isinstance(diff, types.updates.DifferenceTooLong):
            print("[hub] DifferenceTooLong")
            return diff.pts, qts, date
        for message in diff.new_messages:
            text = (getattr(message, "message", "") or "").strip()
            if message.out and text.startswith("ack ") and text[4:].isdigit():
                hub_out.add(int(text[4:]))
            elif not message.out and text.isdigit():
                hub_in.add(int(text))
                print(f"[hub]  {text}")
        new = diff.intermediate_state if isinstance(diff, types.updates.DifferenceSlice) else diff.state
        return new.pts, new.qts, new.date

    stop_at = time.time() + duration
    while time.time() < stop_at:
        pts, qts, date = await step(pts, qts, date)
        await asyncio.sleep(1)
    print("Vaqt tugadi. Oxirgi xabarlar yetib kelishi uchun 5 soniya kutilmoqda...")
    await asyncio.sleep(5)
    for _ in range(10):  # drain: a DifferenceSlice may need several calls
        before = pts
        pts, qts, date = await step(pts, qts, date)
        if pts == before:
            break
    await client.disconnect()


def main():
    token = os.environ["BOT_TOKEN"]
    api_id = int(os.environ["API_ID"])
    api_hash = os.environ["API_HASH"]
    duration = int(os.environ.get("DURATION", "120"))
    polled, hub_in, hub_out = set(), set(), set()
    stop = threading.Event()
    poller = threading.Thread(target=poll, args=(token, polled, stop), daemon=True)
    poller.start()
    asyncio.run(hub(token, api_id, api_hash, hub_in, hub_out, duration))
    stop.set()
    poller.join(timeout=25)
    # SENT: how many numbers you actually sent. Without it, the largest number seen is used.
    sent = int(os.environ.get("SENT") or 0) or max(polled | hub_in, default=0)
    print(json.dumps(report(sent, polled, hub_in, hub_out), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
