"""Adds the new custom music discs. Settings come from config.json ("music_discs").

To add a disc:
    music_discs.list (data/music_discs.json): a line at the end, "<id>": "Artist - Song"
    resourcepack: assets/lbl/sounds/music_disc/<id>.ogg
                  assets/lbl/textures/item/music_disc/<id>.png, 16x16
Discs the datapack already has are left as they are. python music_discs.py --all generates every disc again, to
apply a changed name, sound or music_discs setting to the existing ones.

Datapack (lbl):
    jukebox_song/<id>.json, loot_table/disc/discs/<id>.json, function/disc/give/<id>.mcfunction,
    loot_table/disc/random.json (one of the discs at random, except those in music_discs.random_exclude)
    villager_trade/wandering_trader/disc/<id>.json and the tag #lbl:wandering_trader/disc, the same discs
    sold for music_discs.trader_price emeralds
Resourcepack (lbl):
    models and item definitions, sounds.json, jukebox_song.lbl.<id> in lang/en_us.json
Resourcepack (minecraft):
    sounds.json, the vanilla music discs with the same music_discs.attenuation_distance as the custom ones
    (a jukebox plays at volume 4, so it is heard up to 4 times that far; the vanilla default is 16)

Run creative_menu.py afterwards to show new discs in the creative menu.
Files that would not change are left untouched, and nothing is ever deleted.
"""

import json
import struct
import sys
from pathlib import Path

from common import CONFIG, DATAPACKS, RESOURCEPACKS, disc_songs, merge, read_json, write_json, write_text
from vanilla import asset

DISCS = CONFIG["music_discs"]
ALL = "--all" in sys.argv[1:]
DP = DATAPACKS / DISCS["datapack"] / "data/lbl"
RP = RESOURCEPACKS / DISCS["resourcepack"] / "assets/lbl"
VANILLA_RP = RESOURCEPACKS / DISCS["resourcepack"] / "assets/minecraft"
ATTENUATION = DISCS["attenuation_distance"]

BASE_ITEM = "minecraft:music_disc_creator"
# the item name of each disc is a vanilla disc with the same comparator signal, so packs that show the signal
# in the disc name (e.g. Vanilla Tweaks) show the right one
SIGNAL_DISCS = {1: "13", 2: "cat", 3: "blocks", 4: "chirp", 5: "far", 6: "mall", 7: "mellohi", 8: "stal",
                9: "strad", 10: "ward", 11: "11", 12: "wait", 13: "pigstep", 14: "otherside", 15: "5"}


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


def comparator_output(path: Path, n: int) -> int:
    """Keeps the signal an existing disc already has, so adding or renaming discs leaves the others alone."""
    if path.exists():
        return read_json(path)["comparator_output"]
    return n % 15 + 1


def disc_modifiers(disc: str, signal: int) -> list:
    return [
        {"type": "minecraft:set_enchantments", "enchantments": {"lbl:rejecting_curse": 1}},
        {
            "type": "minecraft:set_components",
            "components": {
                "minecraft:custom_data": {"item": "music_disc", "music_disc": disc},
                "minecraft:item_name": {"translate": f"item.minecraft.music_disc_{SIGNAL_DISCS[signal]}", "color": "aqua"},
                "minecraft:item_model": f"lbl:music_disc/{disc}",
                "minecraft:jukebox_playable": f"lbl:{disc}",
                "minecraft:tooltip_display": {"hidden_components": ["minecraft:enchantments"]},
                "minecraft:enchantment_glint_override": False,
            },
        },
    ]


def append(path: Path, key: str, values: list) -> None:
    """Adds the values to the end of the file's list `key`; with --all they are the whole list."""
    table = read_json(path)
    target = table["pools"][0] if "pools" in table else table
    target[key] = values if ALL else target[key] + [value for value in values if value not in target[key]]
    write_json(path, table, 4)


songs = disc_songs()
new = [disc for disc in songs if ALL or not (DP / f"jukebox_song/{disc}.json").exists()]
missing = [path for disc in new for path in (RP / f"sounds/music_disc/{disc}.ogg",
                                             RP / f"textures/item/music_disc/{disc}.png") if not path.exists()]
if missing:
    sys.exit("missing files:\n" + "\n".join(f"  {path}" for path in missing))

sounds_path = RP / "sounds.json"
sounds = read_json(sounds_path)
lang_path = RP / "lang/en_us.json"
lang = read_json(lang_path)

new_sounds, new_lang, signals = {}, {}, {}
for n, disc in enumerate(songs):
    if disc not in new:
        continue
    new_sounds[f"music_disc.{disc}"] = {"sounds": [{"name": f"lbl:music_disc/{disc}", "stream": True,
                                                      "attenuation_distance": ATTENUATION}]}
    new_lang[f"jukebox_song.lbl.{disc}"] = songs[disc]
    write_json(RP / f"models/item/music_disc/{disc}.json", {
        "parent": "minecraft:item/generated",
        "textures": {"layer0": f"lbl:item/music_disc/{disc}"},
    }, "\t")
    write_json(RP / f"items/music_disc/{disc}.json", {
        "model": {"type": "minecraft:model", "model": f"lbl:item/music_disc/{disc}"},
    }, "\t")

    signals[disc] = comparator_output(DP / f"jukebox_song/{disc}.json", n)
    write_json(DP / f"jukebox_song/{disc}.json", {
        "sound_event": {"sound_id": f"lbl:music_disc.{disc}"},
        "description": {"translate": f"jukebox_song.lbl.{disc}"},
        "length_in_seconds": round(ogg_seconds(RP / f"sounds/music_disc/{disc}.ogg"), 2),
        "comparator_output": signals[disc],
    }, 4)
    write_json(DP / f"loot_table/disc/discs/{disc}.json", {
        "type": "minecraft:generic",
        "pools": [{
            "rolls": 1,
            "entries": [{
                "type": "minecraft:item",
                "name": BASE_ITEM,
                "modifier": disc_modifiers(disc, signals[disc]),
            }],
        }],
    }, 4)
    write_text(DP / f"function/disc/give/{disc}.mcfunction", f"loot give @s loot lbl:disc/discs/{disc}\n")

random_discs = [disc for disc in new if disc not in DISCS.get("random_exclude", [])]
append(DP / "loot_table/disc/random.json", "entries",
       [{"type": "minecraft:loot_table", "value": f"lbl:disc/discs/{disc}"} for disc in random_discs])
for disc in random_discs:
    write_json(DP / f"villager_trade/wandering_trader/disc/{disc}.json", {
        "wants": {"id": "minecraft:emerald", "count": DISCS["trader_price"]},
        "gives": {"id": BASE_ITEM},
        "given_item_modifier": disc_modifiers(disc, signals[disc]),
        "max_uses": 1,
        "reputation_discount": 0.05,
    }, 4)
append(DP / "tags/villager_trade/wandering_trader/disc.json", "values",
       [f"lbl:wandering_trader/disc/{disc}" for disc in random_discs])

write_json(sounds_path, merge(sounds, new_sounds), "\t")
write_json(lang_path, merge(lang, new_lang), 2)

vanilla_sounds_path = VANILLA_RP / "sounds.json"
vanilla_sounds = read_json(vanilla_sounds_path) if vanilla_sounds_path.exists() else {}
vanilla_discs = {}
for event, entry in json.loads(asset("sounds.json")).items():
    if event.startswith("music_disc.") and (ALL or event not in vanilla_sounds):
        vanilla_discs[event] = {"replace": True, "sounds": [
            dict({"name": sound} if isinstance(sound, str) else sound, attenuation_distance=ATTENUATION)
            for sound in entry["sounds"]]}
write_json(vanilla_sounds_path, merge(vanilla_sounds, vanilla_discs), "\t")

sys.stdout.reconfigure(encoding="utf-8")
print(f"{len(songs)} discs, {len(new)} generated" + (f": {', '.join(new)}" if new and not ALL else ""))
