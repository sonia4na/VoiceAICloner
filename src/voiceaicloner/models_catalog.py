"""Catalog of downloadable models."""

from __future__ import annotations

from dataclasses import dataclass, field

GGUF_REPO = "Serveurperso/Qwen3-TTS-GGUF"
GGUF_QUANT = "BF16"


@dataclass(frozen=True)
class ModelSpec:
    key: str
    repo_id: str
    kind: str  # "base" | "design" | "asr"
    label: str
    description: str
    size_mb: int
    gguf_talker: str | None = None
    optional: bool = False
    tags: tuple[str, ...] = field(default_factory=tuple)


CATALOG: dict[str, ModelSpec] = {
    spec.key: spec
    for spec in [
        ModelSpec(
            key="base-1.7b",
            repo_id="Qwen/Qwen3-TTS-12Hz-1.7B-Base",
            kind="base",
            label="Best quality",
            description="Qwen3-TTS 1.7B — the most natural and most similar voice clones.",
            size_mb=4230,
            gguf_talker="qwen-talker-1.7b-base",
            tags=("recommended",),
        ),
        ModelSpec(
            key="base-0.6b",
            repo_id="Qwen/Qwen3-TTS-12Hz-0.6B-Base",
            kind="base",
            label="Faster",
            description="Qwen3-TTS 0.6B — smaller and quicker, slightly less accurate voice match.",
            size_mb=2340,
            gguf_talker="qwen-talker-0.6b-base",
        ),
        ModelSpec(
            key="design-1.7b",
            repo_id="Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign",
            kind="design",
            label="Voice Design",
            description="Invent a brand-new voice from a text description.",
            size_mb=4210,
            gguf_talker="qwen-talker-1.7b-voicedesign",
            optional=True,
        ),
        ModelSpec(
            key="whisper",
            repo_id="openai/whisper-large-v3-turbo",
            kind="asr",
            label="Auto-transcribe",
            description="Whisper large-v3-turbo — writes down what you said in your recording.",
            size_mb=1550,
            optional=True,
        ),
    ]
}


def get_spec(key: str) -> ModelSpec:
    try:
        return CATALOG[key]
    except KeyError:
        raise KeyError(f"Unknown model '{key}'") from None


def download_plan(spec: ModelSpec, backend: str) -> tuple[str, list[str] | None]:
    """Return (repo_id, filenames or None for the whole repo) needed for a backend."""
    if backend == "ggml" and spec.gguf_talker:
        return GGUF_REPO, [
            f"{spec.gguf_talker}-{GGUF_QUANT}.gguf",
            f"qwen-tokenizer-12hz-{GGUF_QUANT}.gguf",
        ]
    return spec.repo_id, None


IGNORED_FILES = {".gitattributes", "README.md"}
