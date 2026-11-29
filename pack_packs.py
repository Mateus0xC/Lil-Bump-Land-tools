"""Builds release zips into the output folder. Paths and names come from config.json.

output/data/       every folder in datapacks_dir, zipped (existing .zip files are copied as-is)
output/resources/  merged_resourcepack: its sources merged into one zip. A source is a folder or
                   .zip, either a name inside resourcepacks_dir or an absolute path. The optional
                   "icon" (same path rules) becomes the zip's pack.png.

- Folder contents go at the root of the zip (no wrapping folder).
- Anything listed in "exclude" (e.g. .git, spyglass.json) is left out.
- Item definitions that several packs select on the same property (e.g. items/painting.json) keep every pack's cases.
- Files in "keep_first" keep the first pack's version, for a pack whose file only works with the files of an
  earlier one (e.g. a blockstate using another pack's textures).
"""

import json
import shutil
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
if not (HERE / "config.json").exists():
    raise SystemExit("config.json not found: copy config.example.json to config.json and set your paths.")
CONFIG = json.loads((HERE / "config.json").read_text(encoding="utf-8"))

# Relative paths in config.json are relative to this script's folder
SOURCE = (HERE / CONFIG["datapacks_dir"]).resolve()
RESOURCEPACKS = (HERE / CONFIG["resourcepacks_dir"]).resolve()
OUTPUT = (HERE / CONFIG["output_dir"]).resolve()
EXCLUDE = set(CONFIG["exclude"])

MERGED_NAME = CONFIG["merged_resourcepack"]["name"]
MERGED_SOURCES = CONFIG["merged_resourcepack"]["sources"]
MERGED_DESCRIPTION = CONFIG["merged_resourcepack"]["description"]
MERGED_ICON = CONFIG["merged_resourcepack"].get("icon")
KEEP_FIRST = set(CONFIG["merged_resourcepack"].get("keep_first", []))


def iter_files(folder: Path):
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder)
        if EXCLUDE.intersection(rel.parts) or not path.is_file():
            continue
        yield rel.as_posix(), path


def read_pack(pack: Path):
    """Yields (relative path, bytes) for every file in a pack folder or .zip."""
    if pack.suffix.lower() == ".zip":
        with zipfile.ZipFile(pack) as zf:
            for info in zf.infolist():
                if info.is_dir() or EXCLUDE.intersection(info.filename.split("/")):
                    continue
                yield info.filename, zf.read(info)
    else:
        for rel, path in iter_files(pack):
            yield rel, path.read_bytes()


def zip_folder(folder: Path, dest: Path) -> None:
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel, path in iter_files(folder):
            zf.write(path, rel)


def merge_dicts(dict1, dict2):
    for k, v in dict2.items():
        if isinstance(v, dict) and isinstance(dict1.get(k), dict):
            merge_dicts(dict1[k], v)
        elif isinstance(v, list) and isinstance(dict1.get(k), list):
            # For lists (e.g. overrides), append only the new items
            dict1[k].extend(x for x in v if x not in dict1[k])
        else:
            dict1[k] = v
    return dict1


def is_mergeable(rel: str) -> bool:
    """Files that combine across packs. Anything else (models, blockstates...) is replaced whole,
    since deep-merging those would e.g. concatenate model elements."""
    if rel in ("pack.mcmeta",) or rel.endswith("/sounds.json"):
        return True
    parts = rel.split("/")
    return rel.endswith(".json") and len(parts) > 3 and parts[2] in ("lang", "font", "atlases")


def is_item_definition(rel: str) -> bool:
    parts = rel.split("/")
    return rel.endswith(".json") and len(parts) > 3 and parts[2] == "items"


def short_id(value):
    return value.removeprefix("minecraft:") if isinstance(value, str) else value


def merge_item_definitions(old: dict, new: dict):
    """Two item definitions that both select on the same property (e.g. the painting variant) keep the cases of
    both; the later pack wins for a case value both define. Returns None when they can't be combined."""
    a, b = old.get("model", {}), new.get("model", {})
    if not all(short_id(m.get("type")) == "select" for m in (a, b)):
        return None
    if any(short_id(a.get(key)) != short_id(b.get(key)) for key in ("property", "component")):
        return None

    def whens(case):
        return {short_id(w) for w in (case["when"] if isinstance(case["when"], list) else [case["when"]])}

    taken = set().union(*(whens(case) for case in b.get("cases", [])))
    merged = dict(b, cases=b.get("cases", []) + [case for case in a.get("cases", []) if not whens(case) & taken])
    return dict(new, model=merged)


def merge_packs(packs: list[Path], dest: Path) -> None:
    """Later packs overwrite earlier ones; lang/font/atlases/sounds.json/pack.mcmeta are deep-merged, and item
    definitions selecting on the same property keep the cases of both."""
    files: dict[str, bytes] = {}
    for pack in packs:
        for rel, data in read_pack(pack):
            if rel in files and rel in KEEP_FIRST:
                continue
            if rel in files and is_item_definition(rel):
                try:
                    merged = merge_item_definitions(json.loads(files[rel]), json.loads(data))
                    if merged is not None:
                        data = json.dumps(merged, indent=2, ensure_ascii=False).encode()
                except (ValueError, AttributeError, KeyError) as e:
                    print(f"  warning: couldn't merge {rel}, overwriting ({e})")
            elif rel in files and is_mergeable(rel):
                try:
                    d1, d2 = json.loads(files[rel]), json.loads(data)
                    if isinstance(d1, dict) and isinstance(d2, dict):
                        data = json.dumps(merge_dicts(d1, d2), indent=2, ensure_ascii=False).encode()
                except ValueError as e:
                    print(f"  warning: couldn't merge {rel}, overwriting ({e})")
            files[rel] = data

    if "pack.mcmeta" in files:
        try:
            mcmeta = json.loads(files["pack.mcmeta"])
            mcmeta["pack"]["description"] = MERGED_DESCRIPTION
            entries = mcmeta.get("overlays", {}).get("entries")
            if entries:
                # Same overlay directory declared by several packs: keep the last pack's entry
                mcmeta["overlays"]["entries"] = list({e["directory"]: e for e in entries}.values())
            files["pack.mcmeta"] = json.dumps(mcmeta, indent=2, ensure_ascii=False).encode()
        except (ValueError, KeyError, TypeError):
            pass

    if MERGED_ICON:
        files["pack.png"] = (RESOURCEPACKS / MERGED_ICON).read_bytes()

    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel, data in sorted(files.items()):
            zf.writestr(rel, data)


def main() -> None:
    if OUTPUT.exists():
        shutil.rmtree(OUTPUT)
    data_out = OUTPUT / "data"
    resources_out = OUTPUT / "resources"
    data_out.mkdir(parents=True)
    resources_out.mkdir()

    print("Datapacks:")
    for entry in sorted(SOURCE.iterdir()):
        if entry == HERE:
            continue
        if entry.is_dir():
            zip_folder(entry, data_out / f"{entry.name}.zip")
            print(f"  zipped  {entry.name}")
        elif entry.suffix.lower() == ".zip":
            shutil.copy2(entry, data_out / entry.name)
            print(f"  copied  {entry.name}")

    print("Resourcepacks:")
    merge_packs([RESOURCEPACKS / name for name in MERGED_SOURCES], resources_out / f"{MERGED_NAME}.zip")
    print(f"  merged  {' + '.join(Path(name).name for name in MERGED_SOURCES)} -> {MERGED_NAME}")

    print(f"\nDone -> {OUTPUT}")


if __name__ == "__main__":
    main()
