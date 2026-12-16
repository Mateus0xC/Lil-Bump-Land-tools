"""Builds the Become a Donor dialog (lbl:menu/donor) from donor.json: the tiers, their prices and what they give.

It also draws shiny text: the title, for the menu's button, and the names of the "shiny" tiers. They are animated sprites of 8x8
pixels put side by side (a font can't be animated), in textures/gui/sprites/menu in the resourcepack.

The dialog centres every line of its text, so each line is padded to the same width to line up on the left.
"""

import io

from PIL import Image, ImageChops

from common import CONFIG, DATAPACKS, HERE, RESOURCEPACKS, read_json, write_bytes, write_json
from vanilla import FONT_SOURCES, pad, text_width

CONTENT = read_json(HERE / "donor.json")
OUT = DATAPACKS / CONFIG["guide"]["datapack"] / "data/lbl/dialog/menu/donor.json"
WIDTH = 280
# the item and the gap before its text
ITEM_WIDTH = 18
WRAP_SLACK = 16
BULLET = "• "
SPRITES = RESOURCEPACKS / CONFIG["guide"]["resourcepack"] / "assets/lbl/textures/gui/sprites/menu"
TILE = 8
SHINE_COLOUR = (184, 170, 255)
# in pixels: half the width of the shine, and how far it moves each tick
SHINE_WIDTH, SHINE_SPEED = 9, 3
# ticks between two shines
SHINE_PAUSE = 10


def wrap(text: str, width: int) -> list:
    lines = [""]
    for word in text.split():
        longer = f"{lines[-1]} {word}".strip()
        if lines[-1] and text_width(longer) > width:
            lines.append(word)
        else:
            lines[-1] = longer
    return lines


def message(lines: list, width: int) -> dict:
    """lines: (parts, width of the parts)"""
    contents = [""]
    for i, (parts, used) in enumerate(lines):
        contents += (["\n"] if i else []) + parts + pad(width - used)
    return {"contents": contents, "width": width + WRAP_SLACK}


def paragraph(text: str, colour: str) -> list:
    return [([{"text": line, "color": colour}], text_width(line)) for line in wrap(text, WIDTH)]


def perk(text: str) -> list:
    indent = text_width(BULLET)
    return [([{"text": BULLET + line, "color": "white"}] if i == 0 else pad(indent) + [{"text": line, "color": "white"}],
             indent + text_width(line)) for i, line in enumerate(wrap(text, WIDTH - indent))]


def glyph(char: str) -> Image.Image:
    for provider, image in FONT_SOURCES:
        for r, row in enumerate(provider["chars"]):
            if char in row and provider.get("height", 8) == TILE:
                size = image.height // len(provider["chars"])
                c = row.index(char)
                return image.crop((c * size, r * size, (c + 1) * size, (r + 1) * size)).getchannel("A")
    raise SystemExit(f"no 8 pixel glyph for {char!r}")


def shiny_sprites(text: str, name: str, colour: str, bold: bool) -> list:
    """Draws the text as sprites and gives the text components that show them. Bold text is drawn twice, a pixel apart."""
    letters = [(char, text_width(char) + (bold and char != " ")) for char in text]
    used = sum(width for _, width in letters) - 1
    tiles = -(-used // TILE)
    mask = Image.new("L", (tiles * TILE, TILE))
    x = 0
    for char, width in letters:
        if char != " ":
            for offset in range(1 + bold):
                mask.paste(255, (x + offset, 0), glyph(char))
        x += width
    base = tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))
    # the game draws sprites a pixel above the text: the letters go a pixel down, unless one (a "p") already uses the last row
    if mask.getbbox()[3] < TILE:
        mask = ImageChops.offset(mask, 0, 1)
    # the shine leans to the right, so it starts and ends outside the text
    centres = range(-SHINE_WIDTH, mask.width + TILE + SHINE_WIDTH + SHINE_SPEED, SHINE_SPEED)
    sheet = Image.new("RGBA", (mask.width, TILE * len(centres)))
    for frame, centre in enumerate(centres):
        for y in range(TILE):
            for x in range(mask.width):
                if mask.getpixel((x, y)):
                    shine = max(0, 1 - abs(x + y - centre) / SHINE_WIDTH)
                    sheet.putpixel((x, frame * TILE + y), tuple(round(a + (b - a) * shine) for a, b in zip(base, SHINE_COLOUR)) + (255,))
    frames = [{"index": 0, "time": SHINE_PAUSE}, *range(1, len(centres))]
    for tile in range(tiles):
        buffer = io.BytesIO()
        sheet.crop((tile * TILE, 0, (tile + 1) * TILE, sheet.height)).save(buffer, "PNG")
        write_bytes(SPRITES / f"{name}{tile}.png", buffer.getvalue())
        write_json(SPRITES / f"{name}{tile}.png.mcmeta", {"animation": {"frametime": 1, "frames": frames}}, "\t")
    return [{"type": "object", "atlas": "minecraft:gui", "sprite": f"lbl:menu/{name}{tile}"} for tile in range(tiles)]


def tier_body(tier: dict) -> list:
    if tier.get("shiny"):
        name = shiny_sprites(tier["name"], tier["name"].split()[-1].lower() + "/", CONTENT["color"], True)
        used = len(name) * TILE
    else:
        # spaces stay out of the bold, since the game measures bold spaces differently
        name, used = [], 0
        for i, word in enumerate(tier["name"].split()):
            name += ([" "] if i else []) + [{"text": word, "color": CONTENT["color"], "bold": True}]
            used += (text_width(" ") if i else 0) + text_width(word) + len(word)
    click = {"click_event": {"action": "open_url", "url": CONTENT["url"]},
             "hover_event": {"action": "show_text", "value": CONTENT["button"]}}
    name = [{"text": "", "extra": name, **click}]
    amount, _, period = tier["price"].partition("/")
    price = ([{"text": amount, "color": "white", **click}, {"text": f"/{period}", "color": "gray", **click}], text_width(tier["price"]))
    lines = paragraph(tier["text"], "gray") + [line for text in tier["perks"] for line in perk(text)]
    return [{"type": "minecraft:item", "item": tier["item"], "description": message([(name, used), price], WIDTH - ITEM_WIDTH),
             "show_decorations": False, "show_tooltip": False},
            {"type": "minecraft:plain_message", **message(lines, WIDTH)}]


write_json(OUT, {
    "type": "minecraft:multi_action",
    "title": CONTENT["title"],
    "body": [{"type": "minecraft:plain_message", **message(paragraph(CONTENT["text"], "gray"), WIDTH)},
             *(body for tier in CONTENT["tiers"] for body in tier_body(tier))],
    "pause": False,
    "after_action": "none",
    "columns": 1,
    "actions": [{"label": CONTENT["button"], "width": 200, "action": {"type": "open_url", "url": CONTENT["url"]}}],
    "exit_action": {"label": {"translate": "gui.back"}, "width": 200,
                    "action": {"type": "show_dialog", "dialog": "lbl:menu/main"}},
}, 4)

shiny_sprites(CONTENT["title"], "become_a_donor/", CONTENT["color"], False)
