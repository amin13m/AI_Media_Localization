"""Input directory discovery.

The engine only *understands* two processable inputs today:

* ``.srt`` subtitle files -> translation -> voice-over
* image files (``.png .jpg .jpeg .bmp .tif .tiff .webp``) -> OCR (optional)

Reference documents/audio are recorded in the manifest for traceability but
are not processed.  Video files are explicitly reported as unsupported and
no audio/video synchronization is attempted anywhere in the engine.
"""
from __future__ import annotations

from pathlib import Path

from engine.core.exceptions import InputValidationError
from engine.models.schemas import AssetKind, InputAsset, InputManifest, utc_now_iso
from engine.utils.files import sha256_file, sha256_json

SUBTITLE_EXTENSIONS = {".srt"}
UNSUPPORTED_SUBTITLE_EXTENSIONS = {".vtt", ".ass", ".ssa", ".sub", ".sbv"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}
REFERENCE_TEXT_EXTENSIONS = {".txt", ".md", ".json", ".csv", ".pdf", ".docx", ".rtf", ".html", ".htm"}
REFERENCE_AUDIO_EXTENSIONS = {".wav", ".mp3", ".flac", ".m4a", ".ogg", ".aac", ".opus"}
VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".wmv", ".ts", ".flv"}


def discover_inputs(input_dir: str | Path) -> InputManifest:
    input_path = Path(input_dir).expanduser()
    if not input_path.exists():
        raise InputValidationError(
            f"Input directory not found: {input_path}",
            code="INPUT_DIR_NOT_FOUND", details={"input_dir": str(input_path)},
        )
    input_path = input_path.resolve()
    if not input_path.is_dir():
        raise InputValidationError(
            f"Input path is not a directory: {input_path}",
            code="INPUT_NOT_A_DIRECTORY", details={"input_dir": str(input_path)},
        )

    manifest = InputManifest(input_dir=str(input_path), discovered_at=utc_now_iso())
    hashed: list[tuple[str, str]] = []

    files = sorted(
        (p for p in input_path.rglob("*") if p.is_file()),
        key=lambda p: p.relative_to(input_path).as_posix().lower(),
    )
    for path in files:
        rel = path.relative_to(input_path)
        if any(part.startswith(".") or part == "__pycache__" for part in rel.parts):
            continue
        rel_posix = rel.as_posix()
        suffix = path.suffix.lower()
        try:
            size = path.stat().st_size
        except OSError:
            manifest.ignored_files.append(rel_posix)
            continue

        if suffix in SUBTITLE_EXTENSIONS:
            asset = InputAsset(
                kind=AssetKind.SUBTITLE, path=str(path), name=path.name,
                relative_path=rel_posix, size_bytes=size, supported=True,
                note="translated to Persian and used for voice-over",
            )
        elif suffix in IMAGE_EXTENSIONS:
            asset = InputAsset(
                kind=AssetKind.IMAGE, path=str(path), name=path.name,
                relative_path=rel_posix, size_bytes=size, supported=True,
                note="processed by the optional OCR stage when enabled",
            )
        elif suffix in REFERENCE_AUDIO_EXTENSIONS:
            asset = InputAsset(
                kind=AssetKind.AUDIO, path=str(path), name=path.name,
                relative_path=rel_posix, size_bytes=size, supported=False,
                note="reference audio only; not processed by the engine",
            )
        elif suffix in REFERENCE_TEXT_EXTENSIONS:
            asset = InputAsset(
                kind=AssetKind.TEXT, path=str(path), name=path.name,
                relative_path=rel_posix, size_bytes=size, supported=False,
                note="reference document only; not processed by the engine",
            )
        else:
            manifest.ignored_files.append(rel_posix)
            if suffix in VIDEO_EXTENSIONS:
                manifest.warnings.append(
                    "video file ignored (video processing and audio/video synchronization are not implemented): "
                    f"{rel_posix}"
                )
            elif suffix in UNSUPPORTED_SUBTITLE_EXTENSIONS:
                manifest.warnings.append(
                    f"unsupported subtitle format ignored (only .srt is supported): {rel_posix}"
                )
            continue

        manifest.assets.append(asset)
        if asset.supported:
            hashed.append((rel_posix, sha256_file(path)))

    if len(manifest.subtitles) > 1:
        primary = manifest.subtitles[0]
        extras = ", ".join(a.relative_path for a in manifest.subtitles[1:])
        manifest.warnings.append(
            f"multiple subtitle files found; only the first one ('{primary.relative_path}') is processed, "
            f"ignored: {extras}"
        )

    manifest.fingerprint = (
        sha256_json({"files": hashed, "engine_input_schema": 1}) if hashed else None
    )
    return manifest


def manifest_summary(manifest: InputManifest) -> dict:
    """Compact JSON-serialisable summary stored in the job record."""
    return {
        "input_dir": manifest.input_dir,
        "discovered_at": manifest.discovered_at,
        "fingerprint": manifest.fingerprint,
        "counts": {
            "subtitles": len(manifest.subtitles),
            "images": len(manifest.images),
            "references": len(manifest.references),
            "ignored": len(manifest.ignored_files),
        },
        "primary_subtitle": manifest.subtitles[0].relative_path if manifest.subtitles else None,
        "assets": [a.to_dict() for a in manifest.assets],
        "ignored_files": list(manifest.ignored_files),
        "warnings": list(manifest.warnings),
    }
