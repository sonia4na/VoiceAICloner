"""Model downloads with progress, stored in the Hugging Face cache under data/models."""

from __future__ import annotations

import logging
import shutil
import threading
import time
from pathlib import Path

from .config import Paths, read_json, write_json_atomic
from .jobs import EventLog
from .models_catalog import CATALOG, IGNORED_FILES, ModelSpec, download_plan, get_spec

log = logging.getLogger(__name__)


class ModelMissing(Exception):
    def __init__(self, key: str):
        self.key = key
        super().__init__(f"The model '{get_spec(key).label}' is not downloaded yet.")


def _repo_cache_dir(paths: Paths, repo_id: str) -> Path:
    return paths.models / "hub" / ("models--" + repo_id.replace("/", "--"))


class DownloadManager:
    def __init__(self, paths: Paths, events: EventLog, fake: bool = False):
        self.paths = paths
        self.events = events
        self.fake = fake
        self.state: dict[str, dict] = {}
        self._cancel: dict[str, threading.Event] = {}
        self._lock = threading.Lock()
        self.markers = paths.models / "installed"

    def _marker(self, key: str, backend: str) -> Path:
        variant = "gguf" if backend == "ggml" and get_spec(key).gguf_talker else "hf"
        return self.markers / f"{key}.{variant}.json"

    def is_installed(self, key: str, backend: str) -> bool:
        if self.fake:
            return (self.markers / f"{key}.fake").exists()
        marker = self._marker(key, backend)
        if not marker.is_file():
            return False
        try:
            data = read_json(marker)
        except (OSError, ValueError):
            return False
        return all(Path(p).is_file() for p in data.get("files", []))

    def local_path(self, key: str) -> str:
        """Snapshot directory of a fully downloaded HF repo (torch/reference backends, Whisper)."""
        data = read_json(self._marker(key, "torch"))
        return data["snapshot"]

    def status(self, key: str, backend: str) -> dict:
        spec = get_spec(key)
        st = dict(self.state.get(key, {}))
        return {
            "key": key,
            "label": spec.label,
            "description": spec.description,
            "kind": spec.kind,
            "size_mb": spec.size_mb,
            "optional": spec.optional,
            "tags": list(spec.tags),
            "installed": self.is_installed(key, backend),
            "downloading": st.get("status") == "downloading",
            "progress": st.get("progress", 0.0),
            "downloaded_mb": st.get("downloaded_mb", 0),
            "total_mb": st.get("total_mb", spec.size_mb),
            "speed_mbps": st.get("speed_mbps", 0.0),
            "eta_s": st.get("eta_s"),
            "error": st.get("error"),
        }

    def all_status(self, backend: str) -> list[dict]:
        return [self.status(k, backend) for k in CATALOG]

    def _update(self, key: str, backend: str, **changes) -> None:
        with self._lock:
            self.state.setdefault(key, {}).update(changes)
        self.events.emit("download", model=self.status(key, backend))

    def start(self, key: str, backend: str) -> dict:
        spec = get_spec(key)
        with self._lock:
            if self.state.get(key, {}).get("status") == "downloading":
                return self.status(key, backend)
            self.state[key] = {"status": "downloading", "progress": 0.0, "error": None}
            self._cancel[key] = threading.Event()
        threading.Thread(target=self._run, args=(spec, backend), name=f"download-{key}", daemon=True).start()
        return self.status(key, backend)

    def cancel(self, key: str) -> None:
        ev = self._cancel.get(key)
        if ev:
            ev.set()

    def _run(self, spec: ModelSpec, backend: str) -> None:
        key = spec.key
        try:
            if self.fake:
                self._run_fake(spec, backend)
                return
            self._download(spec, backend)
            self._update(key, backend, status="done", progress=1.0, eta_s=0)
        except _Cancelled:
            self._update(key, backend, status="cancelled", progress=0.0)
        except Exception as exc:  # noqa: BLE001
            log.exception("Download of %s failed", key)
            self._update(key, backend, status="error", error=_friendly_download_error(exc))

    def _run_fake(self, spec: ModelSpec, backend: str) -> None:
        for i in range(1, 11):
            time.sleep(0.05)
            self._update(spec.key, backend, progress=i / 10, downloaded_mb=spec.size_mb * i // 10, total_mb=spec.size_mb)
        self.markers.mkdir(parents=True, exist_ok=True)
        (self.markers / f"{spec.key}.fake").write_text("ok")
        self._update(spec.key, backend, status="done", progress=1.0)

    def _download(self, spec: ModelSpec, backend: str) -> None:
        from huggingface_hub import HfApi, hf_hub_download

        repo_id, wanted = download_plan(spec, backend)
        info = HfApi().model_info(repo_id, files_metadata=True)
        files = [
            (s.rfilename, int(s.size or 0))
            for s in info.siblings
            if (wanted is None and s.rfilename not in IGNORED_FILES) or (wanted is not None and s.rfilename in wanted)
        ]
        if wanted and len(files) != len(wanted):
            raise RuntimeError(f"Some model files are missing from {repo_id}.")
        total = sum(size for _, size in files) or 1
        cancel = self._cancel[spec.key]
        blobs = _repo_cache_dir(self.paths, repo_id) / "blobs"
        done_bytes = 0
        stop = threading.Event()
        samples: list[tuple[float, int]] = []
        smoothed = [0.0]

        def poll() -> None:
            while not stop.wait(0.5):
                partial = 0
                if blobs.exists():
                    for p in blobs.glob("*.incomplete"):
                        try:
                            partial += p.stat().st_size
                        except OSError:
                            pass
                current = min(total, done_bytes + partial)
                now = time.monotonic()
                samples.append((now, current))
                # Xet storage reports progress in large chunks, so average over a long
                # window and then smooth again to keep speed/ETA from jumping around.
                while samples and now - samples[0][0] > 15:
                    samples.pop(0)
                window = 0.0
                if len(samples) > 1 and samples[-1][0] > samples[0][0]:
                    window = (samples[-1][1] - samples[0][1]) / (samples[-1][0] - samples[0][0])
                smoothed[0] = window if smoothed[0] == 0 else 0.85 * smoothed[0] + 0.15 * window
                speed = smoothed[0]
                eta = (total - current) / speed if speed > 1 else None
                self._update(
                    spec.key,
                    backend,
                    progress=round(current / total, 4),
                    downloaded_mb=int(current / 1e6),
                    total_mb=int(total / 1e6),
                    speed_mbps=round(speed / 1e6, 1),
                    eta_s=int(eta) if eta else None,
                )

        poller = threading.Thread(target=poll, daemon=True)
        poller.start()
        local_files = []
        try:
            for name, size in files:
                if cancel.is_set():
                    raise _Cancelled()
                path = hf_hub_download(repo_id, name)
                local_files.append(path)
                done_bytes += size
        finally:
            stop.set()
            poller.join(timeout=2)

        names = [n for n, _ in files]
        anchor = names.index("config.json") if "config.json" in names else 0
        snapshot = str(Path(local_files[anchor]).parent)
        write_json_atomic(self._marker(spec.key, backend), {"repo_id": repo_id, "sha": info.sha, "snapshot": snapshot, "files": local_files})

    def delete(self, key: str, backend: str) -> None:
        spec = get_spec(key)
        if self.fake:
            (self.markers / f"{key}.fake").unlink(missing_ok=True)
            self.events.emit("download", model=self.status(key, backend))
            return
        marker = self._marker(key, backend)
        repo_id, wanted = download_plan(spec, backend)
        if wanted is None:
            shutil.rmtree(_repo_cache_dir(self.paths, repo_id), ignore_errors=True)
        elif marker.is_file():
            talker = read_json(marker)["files"][0]
            p = Path(talker)
            real = p.resolve()
            p.unlink(missing_ok=True)
            if real != p:
                real.unlink(missing_ok=True)
        marker.unlink(missing_ok=True)
        with self._lock:
            self.state.pop(key, None)
        self.events.emit("download", model=self.status(key, backend))

    def disk_usage(self) -> int:
        total = 0
        if self.paths.models.exists():
            for p in self.paths.models.rglob("*"):
                if p.is_file():
                    total += p.stat().st_size
        return total


class _Cancelled(Exception):
    pass


def _friendly_download_error(exc: Exception) -> str:
    text = str(exc)
    low = text.lower()
    if "connection" in low or "resolve" in low or "timed out" in low or "offline" in low:
        return "Couldn't reach Hugging Face. Check your internet connection and try again."
    if "no space" in low or "disk" in low:
        return "Not enough disk space for this model."
    return text or exc.__class__.__name__
