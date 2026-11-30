"""Generates what the Wrench rotates. Paths come from config.json ("wrench").

Every block with a rotating property is rotated, except those matching a wrench.blacklist pattern:
    facing          north -> west -> down -> up -> south -> east, skipping the values a block doesn't have
    orientation     the crafter's 12 orientations, in order
    axis            x -> y -> z
    rotation        one step of 22.5 degrees (signs, banners, heads)
    shape           rails turn a quarter like the rest: north_south <-> east_west, and curves turn with them;
                    sloped rails stay, since they need a block on their high side
    half            top <-> bottom (stairs, trapdoors), once the block went through all its directions
    type            bottom <-> top (slabs); double slabs stay
    face            floor -> wall -> ceiling, only for blocks matching a wrench.turn_face pattern (grindstone), once
                    they went through all their directions
Every other property keeps its value. States matching
wrench.skip_states (e.g. one half of a double chest) are left alone.

wrench.setblock_mode: how setblock swaps the state, "replace" (neighbours update) or "strict" (no block updates);
wrench.strict: blocks that always use "strict", e.g. the observer, which would otherwise fire when turned.
wrench.block_properties: every block's properties and their values, from IrisDataGen's blocks.json.

Datapack (lbl):
    function/item/wrench/logic/rotate.mcfunction, which picks the block's function
    function/item/wrench/logic/rotate/<block>.mcfunction, one line per state
    function/item/wrench/logic/rotate_back.mcfunction and rotate_back/<block>.mcfunction, the same turned the
    other way, for hitting a block with the Wrench
    tags/block/wrench_rotatable.json
Files that would not change are left untouched, and nothing is ever deleted.
"""

import itertools
import re
import sys

from common import CONFIG, DATAPACKS, HERE, read_json, write_json, write_text

WRENCH = CONFIG["wrench"]
DP = DATAPACKS / WRENCH["datapack"] / "data/lbl"
PROPERTIES = read_json(HERE / WRENCH["block_properties"])
BLACKLIST = [re.compile(pattern) for pattern in WRENCH["blacklist"]]
TURN_FACE = [re.compile(pattern) for pattern in WRENCH["turn_face"]]
MODE = WRENCH["setblock_mode"]
STRICT = [re.compile(pattern) for pattern in WRENCH["strict"]]
SKIP_STATES = [(re.compile(pattern), states) for pattern, states in WRENCH["skip_states"].items()]

FACING = ["north", "west", "down", "up", "south", "east"]
AXIS = ["x", "y", "z"]
# a quarter turn the same way as FACING (north -> west)
RAIL_SHAPES = {"north_south": "east_west", "east_west": "north_south", "north_east": "north_west",
               "north_west": "south_west", "south_west": "south_east", "south_east": "north_east"}


def cycle(prop: str, values: list):
    """The order a property's values rotate in, or None when the property doesn't rotate."""
    if prop == "facing":
        return [v for v in FACING if v in values]
    if prop == "orientation":
        return sorted(values)
    if prop == "axis":
        return [v for v in AXIS if v in values]
    if prop == "rotation":
        return sorted(values, key=int)
    if prop == "shape" and "north_south" in values:
        return {k: v for k, v in RAIL_SHAPES.items() if k in values}
    return None


def turn(state: dict, rotating: list) -> dict:
    """The next state: the first rotating property steps forward, and the next one only when it wraps around."""
    new = dict(state)
    for prop, order in rotating:
        if state[prop] not in order:
            return state
        if isinstance(order, dict):
            new[prop] = order[state[prop]]
            break
        i = order.index(state[prop])
        new[prop] = order[(i + 1) % len(order)]
        if i + 1 < len(order):
            break
    return new


def skipped(block: str, state: dict) -> bool:
    return any(pattern.fullmatch(block) and any(state.get(k) in v for k, v in states.items())
               for pattern, states in SKIP_STATES)


def text(block: str, state: dict) -> str:
    return block + "[" + ",".join(f"{k}={v}" for k, v in state.items()) + "]" if state else block


blocks, backwards = {}, {}
for block_id, props in PROPERTIES.items():
    block = block_id.removeprefix("minecraft:")
    if any(pattern.fullmatch(block) for pattern in BLACKLIST):
        continue
    rotating = [(p, cycle(p, v)) for p, v in props.items() if cycle(p, v)]
    if set(props.get("half", [])) == {"top", "bottom"}:
        rotating.append(("half", ["bottom", "top"]))
    if rotating and "face" in props and any(pattern.fullmatch(block) for pattern in TURN_FACE):
        rotating.append(("face", ["floor", "wall", "ceiling"]))
    if set(props.get("type", [])) == {"top", "bottom", "double"}:
        rotating.append(("type", ["bottom", "top"]))
    if not rotating:
        continue
    mode = "strict" if any(pattern.fullmatch(block) for pattern in STRICT) else MODE
    lines, back = [], []
    for values in itertools.product(*props.values()):
        state = dict(zip(props, values))
        if skipped(block, state):
            continue
        new = turn(state, rotating)
        if new == state:
            continue
        lines.append(f"execute if block ~ ~ ~ {text(block, state)} run return run setblock ~ ~ ~ {text(block, new)} {mode}")
        back.append(f"execute if block ~ ~ ~ {text(block, new)} run return run setblock ~ ~ ~ {text(block, state)} {mode}")
    if lines:
        blocks[block] = lines
        backwards[block] = back

for block, lines in blocks.items():
    write_text(DP / f"function/item/wrench/logic/rotate/{block}.mcfunction", "\n".join(lines) + "\n")
write_text(DP / "function/item/wrench/logic/rotate.mcfunction", "\n".join([
    "swing @s mainhand stab 3t",
    "playsound lbl:item.wrench.use block @a",
    *[f"execute if block ~ ~ ~ {block} run return run function lbl:item/wrench/logic/rotate/{block}" for block in blocks],
]) + "\n")
for block, lines in backwards.items():
    write_text(DP / f"function/item/wrench/logic/rotate_back/{block}.mcfunction", "\n".join(lines) + "\n")
write_text(DP / "function/item/wrench/logic/rotate_back.mcfunction", "\n".join([
    "playsound lbl:item.wrench.use block @a",
    *[f"execute if block ~ ~ ~ {block} run return run function lbl:item/wrench/logic/rotate_back/{block}" for block in backwards],
]) + "\n")
write_json(DP / "tags/block/wrench_rotatable.json", {"values": [f"minecraft:{block}" for block in blocks]}, 4)

sys.stdout.reconfigure(encoding="utf-8")
print(f"{len(blocks)} blocks, {sum(len(lines) for lines in blocks.values())} states")
