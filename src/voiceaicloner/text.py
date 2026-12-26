"""Split long text into speakable segments with pauses."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

MAX_SEGMENT_CHARS = 250
DEFAULT_TAG_PAUSE_MS = 1000
MAX_TAG_PAUSE_MS = 10000

PAUSE_TAG = re.compile(r"\[\s*pause(?:\s+(\d+(?:\.\d+)?)\s*(ms|s|sec|secs|seconds?)?)?\s*\]", re.IGNORECASE)
_PARAGRAPH_SPLIT = re.compile(r"\n[ \t]*\n+")
_SENTENCE_END = re.compile(r"([.!?\u2026]+)([\"'\u201d\u2019)\]]*)(\s+)|([\u3002\uff01\uff1f]+)([\"'\u201d\u2019\u300d\u300f)\]]*)\s*")
_CLAUSE_BREAK = re.compile(r"(?<=[,;:\u2014\u2013\uff0c\u3001\uff1b\uff1a])\s*")
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uff00-\uffef]")
_ABBREVIATIONS = {
    "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "etc", "e.g", "i.e", "no", "mt",
    "inc", "ltd", "co", "fig", "approx", "dept", "est", "u.s", "u.k", "a.m", "p.m",
}


@dataclass
class Segment:
    index: int
    text: str
    pause_after_ms: int

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Plan:
    segments: list[Segment]
    lead_ms: int = 0

    def to_dict(self) -> dict:
        return {"lead_ms": self.lead_ms, "segments": [s.to_dict() for s in self.segments]}


def _pause_ms(value: str | None, unit: str | None) -> int:
    if value is None:
        return DEFAULT_TAG_PAUSE_MS
    amount = float(value)
    ms = amount if (unit or "").lower() == "ms" else amount * 1000
    return int(max(0, min(MAX_TAG_PAUSE_MS, ms)))


def split_sentences(text: str) -> list[str]:
    """Split a single line of text into sentences."""
    text = text.strip()
    if not text:
        return []
    sentences: list[str] = []
    start = 0
    for m in _SENTENCE_END.finditer(text):
        end = m.end()
        if m.group(1):
            punct_start = m.start(1)
            if m.group(1) == ".":
                word = re.search(r"([\w.]+)$", text[start:punct_start])
                w = word.group(1).lower() if word else ""
                if w in _ABBREVIATIONS or (len(w) == 1 and w.isalpha()):
                    continue
        piece = text[start:end].strip()
        if piece:
            sentences.append(piece)
        start = end
    tail = text[start:].strip()
    if tail:
        sentences.append(tail)
    return sentences


def _hard_split(sentence: str, limit: int) -> list[str]:
    if len(sentence) <= limit:
        return [sentence]
    parts: list[str] = []
    clauses = [c for c in _CLAUSE_BREAK.split(sentence) if c]
    current = ""
    for clause in clauses:
        candidate = f"{current} {clause}".strip() if current and not _CJK.search(clause[:1]) else current + clause
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            parts.append(current.strip())
        if len(clause) <= limit:
            current = clause
        else:
            words = _split_words(clause, limit)
            parts.extend(words[:-1])
            current = words[-1]
    if current.strip():
        parts.append(current.strip())
    return parts


def _split_words(text: str, limit: int) -> list[str]:
    words = text.split(" ")
    if len(words) == 1:
        return [text[i : i + limit] for i in range(0, len(text), limit)]
    out: list[str] = []
    current = ""
    for w in words:
        if len(w) > limit:
            if current:
                out.append(current)
                current = ""
            chunks = [w[i : i + limit] for i in range(0, len(w), limit)]
            out.extend(chunks[:-1])
            current = chunks[-1]
            continue
        candidate = f"{current} {w}".strip()
        if len(candidate) <= limit:
            current = candidate
        else:
            out.append(current)
            current = w
    if current:
        out.append(current)
    return out


def _pack(sentences: list[str], limit: int) -> list[str]:
    pieces: list[str] = []
    for s in sentences:
        pieces.extend(_hard_split(s, limit))
    packed: list[str] = []
    current = ""
    for p in pieces:
        joiner = "" if (_CJK.search(current[-1:]) if current else False) else " "
        candidate = (current + joiner + p).strip() if current else p
        if len(candidate) <= limit:
            current = candidate
        else:
            packed.append(current)
            current = p
    if current:
        packed.append(current)
    return packed


def plan_segments(
    text: str,
    *,
    max_chars: int = MAX_SEGMENT_CHARS,
    sentence_pause_ms: int = 250,
    paragraph_pause_ms: int = 650,
) -> Plan:
    """Turn free text into segments. Pause tags override the natural gap that follows them."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    line_pause_ms = (sentence_pause_ms + paragraph_pause_ms) // 2
    segments: list[Segment] = []
    lead_ms = 0
    pending_tag_ms: int | None = None

    def add_pause(ms: int) -> None:
        nonlocal lead_ms
        if segments:
            segments[-1].pause_after_ms = ms
        else:
            lead_ms = ms

    def add_text_block(block: str) -> None:
        nonlocal pending_tag_ms
        paragraphs = [p for p in _PARAGRAPH_SPLIT.split(block)]
        for p_idx, para in enumerate(paragraphs):
            if p_idx > 0 and segments and pending_tag_ms is None:
                segments[-1].pause_after_ms = max(segments[-1].pause_after_ms, paragraph_pause_ms)
            lines = [ln.strip() for ln in para.split("\n")]
            for l_idx, line in enumerate(lines):
                if not line:
                    continue
                if l_idx > 0 and segments and pending_tag_ms is None:
                    segments[-1].pause_after_ms = max(segments[-1].pause_after_ms, line_pause_ms)
                for chunk in _pack(split_sentences(line), max_chars):
                    if not re.search(r"\w", chunk):
                        continue
                    segments.append(Segment(len(segments), chunk, sentence_pause_ms))
                    pending_tag_ms = None

    pos = 0
    for m in PAUSE_TAG.finditer(text):
        add_text_block(text[pos : m.start()])
        ms = _pause_ms(m.group(1), m.group(2))
        pending_tag_ms = ms if pending_tag_ms is None else min(MAX_TAG_PAUSE_MS, pending_tag_ms + ms)
        add_pause(pending_tag_ms)
        pos = m.end()
    add_text_block(text[pos:])

    if segments and pending_tag_ms is None:
        segments[-1].pause_after_ms = 0
    return Plan(segments=segments, lead_ms=lead_ms)


def count_chars(text: str) -> tuple[int, int]:
    cjk = len(_CJK.findall(text))
    return len(text) - cjk, cjk


def max_new_tokens_for(text: str) -> int:
    """Generous cap on codec steps (12 per second of audio) to stop runaway generations."""
    latin, cjk = count_chars(text)
    est = 48 + 2.2 * latin + 8 * cjk
    return int(max(96, min(1200, est)))


def estimate_seconds(text: str) -> float:
    plan_text = PAUSE_TAG.sub(" ", text)
    latin, cjk = count_chars(plan_text)
    return latin / 14.0 + cjk / 4.5


def strip_tags(text: str) -> str:
    return re.sub(r"\s+", " ", PAUSE_TAG.sub(" ", text)).strip()
