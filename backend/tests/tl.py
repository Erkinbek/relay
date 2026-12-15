"""Small builders for real Telethon TL objects, plus a scripted fake client."""
from datetime import datetime, timezone

from telethon.tl import types

NOW = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)


def msg(id, user_id, text="x", out=False):
    return types.Message(id=id, peer_id=types.PeerUser(user_id), date=NOW, message=text, out=out)


def state(pts):
    return types.updates.State(pts=pts, qts=0, date=NOW, seq=0, unread_count=0)


def diff(messages, pts, users=()):
    return types.updates.Difference(new_messages=list(messages), new_encrypted_messages=[],
                                    other_updates=[], chats=[], users=list(users), state=state(pts))


def slice_(messages, pts):
    return types.updates.DifferenceSlice(new_messages=list(messages), new_encrypted_messages=[],
                                         other_updates=[], chats=[], users=[],
                                         intermediate_state=state(pts))


def empty():
    return types.updates.DifferenceEmpty(date=NOW, seq=0)


def too_long(pts):
    return types.updates.DifferenceTooLong(pts=pts)


class FakeClient:
    """Answers each call with the next scripted response; an Exception is raised."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    async def __call__(self, request):
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response
