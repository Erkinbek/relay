"""The single database writer: every ingest write goes through here.

Callers submit an op (a function of the connection) and await its future. The
writer takes the first queued op plus whatever else is already waiting (up to
max_batch), runs them in one transaction on its own connection inside a worker
thread, so the event loop never waits on the disk. Retry individual operations
after a rolled-back batch. On connection errors the commit outcome can be
unknown, so callers must recover from the persisted checkpoint instead.
"""
import asyncio
import logging

import psycopg

log = logging.getLogger(__name__)


class Writer:
    def __init__(self, conn, max_batch=500):
        self.conn = conn
        self.max_batch = max_batch
        self.queue = asyncio.Queue()

    def submit(self, op):
        future = asyncio.get_running_loop().create_future()
        self.queue.put_nowait((op, future))
        return future

    async def run(self):
        while True:
            batch = [await self.queue.get()]
            while len(batch) < self.max_batch and not self.queue.empty():
                batch.append(self.queue.get_nowait())
            try:
                await self._apply(batch)
            finally:
                for _ in batch:
                    self.queue.task_done()

    async def _apply(self, batch):
        live = [(op, future) for op, future in batch if not future.cancelled()]
        try:
            await asyncio.to_thread(self._transaction, [op for op, _ in live])
        except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
            # A disconnect during COMMIT leaves the result unknown. A fresh
            # checkout must resume from persisted cursors/outbox state, not
            # blindly re-run every callback on a second connection.
            log.warning("Database connection failed (%s)", type(exc).__name__)
            for _, future in live:
                if not future.done():
                    future.set_exception(exc)
            return
        except Exception:
            for op, future in live:
                try:
                    await asyncio.to_thread(self._transaction, [op])
                except Exception as exc:
                    log.warning("Database write failed (%s)", type(exc).__name__)
                    if not future.done():
                        future.set_exception(exc)
                else:
                    if not future.done():
                        future.set_result(None)
            return
        for _, future in live:
            if not future.done():
                future.set_result(None)

    def _transaction(self, ops):
        with self.conn:
            for op in ops:
                op(self.conn)

    async def close(self):
        await self.queue.join()
        self.conn.close()
