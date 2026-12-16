"""Shared config (config.json, and this computer's folders in paths.json) and file helpers for the generators. Writes leave unchanged files untouched and never delete."""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
if not (HERE / "paths.json").exists():
    raise SystemExit("paths.json not found: copy paths.example.json to paths.json and set your paths.")
CONFIG = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
PATHS = json.loads((HERE / "paths.json").read_text(encoding="utf-8"))
DATAPACKS = (HERE / PATHS["datapacks_dir"]).resolve()
RESOURCEPACKS = (HERE / PATHS["resourcepacks_dir"]).resolve()


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_text(path: Path, text: str, final_newline: bool | None = None) -> None:
    """Writes LF text, keeping the existing file's final newline (or `final_newline` for new files)."""
    old = path.read_bytes().replace(b"\r\n", b"\n").decode("utf-8") if path.exists() else None
    if final_newline is None:
        final_newline = old.endswith("\n") if old is not None else text.endswith("\n")
    text = text.rstrip("\n") + ("\n" if final_newline else "")
    if old == text:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def write_json(path: Path, data, indent) -> None:
    write_text(path, json.dumps(data, indent=indent, ensure_ascii=False))


def write_bytes(path: Path, data: bytes) -> None:
    if path.exists() and path.read_bytes() == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def merge(old: dict, new: dict) -> dict:
    """Puts the generated keys, in entry order, where the first of them already was; keeps every other key."""
    result = {}
    for key, value in old.items():
        if key in new:
            result |= new
        elif key not in result:
            result[key] = value
    return result | new


def disc_songs() -> dict:
    """The music discs in entry order, id -> song name, from music_discs.list."""
    return read_json(HERE / CONFIG["music_discs"]["list"])
