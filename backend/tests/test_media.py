import json

from telethon.tl import types

from media import describe
from tests.tl import NOW

GEO = types.GeoPoint(long=69.24, lat=41.31, access_hash=0)


def with_media(media, text=""):
    return types.Message(id=1, peer_id=types.PeerUser(7), date=NOW, message=text, media=media)


def doc(mime, attrs, size=2048):
    return types.MessageMediaDocument(document=types.Document(
        id=1, access_hash=0, file_reference=b"", date=NOW, mime_type=mime, size=size, dc_id=2, attributes=attrs))


def test_contact():
    d = describe(with_media(types.MessageMediaContact(phone_number="998901234567", first_name="Ali",
                                                      last_name="Valiyev", vcard="", user_id=55)))
    assert d == {"type": "contact", "phone": "998901234567", "first_name": "Ali", "last_name": "Valiyev", "user_id": 55}


def test_location_and_venue():
    assert describe(with_media(types.MessageMediaGeo(geo=GEO))) == {"type": "location", "lat": 41.31, "long": 69.24}
    v = describe(with_media(types.MessageMediaVenue(geo=GEO, title="Chorsu", address="Toshkent",
                                                    provider="foursquare", venue_id="x", venue_type="")))
    assert (v["type"], v["title"], v["address"], v["lat"]) == ("venue", "Chorsu", "Toshkent", 41.31)


def test_poll_with_results():
    t = lambda s: types.TextWithEntities(text=s, entities=[])  # noqa: E731
    poll = types.Poll(id=1, question=t("Qaysi?"), hash=0, quiz=True,
                      answers=[types.PollAnswer(text=t("A"), option=b"0"), types.PollAnswer(text=t("B"), option=b"1")])
    results = types.PollResults(total_voters=4, results=[types.PollAnswerVoters(option=b"0", voters=3),
                                                         types.PollAnswerVoters(option=b"1", voters=1)])
    d = describe(with_media(types.MessageMediaPoll(poll=poll, results=results)))
    assert d["type"] == "poll" and d["question"] == "Qaysi?" and d["quiz"] is True and d["total_voters"] == 4
    assert d["answers"] == [{"text": "A", "voters": 3}, {"text": "B", "voters": 1}]


def test_dice():
    assert describe(with_media(types.MessageMediaDice(value=6, emoticon="🎲"))) == {"type": "dice", "emoticon": "🎲", "value": 6}


def test_photo_reports_largest_size():
    photo = types.Photo(id=1, access_hash=0, file_reference=b"", date=NOW, dc_id=2, sizes=[
        types.PhotoSize(type="m", w=320, h=240, size=100), types.PhotoSize(type="y", w=1280, h=960, size=900)])
    d = describe(with_media(types.MessageMediaPhoto(photo=photo)))
    assert (d["type"], d["w"], d["h"], d["has_file"]) == ("photo", 1280, 960, True)


def test_document_kinds():
    assert describe(with_media(doc("audio/ogg", [types.DocumentAttributeAudio(duration=7, voice=True)])))["type"] == "voice"
    s = describe(with_media(doc("image/webp", [types.DocumentAttributeSticker(alt="😀", stickerset=types.InputStickerSetEmpty())])))
    assert (s["type"], s["emoji"], s["format"]) == ("sticker", "😀", "webp")
    r = describe(with_media(doc("video/mp4", [types.DocumentAttributeVideo(duration=5, w=240, h=240, round_message=True)])))
    assert (r["type"], r["duration"]) == ("video_note", 5)
    g = describe(with_media(doc("video/mp4", [types.DocumentAttributeVideo(duration=2, w=320, h=200), types.DocumentAttributeAnimated()])))
    assert g["type"] == "animation"
    f = describe(with_media(doc("application/pdf", [types.DocumentAttributeFilename(file_name="chek.pdf")], size=5000)))
    assert (f["type"], f["file_name"], f["size"], f["mime"]) == ("document", "chek.pdf", 5000, "application/pdf")


def test_webpage():
    wp = types.WebPage(id=1, url="https://t.me/x", display_url="t.me/x", hash=0, site_name="Telegram", title="X", description="d")
    d = describe(with_media(types.MessageMediaWebPage(webpage=wp)))
    assert (d["type"], d["url"], d["title"], d["site_name"]) == ("webpage", "https://t.me/x", "X", "Telegram")


def test_service_message():
    m = types.MessageService(id=9, peer_id=types.PeerUser(7), date=NOW, out=False, action=types.MessageActionScreenshotTaken())
    assert describe(m) == {"type": "service", "action": "MessageActionScreenshotTaken"}


def test_plain_text_has_no_media():
    assert describe(with_media(None, "salom")) is None


def test_result_is_json_serialisable():
    json.dumps(describe(with_media(types.MessageMediaDice(value=1, emoticon="🎯"))))
