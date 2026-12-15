"""Builds the Iris raycast library (github.com/Aeldrion/Iris) for the Minecraft version in config.json and embeds it
in the datapack under its own namespace. Paths come from config.json ("iris" and "minecraft").

Run it again after changing minecraft.version. It always takes the latest Iris and IrisDataGen; when the result
differs from what the datapack had, it lists every function that uses the library, to test them. Needs git, uv and the Java version IrisDataGen asks for (set
iris.java_home if it isn't JAVA_HOME). The sources are cloned into .iris/, which git ignores. Keep this folder outside
the world: .iris/ holds a link to the launcher's libraries, and Minecraft won't open a world with a link inside.

1. IrisDataGen reads every block state's shape from the client jar: once the collision shapes, for the tag of
   blocks without collision (iris.no_collision_tag), and once the outline shapes, which Iris is built from, so thin
   blocks like signs and banners are hit.
2. Iris is built with beet.
3. Its iris namespace is renamed (iris.namespace), so it can't clash with another copy of Iris, and its predicates
   are written in the current format.
4. The block states also go to wrench.block_properties, which wrench.py reads.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from common import CONFIG, DATAPACKS, HERE, read_json, write_bytes, write_json, write_text

SETTINGS = CONFIG["iris"]
LAUNCHER = Path(CONFIG["minecraft"]["launcher_dir"])
VERSION = CONFIG["minecraft"]["version"]
DATAPACK = DATAPACKS / SETTINGS["datapack"]
NAMESPACE = SETTINGS["namespace"]
WORK = HERE / ".iris"
IRIS = WORK / "Iris"
DATAGEN = WORK / "IrisDataGen"
EXTRACT = DATAGEN / "app/src/main/java/com/ael/Extract.java"
OUTLINE = "blockState.getShape(EmptyBlockGetter.INSTANCE, BlockPos.ZERO)"
COLLISION = "blockState.getCollisionShape(EmptyBlockGetter.INSTANCE, BlockPos.ZERO)"


def run(command: list, cwd: Path, env: dict | None = None) -> None:
    print("  >", " ".join(str(c) for c in command))
    result = subprocess.run(command, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace")
    if result.returncode:
        print(result.stdout[-4000:])
        sys.exit(f"failed: {' '.join(str(c) for c in command)}")


def clone(url: str, folder: Path, branch: str) -> None:
    if not folder.exists():
        run(["git", "clone", "-q", "-b", branch, url, folder.name], WORK)
    else:
        run(["git", "checkout", "-q", "--", "."], folder)
        run(["git", "fetch", "-q", "origin", branch], folder)
        run(["git", "checkout", "-q", "-B", branch, f"origin/{branch}"], folder)
    latest = subprocess.run(["git", "log", "-1", "--format=%h %cs %s"], cwd=folder, capture_output=True, text=True,
                            encoding="utf-8").stdout.strip()
    print(f"  {folder.name} {branch}: {latest}")


def snapshot(*paths: Path) -> dict:
    files = [f for path in paths for f in ([path] if path.is_file() else path.rglob("*") if path.exists() else [])]
    return {f.as_posix(): f.read_bytes().replace(b"\r\n", b"\n") for f in files if f.is_file()}


def minecraft_dir() -> Path:
    """A folder laid out like .minecraft (versions/<v>/<v>.jar and .json, libraries/), which IrisDataGen reads."""
    if (LAUNCHER / f"versions/{VERSION}/{VERSION}.jar").exists():
        return LAUNCHER
    # Prism Launcher / MultiMC: build one from the launcher's meta and libraries
    meta_file = LAUNCHER / f"meta/net.minecraft/{VERSION}.json"
    jar = LAUNCHER / f"libraries/com/mojang/minecraft/{VERSION}/minecraft-{VERSION}-client.jar"
    if not (meta_file.exists() and jar.exists()):
        sys.exit(f"Minecraft {VERSION} not found in {LAUNCHER}; open that version once in the launcher")
    folder = WORK / "minecraft"
    version_dir = folder / f"versions/{VERSION}"
    version_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(jar, version_dir / f"{VERSION}.jar")
    meta = read_json(meta_file)
    libraries = list(meta["libraries"])
    for requirement in meta.get("requires", []):
        extra = LAUNCHER / f"meta/{requirement['uid']}/{requirement.get('equals', requirement.get('suggests'))}.json"
        if extra.exists():
            libraries += read_json(extra).get("libraries", [])
    found = []
    for library in libraries:
        group, artifact, version, *classifier = library["name"].split(":")
        path = f"{group.replace('.', '/')}/{artifact}/{version}/{artifact}-{version}{''.join('-' + c for c in classifier)}.jar"
        if (LAUNCHER / "libraries" / path).exists():
            found.append({"name": library["name"], "downloads": {"artifact": {"path": path}}})
    write_json(version_dir / f"{VERSION}.json", {"id": VERSION, "libraries": found}, 1)
    link = folder / "libraries"
    if not link.exists():
        if os.name == "nt":
            run(["cmd", "/c", "mklink", "/J", str(link), str(LAUNCHER / "libraries")], folder)
        else:
            link.symlink_to(LAUNCHER / "libraries", target_is_directory=True)
    return folder


def shapes(kind: str, mc_dir: Path, env: dict) -> dict:
    source = EXTRACT.read_text(encoding="utf-8")
    if OUTLINE not in source:
        sys.exit(f"IrisDataGen changed: {EXTRACT.name} no longer calls {OUTLINE}")
    try:
        if kind == "collision":
            EXTRACT.write_text(source.replace(OUTLINE, COLLISION), encoding="utf-8")
        gradle = DATAGEN / ("gradlew.bat" if os.name == "nt" else "gradlew")
        run([str(gradle), "run", "--no-daemon", "-q", f"-PmcVersion={VERSION}", f"-PmcDir={mc_dir}"], DATAGEN, env)
    finally:
        EXTRACT.write_text(source, encoding="utf-8")
    return read_json(DATAGEN / "app/generated/blocks.json")


def embed() -> None:
    source = IRIS / "build/iris_data_pack/data/iris"
    destination = DATAPACK / "data" / NAMESPACE
    if destination.exists():
        shutil.rmtree(destination)
    word = re.compile(r"\biris\b")
    for file in source.rglob("*"):
        if file.is_file():
            text = word.sub(NAMESPACE, file.read_text(encoding="utf-8"))
            if file.parent.name == "predicate":
                text = text.replace('"condition":', '"type":').replace('"flags":', '"minecraft:flags":')
            write_bytes(destination / file.relative_to(source), text.replace("\r\n", "\n").encode("utf-8"))
    write_bytes(destination / "LICENSE", (IRIS / "LICENSE").read_bytes().replace(b"\r\n", b"\n"))

    load = DATAPACK / "data/minecraft/tags/function/load.json"
    tag = read_json(load)
    if f"{NAMESPACE}:setup/load" not in tag["values"]:
        tag["values"].insert(0, f"{NAMESPACE}:setup/load")
        write_json(load, tag, 4)

    # every #namespace:... tag referenced must exist, or the world won't load
    existing = {f"#{NAMESPACE}:{p.relative_to(destination / 'tags' / registry).with_suffix('').as_posix()}"
                for registry in ("block", "entity_type") for p in (destination / "tags" / registry).rglob("*.json")}
    used = set()
    for file in destination.rglob("*"):
        if file.suffix in (".json", ".mcfunction"):
            used |= set(re.findall(rf"#{NAMESPACE}:[a-z0-9_/]+", file.read_text(encoding="utf-8")))
    if used - existing:
        sys.exit(f"missing tags: {sorted(used - existing)}")
    print(f"  {sum(1 for p in destination.rglob('*') if p.is_file())} files in data/{NAMESPACE}")


def main() -> None:
    WORK.mkdir(exist_ok=True)
    print("sources")
    clone("https://github.com/Aeldrion/Iris.git", IRIS, SETTINGS["iris_branch"])
    clone("https://github.com/Aeldrion/IrisDataGen.git", DATAGEN, SETTINGS["datagen_branch"])
    env = dict(os.environ)
    if SETTINGS.get("java_home"):
        env["JAVA_HOME"] = SETTINGS["java_home"]
    mc_dir = minecraft_dir()

    print("collision shapes")
    collision = shapes("collision", mc_dir, env)
    namespace, _, path = SETTINGS["no_collision_tag"].partition(":")
    no_collision_tag = DATAPACK / f"data/{namespace}/tags/block/{path}.json"
    before = snapshot(DATAPACK / "data" / NAMESPACE, no_collision_tag)
    no_collision = sorted(b for b, states in collision.items() if all(s["shape"] == "[]" for s in states))
    write_json(no_collision_tag, {"values": no_collision}, 4)
    print(f"  {len(no_collision)} blocks in #{SETTINGS['no_collision_tag']}")

    print("outline shapes")
    outline = shapes("outline", mc_dir, env)
    properties = {}
    for block, states in outline.items():
        values = properties.setdefault(block, {})
        for state in states:
            for key, value in state["properties"].items():
                values.setdefault(key, [])
                if value not in values[key]:
                    values[key].append(value)
    block_properties = HERE / CONFIG["wrench"]["block_properties"]
    write_text(block_properties, json.dumps(properties, separators=(",", ":"), sort_keys=True) + "\n")
    print(f"  {len(properties)} blocks in {block_properties.relative_to(HERE).as_posix()}")

    print("Iris")
    for name in ("blocks.json", "entity_types.json"):
        shutil.copyfile(DATAGEN / "app/generated" / name, IRIS / "resources" / name)
    run(["uv", "sync", "-q"], IRIS)
    run(["uv", "run", "beet"], IRIS)
    embed()

    after = snapshot(DATAPACK / "data" / NAMESPACE, no_collision_tag)
    changed = (before.keys() ^ after.keys()) | {f for f in before.keys() & after.keys() if before[f] != after[f]}
    if not changed:
        print(f"done; {NAMESPACE} and #{SETTINGS['no_collision_tag']} didn't change, nothing to test")
        return
    users = sorted({f.relative_to(DATAPACKS).as_posix() for f in DATAPACKS.rglob("*.mcfunction")
                    if NAMESPACE in f.read_text(encoding="utf-8", errors="ignore")
                    and f"data/{NAMESPACE}/" not in f.as_posix() and WORK not in f.parents})
    print(f"done; {len(changed)} file(s) changed. Reopen the world (tags and predicates are registries) and test what "
          f"uses {NAMESPACE}:")
    for user in users:
        print("  " + user)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
