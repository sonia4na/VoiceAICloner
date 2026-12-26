"""Paths, settings and process environment."""

from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parents[1]
WEB_DIR = PACKAGE_DIR / "web"

DEFAULT_PORT = 7865
SAMPLE_RATE = 24000

LANGUAGES = [
    "Auto",
    "English",
    "Chinese",
    "Japanese",
    "Korean",
    "German",
    "French",
    "Russian",
    "Portuguese",
    "Spanish",
    "Italian",
]


def default_data_dir() -> Path:
    env = os.environ.get("VOICEAICLONER_DATA_DIR")
    if env:
        return Path(env).expanduser().resolve()
    if (PROJECT_ROOT / "pyproject.toml").exists():
        return PROJECT_ROOT / "data"
    return Path.home() / "VoiceAICloner" / "data"


class Paths:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.voices = self.root / "voices"
        self.history = self.root / "history"
        self.models = self.root / "models"
        self.logs = self.root / "logs"
        self.tmp = self.root / "tmp"
        self.settings = self.root / "settings.json"

    def ensure(self) -> "Paths":
        for p in (self.root, self.voices, self.history, self.models, self.logs, self.tmp):
            p.mkdir(parents=True, exist_ok=True)
        return self


def configure_environment(paths: Paths) -> None:
    """Must run before huggingface_hub / transformers are imported."""
    os.environ["HF_HOME"] = str(paths.models)
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    os.environ.setdefault("TRANSFORMERS_NO_ADVISORY_WARNINGS", "1")
    os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
    # We show our own download progress in the app; console progress bars are just noise.
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    os.environ.setdefault("FQWEN3TTS_QWENTTS_REF_CACHE_DIR", str(paths.models / "qwentts_refs"))


@dataclass
class Settings:
    model_key: str = "base-1.7b"
    language: str = "Auto"
    temperature: float = 0.9
    sentence_pause_ms: int = 250
    paragraph_pause_ms: int = 650
    normalize: bool = True
    clone_mode: str = "icl"
    auto_transcribe: bool = True
    default_voice_id: str | None = None
    last_voice_id: str | None = None
    first_run_complete: bool = False
    output_format: str = "wav"

    @classmethod
    def field_names(cls) -> set[str]:
        return {f.name for f in fields(cls)}


class SettingsStore:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self._settings = self._load()

    def _load(self) -> Settings:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return Settings()
        known = {k: v for k, v in raw.items() if k in Settings.field_names()}
        try:
            return Settings(**known)
        except TypeError:
            return Settings()

    def get(self) -> Settings:
        with self._lock:
            return Settings(**asdict(self._settings))

    def update(self, changes: dict[str, Any]) -> Settings:
        with self._lock:
            data = asdict(self._settings)
            for key, value in changes.items():
                if key in data:
                    data[key] = value
            self._settings = Settings(**data)
            write_json_atomic(self.path, asdict(self._settings))
            return Settings(**data)


def write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))
