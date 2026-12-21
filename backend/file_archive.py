"""Durable, disk-backed copies of incoming private Telegram attachments."""
import asyncio
import errno
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import tempfile
import time

from telethon import errors, types

from history_control import Deferred, FLOODS
from history_restore import history_rpc, request_messages
from media import FILE_TYPES_SQL, file_details

log = logging.getLogger(__name__)
GIB = 1024**3
STALE_REF = (errors.FileReferenceExpiredError, errors.FileReferenceInvalidError,
             errors.FileReferenceEmptyError, errors.FilerefUpgradeNeededError)


class Unavailable(Exception):
    """Telegram confirmed that this attachment cannot be archived."""


class SpaceNeeded(Exception):
    pass


def archive_root():
    return Path(os.getenv("RELAY_MEDIA_DIR") or Path.home() / ".local" / "share" / "relay" / "media")


def archive_path(root, row):
    # Telegram filenames and user-controlled path components never reach the filesystem.
    key = "\0".join(str(row[k]) for k in ("bot_id", "user_id", "message_id", "id"))
    digest = hashlib.sha256(key.encode()).hexdigest()
    return root / digest[:2] / (digest + ".bin")


def safe_mime(mime):
    if isinstance(mime, str) and re.fullmatch(r"[a-zA-Z0-9!#$&^_.+-]+/[a-zA-Z0-9!#$&^_.+-]+", mime):
        return mime.lower()
    return "application/octet-stream"


def file_info(media):
    if isinstance(media, types.MessageMediaDocument) and isinstance(media.document, types.Document):
        return media.document.size, safe_mime(media.document.mime_type), None
    if isinstance(media, types.MessageMediaPhoto) and isinstance(media.photo, types.Photo):
        choices = []
        for size in media.photo.sizes:
            if isinstance(size, types.PhotoSizeProgressive):
                choices.append((max(size.sizes, default=0), size.type))
            elif isinstance(size, types.PhotoSize):
                choices.append((size.size, size.type))
            elif isinstance(size, types.PhotoCachedSize):
                choices.append((len(size.bytes), size.type))
        if choices:
            length, thumb = max(choices)
            return length, "image/jpeg", thumb
        if any(isinstance(s, types.PhotoStrippedSize) for s in media.photo.sizes):
            return None, "image/jpeg", next(s.type for s in media.photo.sizes if isinstance(s, types.PhotoStrippedSize))
    raise Unavailable()


def ensure_space(folder, floor, needed=0):
    if shutil.disk_usage(folder).free < floor + needed:
        raise SpaceNeeded()


class FileArchive:
    def __init__(self):
        self.root = archive_root()
        self.reserve = int(float(os.getenv("RELAY_MEDIA_MIN_FREE_GIB", "3")) * GIB)
        if self.reserve < 0:
            raise ValueError("RELAY_MEDIA_MIN_FREE_GIB must be nonnegative")
        # A long historical video can occupy only the historical transfer slot.
        self.slots = {True: asyncio.Semaphore(1), False: asyncio.Semaphore(1)}
        self.blocked_until = {}
        self.next_cleanup = 0

    def clean_interrupted_transfers(self):
        # A hard kill cannot run the downloader's finally block. Only clean
        # our private temporary files that have had no writes for a full day.
        cutoff = time.time() - 86400
        for part in self.root.glob("[0-9a-f][0-9a-f]/*.part"):
            if re.fullmatch(r"[a-f0-9]{64}\.[a-z0-9_]+\.part", part.name):
                try:
                    if part.stat().st_mtime < cutoff:
                        part.unlink(missing_ok=True)
                except FileNotFoundError:
                    pass

    def next_file(self, store, bot_id, recent):
        cutoff = "datetime('now','-1 day')"
        age = f"received_at >= {cutoff}" if recent else f"(received_at < {cutoff} OR received_at IS NULL)"
        return store.one(f"""SELECT id, bot_id, user_id, message_id, media_type, media_json FROM messages
            WHERE bot_id=? AND direction='in' AND (chat_id=user_id OR chat_id IS NULL)
              AND media_type IN {FILE_TYPES_SQL} AND archive_mime IS NULL AND archive_retry_at IS NOT NULL
              AND archive_retry_at<=? AND {age}
            ORDER BY received_at DESC, id DESC LIMIT 1""", bot_id, time.time())

    async def transfer(self, client, control, row, floor):
        destination = archive_path(self.root, row)
        destination.parent.mkdir(mode=0o700, exist_ok=True)
        if destination.is_file():
            # A crash can land between the atomic rename and the database commit.
            if row["media_type"] == "MessageMediaPhoto":
                return "image/jpeg", None
            try:
                details = json.loads(row["media_json"] or "{}")
                return safe_mime(details.get("mime") if isinstance(details, dict) else None), None
            except ValueError:
                return "application/octet-stream", None
        mid, owner = int(row["message_id"]), row["user_id"]
        media = control.media.get(mid, owner)
        if media is None:
            result = await request_messages(client, [mid], control=control, source="archive")
            message = next((m for m in result.messages if m.id == mid), None)
            if message is None:
                raise OSError("Telegram returned an incomplete lookup")
            if (not isinstance(message, types.Message) or not isinstance(message.peer_id, types.PeerUser)
                    or str(message.peer_id.user_id) != owner or message.out or message.ttl_period
                    or getattr(message.media, "ttl_seconds", None)):
                raise Unavailable()
            media = message.media
        expected, mime, thumb = file_info(media)
        ensure_space(self.root, floor, expected or 0)
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=destination.stem+".",
                                             suffix=".part", delete=False) as out:
                temp_path = Path(out.name)
                def progress(written, total):
                    # Check actual remaining disk space as the DB and other transfers grow.
                    ensure_space(self.root, floor)
                token = history_rpc.set(client)
                try:
                    result = await client.download_media(media, file=out, thumb=thumb, progress_callback=progress)
                finally:
                    history_rpc.reset(token)
                length = out.tell()
                if result is None or (expected is not None and length != expected) or (not length and expected != 0):
                    raise OSError("Incomplete Telegram download")
                out.flush()
                await asyncio.to_thread(os.fsync, out.fileno())
            os.replace(temp_path, destination)
            if os.name == "posix":
                fd = os.open(destination.parent, os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            metadata = None if row["media_json"] else json.dumps(file_details(media), ensure_ascii=False)
            return mime, metadata
        except STALE_REF:
            control.media.discard(mid)
            raise
        finally:
            if temp_path:
                temp_path.unlink(missing_ok=True)

    async def step(self, client, store, bot_id, control, recent):
        floor = self.reserve + (0 if recent else 2 * GIB)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if time.monotonic() >= self.next_cleanup:
            self.next_cleanup = time.monotonic() + 3600
            await asyncio.to_thread(self.clean_interrupted_transfers)
        ensure_space(self.root, floor)
        blocked = self.blocked_until.get(bot_id, 0) - time.monotonic()
        if blocked > 0:
            return blocked
        row = await asyncio.to_thread(self.next_file, store, bot_id, recent)
        if not row:
            return 5 if recent else 30
        async with self.slots[recent]:
            if control.media.get(int(row["message_id"]), row["user_id"]) is None:
                # Check before reserving a DB row during a live poll or a long wait.
                if control.protecting_live():
                    return 1
                wait = max(control.ready, control.preview_until) - control.clock()
                if wait > 0:
                    return min(wait, 5) if recent else wait
            # Claim against replay, reconnect and the transition between age groups.
            now = time.time()
            def claim():
                with store.session() as conn, conn:
                    return conn.execute("""UPDATE messages SET archive_retry_at=?
                        WHERE id=? AND archive_mime IS NULL AND archive_retry_at<=? RETURNING id""",
                                        (now + 600, row["id"], now)).fetchone()
            if not await asyncio.to_thread(claim):
                return 0
            delay = 0
            try:
                mime, metadata = await self.transfer(client, control, row, floor)
            except Unavailable:
                retry = None
            except Deferred as exc:
                retry = time.time() + max(.5, exc.seconds)
                delay = min(5, max(.5, exc.seconds))
            except FLOODS as exc:
                delay = max(1, exc.seconds)
                self.blocked_until[bot_id] = time.monotonic() + delay
                retry = time.time() + delay
            except SpaceNeeded:
                retry = time.time() + 300
            except STALE_REF:
                retry = time.time() + 2
            except (OSError, errors.RPCError) as exc:
                retry = time.time() + 60
                if getattr(exc, "errno", None) == errno.ENOSPC:
                    delay = 60
                log.warning("Archive download deferred (%s)", type(exc).__name__)
            else:
                await asyncio.to_thread(store.write, """UPDATE messages SET archive_mime=?, archive_retry_at=NULL,
                    media_json=COALESCE(media_json,?), media_loaded_at=COALESCE(media_loaded_at,CURRENT_TIMESTAMP)
                    WHERE id=?""", mime, metadata, row["id"])
                return 0
            await asyncio.to_thread(store.write, """UPDATE messages SET archive_retry_at=?
                WHERE id=? AND archive_mime IS NULL""", retry, row["id"])
            return delay

    async def run(self, client, store, bot_id, control, recent):
        while True:
            try:
                delay = await self.step(client, store, bot_id, control, recent)
            except SpaceNeeded:
                delay = 30
            except Exception as exc:
                # Storage problems must never tear down the live Telegram listener.
                log.warning("Archive worker will retry (%s)", type(exc).__name__)
                delay = 15
            await asyncio.sleep(delay)
