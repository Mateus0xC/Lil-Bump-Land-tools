"""Generates what the Wrench rotates. Settings come from config.json ("wrench").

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
Every other property keeps its value. States matching wrench.skip_states (e.g. one half of a double chest) are left
alone. Right-clicking turns a block forward, left-clicking turns it back.

wrench.setblock_mode: how setblock swaps the state, "replace" (neighbours update) or "strict" (no block updates);
wrench.strict: blocks that always use "strict", e.g. the observer, which would otherwise fire when turned.
wrench.block_properties: every block's properties and their values, from IrisDataGen's blocks.json.

How a turn works (function/item/wrench/logic):
    load                    loads the cycle tables into storage lbl:wrench cycles (called from lbl:load)
    rotate / rotate_back    the entry points, which set the direction ("next" or "prev")
    turn                    skips the states that stay, then reads the block and turns it
    read                    stores each property of the block in storage lbl:wrench state, one check per value
    block                   picks the block's turn, the setblock line and the setblock mode
    kind/<n>                steps the block's rotating properties through the cycles in storage lbl:wrench cycles;
                            a property after the first only steps when the one before it wrapped around
    set/<n>                 the macro setblock for one set of property names
    step                    one property one step forward or back
The block's own state is never listed whole, so a block costs one line however many states it has.

Datapack (lbl): the functions above and tags/block/item/wrench/rotatable.json.
Files that would not change are left untouched, and nothing is ever deleted.
"""

import itertools
import re
import sys

from common import CONFIG, DATAPACKS, HERE, read_json, write_json, write_text

WRENCH = CONFIG["wrench"]
DP = DATAPACKS / WRENCH["datapack"] / "data/lbl"
LOGIC = DP / "function/item/wrench/logic"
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
    """The order a property's values rotate in (a dict for rails, which turn in two separate loops), or None."""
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


def rotating_properties(block: str, props: dict) -> list:
    rotating = [(p, cycle(p, v)) for p, v in props.items() if cycle(p, v)]
    if set(props.get("half", [])) == {"top", "bottom"}:
        rotating.append(("half", ["bottom", "top"]))
    if rotating and "face" in props and any(pattern.fullmatch(block) for pattern in TURN_FACE):
        rotating.append(("face", ["floor", "wall", "ceiling"]))
    if set(props.get("type", [])) == {"top", "bottom", "double"}:
        rotating.append(("type", ["bottom", "top"]))
    return rotating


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


def snbt(value) -> str:
    if isinstance(value, dict):
        return "{" + ",".join(f"{k}:{snbt(v)}" for k, v in value.items()) + "}"
    return f'"{value}"' if isinstance(value, str) else f"{value}b"


# ---------------------------------------------------------------- the blocks

blocks = {}
for block_id, props in PROPERTIES.items():
    block = block_id.removeprefix("minecraft:")
    if any(pattern.fullmatch(block) for pattern in BLACKLIST):
        continue
    rotating = rotating_properties(block, props)
    if rotating and any(turn(dict(zip(props, values)), rotating) != dict(zip(props, values))
                        for values in itertools.product(*props.values())):
        blocks[block] = (props, rotating)

# every distinct cycle becomes a table: the value after and before each value, and where it wraps around.
# Values are stored with a "v" in front, since storage keys can't start with a digit in a path.
cycles, cycle_names = {}, {}
for props, rotating in blocks.values():
    for prop, order in rotating:
        key = (prop, tuple(order.items()) if isinstance(order, dict) else tuple(order))
        if key in cycle_names:
            continue
        name = f"c{len(cycle_names)}"
        cycle_names[key] = name
        if isinstance(order, dict):
            cycles[name] = {"next": {f"v{k}": v for k, v in order.items()},
                            "prev": {f"v{v}": k for k, v in order.items()}, "wrap_next": {}, "wrap_prev": {}}
        else:
            cycles[name] = {"next": {f"v{v}": order[(i + 1) % len(order)] for i, v in enumerate(order)},
                            "prev": {f"v{v}": order[i - 1] for i, v in enumerate(order)},
                            "wrap_next": {f"v{order[-1]}": 1}, "wrap_prev": {f"v{order[0]}": 1}}

kinds, sets, block_lines = {}, {}, []
for block, (props, rotating) in blocks.items():
    kind = tuple((prop, cycle_names[(prop, tuple(o.items()) if isinstance(o, dict) else tuple(o))]) for prop, o in rotating)
    kinds.setdefault(kind, f"k{len(kinds)}")
    names = tuple(props)
    sets.setdefault(names, f"s{len(sets)}")
    mode = "strict" if any(pattern.fullmatch(block) for pattern in STRICT) else MODE
    info = {"id": block, "kind": kinds[kind], "set": sets[names], "mode": mode}
    block_lines.append(f"execute if block ~ ~ ~ {block} run return run data modify storage lbl:wrench block set value {snbt(info)}")

values = sorted({(prop, value) for props, _ in blocks.values() for prop, vals in props.items() for value in vals})
skip_lines = sorted({f"execute if block ~ ~ ~ {block}[{prop}={value}] run return 0"
                     for block, (props, _) in blocks.items() for pattern, states in SKIP_STATES if pattern.fullmatch(block)
                     for prop, vals in states.items() if prop in props for value in vals if value in props[prop]})


# ---------------------------------------------------------------- the check: the functions, run in Python

def kind_of(rotating: list) -> tuple:
    return tuple((prop, cycle_names[(prop, tuple(o.items()) if isinstance(o, dict) else tuple(o))]) for prop, o in rotating)


def simulate(block: str, state: dict, direction: str) -> dict:
    props, rotating = blocks[block]
    if skipped(block, state):
        return state
    new = dict(state)
    for prop, name in kind_of(rotating):
        table = cycles[name]
        value = new[prop]
        if f"v{value}" not in table[direction]:
            return new
        new[prop] = table[direction][f"v{value}"]
        if f"v{value}" not in table[f"wrap_{direction}"]:
            break
    return new


for names in sets:
    assert "_id" not in names and "_mode" not in names, names

for block, (props, rotating) in blocks.items():
    for vals in itertools.product(*props.values()):
        state = dict(zip(props, vals))
        if skipped(block, state):
            continue
        forward = turn(state, rotating)
        assert simulate(block, state, "next") == forward, (block, state)
        if forward != state:
            assert simulate(block, forward, "prev") == state, (block, forward)


# ---------------------------------------------------------------- the functions

write_text(LOGIC / "load.mcfunction", f"data modify storage lbl:wrench cycles set value {snbt(cycles)}\n")
write_text(LOGIC / "rotate.mcfunction", "\n".join([
    "swing @s mainhand stab 3t",
    "playsound lbl:item.wrench.use block @a",
    'data modify storage lbl:wrench dir set value "next"',
    "function lbl:item/wrench/logic/turn",
]) + "\n")
write_text(LOGIC / "rotate_back.mcfunction", "\n".join([
    "playsound lbl:item.wrench.use block @a",
    'data modify storage lbl:wrench dir set value "prev"',
    "function lbl:item/wrench/logic/turn",
]) + "\n")
write_text(LOGIC / "turn.mcfunction", "\n".join([
    *skip_lines,
    "data remove storage lbl:wrench state",
    "function lbl:item/wrench/logic/read",
    "data remove storage lbl:wrench block",
    "function lbl:item/wrench/logic/block",
    "execute unless data storage lbl:wrench block run return 0",
    "function lbl:item/wrench/logic/run with storage lbl:wrench block",
]) + "\n")
write_text(LOGIC / "read.mcfunction", "\n".join(
    f'execute if block ~ ~ ~ #lbl:item/wrench/rotatable[{prop}={value}] run data modify storage lbl:wrench state.{prop} set value "{value}"'
    for prop, value in values) + "\n")
write_text(LOGIC / "block.mcfunction", "\n".join(block_lines) + "\n")
write_text(LOGIC / "run.mcfunction", "\n".join([
    "$function lbl:item/wrench/logic/kind/$(kind)",
    "data modify storage lbl:wrench state._id set from storage lbl:wrench block.id",
    "data modify storage lbl:wrench state._mode set from storage lbl:wrench block.mode",
    "$function lbl:item/wrench/logic/set/$(set) with storage lbl:wrench state",
]) + "\n")
write_text(LOGIC / "step.mcfunction", "\n".join([
    "$data modify storage lbl:wrench state.$(prop) set from storage lbl:wrench cycles.$(cycle).$(dir).v$(value)",
    "$execute store success score #wrench.carry lbl.temp if data storage lbl:wrench cycles.$(cycle).wrap_$(dir).v$(value)",
]) + "\n")
for kind, name in kinds.items():
    lines = []
    for i, (prop, cycle_name) in enumerate(kind):
        if i:
            lines.append("execute if score #wrench.carry lbl.temp matches 0 run return 0")
        lines += [
            f'data modify storage lbl:wrench args set value {{prop:"{prop}",cycle:"{cycle_name}"}}',
            f"data modify storage lbl:wrench args.value set from storage lbl:wrench state.{prop}",
            "data modify storage lbl:wrench args.dir set from storage lbl:wrench dir",
            "function lbl:item/wrench/logic/step with storage lbl:wrench args",
        ]
    write_text(LOGIC / f"kind/{name}.mcfunction", "\n".join(lines) + "\n")
for names, name in sets.items():
    write_text(LOGIC / f"set/{name}.mcfunction",
               "$setblock ~ ~ ~ $(_id)[" + ",".join(f"{p}=$({p})" for p in names) + "] $(_mode)\n")
write_json(DP / "tags/block/item/wrench/rotatable.json", {"values": [f"minecraft:{block}" for block in blocks]}, 4)

sys.stdout.reconfigure(encoding="utf-8")
print(f"{len(blocks)} blocks, {len(values)} property values, {len(kinds)} kinds, {len(sets)} property sets, "
      f"{len(cycles)} cycles, {len(skip_lines)} skipped states")
