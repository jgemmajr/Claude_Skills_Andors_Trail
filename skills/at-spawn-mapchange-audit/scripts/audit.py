#!/usr/bin/env python3
"""Audit Tiled .tmx maps for spawn areas that touch map change events (MCEs).

Policy: a player arriving through an MCE must not land next to a monster they
could not see before the transition. A spawn area violates the policy when one
of its usable tiles overlaps, or is next to (including diagonally), a walkable
tile of an MCE. A gap of one or more tiles is fine.

The rules below follow the game engine (MonsterSpawningController,
MonsterMovementController.monsterCanMoveTo, TMXMapTranslator, Monster.isAgressive):

Walkability: any tile drawn on the layer named "Walkable" is unwalkable. A
walkable spawn tile counts even if cut off from the rest of the spawn area,
because new monsters are placed on any free tile inside the spawn rectangle.

Areas: monsters can be neither placed on nor moved onto tiles covered by an
active "key", "mapchange" or "rest" object, unless the spawn has the property
ignoreAreas="true". An object is active unless its object group has the property
active="false". These tiles only limit the spawn side: the player still arrives
on the MCE.

Dialog: a monster is aggressive when it has no phraseID, or when it has a faction
and the player's standing with that faction is negative. A spawn whose monsters
all have a phraseID and no faction only ever starts a conversation, so it is not
a violation. Spawn groups are resolved like the engine does: the spawn's
"spawngroup" property (default: the spawn object's name) is matched, ignoring
case, against each monster's "spawnGroup" (default: its id), falling back to a
monster with that exact id. Monster data is read from every monsterlist*.json
under the --monsters folders (the base game's res/raw) and then under --root,
later files overriding earlier ones by monster id.

Usage:
  python audit.py [--root DIR] [--monsters DIR ...] [--out FILE] [--baseline REF]

  --root        project folder to scan for .tmx files (default: current folder)
  --monsters    folder with the base game's monsterlist*.json files, e.g.
                <andors-trail clone>/AndorsTrail/res/raw; may be repeated.
                Without it, spawns that use base-game monsters cannot be checked
                for dialog and stay flagged.
  --out         report path (default: <root>/spawn_mapchange_violations.txt)
  --baseline    git ref to compare against, to list what has been fixed
                (default: HEAD; use "none" to skip)

Prints a short summary; the full report is written to --out.
"""
import argparse, base64, glob, gzip, json, os, struct, subprocess, sys, tempfile, zlib
import xml.etree.ElementTree as ET


# ---------- monster data ----------

class Monsters:
    def __init__(self, folders):
        self.by_id, self.files = {}, 0
        for folder in folders:
            for f in sorted(glob.glob(os.path.join(folder, "**", "monsterlist*.json"), recursive=True)):
                try:
                    with open(f, encoding="utf-8") as fh:
                        data = json.load(fh)
                except (ValueError, OSError) as err:
                    print("warning: could not read %s: %s" % (f, err), file=sys.stderr)
                    continue
                self.files += 1
                for m in data if isinstance(data, list) else []:
                    if isinstance(m, dict) and m.get("id"):
                        self.by_id[m["id"]] = m
        self.groups = {}
        for m in self.by_id.values():
            self.groups.setdefault((m.get("spawnGroup") or m["id"]).lower(), []).append(m)

    def resolve(self, spawn_group):
        found = self.groups.get(spawn_group.lower())
        if found:
            return found
        m = self.by_id.get(spawn_group)
        return [m] if m else []


def dialog_verdict(monsters):
    """(talk_only, note). talk_only is True when every monster has a phraseID and
    no faction, i.e. the engine never treats it as aggressive on arrival."""
    if not monsters:
        return False, "no monster data for this spawn group"
    silent = [m["id"] for m in monsters if not m.get("phraseID")]
    if silent:
        return False, None
    factions = [m["id"] + " (faction " + m["faction"] + ")" for m in monsters if m.get("faction")]
    if factions:
        return False, "has dialog, but turns hostile if the player's faction standing is negative: " + ", ".join(factions)
    return True, None


# ---------- map geometry ----------

def layer_gids(layer):
    data = layer.find("data")
    enc, comp = data.get("encoding"), data.get("compression")
    if enc == "csv":
        return [int(v) for v in data.text.replace("\n", "").split(",") if v.strip()]
    if enc == "base64":
        raw = base64.b64decode(data.text.strip())
        if comp == "zlib": raw = zlib.decompress(raw)
        elif comp == "gzip": raw = gzip.decompress(raw)
        elif comp: raise ValueError("unsupported compression: %s" % comp)
        return list(struct.unpack("<%dI" % (len(raw) // 4), raw))
    return [int(t.get("gid", 0)) for t in data.iter("tile")]  # legacy XML encoding


def blocked_tiles(root):
    width = int(root.get("width"))
    blocked = set()
    for layer in root.iter("layer"):
        if layer.get("name") != "Walkable":
            continue
        for i, gid in enumerate(layer_gids(layer)):
            if gid & 0x1FFFFFFF:
                blocked.add((i % width, i // width))
    return blocked


def tile_rect(obj, tw, th):
    x, y = float(obj.get("x", 0)), float(obj.get("y", 0))
    w, h = float(obj.get("width", 0)), float(obj.get("height", 0))
    return (int(x // tw), int(y // th),
            int(max(x, x + w - 0.001) // tw), int(max(y, y + h - 0.001) // th))


def rect_gap(a, b):
    return max(max(0, b[0] - a[2], a[0] - b[2]), max(0, b[1] - a[3], a[1] - b[3]))


def cells(r):
    return [(x, y) for x in range(r[0], r[2] + 1) for y in range(r[1], r[3] + 1)]


def prop(obj, name):
    props = obj.find("properties")
    if props is None:
        return None
    for p in props.iter("property"):
        if (p.get("name") or "").lower() == name.lower():
            return p.get("value") if p.get("value") is not None else (p.text or "")
    return None


def objtype(o):
    return (o.get("type") or o.get("class") or "").lower()


def map_objects(root):
    """Yields (object, group_is_active) for every object in every object group."""
    for group in root.iter("objectgroup"):
        active = (prop(group, "active") or "true").strip().lower() != "false"
        for o in group.iter("object"):
            yield o, active


def walkable_contact(spawn_r, mce_r, blocked, spawn_blocked=None):
    """Smallest distance (0 or 1) between a usable spawn tile and a walkable MCE
    tile, or None if they only meet through unusable tiles. spawn_blocked (if
    given) is the set of tiles the spawn's monsters cannot use; MCE tiles are
    filtered by walkability only."""
    sb = blocked if spawn_blocked is None else spawn_blocked
    spawn_cells = [c for c in cells(spawn_r) if c not in sb]
    mce_cells = [c for c in cells(mce_r) if c not in blocked] or cells(mce_r)
    best = None
    for a in spawn_cells:
        for b in mce_cells:
            d = max(abs(a[0] - b[0]), abs(a[1] - b[1]))
            if d <= 1 and (best is None or d < best):
                best = d
                if d == 0: return 0
    return best


def scan(root_dir, monsters):
    """Returns a dict of result buckets plus the file count. Each bucket maps
    (relative map path, spawn name, mce name) -> (kind, note)."""
    R = {b: {} for b in ("violations", "walk", "areas", "dialog")}
    files = sorted(glob.glob(os.path.join(root_dir, "**", "*.tmx"), recursive=True))
    for f in files:
        rel = os.path.relpath(f, root_dir).replace(os.sep, "/")
        try:
            root = ET.parse(f).getroot()
        except ET.ParseError as err:
            print("warning: could not parse %s: %s" % (rel, err), file=sys.stderr)
            continue
        tw, th = int(root.get("tilewidth")), int(root.get("tileheight"))
        objs = list(map_objects(root))
        spawns = [o for o, _ in objs if objtype(o) == "spawn"]
        mces = [o for o, _ in objs if objtype(o) == "mapchange"]
        if not spawns or not mces:
            continue
        blocked = blocked_tiles(root)
        area_tiles = set()
        for o, active in objs:
            if active and objtype(o) in ("key", "mapchange", "rest"):
                area_tiles.update(cells(tile_rect(o, tw, th)))
        for s in spawns:
            sr = tile_rect(s, tw, th)
            ignores_areas = (prop(s, "ignoreAreas") or "").strip().lower() == "true"
            spawn_blocked = blocked if ignores_areas else blocked | area_tiles
            group = prop(s, "spawngroup") or s.get("name") or ""
            verdict = None
            for c in mces:
                cr = tile_rect(c, tw, th)
                g = rect_gap(sr, cr)
                if g > 1:
                    continue
                key = (rel, s.get("name") or "(unnamed)", c.get("name") or "(unnamed)")
                d = walkable_contact(sr, cr, blocked)
                if d is None:
                    R["walk"][key] = ("overlaps" if g == 0 else "touches", None)
                    continue
                da = walkable_contact(sr, cr, blocked, spawn_blocked)
                if da is None:
                    R["areas"][key] = ("overlaps" if d == 0 else "touches", None)
                    continue
                kind = "overlaps" if da == 0 else "touches"
                if verdict is None:
                    verdict = dialog_verdict(monsters.resolve(group))
                talk_only, note = verdict
                if talk_only:
                    ids = ", ".join(m["id"] for m in monsters.resolve(group))
                    R["dialog"][key] = (kind, "dialog only: " + ids)
                    continue
                R["violations"][key] = (kind, note)
    return R, len(files)


# ---------- git baseline ----------

def export_baseline(root_dir, ref):
    """Copy the .tmx files as they were at `ref` into a temp folder, or None."""
    try:
        top = subprocess.run(["git", "-C", root_dir, "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, check=True).stdout.strip()
        prefix = subprocess.run(["git", "-C", root_dir, "rev-parse", "--show-prefix"],
                                capture_output=True, text=True, check=True).stdout.strip()
        listed = subprocess.run(["git", "-C", top, "ls-tree", "-r", "--name-only", ref],
                                capture_output=True, text=True, check=True).stdout.split("\n")
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None
    tmp = tempfile.mkdtemp(prefix="spawn_audit_")
    for path in listed:
        if not path.endswith(".tmx") or not path.startswith(prefix):
            continue
        blob = subprocess.run(["git", "-C", top, "show", "%s:%s" % (ref, path)],
                              capture_output=True, check=True).stdout
        dest = os.path.join(tmp, path[len(prefix):])
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(blob)
    return tmp


# ---------- report ----------

def by_map(d):
    g = {}
    for k in sorted(d):
        g.setdefault(k[0], []).append(k)
    return g


def pair_line(k, val, suffix=""):
    kind, note = val
    line = "   spawn '%s' %s mapchange '%s'%s" % (k[1], kind, k[2], suffix)
    return line + ("   [%s]" % note if note else "")


def section(L, title, bucket, suffix_for=lambda k: ""):
    L += ["", title, "=" * 60]
    for m, ks in by_map(bucket).items():
        L.append(m)
        L += [pair_line(k, bucket[k], suffix_for(k)) for k in ks]
    if not bucket: L.append("(none)")


def write_report(path, root_dir, nfiles, R, base, baseline_ref, monsters, monster_dirs):
    cur = R["violations"]
    open_maps = by_map(cur)
    fixed = {k: v for k, v in base.items() if k not in cur} if base is not None else {}
    new = {k for k in cur if base is not None and k not in base}
    fixed_maps = by_map(fixed)
    fully = [m for m in fixed_maps if m not in open_maps]
    partly = [m for m in fixed_maps if m in open_maps]
    unknown = sum(1 for v in cur.values() if v[1] and v[1].startswith("no monster data"))

    L = ["SPAWN / MAP CHANGE AUDIT - TMX MAPS",
         "Scanned %d .tmx files under %s" % (nfiles, os.path.abspath(root_dir)),
         "Monster data: %d monster types from %d files (%s)" % (
             len(monsters.by_id), monsters.files,
             ", ".join(os.path.abspath(d) for d in monster_dirs)),
         "",
         "Policy: no spawn area may touch a map change event (MCE) in any way: overlapping,",
         "sharing an edge, or meeting at a corner. A player arriving through the MCE must not",
         "land straight into a fight with a monster they could not see before transitioning.",
         "A gap of one or more tiles is OK.",
         "",
         "How a contact is judged (rules taken from the game engine):",
         "- Tiles drawn in the 'Walkable' layer are unwalkable. Walkable spawn tiles cut off from",
         "  the rest of the spawn area still count: monsters can be placed on any of them.",
         "- Monsters can't be placed on or step onto tiles under an active key, mapchange or rest",
         "  object, unless the spawn has ignoreAreas=true. Objects in a group with active=false",
         "  don't count.",
         "- A spawn whose monsters all have a phraseID (dialog) and no faction never attacks, so",
         "  it is not a violation. Monsters with a faction can turn hostile and stay flagged.",
         "- Alternate Walkable layers swapped in by replace events are not evaluated.",
         "",
         "SUMMARY",
         "=" * 60,
         "Maps still in violation:   %d" % len(open_maps)]
    if base is not None:
        L += ["Maps fully fixed:          %d   (compared with %s)" % (len(fully), baseline_ref),
              "Maps partly fixed:         %d   (still in violation, also counted above)" % len(partly)]
    if unknown:
        L += ["Open pairs whose spawn group has no monster data: %d (point --monsters at the" % unknown,
              "  base game's res/raw folder so they can be checked for dialog)"]
    L += ["", "1. MAPS STILL IN VIOLATION (%d)" % len(open_maps), "=" * 60]
    L += [os.path.basename(m) for m in open_maps] or ["(none)"]
    if base is not None:
        L += ["", "2. MAPS FIXED SINCE %s (%d fully, %d partly)" % (baseline_ref, len(fully), len(partly)), "=" * 60]
        L += [os.path.basename(m) + "  (fully fixed)" for m in fully]
        L += [os.path.basename(m) + "  (partly fixed, still listed in section 1)" for m in partly]
        if not fixed_maps: L.append("(none)")
    section(L, "3. DETAILS: OPEN VIOLATIONS", cur,
            lambda k: "   <- NEW since %s" % baseline_ref if k in new else "")
    if base is not None:
        section(L, "4. DETAILS: FIXED SINCE %s" % baseline_ref, fixed)
    section(L, "5. CLEARED BY WALKABILITY (rectangles touch, but only through unwalkable tiles)", R["walk"])
    section(L, "6. CLEARED BY AREAS (contact only through key/mapchange/rest tiles; spawn lacks ignoreAreas=true)", R["areas"])
    section(L, "7. CLEARED BY DIALOG (every monster in the spawn group has a phraseID and no faction)", R["dialog"])

    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(L) + "\n")
    return open_maps, fully, partly


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=".")
    ap.add_argument("--monsters", action="append", default=[])
    ap.add_argument("--out")
    ap.add_argument("--baseline", default="HEAD")
    a = ap.parse_args()

    root = a.root
    out = a.out or os.path.join(root, "spawn_mapchange_violations.txt")
    monster_dirs = a.monsters + [root]
    monsters = Monsters(monster_dirs)

    R, nfiles = scan(root, monsters)
    base = None
    if a.baseline.lower() != "none":
        tmp = export_baseline(root, a.baseline)
        if tmp:
            base = scan(tmp, monsters)[0]["violations"]
        else:
            print("note: no git baseline available, skipping the fixed-maps comparison", file=sys.stderr)

    cur = R["violations"]
    open_maps, fully, partly = write_report(out, root, nfiles, R, base, a.baseline, monsters, monster_dirs)
    print("Scanned %d .tmx files; %d monster types from %d files" % (
        nfiles, len(monsters.by_id), monsters.files))
    if not a.monsters:
        print("note: no --monsters folder given; spawns using base-game monsters can't be checked for dialog",
              file=sys.stderr)
    print("Maps still in violation: %d" % len(open_maps))
    for m, ks in open_maps.items():
        print("  %s" % m)
        for k in ks:
            print(pair_line(k, cur[k]).replace("   spawn", "    spawn", 1))
    print("Cleared by dialog: %d pairs; by areas: %d; by walkability: %d" % (
        len(R["dialog"]), len(R["areas"]), len(R["walk"])))
    if base is not None:
        print("Fixed since %s: %d fully, %d partly" % (a.baseline, len(fully), len(partly)))
    print("Report written to %s" % os.path.abspath(out))


if __name__ == "__main__":
    main()
