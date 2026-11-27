"""Shared config and file helpers for the generators. Writes leave unchanged files untouched and never delete."""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
if not (HERE / "config.json").exists():
    raise SystemExit("config.json not found: copy config.example.json to config.json and set your paths.")
CONFIG = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
DATAPACKS = (HERE / CONFIG["datapacks_dir"]).resolve()
RESOURCEPACKS = (HERE / CONFIG["resourcepacks_dir"]).resolve()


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
    """The music discs in entry order, id -> song name, from the music_discs source folder."""
    mapping = read_json(Path(CONFIG["music_discs"]["source_dir"]) / "mapeamento.json")
    return {disc: info["nome_completo"] for disc, info in mapping.items()}
