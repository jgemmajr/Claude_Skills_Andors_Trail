#!/usr/bin/env python3
"""Audit Tiled .tmx maps for spawn areas that touch map change events (MCEs).

Policy: a player arriving through an MCE must not land next to a monster they
could not see before the transition. A spawn area violates the policy when one
of its walkable tiles overlaps, or is next to (including diagonally), a walkable
tile of an MCE. A gap of one or more tiles is fine.

Walkability comes from each map's layer named exactly "Walkable": any tile drawn
there is unwalkable. A spawn tile that is walkable counts even if it is cut off
from the rest of the spawn area, because the game places new monsters on any
walkable tile inside the spawn rectangle.

Usage:
  python audit.py [--root DIR] [--exceptions FILE] [--out FILE] [--baseline REF]

  --root        project folder to scan for .tmx files (default: current folder)
  --exceptions  JSON file of approved exceptions
                (default: <root>/spawn_audit_exceptions.json if it exists)
  --out         report path (default: <root>/spawn_mapchange_violations.txt)
  --baseline    git ref to compare against, to list what has been fixed
                (default: HEAD; use "none" to skip)

Prints a short summary; the full report is written to --out.
"""
import argparse, base64, glob, gzip, json, os, struct, subprocess, sys, tempfile, zlib
import xml.etree.ElementTree as ET


# ---------- exceptions ----------

def load_exceptions(path):
    """Each entry matches a spawn/MCE pair when every field it gives matches.
    Fields: map, spawn, spawn_prefix, mapchange, only ("overlaps"|"touches"), reason."""
    if not path or not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    entries = data.get("exceptions", data) if isinstance(data, dict) else data
    for e in entries:
        if not e.get("reason"):
            print("warning: exception without a reason: %s" % e, file=sys.stderr)
    return entries


def matching_exception(entries, map_name, spawn, mce, kind):
    for e in entries:
        if "map" in e and e["map"] != map_name: continue
        if "spawn" in e and e["spawn"] != spawn: continue
        if "spawn_prefix" in e and not spawn.startswith(e["spawn_prefix"]): continue
        if "mapchange" in e and e["mapchange"] != mce: continue
        if "only" in e and e["only"] != kind: continue
        return e
    return None


def describe_exception(e):
    parts = []
    parts.append(e.get("map", "all maps"))
    if "spawn" in e: parts.append("spawn " + e["spawn"])
    if "spawn_prefix" in e: parts.append("spawns " + e["spawn_prefix"] + "*")
    if "mapchange" in e: parts.append("mapchange " + e["mapchange"])
    if "only" in e: parts.append("only " + e["only"])
    if len(parts) == 1 and "map" in e: parts.append("whole map")
    return " / ".join(parts) + ": " + e.get("reason", "(no reason given)")


# ---------- map geometry ----------

def layer_gids(layer, width):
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
        for i, gid in enumerate(layer_gids(layer, width)):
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


def walkable_contact(spawn_r, mce_r, blocked):
    """Smallest distance (0 or 1) between a walkable spawn tile and a walkable MCE
    tile, or None if they only meet through unwalkable tiles."""
    spawn_cells = [c for c in cells(spawn_r) if c not in blocked]
    mce_cells = [c for c in cells(mce_r) if c not in blocked] or cells(mce_r)
    best = None
    for a in spawn_cells:
        for b in mce_cells:
            d = max(abs(a[0] - b[0]), abs(a[1] - b[1]))
            if d <= 1 and (best is None or d < best):
                best = d
                if d == 0: return 0
    return best


def scan(root_dir, exceptions):
    """Returns (violations, cleared_by_walkability, excepted, file_count).
    Each is a dict keyed by (relative map path, spawn name, mce name) -> kind."""
    violations, cleared, excepted = {}, {}, {}
    files = sorted(glob.glob(os.path.join(root_dir, "**", "*.tmx"), recursive=True))
    for f in files:
        rel = os.path.relpath(f, root_dir).replace(os.sep, "/")
        map_name = os.path.basename(f)
        try:
            root = ET.parse(f).getroot()
        except ET.ParseError as err:
            print("warning: could not parse %s: %s" % (rel, err), file=sys.stderr)
            continue
        tw, th = int(root.get("tilewidth")), int(root.get("tileheight"))
        objs = list(root.iter("object"))
        spawns = [o for o in objs if o.get("type") == "spawn"]
        mces = [o for o in objs if o.get("type") == "mapchange"]
        if not spawns or not mces:
            continue
        blocked = blocked_tiles(root)
        for s in spawns:
            sr = tile_rect(s, tw, th)
            for c in mces:
                cr = tile_rect(c, tw, th)
                g = rect_gap(sr, cr)
                if g > 1:
                    continue
                key = (rel, s.get("name") or "(unnamed)", c.get("name") or "(unnamed)")
                d = walkable_contact(sr, cr, blocked)
                if d is None:
                    cleared[key] = "overlaps" if g == 0 else "touches"
                    continue
                kind = "overlaps" if d == 0 else "touches"
                exc = matching_exception(exceptions, map_name, key[1], key[2], kind)
                if exc:
                    excepted[key] = kind
                else:
                    violations[key] = kind
    return violations, cleared, excepted, len(files)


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


def pair_line(k, kind, suffix=""):
    return "   spawn '%s' %s mapchange '%s'%s" % (k[1], kind, k[2], suffix)


def write_report(path, root_dir, nfiles, cur, cleared, base, baseline_ref, exceptions):
    open_maps = by_map(cur)
    fixed = {k: v for k, v in base.items() if k not in cur} if base is not None else {}
    new = {k for k in cur if base is not None and k not in base}
    fixed_maps = by_map(fixed)
    fully = [m for m in fixed_maps if m not in open_maps]
    partly = [m for m in fixed_maps if m in open_maps]

    L = ["SPAWN / MAP CHANGE AUDIT - TMX MAPS",
         "Scanned %d .tmx files under %s" % (nfiles, os.path.abspath(root_dir)),
         "",
         "Policy: no spawn area may touch a map change event (MCE) in any way: overlapping,",
         "sharing an edge, or meeting at a corner. A player arriving through the MCE must not",
         "land straight into a fight with a monster they could not see before transitioning.",
         "A gap of one or more tiles is OK.",
         "",
         "Walkability: tiles drawn in each map's 'Walkable' layer are unwalkable. A spawn only",
         "counts if one of its walkable tiles overlaps or is next to (including diagonally) a",
         "walkable MCE tile. Walkable spawn tiles cut off from the rest of the spawn area still",
         "count, because monsters can be placed on any walkable tile inside the spawn area.",
         "Alternate Walkable layers swapped in by replace events are not evaluated.",
         "",
         "SUMMARY",
         "=" * 60,
         "Maps still in violation:   %d" % len(open_maps)]
    if base is not None:
        L += ["Maps fully fixed:          %d   (compared with %s)" % (len(fully), baseline_ref),
              "Maps partly fixed:         %d   (still in violation, also counted above)" % len(partly)]
    L += ["", "1. MAPS STILL IN VIOLATION (%d)" % len(open_maps), "=" * 60]
    L += [os.path.basename(m) for m in open_maps] or ["(none)"]
    if base is not None:
        L += ["", "2. MAPS FIXED SINCE %s (%d fully, %d partly)" % (baseline_ref, len(fully), len(partly)), "=" * 60]
        L += [os.path.basename(m) + "  (fully fixed)" for m in fully]
        L += [os.path.basename(m) + "  (partly fixed, still listed in section 1)" for m in partly]
        if not fixed_maps: L.append("(none)")
    L += ["", "3. DETAILS: OPEN VIOLATIONS", "=" * 60]
    for m, ks in open_maps.items():
        L.append(m)
        L += [pair_line(k, cur[k], "   <- NEW since %s" % baseline_ref if k in new else "") for k in ks]
    if not open_maps: L.append("(none)")
    if base is not None:
        L += ["", "4. DETAILS: FIXED SINCE %s" % baseline_ref, "=" * 60]
        for m, ks in fixed_maps.items():
            L.append(m)
            L += [pair_line(k, fixed[k]) for k in ks]
        if not fixed_maps: L.append("(none)")
    L += ["", "5. CLEARED BY WALKABILITY (rectangles touch, but only through unwalkable tiles)", "=" * 60]
    for m, ks in by_map(cleared).items():
        L.append(m)
        L += [pair_line(k, cleared[k]) for k in ks]
    if not cleared: L.append("(none)")
    L += ["", "6. APPROVED EXCEPTIONS (reviewed, not violations)", "=" * 60]
    L += [describe_exception(e) for e in exceptions] or ["(none)"]

    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(L) + "\n")
    return open_maps, fully, partly


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=".")
    ap.add_argument("--exceptions")
    ap.add_argument("--out")
    ap.add_argument("--baseline", default="HEAD")
    a = ap.parse_args()

    root = a.root
    exc_path = a.exceptions or os.path.join(root, "spawn_audit_exceptions.json")
    out = a.out or os.path.join(root, "spawn_mapchange_violations.txt")
    exceptions = load_exceptions(exc_path)

    cur, cleared, _, nfiles = scan(root, exceptions)
    base = None
    if a.baseline.lower() != "none":
        tmp = export_baseline(root, a.baseline)
        if tmp:
            base = scan(tmp, exceptions)[0]
        else:
            print("note: no git baseline available, skipping the fixed-maps comparison", file=sys.stderr)

    open_maps, fully, partly = write_report(out, root, nfiles, cur, cleared, base, a.baseline, exceptions)
    print("Scanned %d .tmx files; %d exceptions loaded from %s" %
          (nfiles, len(exceptions), exc_path if os.path.exists(exc_path) else "(no exceptions file)"))
    print("Maps still in violation: %d" % len(open_maps))
    for m, ks in open_maps.items():
        print("  %s" % m)
        for k in ks:
            print("    spawn '%s' %s mapchange '%s'" % (k[1], cur[k], k[2]))
    if base is not None:
        print("Fixed since %s: %d fully, %d partly" % (a.baseline, len(fully), len(partly)))
    print("Report written to %s" % os.path.abspath(out))


if __name__ == "__main__":
    main()
