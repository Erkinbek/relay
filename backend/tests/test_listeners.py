from listeners import Listeners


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
