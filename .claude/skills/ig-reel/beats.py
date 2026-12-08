#!/usr/bin/env python3
"""Estimate script timing and structure as a Reel beat sheet."""

import argparse
import json
import re
import sys

WORD_RE = re.compile(r"[A-Za-z0-9$%'’-]+")
SENT_RE = re.compile(r"[^.!?]+[.!?]*")
CONCRETE_RE = re.compile(r"\$\s?\d|\b\d[\d,.]*\b|(?<!^)\b[A-Z][a-z]{2,}\b", re.MULTILINE)
STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "if", "of", "to", "in", "on", "for",
    "with", "that", "this", "it", "is", "are", "was", "were", "be", "been",
    "you", "your", "i", "my", "me", "we", "our", "they", "them", "he", "she",
    "so", "just", "not", "no", "do", "did", "does", "have", "has", "had",
    "will", "can", "at", "as", "by", "from", "out", "up", "off", "one", "all",
}
HOOK_WINDOW = 3.0
MAX_BEAT = 4.0
ABSTRACT_RUN = 3


def words(text):
    return WORD_RE.findall(re.sub(r"(?<=\d),(?=\d)", "", text))


def pretty(token):
    return re.sub(r"(\d)(?=(\d{3})+$)", r"\1,", token)


def tc(seconds):
    minutes, seconds = divmod(seconds, 60)
    return f"{int(minutes)}:{seconds:04.1f}"


def split_beats(raw, wps):
    beats = []
    for line in [line.strip() for line in raw.splitlines()]:
        if not line:
            continue
        if len(words(line)) / wps <= MAX_BEAT * 1.5:
            beats.append(line)
            continue
        parts = [part.strip() for part in SENT_RE.findall(line) if part.strip()]
        buf = ""
        for part in parts:
            candidate = (buf + " " + part).strip()
            if buf and len(words(candidate)) / wps > MAX_BEAT:
                beats.append(buf)
                buf = part
            else:
                buf = candidate
        if buf:
            beats.append(buf)
    return beats


def analyse(raw, wpm=165, target=None):
    wps = wpm / 60.0
    beats = split_beats(raw, wps)
    if not beats:
        return None
    rows, clock = [], 0.0
    for i, text in enumerate(beats):
        n = len(words(text))
        dur = n / wps
        rows.append({
            "n": i + 1, "start": round(clock, 2), "dur": round(dur, 2),
            "words": n, "text": text, "concrete": len(CONCRETE_RE.findall(text)),
            "label": "", "flags": [],
        })
        clock += dur
    total = clock
    for row in rows:
        if row["n"] == 1 or row["start"] + row["dur"] <= HOOK_WINDOW:
            row["label"] = "HOOK"
    rows[-1]["label"] = "CTA" if rows[-1]["label"] != "HOOK" else "HOOK/CTA"
    half = total / 2
    for row in rows:
        if not row["label"] and row["start"] <= half < row["start"] + row["dur"]:
            row["label"] = "MID"
    notes = []
    if rows[0]["dur"] > HOOK_WINDOW:
        rows[0]["flags"].append(f"hook runs {rows[0]['dur']:.1f}s, past the {HOOK_WINDOW:.0f}s mark")
        notes.append(f"Beat 1 takes {rows[0]['dur']:.1f}s to say. Cut it to {int(HOOK_WINDOW * wps)} words or fewer, or the hook lands after the decision has been made.")
    if rows[0]["concrete"] == 0:
        notes.append("Beat 1 has no number and no name in it. Hooks without something checkable are the ones that get scrolled.")
    for row in rows:
        if row["dur"] > MAX_BEAT:
            row["flags"].append(f"{row['dur']:.1f}s on one beat")
    long_beats = [row["n"] for row in rows if row["dur"] > MAX_BEAT]
    if long_beats:
        notes.append(f"Beat(s) {', '.join(map(str, long_beats))} run past {MAX_BEAT:.0f}s. Either split the line or change what is on screen inside it. A static frame is where people leave.")
    run, start = 0, None
    for row in rows:
        if row["concrete"] == 0:
            run += 1
            start = start if start is not None else row["n"]
            if run == ABSTRACT_RUN:
                notes.append(f"Beats {start}-{row['n']} have nothing concrete in them. Put a number, a name or a price in one of them.")
        else:
            run, start = 0, None
    first = {word.lower() for word in words(rows[0]["text"]) if word.lower() not in STOPWORDS}
    last = {word.lower() for word in words(rows[-1]["text"]) if word.lower() not in STOPWORDS}
    loop = sorted(pretty(word) for word in first & last)
    if loop:
        notes.append(f"Loops: the last beat repeats \"{', '.join(loop[:3])}\" from the hook. Second watches are free reach.")
    else:
        notes.append("No loop. The last beat shares no word with the hook, so the video ends flat. Echoing one word from beat 1 is the cheapest replay you get.")
    if target:
        delta = total - target
        if abs(delta) <= target * 0.1:
            notes.append(f"Length is on target ({total:.1f}s against {target}s).")
        elif delta > 0:
            notes.append(f"{delta:.1f}s over target. Cut about {int(delta * wps)} words.")
        else:
            notes.append(f"{-delta:.1f}s under target. Either add {int(-delta * wps)} words or shoot it short. Short is usually right.")
    return {
        "wpm": wpm, "target": target, "total_seconds": round(total, 2),
        "total_words": sum(row["words"] for row in rows), "beats": rows, "notes": notes,
    }


def render(result, out=sys.stdout):
    heading = f"BEAT SHEET  ·  {result['total_words']} words  ·  ~{result['total_seconds']:.1f}s at {result['wpm']} wpm"
    if result["target"]:
        heading += f"  ·  target {result['target']}s"
    print("\n" + heading, file=out)
    print("=" * max(len(heading), 72), file=out)
    for row in result["beats"]:
        label = f"{row['label']:<8}" if row["label"] else " " * 8
        print(f"  {tc(row['start'])}  {row['dur']:4.1f}s  {label}{row['text']}", file=out)
        for flag in row["flags"]:
            print(f"  {'':>6}  {'':>5}  {'':<8}^ {flag}", file=out)
    print("-" * max(len(heading), 72), file=out)
    for note in result["notes"]:
        print(f"  - {note}", file=out)
    print("", file=out)


def main():
    parser = argparse.ArgumentParser(description="Time a Reel script into a beat sheet.")
    parser.add_argument("input", nargs="?", default="-", help="script file, or - for stdin")
    parser.add_argument("--wpm", type=float, default=165, help="speaking rate (default 165)")
    parser.add_argument("--target", type=float, help="target length in seconds")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    raw = sys.stdin.read() if args.input == "-" else open(args.input, encoding="utf-8").read()
    result = analyse(raw, wpm=args.wpm, target=args.target)
    if not result:
        print("empty script", file=sys.stderr)
        sys.exit(2)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        render(result)


if __name__ == "__main__":
    main()
