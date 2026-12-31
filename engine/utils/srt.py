"""Dependency-free SRT parsing/formatting utilities used by the engine.

The engine only relies on the standard library for SRT handling so that it can
run in the same interpreter as any of the three projects (some of which do not
have ``pysrt`` installed).  The translation adapter still delegates actual SRT
reading to the translation project's own ``SRTReader``.
"""
from __future__ import annotations

import re
from pathlib import Path

from engine.core.exceptions import InputValidationError
from engine.models.schemas import SubtitleCue

_TIME_RE = re.compile(
    r"(?P<h1>\d{1,3}):(?P<m1>\d{2}):(?P<s1>\d{2})[,.](?P<ms1>\d{1,3})"
    r"\s*-->\s*"
    r"(?P<h2>\d{1,3}):(?P<m2>\d{2}):(?P<s2>\d{2})[,.](?P<ms2>\d{1,3})"
)


class SrtFormatError(ValueError):
    """Raised when an SRT document cannot be parsed."""


def _to_ms(hours: str, minutes: str, seconds: str, millis: str) -> int:
    ms = int(millis.ljust(3, "0")[:3])
    return ((int(hours) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + ms


def ms_to_srt_time(ms: int) -> str:
    if ms < 0:
        raise ValueError("milliseconds must be >= 0")
    hours, rem = divmod(int(ms), 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def parse_srt_text(text: str) -> list[SubtitleCue]:
    """Parse SRT text into cues.

    Handles UTF-8 BOMs, CRLF/LF, missing indices, position coordinates after
    the timestamp line and multi-line cue text.  Text lines are preserved
    verbatim (joined with ``\\n``); cue order and indices are preserved.
    """
    if text is None:
        raise SrtFormatError("SRT content is None")
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")

    blocks: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        if line.strip() == "":
            if current:
                blocks.append(current)
                current = []
        else:
            current.append(line)
    if current:
        blocks.append(current)

    cues: list[SubtitleCue] = []
    auto_index = 0
    for block_no, block in enumerate(blocks, start=1):
        # Locate the timing line. Standard SRT has it on line 2.
        timing_pos = None
        for pos in (1, 0):
            if pos < len(block) and _TIME_RE.search(block[pos]):
                timing_pos = pos
                break
        if timing_pos is None:
            raise SrtFormatError(
                f"Block {block_no}: no timing line found: {block[0][:80]!r}"
            )

        if timing_pos == 1:
            raw_index = block[0].strip()
            try:
                index = int(raw_index)
            except ValueError as exc:
                raise SrtFormatError(
                    f"Block {block_no}: invalid cue index {raw_index!r}"
                ) from exc
        else:
            index = auto_index + 1

        match = _TIME_RE.search(block[timing_pos])
        assert match is not None
        start_ms = _to_ms(match.group("h1"), match.group("m1"), match.group("s1"), match.group("ms1"))
        end_ms = _to_ms(match.group("h2"), match.group("m2"), match.group("s2"), match.group("ms2"))
        if end_ms < start_ms:
            raise SrtFormatError(
                f"Block {block_no} (cue {index}): end time is before start time"
            )
        cue_text = "\n".join(block[timing_pos + 1:]).strip("\n")
        cues.append(SubtitleCue(index=index, start_ms=start_ms, end_ms=end_ms, text=cue_text))
        auto_index = index
    return cues


def parse_srt_file(path: str | Path) -> list[SubtitleCue]:
    path = Path(path)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise InputValidationError(
            f"Cannot read SRT file: {path} ({exc})", code="SRT_UNREADABLE",
            details={"path": str(path)},
        ) from exc
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = raw.decode("cp1256")
        except UnicodeDecodeError as exc:
            raise SrtFormatError(f"Cannot decode SRT file {path} as UTF-8 or CP1256") from exc
    return parse_srt_text(text)


def format_srt_text(cues: list[SubtitleCue]) -> str:
    parts: list[str] = []
    for position, cue in enumerate(cues, start=1):
        if cue.index is None:  # pragma: no cover - defensive
            index = position
        else:
            index = int(cue.index)
        text = cue.text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
        parts.append(
            f"{index}\n{ms_to_srt_time(cue.start_ms)} --> {ms_to_srt_time(cue.end_ms)}\n{text}\n"
        )
    return "\n".join(parts)


def write_srt_file(path: str | Path, cues: list[SubtitleCue]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(format_srt_text(cues), encoding="utf-8", newline="\n")
    tmp.replace(path)
    return path


def cue_identities(cues: list[SubtitleCue]) -> list[tuple[int, int, int]]:
    return [cue.identity() for cue in cues]


def validate_translated_srt(
    source_cues: list[SubtitleCue],
    translated_cues: list[SubtitleCue],
) -> list[str]:
    """Return a list of structural problems (empty list == valid).

    Checks that indices and timestamps are identical to the source and that
    every source cue with text has a non-empty translation.
    """
    problems: list[str] = []
    if len(source_cues) != len(translated_cues):
        problems.append(
            f"cue count mismatch: source={len(source_cues)} translated={len(translated_cues)}"
        )
        return problems
    for src, dst in zip(source_cues, translated_cues):
        if src.index != dst.index:
            problems.append(f"index mismatch: source={src.index} translated={dst.index}")
        if src.start_ms != dst.start_ms or src.end_ms != dst.end_ms:
            problems.append(
                f"timestamp mismatch for cue {src.index}: "
                f"source={src.start_ms}-{src.end_ms} translated={dst.start_ms}-{dst.end_ms}"
            )
        if src.text.strip() and not dst.text.strip():
            problems.append(f"cue {src.index} has empty translated text")
    return problems
