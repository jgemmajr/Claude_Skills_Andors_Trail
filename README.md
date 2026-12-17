# Claude Skills for Andor's Trail

[Claude Code](https://claude.com/claude-code) skills for people who build content for
[Andor's Trail](https://github.com/AndorsTrailRelease/andors-trail). Once they're installed,
Claude uses them automatically when you ask for something they cover. You don't call them by name.

| Skill | What it does | Try asking |
|---|---|---|
| `at-text-proofread` | Proofreads all the text a player can see (dialog, replies, items, monsters, actor conditions, quests) for grammar, spelling, punctuation and consistency. Writes a TXT report that lists each problem by object ID with a suggested fix. | "Proofread this mod" · "Check the dialog for typos since the last commit" |
| `at-spawn-mapchange-audit` | Scans Tiled `.tmx` maps for monster/NPC spawn areas that touch a map change event (MCE), so a player never arrives on a map straight into a fight. Follows the game engine's rules for walkability, key/rest areas, `ignoreAreas` and NPC dialog. | "Audit the maps for spawns near exits" · "Why was the spawn on map X flagged?" |

## Requirements

- Claude Code
- Python 3 on your `PATH` (the skills run small helper scripts)

## Install (recommended): as a plugin

In Claude Code, run:

```
/plugin marketplace add jgemmajr/Claude_Skills_Andors_Trail
/plugin install andors-trail@andors-trail-skills
```

Restart Claude Code when it asks you to. Run `/plugin` to check that `andors-trail` is installed.
Installed from a plugin, the skills have namespaced names such as `andors-trail:at-text-proofread`.

### Updating

```
/plugin marketplace update andors-trail-skills
```

New skills added to this repo show up after an update. You don't need to reinstall.

### Uninstalling

```
/plugin uninstall andors-trail@andors-trail-skills
```

## Install (alternative): copy the skills by hand

Use this if you'd rather not use plugins, or if you only want one skill. Copy the skill's folder
from `skills/` into your personal skills folder:

- Windows: `%USERPROFILE%\.claude\skills\`
- macOS / Linux: `~/.claude/skills/`

You should end up with, for example, `~/.claude/skills/at-text-proofread/SKILL.md`. To update a
skill copied this way, copy its folder again.

## Developing these skills

Keep this repo as the only copy of each skill, and link it into your skills folder so your edits
take effect right away and show up in `git status`:

```powershell
# Windows (a directory junction, no admin rights needed)
cmd /c mklink /J "%USERPROFILE%\.claude\skills\<skill-name>" "<path-to-repo>\skills\<skill-name>"
```

```bash
# macOS / Linux
ln -s "<path-to-repo>/skills/<skill-name>" ~/.claude/skills/<skill-name>
```

Don't install the plugin on the same machine as well, or the skills load twice.

### Adding a new skill

1. Create `skills/<skill-name>/SKILL.md`, with `name` and `description` frontmatter, plus any
   `scripts/` the skill needs.
2. Link it into your skills folder as shown above.
3. Add a row to the table at the top of this README.
4. Increase `version` in `.claude-plugin/plugin.json`, then commit and push.

## License

[MIT](LICENSE)
