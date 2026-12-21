import asyncio
from types import SimpleNamespace

import pytest
from telethon import errors

import listeners as listeners_module
from history_restore import request_messages
from listeners import Listeners, RelayClient


async def test_only_history_surfaces_short_flood_waits(monkeypatch):
    # Exercise Telethon's real RPC/retry path without opening a connection.
    client = RelayClient(None, 1, "hash", receive_updates=False, flood_sleep_threshold=60)
    started = asyncio.Event()
    response = asyncio.get_running_loop().create_future()

    def send(request, ordered=False):
        assert client.flood_sleep_threshold == 0
        started.set()
        return response

    monkeypatch.setattr(client._sender, "send", send)
    task = asyncio.create_task(request_messages(client, [1]))
    try:
        await asyncio.wait_for(started.wait(), 2)
        # Concurrent live requests retain the original auto-sleep policy.
        assert client.flood_sleep_threshold == 60
        response.set_exception(errors.FloodWaitError(request=None, capture=30))
        with pytest.raises(errors.FloodWaitError) as raised:
            await asyncio.wait_for(task, 2)
        assert raised.value.seconds == 30
        assert client.flood_sleep_threshold == 60
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await client.disconnect()


async def test_client_is_pull_only(store):
    made = {}

    class Fake:
        def __init__(self, *a, **kw):
            made.update(kw)
            self.handlers = []

        def on(self, *a):
            self.handlers.append(a)
            return lambda f: f

        def add_event_handler(self, *a):
            self.handlers.append(a)

        async def start(self, **kw):
            raise RuntimeError("stop here")

        async def disconnect(self):
            pass

    def factory(*a, **kw):
        made["instance"] = Fake(*a, **kw)
        return made["instance"]

    ls = Listeners(store, 1, "h", bytes(32), client_factory=factory)
    store.write("INSERT INTO bots (id, name, token_enc) VALUES ('b','n',?)", ls.seal("1:x"))
    await ls.listen(store.one("SELECT * FROM bots WHERE id='b'"))
    assert made["receive_updates"] is False
    assert made["flood_sleep_threshold"] == 60  # short FloodWaits are awaited, not raised
    assert made["instance"].handlers == []


import asyncio  # noqa: E402

from telethon import errors  # noqa: E402

import listeners as listeners_module  # noqa: E402


def make(store, outcomes, sleep):
    """Listeners whose connection attempts return the given outcomes in turn."""
    ls = Listeners(store, 1, "h", bytes(32), sleep=sleep)
    store.write("INSERT INTO bots (id, name, token_enc) VALUES ('b','n',?)", ls.seal("1:x"))
    calls = iter(outcomes)

    async def listen(row):
        outcome = next(calls)
        store.status("b", "error", "xato")
        return outcome
    ls.listen = listen
    return ls


async def test_failed_connections_are_retried_with_growing_waits(store):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)
    ls = make(store, ["failed", "failed", "disconnected", "failed", "failed", "failed", "failed", "fatal"], sleep)
    ls.start(store.one("SELECT * FROM bots WHERE id='b'"))
    await asyncio.wait_for(ls.tasks["b"], 2)
    # A connection that worked ("disconnected") starts the wait over; the last wait repeats.
    assert waits == [5, 15, 5, 5, 15, 60, 300]
    assert "b" not in ls.tasks
    kinds = [r["kind"] for r in store.all("SELECT kind FROM bot_events WHERE bot_id='b'")]
    assert kinds.count("retry") == 7


async def test_waiting_bot_shows_when_it_retries(store):
    started = asyncio.Event()

    async def sleep(seconds):
        started.set()
        await asyncio.Event().wait()
    ls = make(store, ["failed"], sleep)
    ls.start(store.one("SELECT * FROM bots WHERE id='b'"))
    await asyncio.wait_for(started.wait(), 2)
    row = store.one("SELECT status, last_error FROM bots WHERE id='b'")
    assert row["status"] == "error" and row["last_error"] == "xato · 5 soniyadan keyin qayta ulaniladi"
    await ls.stop("b")


async def test_start_during_a_wait_connects_now(store):
    waiting = asyncio.Event()

    async def sleep(seconds):
        waiting.set()
        await asyncio.Event().wait()  # never ends by itself
    ls = make(store, ["failed", "fatal"], sleep)
    row = store.one("SELECT * FROM bots WHERE id='b'")
    ls.start(row)
    await asyncio.wait_for(waiting.wait(), 2)
    task = ls.tasks["b"]
    ls.start(row)  # the panel's "Ishga tushirish" button
    await asyncio.wait_for(task, 2)
    assert "b" not in ls.tasks


async def test_stop_during_a_wait_sticks(store):
    waiting = asyncio.Event()

    async def sleep(seconds):
        waiting.set()
        await asyncio.Event().wait()
    ls = make(store, ["failed"], sleep)
    ls.start(store.one("SELECT * FROM bots WHERE id='b'"))
    await asyncio.wait_for(waiting.wait(), 2)
    await ls.stop("b")
    assert "b" not in ls.tasks and "b" not in ls.retry_now
    assert store.one("SELECT status FROM bots WHERE id='b'")["status"] == "stopped"


async def test_a_bad_token_is_not_retried(store):
    class Fake:
        def __init__(self, *a, **kw):
            pass

        async def start(self, **kw):
            raise errors.AccessTokenInvalidError(request=None)

        async def disconnect(self):
            pass

    async def sleep(seconds):
        raise AssertionError("must not wait to retry")
    ls = Listeners(store, 1, "h", bytes(32), client_factory=Fake, sleep=sleep)
    store.write("INSERT INTO bots (id, name, token_enc) VALUES ('b','n',?)", ls.seal("1:x"))
    ls.start(store.one("SELECT * FROM bots WHERE id='b'"))
    await asyncio.wait_for(ls.tasks["b"], 2)
    row = store.one("SELECT status, last_error FROM bots WHERE id='b'")
    assert row["status"] == "error" and "AccessTokenInvalidError" in row["last_error"]
    assert "tokenni" in row["last_error"]


async def test_a_failing_connection_comes_back(store):
    """The real listen(): a network error, then a fatal one, through the supervisor."""
    attempts = []

    class Fake:
        def __init__(self, *a, **kw):
            pass

        async def start(self, **kw):
            attempts.append(1)
            if len(attempts) == 1:
                raise ConnectionError("tarmoq yo'q")
            raise errors.ApiIdInvalidError(request=None)

        async def disconnect(self):
            pass

    waits = []

    async def sleep(seconds):
        waits.append(seconds)
    ls = Listeners(store, 1, "h", bytes(32), client_factory=Fake, sleep=sleep)
    store.write("INSERT INTO bots (id, name, token_enc) VALUES ('b','n',?)", ls.seal("1:x"))
    ls.start(store.one("SELECT * FROM bots WHERE id='b'"))
    await asyncio.wait_for(ls.tasks["b"], 2)
    assert len(attempts) == 2 and waits == [listeners_module.RETRY_DELAYS[0]]
