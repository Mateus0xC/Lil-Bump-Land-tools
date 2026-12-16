"""Vanilla game assets for the generators: the client jar, the asset index, the game languages and the default
font's glyph widths. The launcher folder comes from paths.json and the Minecraft version from config.json; the
launcher folder is either a Prism Launcher / MultiMC folder or the official launcher's .minecraft folder."""

import io
import json
import zipfile
from pathlib import Path

from PIL import Image

from common import CONFIG, PATHS, read_json

LAUNCHER = Path(PATHS["launcher_dir"])
VERSION = CONFIG["minecraft"]["version"]


def find(*candidates: Path) -> Path:
    for path in candidates:
        if path.exists():
            return path
    raise SystemExit(f"Minecraft {VERSION} not found in {LAUNCHER}: set launcher_dir in paths.json and minecraft.version "
                     "in config.json, and open that version once in the launcher so it downloads")


JAR = zipfile.ZipFile(find(LAUNCHER / f"libraries/com/mojang/minecraft/{VERSION}/minecraft-{VERSION}-client.jar",
                           LAUNCHER / f"versions/{VERSION}/{VERSION}.jar"))
ASSET_INDEX = read_json(find(LAUNCHER / f"meta/net.minecraft/{VERSION}.json",
                             LAUNCHER / f"versions/{VERSION}/{VERSION}.json"))["assetIndex"]["id"]
OBJECTS = read_json(LAUNCHER / f"assets/indexes/{ASSET_INDEX}.json")["objects"]


def asset(name: str) -> bytes:
    digest = OBJECTS[f"minecraft/{name}"]["hash"]
    return (LAUNCHER / "assets/objects" / digest[:2] / digest).read_bytes()


def vanilla_lang(language: str) -> dict:
    if language == "en_us":
        return json.loads(JAR.read("assets/minecraft/lang/en_us.json"))
    return json.loads(asset(f"lang/{language}.json"))


FONT_SOURCES = []
for provider in json.loads(JAR.read("assets/minecraft/font/include/default.json"))["providers"]:
    image = Image.open(io.BytesIO(JAR.read("assets/minecraft/textures/" + provider["file"].split(":")[1])))
    FONT_SOURCES.append((provider, image.convert("RGBA")))

UNIHEX = {}
with zipfile.ZipFile(io.BytesIO(asset("font/unifont.zip"))) as archive:
    hex_name = next(n for n in archive.namelist() if n.endswith(".hex"))
    for raw in archive.read(hex_name).decode("ascii").splitlines():
        code, bits = raw.split(":")
        UNIHEX[int(code, 16)] = bits

WIDTHS = {" ": 4}
for provider, image in FONT_SOURCES:
    rows = provider["chars"]
    cell_w = image.width // len(rows[0])
    cell_h = image.height // len(rows)
    scale = provider.get("height", 8) / cell_h
    alpha = image.getchannel("A").load()
    for r, row in enumerate(rows):
        for c, char in enumerate(row):
            if char in WIDTHS or char == "\0":
                continue
            width = next((x + 1 for x in range(cell_w - 1, -1, -1)
                          if any(alpha[c * cell_w + x, r * cell_h + y] for y in range(cell_h))), 0)
            WIDTHS[char] = int(0.5 + width * scale) + 1


def char_width(char: str) -> int:
    if char in WIDTHS:
        return WIDTHS[char]
    code = ord(char)
    if 0x3001 <= code <= 0x9FFF or 0xF900 <= code <= 0xFAFF:
        return 9
    raise SystemExit(f"no width known for {char!r} (U+{code:04X}); add it to char_width")


def text_width(text: str) -> int:
    return sum(char_width(c) for c in text)


SPACE_FONT = "lbl:space"
# blanks of 1, 2, 4 ... 64 px: the game gives a 128 px space advance no width
SPACE_BITS = 7
SPACE_FIRST = 0xE000


def pad(width: int) -> list:
    """Blank characters of the resourcepack's lbl:space font, for lining up text in a dialog."""
    if width <= 0:
        return []
    largest = 1 << (SPACE_BITS - 1)
    chars = chr(SPACE_FIRST + SPACE_BITS - 1) * (width // largest)
    chars += "".join(chr(SPACE_FIRST + bit) for bit in range(SPACE_BITS - 1) if width % largest >> bit & 1)
    return [{"text": chars, "font": SPACE_FONT}]
