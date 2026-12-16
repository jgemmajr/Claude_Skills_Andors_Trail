---
name: at-text-proofread
description: Proofread every piece of player-visible text in an Andor's Trail project (dialog messages and replies, item names and descriptions, monster/NPC names, actor conditions, quest names and quest log entries) for grammar, spelling, punctuation and consistency mistakes, and write a TXT report listing each problem by object ID with a suggested fix. Use this whenever the user asks to proofread, spell-check, grammar-check, copy-edit, review the writing/text/dialog/typos of an Andor's Trail mod, content repo or its JSON files, or wants to re-check only the text that changed since a commit, even if they don't say "proofread".
---

# Andor's Trail text proofread

The goal is a report a content author can work through line by line: every mistake a player
could actually see, located by its object ID, with a concrete fix. Finding real errors matters
more than finding many; a report padded with style nitpicks and false alarms gets ignored.

## 1. Extract the text

`scripts/extract_text.py` (in this skill's folder) finds every content JSON under the project,
recognises conversations, items, monsters, actor conditions and quests by their structure, and
writes the visible strings into chunk files sized to be read in one go. Run it from the project root:

```bash
python "<this skill's folder>/scripts/extract_text.py" --root . --out-dir "<scratch folder>/proofread"
```

Useful options:
- `--since REF` — only strings that are new or changed since a git ref (e.g. `HEAD~5`, `main`,
  a tag). Use it when the user asks to check "what I changed" / "the new dialog" / "since last time".
- `--include-hidden` — also include quests with `showInLog` 0. These never appear in the
  quest log, so they're skipped by default; include them only if the user asks.
- Positional paths limit the scan to particular files or folders.

What the script already handles, so you don't have to:
- The `dbg_prj` conversation (debug teleport menu) is internal testing dialog and is skipped.
  Don't report it.
- Reply texts `N`/`X` are engine placeholders ("continue"), not shown to players, and are skipped.
- Identical strings are merged into one line listing every place they occur, so a reply that
  appears on 20 phrases is read once and reported once with all its IDs.
- `lint.txt` holds mechanical hits: doubled words, missing space after a full stop, lowercase
  after a sentence end, contractions without apostrophes, curly quotes, unbalanced `[ ]`,
  trailing whitespace. Treat these as leads to confirm, not findings: a goblin saying
  "GO GO Chonkers!" is a deliberate doubled word, and a `"` left open often closes in the next phrase.

Each chunk line is `text<TAB>file|id|field ; file|id|field ...`. `\n` in text is a literal line break in game.

## 2. Read every chunk

Read all the chunk files fully, yourself. Don't sample, and don't grep for a list of known
misspellings instead of reading: most real errors are grammatical (comma splices, fragments,
wrong tense, scrambled word order, a missing word) and no pattern finds them. Keep a running list
of findings as you go so nothing is lost between chunks.

What to look for:
- Spelling and typos, including in proper nouns that are spelled differently in different places.
- Grammar: subject/verb agreement, tense consistency within a line, dangling modifiers
  ("After coughing, the smoke clears"), missing or doubled words, scrambled order.
- Punctuation: comma splices, fragments, missing end punctuation, a question ending in `.`,
  missing comma of direct address ("Sorry, $playername."), unbalanced brackets/quotes, stray `.`.
- Consistency across the whole data set: the same name or term spelled two ways (place names,
  NPC names, `OK`/`okay`, US/UK spelling, a game's own term capitalised two ways), an item that is
  a "bottle" in one place and a "bowl" in another, a quest log that contradicts the dialog.
- 'okay' (regardless of casing) should not be used and instead we use 'OK'.
- 'alright' should not be used and instead we use 'all right'.
- Leftover debug or placeholder text that a player could reach ("REMOVE THIS", "test", "TODO").
  Report these first; they're the most embarrassing to ship.
- The dialog attribute descriptors (the bracketed text doesn't need periods or other sentence terminators)

What is *not* an error — leave it alone:
- Deliberate character voice: goblins, lizardmen and other creatures with broken grammar, kids
  speaking casually, drunk or possessed characters, "Pleaseee", onomatopoeia, sound effects.
  Flag one of these only if it's inconsistent with how that same character talks elsewhere.
- Colloquial speech in dialog ("You better get out", "gonna") — dialog is speech, not prose.
  Narration, item descriptions and the quest log should be held to a stricter standard.
- `$playername` and other `$` tokens, `{1234}` number tokens, and `[bracketed narration]` are engine
  or house conventions. Check the punctuation around them, not the tokens themselves.
- Andor's Trail house style: item and monster names in sentence case ("Well-baked sweet pie",
  not "Well-Baked Sweet Pie"), US spelling, straight quotes and apostrophes. Departures from
  these are worth reporting as consistency issues.
- Text whose own content says it's deprecated or not to be flagged.
- Wording that is already grammatical. Report errors, not rewrites: "cause for" vs "cause of",
  "relatively safer", "as if it were never there" are preferences. If a fix only makes a correct
  sentence read the way you would have written it, leave it out.
- Spaced hyphens used as dashes ("fire creatures - spirits or whatever") are an allowed style.
- Small repetitions ("draw her attention away... That ought to get her attention") aren't errors.
- Object IDs don't need to match the display text (`yumyum` vs "yam-yam", a `firespirit1`
  phrase spoken by the "Fire person"). Don't infer a typo or a wrong speaker from an ID.
- Hidden quest logs (`showInLog` 0) are written short and rough on purpose. Even when they're
  included with `--include-hidden`, don't hold them to the quest-log standard.
- Characters may reason loosely, speak in fragments ("Nothing like I've ever seen before"), or
  be wrong about lore they have no way of knowing. An NPC or an old in-world book disagreeing
  with another source is a contradiction only if the text presents both as fact.
- Anything about data structure rather than text: the order of quest stages or objects in a
  file, stage numbering, conditions, rewards, IDs. This skill reports only the wording players
  read; it never comments on how the content is wired up.
- Wording that deliberately leaves someone's gender unstated ("the person named Jalmor"). Don't
  supply one.

Lore names are not typos just because they look odd (Dhayavar, Aewhata, Thukuzun). Only flag a
name when the data itself spells it two different ways, and say which spellings occur where.

## 3. Write the report

Write the report into the project root as `proofread_report.txt` unless the user names another
place (it isn't committed automatically; leave that to them). Use this layout:

```
PLAYER-VISIBLE TEXT PROOFREAD REPORT
====================================
Date: <today>
Scope: <what was scanned; whether --since was used; which hidden quests were skipped>

Format:  ID  [field]  -- problem  =>  suggested fix
reply[n] = the n-th reply (0-based) of that phrase.

1. LIKELY BUGS / MUST FIX      (debug text, broken sentences, typos in common words)
2..N. one section per area     (group by file or by feature: dialog, items, quest log...)
LAST. CONSISTENCY / STYLE      (low priority: naming, OK/okay, dashes, whitespace)
```

For each finding give the object ID, the field, a short quote of the faulty part, and the
corrected wording:

```
poisonland_lowyna2  [message]
    -- "Here it is. turned out pretty well, eh?"  => "Here it is. Turned out pretty well, eh?"
```

When one problem repeats across many objects (the same faulty reply on 20 phrases, a typo in a
family of items), write it once and list all the IDs, rather than 20 identical entries.

A long text with many problems (a lore book, a lecture) gets one entry with a bullet per error.

Misspelled IDs (e.g. `poisonlan_isolatedman12`) aren't visible to players; mention them in a
short note at the end at most.

## 4. Tell the user

Keep the chat summary short; the file has the detail. Give:
- where the report is
- the must-fix items (debug text, broken sentences) by ID
- the biggest themes (e.g. "comma splices throughout the baking messages", "two spellings of Lord Erwyn")
- anything skipped and why (hidden quests, map files, upstream base-game text if the user says so)
