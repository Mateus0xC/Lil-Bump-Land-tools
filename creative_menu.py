"""Generates the creative menu entries. Paths come from config.json ("creative_menu").

One painting per music disc (from the music_discs source folder, in entry order) and per item loot table listed
in creative_menu.items:
    datapack lbl_creative:  painting_variant/<namespace>/<path>.json
    datapack lbl:           function/creative/target.mcfunction, which maps the painting back to the loot table
    resourcepack lbl_creative: the tooltip font, its textures and lang keys
    resourcepack minecraft: items/painting.json, showing the item icon on each painting
The painting lbl_creative:<namespace>/<path> turns into the loot table <namespace>:<path> when it enters an inventory.

The painting tooltip is: item name, one line in between, the painting title. The title holds a rectangle and
copies of the name text drawn higher up, so the menu shows the real item name instead of "Painting".

Files that would not change are left untouched. Nothing is ever deleted: files, lang keys, painting cases
and target namespaces that are no longer produced stay as they are.
Needs Pillow (pip install pillow).
"""

import io
import json
import re
import sys
import zipfile
from pathlib import Path

from PIL import Image

from common import CONFIG, DATAPACKS, RESOURCEPACKS, disc_songs, merge, read_json, write_bytes, write_json, write_text

CREATIVE = CONFIG["creative_menu"]
DATAPACK = DATAPACKS / CREATIVE["datapack"]
RESOURCEPACK = RESOURCEPACKS / CREATIVE["resourcepack"]
LOOKUP_RESOURCEPACKS = [RESOURCEPACKS / name for name in CREATIVE["lookup_resourcepacks"]]
LAUNCHER = Path(CREATIVE["launcher_dir"])
VERSION = CREATIVE["minecraft_version"]
LANGUAGES = CREATIVE["languages"]

DP = DATAPACK / "data/lbl"
DP_CREATIVE = DATAPACK / "data/lbl_creative"
RP_CREATIVE = RESOURCEPACK / "assets/lbl_creative"
RP_MINECRAFT = RESOURCEPACK / "assets/minecraft"
FONT_TEXTURES = RP_CREATIVE / "textures/font/tooltip"

DISC_NAME_KEY = "item.minecraft.music_disc_creator"
ITEM_NAME_KEY = "item.minecraft.painting"
TAB_NAME_KEY = "itemGroup.op"
DISC_PAINTING_SIZE = (16, 3)
RARITY_COLOURS = {"common": "white", "uncommon": "yellow", "rare": "aqua", "epic": "light_purple"}

# Tooltip layout: the first line after the item name sits 12px below it, later lines 10px apart.
# The painting title is the second line after the name; its title goes up to the name line and its subtitle
# up to the line in between. The rectangle behind them covers every line down to the painting size line,
# so the whole tooltip gets an opaque background, framed on top, left and right.
TITLE_LINES_UP = 2
COVER_LINES = 4
MARGIN = 2
BOTTOM_MARGIN = 1
# the last rows of the rectangle fade out into the vanilla tooltip background below
FADE_ROWS = 16
FRAME = 2

# Vanilla tooltip: background #100010 at alpha 0xF0, border gradient #5000FF -> #28007F at alpha 0x50,
# baked as opaque colours. The gradient spans the frame's height.
FILL = (16, 0, 16)
BORDER_TOP = (0x50, 0x00, 0xFF)
BORDER_BOTTOM = (0x28, 0x00, 0x7F)
BORDER_ALPHA = 0x50 / 255

BITS = 9
BLOCK = 0xE100
LEFT = 0xE109
RIGHT = 0xE10A
BACK_ONE = 0xE120
NEGATIVE = 0xE130
POSITIVE = 0xE140
TITLE = 0xE200
SUBTITLE = 0xE400


def line_offset(lines):
    return 0 if lines == 0 else 12 + 10 * (lines - 1)


SHIFT = line_offset(TITLE_LINES_UP)
SUBTITLE_SHIFT = SHIFT - line_offset(TITLE_LINES_UP - 1)
COVER_ROWS = 9 + MARGIN + BOTTOM_MARGIN + line_offset(COVER_LINES - 1)
ASCENT = SHIFT + 7 + MARGIN + FRAME
COVER_HEIGHT = max(ASCENT, FRAME + COVER_ROWS)
TOOLTIP_HEIGHT = COVER_ROWS + 1


def write_image(path: Path, image: Image.Image) -> None:
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    write_bytes(path, buffer.getvalue())



def split_id(resource: str) -> tuple[str, str]:
    namespace, _, path = resource.rpartition(":")
    return namespace or "minecraft", path


# ---------------------------------------------------------------- vanilla assets

JAR = zipfile.ZipFile(LAUNCHER / f"libraries/com/mojang/minecraft/{VERSION}/minecraft-{VERSION}-client.jar")
ASSET_INDEX = read_json(LAUNCHER / f"meta/net.minecraft/{VERSION}.json")["assetIndex"]["id"]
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


# ---------------------------------------------------------------- resourcepack lookups

PACK_LANGS = {}
for language in LANGUAGES:
    PACK_LANGS[language] = {}
    for pack in reversed(LOOKUP_RESOURCEPACKS):
        for path in sorted(pack.glob(f"assets/*/lang/{language}.json")):
            PACK_LANGS[language].update(read_json(path))


def translate(component: dict, language: str) -> str:
    key = component.get("translate")
    if key is None:
        return component.get("text", "")
    for lang in (language, "en_us"):
        if key in PACK_LANGS.get(lang, {}):
            return PACK_LANGS[lang][key]
    return component.get("fallback", key)


def item_definition(item_model: str):
    namespace, path = split_id(item_model)
    for pack in LOOKUP_RESOURCEPACKS:
        file = pack / f"assets/{namespace}/items/{path}.json"
        if file.exists():
            return read_json(file)["model"]
    return {"type": "minecraft:model", "model": f"{namespace}:item/{path}"}


def icon(components: dict):
    model = item_definition(components.get("item_model", "minecraft:barrier"))
    strings = components.get("custom_model_data", {}).get("strings", [])
    if model.get("type") == "minecraft:select" and model.get("property") == "minecraft:custom_model_data" and strings:
        for case in model["cases"]:
            whens = case["when"] if isinstance(case["when"], list) else [case["when"]]
            if strings[0] in whens:
                return case["model"]
    return model


def loot_item(path: Path) -> tuple[str, dict]:
    entry = read_json(path)["pools"][0]["entries"][0]
    modifiers = entry.get("modifier", [])
    components = {}
    for modifier in modifiers if isinstance(modifiers, list) else [modifiers]:
        for key, value in modifier.get("components", {}).items():
            components[key.removeprefix("minecraft:")] = value
    return entry["name"], components


songs = disc_songs()

# ---------------------------------------------------------------- creative entries

vanilla = {language: vanilla_lang(language) for language in LANGUAGES}
entries = []
for source in CREATIVE["items"]:
    folder = DATAPACKS / source["datapack"] / f"data/{source['namespace']}/loot_table" / source["loot_tables"]
    for path in sorted(folder.glob("*.json")):
        _, components = loot_item(path)
        name = components.get("item_name", {"text": path.stem})
        rarity = components.get("rarity", "common")
        loot_id = "/".join(filter(None, [source["loot_tables"], path.stem]))
        entries.append({
            "path": f"{source['namespace']}/{loot_id}",
            "size": source["size"],
            "title": {language: translate(name, language) for language in LANGUAGES},
            "title_colour": name.get("color", RARITY_COLOURS.get(rarity, "white")),
            "subtitle": {language: source["subtitle"].format(id=path.stem) for language in LANGUAGES} if source.get("subtitle") else None,
            "subtitle_colour": source.get("subtitle_colour", "gray"),
            "search": [name] + ([{"text": source["subtitle"].format(id=path.stem)}] if source.get("subtitle") else []),
            "icon": icon(components),
        })
def disc_name_key(disc: str) -> str:
    """The translation the disc's own loot table names it with (it follows the disc's comparator signal)."""
    _, components = loot_item(DP / f"loot_table/disc/discs/{disc}.json")
    return components.get("item_name", {}).get("translate", DISC_NAME_KEY)


for disc in songs:
    entries.append({
        "path": f"lbl/disc/discs/{disc}",
        "size": DISC_PAINTING_SIZE,
        "title": {language: vanilla[language][DISC_NAME_KEY] for language in LANGUAGES},
        "title_colour": "aqua",
        "subtitle": {language: songs[disc] for language in LANGUAGES},
        "subtitle_colour": "gray",
        "search": [{"translate": f"jukebox_song.lbl.{disc}"}, {"translate": disc_name_key(disc)}],
        "icon": {"type": "minecraft:model", "model": f"lbl:item/music_disc/{disc}"},
    })

def back(width: int) -> str:
    return "".join(chr(NEGATIVE + b) for b in range(BITS) if width >> b & 1)


def forward(width: int) -> str:
    return "".join(chr(POSITIVE + b) for b in range(BITS) if width >> b & 1)


painting_path = RP_MINECRAFT / "items/painting.json"
old_cases = {case["when"]: case for case in read_json(painting_path)["model"]["cases"]} if painting_path.exists() else {}
painting_cases = {}
for entry in entries:
    key = "lbl.creative." + entry["path"].replace("/", ".")
    tooltip = "lbl_creative:tooltip"
    title = [
        "",
        {"translate": f"{key}.cover", "color": "white", "shadow_color": 0, "font": tooltip},
    ]
    title.append({"translate": f"{key}.title", "color": entry["title_colour"], "font": tooltip})
    if entry["subtitle"]:
        title.append({"translate": f"{key}.subtitle", "color": entry["subtitle_colour"], "font": tooltip})
    title.append({"translate": f"{key}.pad", "font": tooltip})
    title += [dict(part, font="lbl_creative:invisible") for part in entry["search"]]
    write_json(DP_CREATIVE / f"painting_variant/{entry['path']}.json", {
        "asset_id": "minecraft:back",
        "width": entry["size"][0],
        "height": entry["size"][1],
        "title": title,
    }, 4)
    painting_cases[f"lbl_creative:{entry['path']}"] = {"when": f"lbl_creative:{entry['path']}", "model": entry["icon"]}
write_json(painting_path, {
    "model": {
        "type": "minecraft:select",
        "property": "minecraft:component",
        "component": "minecraft:painting/variant",
        "cases": list(merge(old_cases, painting_cases).values()),
        "fallback": {"type": "minecraft:model", "model": "minecraft:item/painting"},
    },
}, "\t")

target_path = DP / "function/creative/target.mcfunction"
namespaces = {entry["path"].split("/")[0] for entry in entries}
if target_path.exists():
    namespaces |= set(re.findall(r'namespace:"([^"]+)"', target_path.read_text(encoding="utf-8")))
target = []
for namespace in sorted(namespaces):
    prefix = namespace + "/"
    target += [
        f"data modify storage lbl:temp creative.item.prefix set string storage lbl:temp creative.item.path 0 {len(prefix)}",
        f'execute if data storage lbl:temp creative.item{{prefix:"{prefix}"}} run return run function '
        f'lbl:creative/target/set {{namespace:"{namespace}",length:{len(prefix)}}}',
    ]
write_text(target_path, "\n".join(target) + "\n")

# ---------------------------------------------------------------- tooltip font

providers = []
spaces = {" ": 4, chr(BACK_ONE): -1}


def add_bitmap(name: str, image: Image.Image, chars: str, ascent: int, height: int) -> None:
    write_image(FONT_TEXTURES / f"{name}.png", image)
    providers.append({
        "type": "bitmap",
        "file": f"lbl_creative:font/tooltip/{name}.png",
        "ascent": ascent,
        "height": height,
        "chars": [chars],
    })


def border(row: int):
    t = min(max(row / (TOOLTIP_HEIGHT - 1), 0), 1)
    colour = [a + (b - a) * t for a, b in zip(BORDER_TOP, BORDER_BOTTOM)]
    return tuple(round(c * BORDER_ALPHA + f * (1 - BORDER_ALPHA)) for c, f in zip(colour, FILL)) + (255,)


ring = FILL + (255,)


def faded(colour: tuple, y: int) -> tuple:
    """Lowers the alpha over the last FADE_ROWS rows of the rectangle."""
    left = FRAME + COVER_ROWS - y
    if left > FADE_ROWS:
        return colour
    return colour[:3] + (round(255 * left / (FADE_ROWS + 1)),)


for bit in range(BITS):
    width = 1 << bit
    image = Image.new("RGBA", (width, COVER_HEIGHT), (0, 0, 0, 0))
    for x in range(width):
        image.putpixel((x, 0), ring)
        image.putpixel((x, 1), border(0))
        for y in range(FRAME, FRAME + COVER_ROWS):
            image.putpixel((x, y), faded(ring, y))
    add_bitmap(f"cover_{width}", image, chr(BLOCK + bit), ASCENT, COVER_HEIGHT)
    spaces[chr(NEGATIVE + bit)] = -width
    spaces[chr(POSITIVE + bit)] = width

for name, char, outer, inner in [("cover_left", LEFT, 0, 1), ("cover_right", RIGHT, 1, 0)]:
    image = Image.new("RGBA", (2, COVER_HEIGHT), (0, 0, 0, 0))
    image.putpixel((inner, 0), ring)
    for y in range(1, FRAME + COVER_ROWS):
        image.putpixel((outer, y), faded(ring, y))
        image.putpixel((inner, y), faded(border(y - 1), y))
    add_bitmap(name, image, chr(char), ASCENT, COVER_HEIGHT)


def shifted_font(name: str, text: str, shift: int, first: int) -> dict:
    """Copies the vanilla glyphs of `text` into new characters drawn `shift` pixels higher."""
    chars = sorted(set(text) - {" "})
    mapped = {" ": " "}
    code = first
    for provider, image in FONT_SOURCES:
        rows = provider["chars"]
        cell_w = image.width // len(rows[0])
        cell_h = image.height // len(rows)
        height = provider.get("height", 8)
        used = [c for c in chars if c not in mapped and any(c in r for r in rows)]
        if not used:
            continue
        sheet = Image.new("RGBA", (cell_w * len(used), cell_h + shift * cell_h // height), (0, 0, 0, 0))
        for i, char in enumerate(used):
            row = next(r for r, line in enumerate(rows) if char in line)
            col = rows[row].index(char)
            sheet.paste(image.crop((col * cell_w, row * cell_h, (col + 1) * cell_w, (row + 1) * cell_h)), (i * cell_w, 0))
            mapped[char] = chr(code + i)
        add_bitmap(f"{name}_{provider['file'].split('/')[-1][:-4]}", sheet,
                   "".join(chr(code + i) for i in range(len(used))), provider["ascent"] + shift, height + shift)
        code += len(used)
    wide = [c for c in chars if c not in mapped]
    if wide:
        sheet = Image.new("RGBA", (16 * len(wide), 16 + shift * 2), (0, 0, 0, 0))
        for i, char in enumerate(wide):
            bits = int(UNIHEX[ord(char)], 16)
            for y in range(16):
                for x in range(16):
                    if bits >> (255 - (y * 16 + x)) & 1:
                        sheet.putpixel((i * 16 + x, y), (255, 255, 255, 255))
            # unifont CJK glyphs advance as 16 columns even when their last column is empty
            if sheet.getpixel((i * 16 + 15, 0))[3] == 0:
                sheet.putpixel((i * 16 + 15, 0), (255, 255, 255, 1))
            mapped[char] = chr(code + i)
        add_bitmap(f"{name}_unifont", sheet, "".join(chr(code + i) for i in range(len(wide))), 7 + shift, 8 + shift)
    return mapped


all_titles = "".join(t for entry in entries for t in entry["title"].values())
all_subtitles = "".join(t for entry in entries if entry["subtitle"] for t in entry["subtitle"].values())
title_up = shifted_font("title", all_titles, SHIFT, TITLE)
subtitle_up = shifted_font("subtitle", all_subtitles, SUBTITLE_SHIFT, SUBTITLE)
providers.append({"type": "space", "advances": spaces})
write_json(RP_CREATIVE / "font/tooltip.json", {"providers": providers}, "\t")


def cover(width: int) -> str:
    # fill spans -MARGIN .. width+MARGIN; the frame adds a purple column and a ring column on each side
    fill = width + 2 * MARGIN
    bits = [b for b in range(BITS) if fill + 2 >> b & 1]
    blocks = back(MARGIN + 1) + "".join(chr(BLOCK + b) + chr(BACK_ONE) for b in bits) + back(fill + 2)
    sides = chr(BACK_ONE) + chr(LEFT) + forward(fill - 1) + chr(RIGHT) + back(width + MARGIN + 3)
    return blocks + sides


# the hidden search text: every title and subtitle, and every translation of the searched keys, in every game
# language and in every resource pack found in resourcepacks_dir (a pack may rename them, even with icon glyphs)
all_languages = ["en_us"] + [n[len("minecraft/lang/"):-5] for n in OBJECTS if n.startswith("minecraft/lang/")]
search_keys = {part["translate"] for entry in entries for part in entry["search"] if "translate" in part}
invisible = set(all_titles + all_subtitles)
for language in all_languages:
    lang = vanilla_lang(language)
    for key in search_keys:
        invisible |= set(lang.get(key, ""))


def pack_langs(pack: Path):
    if pack.is_dir():
        for path in pack.glob("assets/*/lang/*.json"):
            yield path.read_bytes()
    elif pack.suffix.lower() == ".zip":
        with zipfile.ZipFile(pack) as archive:
            for name in archive.namelist():
                if re.fullmatch(r"assets/[^/]+/lang/[^/]+\.json", name):
                    yield archive.read(name)


for pack in RESOURCEPACKS.iterdir():
    for raw in pack_langs(pack):
        try:
            lang = json.loads(raw.decode("utf-8-sig"))
        except ValueError:
            continue
        for key in search_keys:
            if isinstance(lang.get(key), str):
                invisible |= set(lang[key])
invisible_path = RP_CREATIVE / "font/invisible.json"
if invisible_path.exists():
    invisible |= set(read_json(invisible_path)["providers"][0]["advances"])
write_json(invisible_path, {
    "providers": [{"type": "space", "advances": {c: 0 for c in sorted(invisible)}}],
}, "\t")

for language in LANGUAGES:
    names = vanilla[language]
    # also the advanced tooltip (F3+H) lines: the item id and a two-digit component count
    base = max(text_width(names[ITEM_NAME_KEY]), text_width(names[TAB_NAME_KEY]), text_width("minecraft:painting"),
               text_width(names["item.components"].replace("%s", "99")))
    lang_file = RP_CREATIVE / f"lang/{language}.json"
    keys = {}
    for entry in entries:
        key = "lbl.creative." + entry["path"].replace("/", ".")
        title = entry["title"][language]
        subtitle = entry["subtitle"][language] if entry["subtitle"] else ""
        width = max(base, text_width(title), text_width(subtitle))
        keys[f"{key}.cover"] = cover(width)
        keys[f"{key}.title"] = "".join(title_up[c] for c in title) + back(text_width(title))
        if subtitle:
            keys[f"{key}.subtitle"] = "".join(subtitle_up[c] for c in subtitle)
        keys[f"{key}.pad"] = forward(max(0, width - text_width(subtitle)))
    old = read_json(lang_file) if lang_file.exists() else {}
    write_json(lang_file, keys | {k: v for k, v in old.items() if k not in keys}, 2)

sys.stdout.reconfigure(encoding="utf-8")
print(f"{len(entries)} creative entries")
