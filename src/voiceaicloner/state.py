"""Application state shared by API routes."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from .config import Paths, SettingsStore, configure_environment, default_data_dir
from .downloads import DownloadManager
from .engine.manager import EngineManager
from .jobs import EventLog, GpuWorker, JobManager
from .storage import HistoryStore, VoiceStore
from .transcribe import Transcriber

log = logging.getLogger(__name__)


class AppState:
    def __init__(self, data_dir: Path | None = None, fake: bool | None = None):
        self.paths = Paths(data_dir or default_data_dir()).ensure()
        configure_environment(self.paths)
        self.fake = bool(int(os.environ.get("VOICEAICLONER_FAKE_ENGINE", "0"))) if fake is None else fake
        self.settings = SettingsStore(self.paths.settings)
        self.events = EventLog(maxlen=200)
        self.voices = VoiceStore(self.paths.voices)
        self.history = HistoryStore(self.paths.history)
        self.worker = GpuWorker()
        self.jobs = JobManager(self.worker)
        self.downloads = DownloadManager(self.paths, self.events, fake=self.fake)
        self.engine = EngineManager(self.events, self.downloads, fake=self.fake)
        self.transcriber = Transcriber(self.downloads, fake=self.fake)
        self.transcriber.submit_unload = lambda: self.worker.submit(self.transcriber.unload_if_idle, priority=30)
        self.port: int | None = None
        self.server: Any = None
        self.shutdown_requested = False

    def stopping(self) -> bool:
        """True once the app is quitting, so long-lived event streams can end and let the server exit."""
        return self.shutdown_requested or bool(getattr(self.server, "should_exit", False))

    def preload(self) -> None:
        """Warm the default model in the background so the first generation is quick."""
        s = self.settings.get()

        def task() -> None:
            try:
                backend = self.engine.files_backend
                if self.downloads.is_installed(s.model_key, backend):
                    self.engine.ensure(s.model_key)
            except Exception:  # noqa: BLE001
                log.exception("Preload failed")

        self.worker.submit(task, priority=20)

    def close(self) -> None:
        self.worker.stop()
