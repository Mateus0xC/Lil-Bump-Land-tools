"""Generates the custom music discs and the creative menu entries. Paths come from config.json ("music_discs").

Source folder (music_discs.source_dir):
    mapeamento.json     {"<id>": {"nome_completo": "Artist - Song", ...}}
    sounds/<id>.ogg
    textures/<id>.png   16x16 item texture

Discs, datapack (lbl):
    jukebox_song/<id>.json, loot_table/disc/<id>.json, function/disc/give/<id>.mcfunction
Discs, resourcepack (lbl):
    sounds, item textures, models and item definitions, sounds.json, jukebox_song.lbl.<id> in lang/en_us.json

Creative menu entries, one painting per disc and per item loot table listed in music_discs.creative_items:
    datapack lbl_creative:  painting_variant/<namespace>/<path>.json
    datapack lbl:           function/creative/target.mcfunction, which maps the painting back to the loot table
    resourcepack lbl_creative: the tooltip font, its textures and lang keys
    resourcepack minecraft: items/painting.json, showing the item icon on each painting
The painting lbl_creative:<namespace>/<path> turns into the loot table <namespace>:<path> when it enters an inventory.

The painting tooltip is: item name, one line in between, the painting title. The title holds a rectangle and
copies of the name text drawn higher up, so the menu shows the real item name instead of "Painting".

Files that would not change are left untouched. Nothing is ever deleted: files, lang keys, sounds, painting cases
and target namespaces that are no longer produced stay as they are.
Needs Pillow (pip install pillow).
"""

import io
import json
import re
import struct
import sys
import zipfile
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
if not (HERE / "config.json").exists():
    raise SystemExit("config.json not found: copy config.example.json to config.json and set your paths.")
CONFIG = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
DISCS = CONFIG["music_discs"]

SOURCE = Path(DISCS["source_dir"])
DATAPACKS = (HERE / CONFIG["datapacks_dir"]).resolve()
RESOURCEPACKS = (HERE / CONFIG["resourcepacks_dir"]).resolve()
DATAPACK = DATAPACKS / DISCS["datapack"]
RESOURCEPACK = RESOURCEPACKS / DISCS["resourcepack"]
LOOKUP_RESOURCEPACKS = [RESOURCEPACKS / name for name in DISCS["lookup_resourcepacks"]]
LAUNCHER = Path(DISCS["launcher_dir"])
VERSION = DISCS["minecraft_version"]
LANGUAGES = DISCS["languages"]

DP = DATAPACK / "data/lbl"
DP_CREATIVE = DATAPACK / "data/lbl_creative"
RP = RESOURCEPACK / "assets/lbl"
RP_CREATIVE = RESOURCEPACK / "assets/lbl_creative"
RP_MINECRAFT = RESOURCEPACK / "assets/minecraft"
FONT_TEXTURES = RP_CREATIVE / "textures/font/tooltip"

BASE_ITEM = "minecraft:music_disc_creator"
DISC_NAME_KEY = "item.minecraft.music_disc_creator"
ITEM_NAME_KEY = "item.minecraft.painting"
TAB_NAME_KEY = "itemGroup.op"
DISC_PAINTING_SIZE = (16, 3)
RARITY_COLOURS = {"common": "white", "uncommon": "yellow", "rare": "aqua", "epic": "light_purple"}

# Tooltip layout: the first line after the item name sits 12px below it, later lines 10px apart.
# The painting title is the second line after the name; its title goes up to the name line and its subtitle
# up to the line in between, both over a rectangle covering those two lines.
TITLE_LINES_UP = 2
COVER_LINES = 2
MARGIN = 2
FRAME = 2

# Vanilla tooltip: background #100010 at alpha 0xF0, border gradient #5000FF -> #28007F at alpha 0x50,
# baked as opaque colours. The gradient spans the whole tooltip, about 52px for the disc paintings.
FILL = (16, 0, 16)
BORDER_TOP = (0x50, 0x00, 0xFF)
BORDER_BOTTOM = (0x28, 0x00, 0x7F)
BORDER_ALPHA = 0x50 / 255
TOOLTIP_HEIGHT = 52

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
COVER_ROWS = 9 + 2 * MARGIN + line_offset(COVER_LINES - 1)
ASCENT = SHIFT + 7 + MARGIN + FRAME
COVER_HEIGHT = max(ASCENT, FRAME + COVER_ROWS)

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


def write_image(path: Path, image: Image.Image) -> None:
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    write_bytes(path, buffer.getvalue())


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def ogg_seconds(path: Path) -> float:
    data = path.read_bytes()
    header = data.find(b"\x01vorbis")
    rate = struct.unpack("<I", data[header + 12:header + 16])[0]
    granules = []
    page = data.find(b"OggS")
    while page >= 0:
        granules.append(struct.unpack("<q", data[page + 6:page + 14])[0])
        page = data.find(b"OggS", page + 4)
    granule = granules[-1]
    # some encoders leave the last page granule 2^32 too high
    if granule > granules[-2] + rate * 60:
        granule -= 2 ** 32
    return granule / rate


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


# ---------------------------------------------------------------- discs

mapping = read_json(SOURCE / "mapeamento.json")
ids = list(mapping)
songs = {disc: mapping[disc]["nome_completo"] for disc in ids}

sounds_path = RP / "sounds.json"
sounds = read_json(sounds_path)
lang_path = RP / "lang/en_us.json"
lang = read_json(lang_path)

def merge(old: dict, new: dict) -> dict:
    """Puts the generated keys, in entry order, where the first of them already was; keeps every other key."""
    result = {}
    for key, value in old.items():
        if key in new:
            result |= new
        elif key not in result:
            result[key] = value
    return result | new


def comparator_output(path: Path, n: int) -> int:
    """Keeps the signal an existing disc already has, so adding or renaming discs leaves the others alone."""
    if path.exists():
        return read_json(path)["comparator_output"]
    return n % 15 + 1


new_sounds, new_lang = {}, {}
for n, disc in enumerate(ids):
    write_bytes(RP / f"sounds/music_disc/{disc}.ogg", (SOURCE / f"sounds/{disc}.ogg").read_bytes())
    write_bytes(RP / f"textures/item/music_disc/{disc}.png", (SOURCE / f"textures/{disc}.png").read_bytes())
    write_json(RP / f"models/item/music_disc/{disc}.json", {
        "parent": "minecraft:item/generated",
        "textures": {"layer0": f"lbl:item/music_disc/{disc}"},
    }, "\t")
    write_json(RP / f"items/music_disc/{disc}.json", {
        "model": {"type": "minecraft:model", "model": f"lbl:item/music_disc/{disc}"},
    }, "\t")
    new_sounds[f"music_disc.{disc}"] = {"sounds": [{"name": f"lbl:music_disc/{disc}", "stream": True}]}
    new_lang[f"jukebox_song.lbl.{disc}"] = songs[disc]

    write_json(DP / f"jukebox_song/{disc}.json", {
        "sound_event": {"sound_id": f"lbl:music_disc.{disc}"},
        "description": {"translate": f"jukebox_song.lbl.{disc}"},
        "length_in_seconds": round(ogg_seconds(SOURCE / f"sounds/{disc}.ogg"), 2),
        "comparator_output": comparator_output(DP / f"jukebox_song/{disc}.json", n),
    }, 4)
    write_json(DP / f"loot_table/disc/{disc}.json", {
        "type": "minecraft:generic",
        "pools": [{
            "rolls": 1,
            "entries": [{
                "type": "minecraft:item",
                "name": BASE_ITEM,
                "modifier": [
                    {"type": "minecraft:set_enchantments", "enchantments": {"lbl:rejecting_curse": 1}},
                    {
                        "type": "minecraft:set_components",
                        "components": {
                            "minecraft:custom_data": {"item": "music_disc", "music_disc": disc},
                            "minecraft:item_name": {"translate": DISC_NAME_KEY, "color": "aqua"},
                            "minecraft:item_model": f"lbl:music_disc/{disc}",
                            "minecraft:jukebox_playable": f"lbl:{disc}",
                            "minecraft:tooltip_display": {"hidden_components": ["minecraft:enchantments"]},
                            "minecraft:enchantment_glint_override": False,
                        },
                    },
                ],
            }],
        }],
    }, 4)
    write_text(DP / f"function/disc/give/{disc}.mcfunction", f"loot give @s loot lbl:disc/{disc}\n")

write_json(sounds_path, merge(sounds, new_sounds), "\t")
write_json(lang_path, merge(lang, new_lang), 2)

# ---------------------------------------------------------------- creative entries

vanilla = {language: vanilla_lang(language) for language in LANGUAGES}
entries = []
for source in DISCS["creative_items"]:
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
for disc in ids:
    entries.append({
        "path": f"lbl/disc/{disc}",
        "size": DISC_PAINTING_SIZE,
        "title": {language: vanilla[language][DISC_NAME_KEY] for language in LANGUAGES},
        "title_colour": "aqua",
        "subtitle": {language: songs[disc] for language in LANGUAGES},
        "subtitle_colour": "gray",
        "search": [{"translate": f"jukebox_song.lbl.{disc}"}, {"translate": DISC_NAME_KEY}],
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
for bit in range(BITS):
    width = 1 << bit
    image = Image.new("RGBA", (width, COVER_HEIGHT), (0, 0, 0, 0))
    for x in range(width):
        image.putpixel((x, 0), ring)
        image.putpixel((x, 1), border(0))
        for y in range(FRAME, FRAME + COVER_ROWS):
            image.putpixel((x, y), ring)
    add_bitmap(f"cover_{width}", image, chr(BLOCK + bit), ASCENT, COVER_HEIGHT)
    spaces[chr(NEGATIVE + bit)] = -width
    spaces[chr(POSITIVE + bit)] = width

for name, char, outer, inner in [("cover_left", LEFT, 0, 1), ("cover_right", RIGHT, 1, 0)]:
    image = Image.new("RGBA", (2, COVER_HEIGHT), (0, 0, 0, 0))
    image.putpixel((inner, 0), ring)
    for y in range(1, FRAME + COVER_ROWS):
        image.putpixel((outer, y), ring)
        image.putpixel((inner, y), border(y - 1))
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


# the hidden search text: every title and subtitle, and the disc item name in every game language
all_languages = ["en_us"] + [n[len("minecraft/lang/"):-5] for n in OBJECTS if n.startswith("minecraft/lang/")]
invisible = set(all_titles + all_subtitles)
for language in all_languages:
    invisible |= set(vanilla_lang(language).get(DISC_NAME_KEY, ""))
invisible_path = RP_CREATIVE / "font/invisible.json"
if invisible_path.exists():
    invisible |= set(read_json(invisible_path)["providers"][0]["advances"])
write_json(invisible_path, {
    "providers": [{"type": "space", "advances": {c: 0 for c in sorted(invisible)}}],
}, "\t")

for language in LANGUAGES:
    names = vanilla[language]
    base = max(text_width(names[ITEM_NAME_KEY]), text_width(names[TAB_NAME_KEY]))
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
print(f"{len(ids)} discs, {len(entries)} creative entries")
