"""Generates the Wedge Orb's animation. Tune the constants and curves below, then run it again.

The orb is an item display showing the whole item, so its texture may be anything, animated included. It faces the
viewer (billboard center); its size and the particles around it are worked out here tick by tick:
    0  - FLY       flies ahead of the player, growing early on so that it is seen moving away
    FLY - SPLIT    hovers while the particles close in on it
    SPLIT - GYRO   a five-armed spiral opens around it
    GYRO - FALL    the particles circle it in planes of their own, like a gyroscope
    FALL - PULL    everything falls back into the orb, which shrinks
    PULL - END     the orb bursts open like a portal while the player is pulled in

Datapack (lbl), in function/item/wedge_orb/logic:
    animation/frames/<tick>, next   one tick of the animation: size and particles
The rest of the item (function/item/wedge_orb/logic) is written by hand, and so is the post effect
(post_effect/wedge_orb and shaders/post/wedge_orb in the resourcepack), which keeps its own clock; both follow
the ticks below.
Files that would not change are left untouched, and nothing is ever deleted.
"""

import math

from common import CONFIG, DATAPACKS, write_text

LOGIC = DATAPACKS / CONFIG["creative_menu"]["datapack"] / "data/lbl/function/item/wedge_orb/logic"
FUNCTION = "lbl:item/wedge_orb/logic"
TAG = "lbl.item.wedge_orb"

FLY, SPLIT, GYRO, FALL, PULL, END = 8, 11, 22, 32, 39, 60

# the particles' colours: red, purple, blue, green, yellow
COLOURS = [(0.90, 0.18, 0.18), (0.76, 0.18, 0.90), (0.18, 0.47, 0.90), (0.18, 0.90, 0.47), (0.75, 0.90, 0.18)]
ARM = math.tau / len(COLOURS)


# ---------------------------------------------------------------- helpers

def smooth(t: float, start: float, end: float) -> float:
    t = min(max((t - start) / (end - start), 0), 1)
    return t * t * (3 - 2 * t)


def turned(point: tuple, axis: float, degrees: float) -> tuple:
    """Turns a point around the axis that lies in the x-y plane at the given angle (radians)."""
    ux, uy = math.cos(axis), math.sin(axis)
    x, y, z = point
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    along = (ux * x + uy * y) * (1 - c)
    return x * c + uy * z * s + ux * along, y * c - ux * z * s + uy * along, z * c + (ux * y - uy * x) * s


def number(value: float, digits: int = 2) -> str:
    text = f"{value:.{digits}f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def floats(values) -> str:
    return "[" + ",".join(number(v, 3) + "f" for v in values) + "]"


# ---------------------------------------------------------------- the orb

def size(t: int) -> float:
    if t < SPLIT:
        return 0.25 + 0.4 * smooth(t, 0, FLY / 2) + 0.04 * math.sin(max(t - FLY, 0) * 0.8)
    if t < PULL:
        return 0.6 + 0.08 * math.sin((t - SPLIT) * 0.6) - 0.35 * smooth(t, FALL, PULL - 1)
    return 0.25 + 1.15 * smooth(t, PULL, PULL + 4) + 0.6 * smooth(t, PULL + 6, END) + 0.12 * math.sin((t - PULL) * 0.9)


# ---------------------------------------------------------------- particles, relative to the orb facing away from its owner

def dust(colour: tuple, scale: float, x: float, y: float, z: float) -> str:
    return (f"particle minecraft:dust{{color:[{','.join(number(c) for c in colour)}],scale:{number(scale)}}} "
            f"^{number(x)} ^{number(y)} ^{number(z)} 0 0 0 0 1")


def moving(particle: str, point: tuple, velocity: tuple) -> str:
    x, y, z = map(number, point)
    return f"particle minecraft:{particle} ~{x} ~{y} ~{z} {' '.join(map(number, velocity))} 1 0"


def sphere(count: int, offset: float = 0) -> list:
    points = []
    for i in range(count):
        y = 1 - 2 * (i + 0.5) / count
        ring = math.sqrt(1 - y * y)
        a = i * math.pi * (3 - math.sqrt(5)) + offset
        points.append((ring * math.cos(a), y, ring * math.sin(a)))
    return points


def particles(t: int) -> list:
    lines = []
    for i, colour in enumerate(COLOURS):
        if t < FLY:
            a = t * 0.7 + i * ARM
            lines.append(dust(colour, 0.7, 0.35 * math.cos(a), 0.35 * math.sin(a), -0.2))
        elif t < SPLIT:
            a = t * 0.5 + i * ARM
            r = 1.6 * (1 - (t - FLY) / (SPLIT - FLY)) + 0.3
            lines.append(dust(colour, 0.8, r * math.cos(a), r * math.sin(a), 0))
        elif t < GYRO:
            for k in range(2):
                r = 0.6 + ((t - SPLIT) * 0.12 + k * 0.9) % 1.8
                a = t * 0.18 + i * ARM - r * 1.5
                lines.append(dust(colour, 1.1 - r * 0.3, r * math.cos(a), r * math.sin(a), 0))
        elif t < FALL:
            r = 1.6 + 0.4 * math.sin((t - GYRO) * 0.4)
            for k in range(2):
                a = t * 0.45 + k * math.pi
                lines.append(dust(colour, 0.9, *turned((r * math.cos(a), r * math.sin(a), 0), i * math.pi / 5, 90)))
        elif t < PULL:
            r = 2.6 * (1 - (t - FALL) / (PULL - FALL)) + 0.2
            lines += [dust(colour, 0.9, *(c * r for c in point)) for point in sphere(10, t * 0.6)[i::5]]
        else:
            # a funnel that opens towards the owner and runs into the orb once
            depth = 1 - (t - PULL) * 0.09
            if depth < 0:
                continue
            a = i * ARM + t * 0.35 + depth * 4
            r = 0.35 + 1.5 * depth
            lines.append(dust(colour, 0.6 + 0.6 * depth, r * math.cos(a), r * math.sin(a), -4 * depth))
    if FALL <= t < PULL:
        r = 2.6 * (1 - (t - FALL) / (PULL - FALL)) + 0.8
        lines += [moving("end_rod", [c * r for c in p], [c * -0.12 for c in p]) for p in sphere(3, t * 1.1)]
    if t == PULL:
        lines += ["particle minecraft:flash{color:-1} ~ ~ ~", "particle minecraft:sonic_boom ~ ~ ~",
                  "particle minecraft:gust ~ ~ ~"]
        lines += [moving("end_rod", [c * 0.3 for c in p], [c * 0.28 for c in p]) for p in sphere(30)]
    if t >= PULL:
        lines += [moving("reverse_portal", [c * 2.2 for c in p], [c * -0.11 for c in p]) for p in sphere(3, t * 0.9)]
    return lines


# ---------------------------------------------------------------- files

def scale(t: int) -> str:
    return f"scale:{floats([size(t)] * 3)}"


for t in range(1, END + 1):
    lines = [f"data merge entity @s {{start_interpolation:0,interpolation_duration:2,transformation:{{{scale(t)}}}}}"]
    write_text(LOGIC / f"animation/frames/{t}.mcfunction", "\n".join(lines + particles(t)) + "\n")
write_text(LOGIC / "animation/frames/next.mcfunction", "".join(
    f"execute if score @s {TAG}.age matches {t} run return run function {FUNCTION}/animation/frames/{t}\n"
    for t in range(1, END + 1)))

print(f"{END} frames")
