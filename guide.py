"""Generates the server guide dialogs from the guide folder. Settings come from config.json ("guide").

guide/settings.json:
    title       dialog title, button: the pause menu button label (text components)
guide/<n>_<tab>/<n>_<page>.json, one folder per tab and one file per page, both in the order of their numbers;
    the tab is named after its folder ("1_items" is "Items"); links name a page by its file name without the
    number, which can't repeat anywhere in the guide
    page        {"title", "color", "item" (an item id) or "loot" (a loot table), "components", "text", "more"}
                "components" (optional) are added to the item shown, like a player head's "profile"
                "more" (optional) is a longer text on its own page without the sidebar, opened by a "Read more" link
                without a "title", the page is named after its "translate" key or its item, and the title is shown
                in the player's language; a "loot" page takes its item's colour unless it gives a "color"
                text is a list of paragraphs; `backticked` parts are commands (green), and clicking runs them (a dialog can't
                write in the chat); *starred* parts are headings (bold yellow); {keys} and controls are aqua;
                [[label|page_file]] is a link to that page (underlined); [[Wind Boots]] links to the wind_boots page

Datapack:
    dialog/guide/<tab>/<n>.json, one dialog per page: the tabs in a sidebar on the left, the page on the right,
    and arrow buttons to the previous and next page of the tab, with the page number between them, which goes back to the first page
    tags/dialog/pause_screen_additions.json and tags/dialog/quick_actions.json, the guide in the pause menu and the
    Quick Actions menu; function/open_guide.mcfunction, run by /trigger wiki; all three open the first page
Resourcepack:
    font/space.json (lbl:space), blank characters of exact widths for lining up the two columns

The dialog centres every line of its text, so each line is padded to the same width: the sidebar then lines up.
Files that would not change are left untouched, and nothing is ever deleted.
"""

import re
import sys

from common import CONFIG, DATAPACKS, HERE, RESOURCEPACKS, read_json, write_json, write_text
from vanilla import text_width, vanilla_lang

GUIDE = CONFIG["guide"]
DP = DATAPACKS / GUIDE["datapack"] / "data"
RP = RESOURCEPACKS / GUIDE["resourcepack"] / "assets/lbl"
CONTENT_DIR = HERE / GUIDE["content"]
CONTENT = read_json(CONTENT_DIR / "settings.json")
NUMBERED = re.compile(r"(\d+)_(.+)")


def numbered(paths) -> list:
    """The <n>_<name> paths in the order of their numbers, as (name, path)."""
    entries = []
    for path in paths:
        match = NUMBERED.fullmatch(path.stem)
        if not match:
            raise SystemExit(f"guide entry without an order number: {path}")
        entries.append((int(match[1]), match[2], path))
    return [(name, path) for _, name, path in sorted(entries, key=lambda entry: entry[0])]


CONTENT["tabs"] = [{"name": name.replace("_", " ").title(),
                    "pages": [dict(read_json(page), file=file) for file, page in numbered(folder.glob("*.json"))]}
                   for name, folder in numbered(path for path in CONTENT_DIR.iterdir() if path.is_dir())]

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


MARKUP = re.compile(r"`([^`]+)`|\[\[([^\]]+)\]\]|\*((?:[^*\[]|\[\[[^\]]*\]\])+)\*|\{([^}]+)\}")
LINK = re.compile(r"\[\[([^\]]+)\]\]")


def heading(text: str) -> list:
    """The parts of a *heading*: bold text, and bold links when it holds a [[link]]."""
    out, at = [], 0
    for match in LINK.finditer(text):
        if match.start() > at:
            out.append((text[at:match.start()], "bold", None))
        label, _, target = match.group(1).partition("|")
        out.append((label, "heading_link", target or label))
        at = match.end()
    if at < len(text):
        out.append((text[at:], "bold", None))
    return out


def segments(paragraph: str) -> list:
    """Splits a paragraph into (text, kind, data): plain text, `commands`, [[label|page links]], *bold* (which may
    hold links) and {key} parts."""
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
            out += heading(bold)
        at = match.end()
    if at < len(paragraph):
        out.append((paragraph[at:], "plain", None))
    return out


def word_style(kind: str, data, first: bool) -> dict:
    if kind == "command":
        return {"color": COMMAND_COLOUR if first else ARGUMENT_COLOUR,
                "click_event": {"action": "run_command", "command": data},
                "hover_event": {"action": "show_text", "value": "Click to run it"}}
    if kind in ("link", "heading_link"):
        if slug(data) not in LINKS:
            raise SystemExit(f"guide link to an unknown page: {data}")
        dialog, page = LINKS[slug(data)]
        style = {"color": LINK_COLOUR, "underlined": True,
                 "click_event": {"action": "show_dialog", "dialog": dialog},
                 "hover_event": {"action": "show_text", "value": ["Go to ", title_text(page)]}}
        return dict(style, color=HEADING_COLOUR, bold=True) if kind == "heading_link" else style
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


LANG = vanilla_lang("en_us")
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


def item_key(item: str):
    """The translation key of an item's name: item.<namespace>.<id>, or block.<namespace>.<id> for block items."""
    namespace, path = item.split(":")
    return next((key for key in (f"item.{namespace}.{path}", f"block.{namespace}.{path}") if key in LANG), None)


def page_title(page: dict) -> tuple:
    """The page's English title and colour. Without a "title", it is the English text of the page's translation
    key: its "translate", or the name of its item. Without a "color", a loot page takes its item's colour."""
    colour = "white"
    if "loot" in page:
        _, components = loot_components(page["loot"])
        name = components.get("item_name", {})
        colour = name.get("color", RARITY_COLOURS.get(components.get("rarity", "common"), "white"))
    colour = page.get("color", colour)
    if "title" in page:
        return page["title"], colour
    if "loot" in page and "text" in name and "translate" not in page:
        return name["text"], colour
    key = auto_key(page)
    if key not in LANG:
        raise SystemExit(f"guide page without a title or a known translation key: {page}")
    return LANG[key], colour


def item_body(page: dict) -> dict:
    """The page's item on its own above the guide, drawn as in the inventory without a tooltip."""
    stack = loot_stack(page["loot"]) if "loot" in page else {"id": page["item"]}
    if "components" in page:
        stack["components"] = dict(stack.get("components", {}), **page["components"])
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


def auto_key(page: dict):
    """The page's own translation key: its "translate", or else the name of its item."""
    if "translate" in page:
        return page["translate"]
    if "loot" in page:
        return loot_components(page["loot"])[1].get("item_name", {}).get("translate")
    return item_key(page["item"])


def title_key(page: dict):
    """The translation key the page's title follows, if any: its "translate", or the name of the page's item
    when the page doesn't give its own title."""
    if "translate" in page:
        return page["translate"]
    if "title" not in page:
        return auto_key(page)
    return None


def title_text(page: dict) -> dict:
    """The page's title as a text component, translated when it has a key (English as the fallback)."""
    title, _ = page_title(page)
    key = title_key(page)
    return {"translate": key, "fallback": title} if key else {"text": title}


def title_body(page: dict) -> dict:
    """The page's bold title, centred above its item. It stands alone, so its width may change with the language."""
    if title_key(page) is None:
        parts, width = title_line(page)
        return {"type": "minecraft:plain_message", "contents": ["", *parts], "width": total_width + WRAP_SLACK}
    return {"type": "minecraft:plain_message", "contents": dict(title_text(page), color=page_title(page)[1], bold=True),
            "width": total_width + WRAP_SLACK}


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
              "hover_event": {"action": "show_text", "value": ["More about ", title_text(tab["pages"][n])]}}],
            text_width(READ_MORE))


def dialog_id(tab: dict, n: int) -> str:
    return f"lbl:guide/{slug(tab['name'])}/{n + 1}"


def more_id(tab: dict, n: int) -> str:
    return f"lbl:guide/{slug(tab['name'])}/{n + 1}_more"


tabs = CONTENT["tabs"]
named = {}
for tab in tabs:
    for n, page in enumerate(tab["pages"]):
        named.setdefault(slug(page["file"]), []).append((dialog_id(tab, n), page))
repeated = [f"{file}: {', '.join(dialog for dialog, _ in pages)}" for file, pages in named.items() if len(pages) > 1]
if repeated:
    raise SystemExit("guide pages with the same file name:\n" + "\n".join(repeated))
LINKS = {file: pages[0] for file, pages in named.items()}
sidebar_width = max(text_width(tab["name"]) for tab in tabs)
content_lines = {}
for tab in tabs:
    for n, page in enumerate(tab["pages"]):
        lines = page_lines(page)
        if "more" in page:
            lines += [([], 0), read_more_line(tab, n)]
        content_lines[slug(tab["name"]), n] = lines
rows = max(len(tabs), max(len(lines) for lines in content_lines.values()))
separator = {"text": "|", "color": "dark_gray"}
total_width = sidebar_width + 2 * GAP + text_width("|") + CONTENT_WIDTH


def body(active: dict, lines: list) -> list:
    height = max(rows, len(lines))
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
        dialog = {
            "type": "minecraft:multi_action" if pages > 1 else "minecraft:notice",
            "title": CONTENT["title"],
            "body": [title_body(page), item_body(page), {"type": "minecraft:plain_message", "width": total_width + WRAP_SLACK,
                     "contents": body(tab, content_lines[slug(tab["name"]), n])}],
        }
        if tab is tabs[0] and n == 0:
            # only the first page is in the pause menu, so only it needs the button label
            dialog["external_title"] = CONTENT["button"]
        if "more" in page:
            more_lines = page_lines({"text": page["more"]})
            write_json(DP / f"lbl/dialog/guide/{slug(tab['name'])}/{n + 1}_more.json", {
                "type": "minecraft:notice",
                "title": CONTENT["title"],
                "body": [title_body(page), item_body(page), {"type": "minecraft:plain_message", "width": CONTENT_WIDTH + WRAP_SLACK,
                         "contents": column(more_lines)}],
                "action": {"label": {"translate": "gui.back"}, "width": 200, "action": {"type": "show_dialog", "dialog": dialog_id(tab, n)}},
            }, 4)
        if pages > 1:
            dialog["columns"] = 3
            dialog["actions"] = [
                {"label": "←", "width": 40, "action": {"type": "show_dialog", "dialog": dialog_id(tab, (n - 1) % pages)}},
                {"label": f"{n + 1}/{pages}", "width": 40, "action": {"type": "show_dialog", "dialog": dialog_id(tab, 0)}},
                {"label": "→", "width": 40, "action": {"type": "show_dialog", "dialog": dialog_id(tab, (n + 1) % pages)}},
            ]
            dialog["exit_action"] = {"label": {"translate": "gui.done"}, "width": 200}
        else:
            dialog["action"] = {"label": {"translate": "gui.done"}, "width": 200}
        write_json(DP / f"lbl/dialog/guide/{slug(tab['name'])}/{n + 1}.json", dialog, 4)

write_json(DP / "minecraft/tags/dialog/pause_screen_additions.json", {"values": [dialog_id(tabs[0], 0)]}, 4)
write_json(DP / "minecraft/tags/dialog/quick_actions.json", {"values": [dialog_id(tabs[0], 0)]}, 4)
write_text(DP / "lbl/function/open_guide.mcfunction", f"dialog show @s {dialog_id(tabs[0], 0)}\n"
           "scoreboard players set @s wiki 0\nscoreboard players enable @s wiki\n")
write_json(RP / "font/space.json", {"providers": [{"type": "space", "advances": {
    chr(SPACE_FIRST + bit): 1 << bit for bit in range(SPACE_BITS)}}]}, "\t")

sys.stdout.reconfigure(encoding="utf-8")
print(f"{len(tabs)} tabs, {len(content_lines)} pages, {rows} rows")
