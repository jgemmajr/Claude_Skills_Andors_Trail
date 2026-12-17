---
name: at-spawn-mapchange-audit
description: Audit Tiled .tmx maps for monster/NPC spawn areas that touch map change events (MCEs), the design policy that a player must never arrive on a map straight into a fight. Produces an aggregated TXT report of violating maps, what has been fixed since the last commit, and approved exceptions. Use this whenever the user asks to check, audit, scan or list maps for spawns next to / near / touching / overlapping map changes, MCEs, exits, entrances or transitions, wants to re-run the spawn audit, or says a flagged spawn is OK and should be added as an exception, even if they don't use the word "audit".
---

# Spawn / map change audit

## Why this policy exists

When the player walks through a map change event (MCE) they arrive on the matching MCE of the
next map. If a monster can be standing right next to that arrival tile, the fight starts before
the player ever had a chance to see it. That's unfair, so the rule is: **no spawn area may touch
an MCE in any way** (overlap, shared edge, or diagonal corner). A gap of one or more tiles is fine.

Walkability matters. Tiles drawn on a map's `Walkable` layer are unwalkable. If the spawn and the
MCE only meet through unwalkable tiles, a monster can never stand next to the player, so it's not
a violation. The reverse is a trap worth knowing about: a *walkable* spawn tile that is cut off
from the rest of the spawn area (for example a pocket behind a wall) still counts. The game places
new monsters on any walkable tile inside the spawn rectangle, so a monster can spawn in that pocket
right beside the exit even though nothing could ever walk there.

## Running the audit

The scanner is `scripts/audit.py` in this skill's folder. It needs only Python 3 (no extra
packages). Run it from the project root, the folder that contains the maps:

```bash
python "<this skill's folder>/scripts/audit.py" --root .
```

Options: `--exceptions FILE` (default `spawn_audit_exceptions.json` in the root), `--out FILE`
(default `spawn_mapchange_violations.txt` in the root), `--baseline REF` (git ref to compare with
to list fixed maps; default `HEAD`, `none` to skip). The script prints a summary and writes the
full report. Don't reimplement the geometry by hand; the script handles tile maths, all Tiled
layer encodings, and the git comparison.

After running it, tell the user:
- how many maps are still in violation, and list each one with the offending spawn and MCE names
- what was fixed since the baseline, if anything (fixes in the working copy are uncommitted, so
  mention that the team won't see them until they're committed)
- where the report was written

Keep the summary short; the report file has the full detail.

## Exceptions

Designers know things the map file can't tell us: an NPC has dialog and won't attack, an MCE is
really a script landing point, a spawn is on the ground while the MCE is up on a tower. These go in
the project's `spawn_audit_exceptions.json`, which lives in the project (not in this skill) so the
team can review and commit it. See `exceptions.example.json` in this skill's folder for the format.

Each entry matches a spawn/MCE pair when every field it gives matches:

| field | meaning |
|---|---|
| `map` | map file name, e.g. `guynmart.tmx` (omit = all maps; alone = whole map) |
| `spawn` | exact spawn object name |
| `spawn_prefix` | spawn names starting with this, e.g. `stn_gyra` |
| `mapchange` | exact MCE object name |
| `only` | `"overlaps"` or `"touches"`, to except only that kind of contact |
| `reason` | required: why it's OK, in the user's words |

When the user says a flagged item is fine:
1. Add the narrowest entry that covers what they said. "hannah has dialog" is one spawn on one map,
   not the whole map. Widen the scope only when they say so ("all stoutford_guard1c NPCs").
2. Record their reason. If they didn't give one, ask; the reason is what makes the list useful to
   the rest of the team.
3. If their reason doesn't match what the map data shows (for example they say a tile is
   unwalkable but the `Walkable` layer is empty there), say so once with the evidence, then
   respect their decision. They know the game.
4. Re-run the script so the report reflects the change.

Create `spawn_audit_exceptions.json` in the project root the first time it's needed.

## Fixing violations

Only edit .tmx files if the user asks. The usual fix is to shrink or move the spawn rectangle so at
least one tile separates it from the MCE. Give the concrete new x/y/width/height in pixels (tile
size is in the map header) so the user can apply it in Tiled. Don't move MCEs, since their
positions must match the linked map.
