#!/usr/bin/env python3
"""Extract every player-visible string from Andor's Trail content JSON.

Walks a project for *.json files, recognises the AT content types by their
structure (not their file names, so it works on any mod or the main repo),
and writes the text out in reading-sized chunks for proofreading.

Output: one line per distinct text
    <text>\t<file>|<id>|<field>[ ; <file>|<id>|<field> ...]
Identical texts (e.g. the same reply on 12 oven phrases) are listed once with
every place they occur, so each string only has to be read one time.

Usage:
    python extract_text.py --root . [--out-dir DIR] [--since REF]
                           [--include-hidden] [--chunk-chars N] [paths ...]
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import OrderedDict

SKIP_DIRS = {".git", "node_modules", "build", "bin", "obj", ".gradle", ".idea"}
# Reply texts the engine treats as "no text / continue" rather than showing.
PLACEHOLDER_REPLIES = {"N", "X", ""}


def classify(obj):
    """Return the AT content type of one JSON object, or None."""
    if not isinstance(obj, dict) or "id" not in obj:
        return None
    if "stages" in obj:
        return "quest"
    if "replies" in obj or "message" in obj:
        return "conversation"
    if "items" in obj and "name" not in obj:
        return None  # droplist
    if "name" in obj:
        if "maxHP" in obj or "monsterClass" in obj or "phraseID" in obj or "spawnGroup" in obj:
            return "monster"
        if "abilityEffect" in obj or "isPositive" in obj or "isStacking" in obj:
            return "condition"
        if "category" in obj or "displaytype" in obj or "iconID" in obj:
            return "item"
        return "named"
    return None


# Internal testing dialog (debug teleport menu), never seen by players.
IGNORED_CONVERSATIONS = {"dbg_prj"}


def entries_from(data, include_hidden):
    """Yield (id, field, text) for every player-visible string in a file's data."""
    if not isinstance(data, list):
        return
    for obj in data:
        kind = classify(obj)
        if kind is None:
            continue
        oid = obj["id"]
        if kind == "conversation" and oid in IGNORED_CONVERSATIONS:
            continue
        if kind == "conversation":
            msg = obj.get("message")
            if isinstance(msg, str) and msg.strip():
                yield oid, "message", msg
            for n, r in enumerate(obj.get("replies") or []):
                t = r.get("text") if isinstance(r, dict) else None
                if isinstance(t, str) and t.strip() not in PLACEHOLDER_REPLIES:
                    yield oid, f"reply[{n}]", t
        elif kind == "quest":
            if not include_hidden and not obj.get("showInLog"):
                continue
            if isinstance(obj.get("name"), str):
                yield oid, "name", obj["name"]
            for s in obj.get("stages") or []:
                t = s.get("logText")
                if isinstance(t, str) and t.strip():
                    yield oid, f"stage {s.get('progress')}", t
        else:
            for field in ("name", "description"):
                t = obj.get(field)
                if isinstance(t, str) and t.strip():
                    yield oid, field, t


LINT_RULES = [
    ("doubled word", re.compile(r"\b(\w+) \1\b", re.I)),
    ("missing space after sentence end", re.compile(r"[a-z][.!?][A-Z][a-z]")),
    ("space before punctuation", re.compile(r"\w (?:[,;:!?]|\.(?!\.))(?!\w)")),
    ("double space", re.compile(r"\S  +\S")),
    ("leading/trailing whitespace", re.compile(r"^\s|\s$")),
    ("curly quote/apostrophe (rest of the data uses straight ones?)", re.compile("[‘’“”]")),
    # (?<!\.) skips ellipses, which legitimately continue in lowercase ("... so sleepy")
    ("lowercase after sentence end", re.compile(r"(?<![.\s])[.!?] +(?!e\.g|i\.e)[a-z]")),
    ("starts with lowercase", re.compile(r"^[a-z]")),
    ("contraction missing apostrophe", re.compile(
        r"\b(?:Im|dont|doesnt|didnt|isnt|wasnt|arent|werent|cant|couldnt|wouldnt|shouldnt|"
        r"youre|theyre|thats|whats|ive|youve|weve|theyve|lets go|D-dont)\b")),
    ("it's where its is likely", re.compile(r"\bit's (?:own|reach|importance|branches|way back|body|eyes)\b", re.I)),
]


def lint(text):
    """Cheap mechanical checks. Return list of (rule, snippet)."""
    found = []
    for name, rx in LINT_RULES:
        m = rx.search(text)
        if m:
            s = max(0, m.start() - 15)
            found.append((name, text[s:m.end() + 15].strip()))
    # Unbalanced brackets / quotes (narration uses [...], speech uses "...")
    if text.count("[") != text.count("]"):
        found.append(("unbalanced [ ]", text[:60]))
    if text.count("(") != text.count(")"):
        found.append(("unbalanced ( )", text[:60]))
    if text.count('"') % 2:
        found.append(('odd number of " (may continue in next phrase)', text[:60]))
    return found


def load_json_text(raw, label):
    try:
        return json.loads(raw)
    except ValueError as e:
        print(f"warning: could not parse {label}: {e}", file=sys.stderr)
        return None


def git_old_version(root, rel, ref):
    try:
        out = subprocess.run(["git", "-C", root, "show", f"{ref}:{rel}"],
                             capture_output=True, check=True)
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None  # file is new since REF (or no git): everything counts as changed
    return load_json_text(out.stdout.decode("utf-8-sig", "replace"), f"{ref}:{rel}")


def find_json(root, paths):
    targets = paths or [root]
    for t in targets:
        if os.path.isfile(t):
            yield t
            continue
        for dirpath, dirnames, filenames in os.walk(t):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
            for fn in sorted(filenames):
                if fn.lower().endswith(".json"):
                    yield os.path.join(dirpath, fn)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*", help="specific files/folders (default: whole --root)")
    ap.add_argument("--root", default=".", help="project root (default: current folder)")
    ap.add_argument("--out-dir", help="where to write chunk files (default: a new temp folder)")
    ap.add_argument("--since", metavar="REF", help="only strings that are new/changed since this git ref")
    ap.add_argument("--include-hidden", action="store_true",
                    help="also include quests with showInLog=0 (normally invisible to players)")
    ap.add_argument("--chunk-chars", type=int, default=60000,
                    help="max characters per chunk file (default 60000, comfortably readable in one go)")
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    out_dir = args.out_dir or tempfile.mkdtemp(prefix="at_proofread_")
    os.makedirs(out_dir, exist_ok=True)

    grouped = OrderedDict()   # text -> [locations]
    per_file = OrderedDict()
    hidden_quests = []
    for path in find_json(root, [os.path.abspath(p) for p in args.paths]):
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        with open(path, encoding="utf-8-sig") as f:
            data = load_json_text(f.read(), rel)
        if data is None:
            continue
        if isinstance(data, list):
            hidden_quests += [f"{rel}|{o['id']}" for o in data
                              if classify(o) == "quest" and not o.get("showInLog")]
        new = list(entries_from(data, args.include_hidden))
        if not new:
            continue
        if args.since:
            old_data = git_old_version(root, rel, args.since)
            old = {(i, fld): t for i, fld, t in entries_from(old_data or [], args.include_hidden)}
            new = [(i, fld, t) for i, fld, t in new if old.get((i, fld)) != t]
        for oid, field, text in new:
            clean = text.replace("\r", "").replace("\n", "\\n")
            grouped.setdefault(clean, []).append(f"{rel}|{oid}|{field}")
            per_file[rel] = per_file.get(rel, 0) + 1

    # Write chunks, never splitting a line.
    chunks, buf, size = [], [], 0
    for text, locs in grouped.items():
        line = f"{text}\t{' ; '.join(locs)}\n"
        if buf and size + len(line) > args.chunk_chars:
            chunks.append(buf)
            buf, size = [], 0
        buf.append(line)
        size += len(line)
    if buf:
        chunks.append(buf)
    paths = []
    for n, c in enumerate(chunks, 1):
        p = os.path.join(out_dir, f"chunk_{n:02d}.txt")
        with open(p, "w", encoding="utf-8") as f:
            f.writelines(c)
        paths.append(p)

    lint_path = os.path.join(out_dir, "lint.txt")
    n_lint = 0
    with open(lint_path, "w", encoding="utf-8") as f:
        for text, locs in grouped.items():
            for rule, snippet in lint(text.replace("\\n", "\n")):
                f.write(f"{rule}\t{snippet!r}\t{' ; '.join(locs)}\n")
                n_lint += 1

    total = sum(per_file.values())
    print(f"strings: {total}  distinct: {len(grouped)}  files: {len(per_file)}"
          + (f"  (changed since {args.since})" if args.since else ""))
    for rel, n in per_file.items():
        print(f"  {n:5d}  {rel}")
    if hidden_quests and not args.include_hidden:
        print("skipped hidden quests (showInLog=0): " + ", ".join(h.split("|")[1] for h in hidden_quests))
    print(f"lint hits: {n_lint}  ->  {lint_path.replace(os.sep, '/')}")
    print("chunks:")
    for p in paths:
        print("  " + p.replace(os.sep, "/"))


if __name__ == "__main__":
    main()
