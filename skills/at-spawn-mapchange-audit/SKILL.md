---
name: at-spawn-mapchange-audit
description: Audit Tiled .tmx maps for monster/NPC spawn areas that touch map change events (MCEs), the design policy that a player must never arrive on a map straight into a fight. Reads the map and monster data the way the game engine does (walkability, key/rest/mapchange areas, ignoreAreas, NPC dialog and factions) and produces an aggregated TXT report of violating maps, what has been fixed since the last commit, and what was cleared and why. Use this whenever the user asks to check, audit, scan or list maps for spawns next to / near / touching / overlapping map changes, MCEs, exits, entrances or transitions, wants to re-run the spawn audit, or questions why a spawn was or wasn't flagged, even if they don't use the word "audit".
---

# Spawn / map change audit

## Why this policy exists

When the player walks through a map change event (MCE) they arrive on the matching MCE of the
next map. If a monster can be standing right next to that arrival tile, the fight starts before
the player ever had a chance to see it. That's unfair, so the rule is: **no spawn area may touch
an MCE in any way** (overlap, shared edge, or diagonal corner). A gap of one or more tiles is fine.

## How a contact is judged

Every rule here comes from the game engine (`MonsterSpawningController.getRandomFreePosition`,
`MonsterMovementController.monsterCanMoveTo`, `TMXMapTranslator`, `Monster.isAgressive`), so the
audit flags what can really happen in game and nothing else. A spawn/MCE pair that touches is
cleared by the first rule that applies, and the report lists each cleared pair under that rule.

1. **Walkability.** Tiles drawn on a map's `Walkable` layer are unwalkable. If the spawn and the
   MCE only meet through unwalkable tiles, a monster can never stand next to the player. The
   reverse is a trap worth knowing about: a *walkable* spawn tile cut off from the rest of the
   spawn area (a pocket behind a wall) still counts. The game places new monsters on any free tile
   inside the spawn rectangle, so one can appear in that pocket even though nothing could walk there.
2. **Areas.** Monsters can be neither placed on nor moved onto tiles under an active `key`,
   `mapchange` or `rest` object. So a spawn that only meets an MCE through such tiles is cleared.
   This does not apply to a spawn with the property `ignoreAreas="true"`. An object counts as active
   unless its object group has `active="false"`. These tiles only limit the spawn side: the player
   still arrives on the MCE even if a key covers it, since keys block the player, not where they land.
3. **Dialog.** A monster is aggressive when it has no `phraseID`, or when it has a `faction` and the
   player's standing with that faction is negative. A spawn whose monsters all have a `phraseID` and
   no `faction` only ever starts a conversation when bumped, and never steps onto the player, so
   it's cleared. Monsters with a faction stay flagged, with a note, because they can turn hostile.

Spawn groups are resolved like the engine does. The spawn's `spawngroup` property is used, or the
spawn object's name if it has none. It is matched, ignoring case, against each monster's `spawnGroup`
(or its `id` if it has none), falling back to a monster with exactly that id. A spawn group can mix
several monster types, and all of them must have dialog for rule 3 to clear the spawn.

Key areas are easy to miss in Tiled (large ones like a `dummy_key` covering a whole strip). When a
user questions a result, show the evidence for it: the key objects covering the spawn tiles next to
the MCE, or the monster entries and their `phraseID`/`faction`.

## Running the audit

The scanner is `scripts/audit.py` in this skill's folder. It needs only Python 3 (no extra
packages). Run it from the project root, the folder that contains the maps:

```bash
python "<this skill's folder>/scripts/audit.py" --root . --monsters "<andors-trail clone>/AndorsTrail/res/raw"
```

`--monsters` points at the base game's monster data. Mod projects reuse base-game monsters on
their `altered` maps, so without it most of those spawns can't be checked for dialog and stay
flagged. The project's own `monsterlist*.json` files are always read too, and they override base
entries with the same id. If you don't know where the user's game clone is, look for a folder with
`AndorsTrail/res/raw/monsterlist*.json` near the project, and ask if you can't find one. The
summary and report say how many monster types were loaded and how many open pairs had no monster data.

Other options: `--out FILE` (default `spawn_mapchange_violations.txt` in the root), and `--baseline
REF` (git ref to compare with to list fixed maps; default `HEAD`, `none` to skip). Don't reimplement
the rules by hand. The script handles the tile maths, all Tiled layer encodings, monster data and
the git comparison.

After running it, tell the user:
- how many maps are still in violation, and list each one with the offending spawn and MCE names
  (include the note when there is one, such as a faction that can turn hostile)
- what was fixed since the baseline, if anything (fixes in the working copy are uncommitted, so
  mention that the team won't see them until they're committed)
- where the report was written

Keep the summary short; the report file has the full detail.

## When the user says a flagged spawn is fine

There is no exceptions list: the audit only knows what the map and monster data say. So find out
why the data disagrees with them, because the fix belongs in the data. For example: the NPC is meant
to talk but its monster entry has no `phraseID`, or the spawn should be blocked by a key that sits in
an inactive group. Say once what the data shows, with the evidence. If they're sure it's fine and the
data can't express why (an MCE that is only a script landing point, a spawn on the ground while the
MCE is up on a tower), it stays in the report; don't invent a way to hide it.

## Fixing violations

Only edit .tmx files if the user asks. The usual fix is to shrink or move the spawn rectangle so at
least one tile separates it from the MCE. Give the concrete new x/y/width/height in pixels (tile
size is in the map header) so the user can apply it in Tiled. Don't move MCEs, since their
positions must match the linked map.
