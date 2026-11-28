"""Generates the server guide dialogs from guide.json. Paths come from config.json ("guide").

guide.json:
    title       dialog title, button: the pause menu button label (text components)
    tabs        [{"name", "pages": [{"title", "color", "item" (an item id) or "loot" (a loot table), "text", "more"}]}]
                "more" (optional) is a longer text on its own page without the sidebar, opened by a "Read more" link
                a "loot" page takes its title and colour from the item's English name unless it gives them
                text is a list of paragraphs; `backticked` parts are commands (green), and clicking runs them (a dialog can't
                write in the chat); *starred* parts are headings (bold yellow); {keys} and controls are aqua;
                [[label|Page title]] (or [[Page title]]) is a link to that page (underlined)

Datapack:
    dialog/guide/<tab>/<n>.json, one dialog per page: the tabs in a sidebar on the left, the page on the right,
    and arrow buttons to the previous and next page of the tab
    tags/dialog/pause_screen_additions.json, the guide button in the pause menu
Resourcepack:
    font/space.json (lbl:space), blank characters of exact widths for lining up the two columns

The dialog centres every line of its text, so each line is padded to the same width: the sidebar then lines up.
Files that would not change are left untouched, and nothing is ever deleted.
"""

import json
import re
import sys

from common import CONFIG, DATAPACKS, HERE, RESOURCEPACKS, read_json, write_json
from vanilla import text_width

GUIDE = CONFIG["guide"]
DP = DATAPACKS / GUIDE["datapack"] / "data"
RP = RESOURCEPACKS / GUIDE["resourcepack"] / "assets/lbl"
CONTENT = read_json(HERE / GUIDE["content"])

SPACE_FONT = "lbl:space"
# blanks of 1, 2, 4 ... 64 px: the game gives a 128 px space advance no width
SPACE_BITS = 7
SPACE_FIRST = 0xE000
GAP = 8
# the dialog wraps a line as wide as its message width, so the message is a little wider than the lines
WRAP_SLACK = 16
CONTENT_WIDTH = GUIDE["content_width"]
READ_MORE = "Read more »"
READ_MORE_COLOUR = "gold"
TAB_COLOUR, ACTIVE_COLOUR, TEXT_COLOUR, COMMAND_COLOUR = "gray", "yellow", "white", "green"
ARGUMENT_COLOUR, KEY_COLOUR, LINK_COLOUR, HEADING_COLOUR = "green", "aqua", TEXT_COLOUR, "yellow"


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def pad(width: int) -> list:
    if width <= 0:
        return []
    largest = 1 << (SPACE_BITS - 1)
    chars = chr(SPACE_FIRST + SPACE_BITS - 1) * (width // largest)
    chars += "".join(chr(SPACE_FIRST + bit) for bit in range(SPACE_BITS - 1) if width % largest >> bit & 1)
    return [{"text": chars, "font": SPACE_FONT}]


MARKUP = re.compile(r"`([^`]+)`|\[\[([^\]]+)\]\]|\*([^*]+)\*|\{([^}]+)\}")


def segments(paragraph: str) -> list:
    """Splits a paragraph into (text, kind, data): plain text, `commands`, [[label|page links]], *bold* and {key} parts."""
    out, at = [], 0
    for match in MARKUP.finditer(paragraph):
        if match.start() > at:
            out.append((paragraph[at:match.start()], "plain", None))
        command, link, bold, key = match.groups()
        if command:
            out.append((command, "command", command.strip()))
        elif link:
            label, _, target = link.partition("|")
            out.append((label, "link", target or label))
        elif key:
            out.append((key, "key", None))
        else:
            out.append((bold, "bold", None))
        at = match.end()
    if at < len(paragraph):
        out.append((paragraph[at:], "plain", None))
    return out


def word_style(kind: str, data, first: bool) -> dict:
    if kind == "command":
        return {"color": COMMAND_COLOUR if first else ARGUMENT_COLOUR,
                "click_event": {"action": "run_command", "command": data},
                "hover_event": {"action": "show_text", "value": "Click to run it"}}
    if kind == "link":
        if data not in LINKS:
            raise SystemExit(f"guide link to an unknown page: {data}")
        return {"color": LINK_COLOUR, "underlined": True,
                "click_event": {"action": "show_dialog", "dialog": LINKS[data]},
                "hover_event": {"action": "show_text", "value": f"Go to {data}"}}
    if kind == "key":
        return {"color": KEY_COLOUR}
    if kind == "bold":
        return {"color": HEADING_COLOUR, "bold": True}
    return {"color": TEXT_COLOUR}


def styled_words(paragraph: str) -> list:
    """(word, style, segment, glued) for every word. A word is glued to the one before when no space separates
    them, like the comma in "[[Rupees|Rupee]],"; words of one command or link share a segment."""
    words = []
    for index, (text, kind, data) in enumerate(segments(paragraph)):
        for j, word in enumerate(text.split()):
            glued = j == 0 and bool(words) and not text[0].isspace() and not words[-1][4]
            words.append([word, word_style(kind, data, j == 0), index, glued, False])
        if words and text and text[-1].isspace():
            words[-1][4] = True
    return [tuple(word[:4]) for word in words]


def word_width(word: str, style: dict) -> int:
    # bold letters are a pixel wider each
    return text_width(word) + (len(word) if style.get("bold") else 0)


def wrap(paragraph: str) -> list:
    """Splits a paragraph into lines of styled words that fit the content column."""
    lines, line, width = [], [], 0
    for word, style, segment, glued in styled_words(paragraph):
        extra = word_width(word, style) + (text_width(" ") if line and not glued else 0)
        if line and width + extra > CONTENT_WIDTH:
            lines.append((line, width))
            line, width, extra = [], 0, word_width(word, style)
        line.append((word, style, segment, glued))
        width += extra
    if line:
        lines.append((line, width))
    out = []
    for line, width in lines:
        parts = []
        for i, (word, style, segment, glued) in enumerate(line):
            pieces = []
            if i and not glued:
                # a space inside a command or link keeps its click and underline, but is never bold
                inside = line[i - 1][2] == segment
                space = {k: v for k, v in style.items() if k != "bold"} if inside else {"color": TEXT_COLOUR}
                pieces.append(dict(space, text=" "))
            pieces.append(dict(style, text=word))
            for part in pieces:
                if parts and {k: v for k, v in parts[-1].items() if k != "text"} == {k: v for k, v in part.items() if k != "text"}:
                    parts[-1]["text"] += part["text"]
                else:
                    parts.append(part)
        out.append(([{"text": part.pop("text"), **part} for part in parts], width))
    return out


LANG = {}
for pack in GUIDE["lookup_resourcepacks"]:
    for path in sorted((RESOURCEPACKS / pack).glob("assets/*/lang/en_us.json")):
        LANG.update(read_json(path))
RARITY_COLOURS = {"common": "white", "uncommon": "yellow", "rare": "aqua", "epic": "light_purple"}


def loot_components(loot: str) -> tuple:
    """The item a loot table gives and the components its set_components modifiers add."""
    namespace, path = loot.split(":")
    file = next(DATAPACKS.glob(f"*/data/{namespace}/loot_table/{path}.json"))
    entry = read_json(file)["pools"][0]["entries"][0]
    modifiers = entry.get("modifier", [])
    components = {}
    for modifier in modifiers if isinstance(modifiers, list) else [modifiers]:
        for key, value in modifier.get("components", {}).items():
            components[key.removeprefix("minecraft:")] = value
    return entry["name"], components


def loot_stack(loot: str) -> dict:
    """The item a loot table gives, with only the components that pick its model."""
    item, components = loot_components(loot)
    return {"id": item, "components": {k: v for k, v in components.items() if k in ("item_model", "custom_model_data")}}


def page_title(page: dict) -> tuple:
    """The page's title and colour: given in guide.json, or else the loot table item's English name and colour."""
    if "title" in page or "loot" not in page:
        return page["title"], page.get("color", "white")
    _, components = loot_components(page["loot"])
    name = components.get("item_name", {})
    title = LANG.get(name.get("translate"), name.get("fallback", name.get("text", "")))
    return title, name.get("color", RARITY_COLOURS.get(components.get("rarity", "common"), "white"))


def item_body(page: dict) -> dict:
    """The page's item on its own above the guide, drawn as in the inventory without a tooltip."""
    stack = loot_stack(page["loot"]) if "loot" in page else {"id": page["item"]}
    return {"type": "minecraft:item", "item": stack, "show_decorations": False, "show_tooltip": False}


def title_line(page: dict) -> tuple:
    """The bold title; spaces stay out of the bold, since the game measures bold spaces differently."""
    title, colour = page_title(page)
    parts, width = [], 0
    for i, word in enumerate(title.split(" ")):
        if i:
            parts.append({"text": " ", "color": colour})
            width += text_width(" ")
        parts.append({"text": word, "color": colour, "bold": True})
        width += text_width(word) + len(word)
    return parts, width


def title_body(page: dict) -> dict:
    """The page's bold title, centred above its item."""
    parts, width = title_line(page)
    return {"type": "minecraft:plain_message", "contents": ["", *parts], "width": width + WRAP_SLACK}


def page_lines(page: dict) -> list:
    lines = []
    for i, paragraph in enumerate(page["text"]):
        if i:
            lines.append(([], 0))
        lines += wrap(paragraph)
    return lines


def read_more_line(tab: dict, n: int) -> tuple:
    return ([{"text": READ_MORE, "color": READ_MORE_COLOUR,
              "click_event": {"action": "show_dialog", "dialog": more_id(tab, n)},
              "hover_event": {"action": "show_text", "value": f"More about {page_title(tab['pages'][n])[0]}"}}],
            text_width(READ_MORE))


def dialog_id(tab: dict, n: int) -> str:
    return f"lbl:guide/{slug(tab['name'])}/{n + 1}"


def more_id(tab: dict, n: int) -> str:
    return f"lbl:guide/{slug(tab['name'])}/{n + 1}_more"


tabs = CONTENT["tabs"]
LINKS = {page_title(page)[0]: dialog_id(tab, n) for tab in tabs for n, page in enumerate(tab["pages"])}
sidebar_width = max(text_width(tab["name"]) for tab in tabs)
content_lines = {}
for tab in tabs:
    for n, page in enumerate(tab["pages"]):
        lines = page_lines(page)
        if "more" in page:
            lines += [([], 0), read_more_line(tab, n)]
        content_lines[slug(tab["name"]), n] = lines
rows = max(len(tabs), max(len(lines) for lines in content_lines.values()) + 2)
separator = {"text": "|", "color": "dark_gray"}
total_width = sidebar_width + 2 * GAP + text_width("|") + CONTENT_WIDTH


def body(active: dict, lines: list, counter: str | None = None) -> list:
    height = max(rows, len(lines))
    if counter:
        lines = lines + [([], 0)] * (height - 1 - len(lines)) + [([{"text": counter, "color": "dark_gray"}], text_width(counter))]
    out = [""]
    for row in range(height):
        if row:
            out.append("\n")
        if row < len(tabs):
            tab = tabs[row]
            colour = ACTIVE_COLOUR if tab is active else TAB_COLOUR
            left = [{"text": tab["name"], "color": colour, "underlined": tab is active,
                     "click_event": {"action": "show_dialog", "dialog": dialog_id(tab, 0)}}]
            left_width = text_width(tab["name"])
        else:
            left, left_width = [], 0
        right, right_width = lines[row] if row < len(lines) else ([], 0)
        out.append(["", *left, *pad(sidebar_width - left_width + GAP), separator, *pad(GAP),
                    *right, *pad(CONTENT_WIDTH - right_width)])
    return out


def column(lines: list) -> list:
    """Just the page text, every line padded to the same width so they line up on the left."""
    out = [""]
    for i, (parts, width) in enumerate(lines):
        if i:
            out.append("\n")
        out.append(["", *parts, *pad(CONTENT_WIDTH - width)])
    return out


for tab in tabs:
    pages = len(tab["pages"])
    for n in range(pages):
        page = tab["pages"][n]
        counter = f"{n + 1}/{pages}" if pages > 1 else None
        dialog = {
            "type": "minecraft:multi_action" if pages > 1 else "minecraft:notice",
            "title": CONTENT["title"],
            "external_title": CONTENT["button"],
            "body": [title_body(page), item_body(page), {"type": "minecraft:plain_message", "width": total_width + WRAP_SLACK,
                     "contents": body(tab, content_lines[slug(tab["name"]), n], counter)}],
        }
        if "more" in page:
            more_lines = page_lines({"text": page["more"]})
            write_json(DP / f"lbl/dialog/guide/{slug(tab['name'])}/{n + 1}_more.json", {
                "type": "minecraft:notice",
                "title": CONTENT["title"],
                "body": [title_body(page), item_body(page), {"type": "minecraft:plain_message", "width": CONTENT_WIDTH + WRAP_SLACK,
                         "contents": column(more_lines)}],
                "action": {"label": "← Back", "width": 200, "action": {"type": "show_dialog", "dialog": dialog_id(tab, n)}},
            }, 4)
        if pages > 1:
            dialog["columns"] = 2
            dialog["actions"] = [
                {"label": "←", "width": 40, "action": {"type": "show_dialog", "dialog": dialog_id(tab, (n - 1) % pages)}},
                {"label": "→", "width": 40, "action": {"type": "show_dialog", "dialog": dialog_id(tab, (n + 1) % pages)}},
            ]
            dialog["exit_action"] = {"label": {"translate": "gui.done"}, "width": 200}
        else:
            dialog["action"] = {"label": {"translate": "gui.done"}, "width": 200}
        write_json(DP / f"lbl/dialog/guide/{slug(tab['name'])}/{n + 1}.json", dialog, 4)

write_json(DP / "minecraft/tags/dialog/pause_screen_additions.json", {"values": [dialog_id(tabs[0], 0)]}, 4)
write_json(RP / "font/space.json", {"providers": [{"type": "space", "advances": {
    chr(SPACE_FIRST + bit): 1 << bit for bit in range(SPACE_BITS)}}]}, "\t")

sys.stdout.reconfigure(encoding="utf-8")
print(f"{len(tabs)} tabs, {len(content_lines)} pages, {rows} rows")
