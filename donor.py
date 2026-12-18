"""Builds the Become a Donor dialog (lbl:menu/donor) from donor.json: the tiers, their prices and what they give.
lbl:menu/donor_thanks is the same dialog with the "thanks" line on top, which donors see instead.

The names of the "shiny" tiers are in "shiny_color", which the resourcepack's text shader (shaders/core/text.fsh)
draws with a shine going over it.

The dialog centres every line of its text, so each line is padded to the same width to line up on the left.
"""

from common import CONFIG, DATAPACKS, HERE, read_json, write_json
from vanilla import pad, text_width

CONTENT = read_json(HERE / "donor.json")
OUT = DATAPACKS / CONFIG["guide"]["datapack"] / "data/lbl/dialog/menu"
WIDTH = 280
# the item and the gap before its text
ITEM_WIDTH = 18
WRAP_SLACK = 16
BULLET = "• "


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


def tier_body(tier: dict) -> list:
    colour = CONTENT["shiny_color" if tier.get("shiny") else "color"]
    # spaces stay out of the bold, since the game measures bold spaces differently
    name, used = [], 0
    for i, word in enumerate(tier["name"].split()):
        name += ([" "] if i else []) + [{"text": word, "color": colour, "bold": True}]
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


BODY = [{"type": "minecraft:plain_message", **message(paragraph(CONTENT["text"], "gray"), WIDTH)},
        *(body for tier in CONTENT["tiers"] for body in tier_body(tier))]
HEART = {"text": "\u2764", "color": "#FF5055"}
THANKS = {"type": "minecraft:plain_message", "width": WIDTH + WRAP_SLACK,
          "contents": ["", "\n", {"text": CONTENT["already"], "color": "white", "bold": True}, "\n\n", HEART,
                       {"text": f" {CONTENT['thanks']} ", "color": CONTENT["thanks_color"], "bold": True}, HEART]}

for name, body in (("donor", BODY), ("donor_thanks", [THANKS, *BODY])):
    write_json(OUT / f"{name}.json", {
        "type": "minecraft:multi_action",
        "title": {"translate": "lbl.menu.donor", "fallback": CONTENT["title"]},
        "body": body,
        "pause": False,
        "after_action": "none",
        "columns": 1,
        "actions": [{"label": CONTENT["button"], "width": 200, "action": {"type": "open_url", "url": CONTENT["url"]}}],
        "exit_action": {"label": {"translate": "gui.back"}, "width": 200,
                        "action": {"type": "show_dialog", "dialog": "lbl:menu/main"}},
    }, 4)
