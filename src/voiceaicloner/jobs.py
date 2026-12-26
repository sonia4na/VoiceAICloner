"""Background jobs, event logs for SSE, and the single GPU worker thread."""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import queue
import secrets
import threading
import time
from concurrent.futures import Future
from typing import Any, AsyncIterator, Callable

log = logging.getLogger(__name__)

TERMINAL = {"done", "error", "cancelled"}


class EventLog:
    """Append-only event list that async SSE readers can poll from any thread."""

    def __init__(self, maxlen: int | None = None):
        self._events: list[dict] = []
        self._lock = threading.Lock()
        self._seq = 0
        self._maxlen = maxlen

    def emit(self, type_: str, **data: Any) -> dict:
        with self._lock:
            self._seq += 1
            event = {**data, "seq": self._seq, "type": type_}
            self._events.append(event)
            if self._maxlen and len(self._events) > self._maxlen:
                del self._events[: len(self._events) - self._maxlen]
            return event

    def since(self, seq: int) -> list[dict]:
        with self._lock:
            if not self._events or self._events[-1]["seq"] <= seq:
                return []
            return [e for e in self._events if e["seq"] > seq]

    @property
    def last_seq(self) -> int:
        return self._seq


class Job:
    def __init__(self, kind: str, meta: dict | None = None):
        self.id = secrets.token_hex(6)
        self.kind = kind
        self.meta = meta or {}
        self.status = "queued"
        self.events = EventLog()
        self.cancel_event = threading.Event()
        self.created = time.time()
        self.finished: float | None = None

    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def emit(self, type_: str, **data: Any) -> None:
        if type_ in TERMINAL:
            self.status = type_
            self.finished = time.time()
        self.events.emit(type_, **data)

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "status": self.status, "meta": self.meta}


class JobCancelled(Exception):
    pass


class GpuWorker:
    """Runs every model operation on one thread (CUDA graphs and VRAM are not shareable)."""

    def __init__(self) -> None:
        self._queue: queue.PriorityQueue = queue.PriorityQueue()
        self._counter = itertools.count()
        self._pending: dict[int, Job | None] = {}
        self._lock = threading.Lock()
        self.current: Job | None = None
        self.busy = False
        self._thread = threading.Thread(target=self._run, name="gpu-worker", daemon=True)
        self._stopped = False
        self._thread.start()

    def submit(self, fn: Callable[[], Any], *, priority: int = 10, job: Job | None = None) -> Future:
        fut: Future = Future()
        n = next(self._counter)
        with self._lock:
            self._pending[n] = job
        self._queue.put((priority, n, fn, fut, job))
        return fut

    def queue_position(self, job: Job) -> int:
        with self._lock:
            ahead = sum(1 for j in self._pending.values() if j is not job)
        return ahead + (1 if self.busy and self.current is not job else 0)

    def _run(self) -> None:
        while not self._stopped:
            priority, n, fn, fut, job = self._queue.get()
            with self._lock:
                self._pending.pop(n, None)
            if fn is None:
                break
            if job is not None and job.cancelled:
                job.emit("cancelled")
                fut.set_result(None)
                continue
            self.current = job
            self.busy = True
            try:
                fut.set_result(fn())
            except BaseException as exc:  # noqa: BLE001
                fut.set_exception(exc)
            finally:
                self.current = None
                self.busy = False

    def stop(self) -> None:
        self._stopped = True
        self._queue.put((-1, -1, None, Future(), None))


class JobManager:
    def __init__(self, worker: GpuWorker, keep_seconds: float = 900):
        self.worker = worker
        self.jobs: dict[str, Job] = {}
        self.keep_seconds = keep_seconds
        self._lock = threading.Lock()

    def start(self, job: Job, fn: Callable[[Job], Any], priority: int = 10) -> Job:
        self._cleanup()
        with self._lock:
            self.jobs[job.id] = job

        def run() -> None:
            job.status = "running"
            try:
                fn(job)
                if job.status not in TERMINAL:
                    job.emit("cancelled" if job.cancelled else "done")
            except JobCancelled:
                job.emit("cancelled")
            except Exception as exc:  # noqa: BLE001
                log.exception("Job %s failed", job.id)
                job.emit("error", message=friendly_error(exc))

        self.worker.submit(run, priority=priority, job=job)
        job.emit("queued", position=self.worker.queue_position(job))
        return job

    def get(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)

    def cancel(self, job_id: str) -> bool:
        job = self.jobs.get(job_id)
        if not job:
            return False
        job.cancel_event.set()
        return True

    def _cleanup(self) -> None:
        cutoff = time.time() - self.keep_seconds
        with self._lock:
            for jid in [j.id for j in self.jobs.values() if j.finished and j.finished < cutoff]:
                del self.jobs[jid]


def friendly_error(exc: BaseException) -> str:
    text = str(exc) or exc.__class__.__name__
    lowered = text.lower()
    if "out of memory" in lowered:
        return "The graphics card ran out of memory. Close other GPU-heavy apps (games, video editors) or switch to the Faster model in Settings."
    return text


async def sse_events(
    events: EventLog,
    is_disconnected: Callable[[], Any],
    *,
    start_seq: int = 0,
    stop_on_terminal: bool = True,
    heartbeat: float = 15.0,
    should_stop: Callable[[], bool] | None = None,
) -> AsyncIterator[bytes]:
    seq = start_seq
    last_send = time.monotonic()
    yield b"retry: 2000\n\n"
    while True:
        if should_stop is not None and should_stop():
            return
        batch = events.since(seq)
        for ev in batch:
            seq = ev["seq"]
            yield f"id: {seq}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n".encode("utf-8")
            last_send = time.monotonic()
            if stop_on_terminal and ev["type"] in TERMINAL:
                return
        if not batch:
            if await is_disconnected():
                return
            if time.monotonic() - last_send > heartbeat:
                yield b": ping\n\n"
                last_send = time.monotonic()
            await asyncio.sleep(0.03)
