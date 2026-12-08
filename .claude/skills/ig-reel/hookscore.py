#!/usr/bin/env python3
"""Score and rank short-form video hooks using five local heuristics."""

import argparse
import json
import re
import statistics
import sys

WORD_RE = re.compile(r"[A-Za-z0-9$%'’-]+")
NUMBER_RE = re.compile(
    r"\$\s?\d[\d,]*(?:\.\d+)?"
    r"|\b\d[\d,]*(?:\.\d+)?\s?"
    r"(?:%|k\b|x\b|hrs?\b|hours?\b|mins?\b|minutes?\b|days?\b|weeks?\b|months?\b|years?\b)?",
    re.IGNORECASE,
)
PROPER_RE = re.compile(r"(?<!^)\b[A-Z][a-z]{2,}\b")
HASHTAG_RE = re.compile(r"(?:^|\s)#\w+")
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF☀-➿]")
SPOKEN_NUMBERS = {
    "zero", "two", "three", "four", "five", "six", "seven", "eight", "nine",
    "ten", "eleven", "twelve", "fifteen", "twenty", "thirty", "forty", "fifty",
    "sixty", "seventy", "eighty", "ninety", "hundred", "thousand", "million",
    "billion", "dozen", "half", "twice", "triple",
}
MONEY_WORDS = {
    "dollars", "dollar", "bucks", "grand", "percent", "cents",
    "millionaire", "billionaire", "revenue", "profit", "salary", "rent",
}
STAKES = {
    "stop", "never", "wrong", "mistake", "mistakes", "lost", "lose", "losing",
    "cost", "costs", "broke", "broken", "failed", "failure", "fail", "nobody",
    "no", "not", "don't", "dont", "doesn't", "didn't", "can't", "won't",
    "quit", "quitting", "fired", "deleted", "delete", "killed", "kills", "kill",
    "replaced", "replaces", "cut", "beat", "free", "paid", "charged", "hired",
    "saved", "first", "banned", "illegal", "worst", "hate", "hated", "wasted",
    "waste", "scam", "lie", "lied", "lying", "truth", "secret", "hidden",
    "stole", "stolen", "before", "until", "instead", "but", "except", "unless",
    "problem", "risk", "danger", "warning", "regret", "wish", "should",
    "shouldn't", "still", "already", "only", "without", "versus", "vs",
    "actually",
}
WEAK_OPENERS = [
    "so", "ok", "okay", "hey", "hi", "hello", "guys", "yo", "alright",
    "welcome", "today", "basically", "honestly", "look", "listen", "um",
    "just", "let", "lets", "let's", "i wanted", "i want", "one of", "have you",
    "did you", "do you", "are you", "in this", "in today", "the thing", "a lot",
    "there is", "there are", "this is", "it is", "as a", "when it", "if you've",
    "you know",
]
IMPERATIVES = {
    "stop", "steal", "copy", "delete", "try", "watch", "read", "save", "use",
    "build", "make", "write", "send", "take", "start", "quit", "never",
    "always", "don't", "dont", "do", "put", "run", "check",
}
DEALBREAKERS = [
    (re.compile(r"(?i)^\s*(?:stop scrolling|don'?t scroll)"),
     'Opens with "stop scrolling". Asking for attention proves you have not earned it.'),
    (re.compile(r"(?i)\b(?:in (?:this|today'?s) (?:video|reel)|i'?m going to show you|i'?ll show you how)\b"),
     "Video preamble. Delete it and open on the payoff."),
    (re.compile(r"(?i)^\s*(?:hey |hi |what'?s up |welcome )"),
     "Greeting. Nobody came to the feed to be greeted."),
    (HASHTAG_RE, "Hashtag in the hook. Hashtags belong at the bottom of the caption, if anywhere."),
    (EMOJI_RE, "Emoji in the hook. On-screen text at hook size has room for words or for an emoji, not both."),
]
CHECKS = ["LENGTH", "SPECIFICITY", "STAKES", "FRONTLOAD", "ADDRESS"]


def clamp(n):
    return max(0.0, min(100.0, n))


def words(text):
    return WORD_RE.findall(re.sub(r"(?<=\d),(?=\d)", "", text))


def check_length(text):
    w = words(text)
    n = len(w)
    secs = n / 2.75
    chars = len(text.strip())
    score = 100.0 if 5 <= n <= 12 else clamp(100 - (5 - n) * 20 if n < 5 else 100 - (n - 12) * 11)
    if chars > 60:
        score -= 12
    return clamp(score), f"{n} words, {chars} chars, ~{secs:.1f}s spoken (want 5-12 words)"


def check_specificity(text):
    nums = [n.strip() for n in NUMBER_RE.findall(text) if n.strip()]
    propers = set(PROPER_RE.findall(text))
    low = [w.lower().strip("'’") for w in words(text)]
    spoken = [w for w in low if w in SPOKEN_NUMBERS or w in MONEY_WORDS]
    hits = len(nums) + len(propers) + len(spoken)
    score = 15.0 if hits == 0 else clamp(45 + hits * 30)
    found = ", ".join(nums[:2] + sorted(propers)[:2] + spoken[:2])
    return score, f"{hits} concrete marker(s)" + (f": {found}" if found else " - no number, no name, nothing checkable")


def check_stakes(text):
    w = [x.lower().strip("'’") for x in words(text)]
    markers = sorted(set(x for x in w if x in STAKES))
    if re.search(r"\$\s?\d", text):
        markers.append("a price")
    n = len(markers)
    score = {0: 20.0, 1: 70.0}.get(n, 100.0)
    detail = f"{n} tension marker(s)" + (f": {', '.join(markers[:4])}" if markers else " - nothing is at stake in this line")
    return clamp(score), detail


def check_frontload(text):
    w = words(text)
    if not w:
        return 0.0, "empty"
    low = [x.lower().strip("'’") for x in w]
    opener = " ".join(low[:2])
    penalty, hit_opener = 0, None
    for weak in WEAK_OPENERS:
        if opener.startswith(weak) or low[0] == weak:
            penalty, hit_opener = 30, weak
            break
    payload = None
    for i, token in enumerate(low):
        if token in STAKES or token in SPOKEN_NUMBERS or token in MONEY_WORDS or NUMBER_RE.match(w[i]) or (i and PROPER_RE.match(w[i])):
            payload = i
            break
    if payload is None:
        base, where = 30.0, "no payload word anywhere in the line"
    elif payload <= 3:
        base, where = 100.0, f"payload at word {payload + 1}"
    elif payload <= 6:
        base, where = 70.0, f"payload at word {payload + 1}, could move forward"
    else:
        base, where = 40.0, f"payload at word {payload + 1}, too late"
    detail = where + (f'; weak opener "{hit_opener}"' if hit_opener else "")
    return clamp(base - penalty), detail


def check_address(text):
    low = text.lower()
    w = [x.lower().strip("'’") for x in words(text)]
    if re.search(r"\b(you|your|you're|youre|yourself)\b", low):
        return 100.0, "speaks to the viewer"
    if w and w[0] in IMPERATIVES:
        return 90.0, f"imperative opener ({w[0]!r})"
    if re.search(r"\b(i|my|me|we|our)\b", low):
        return 70.0, "first person, no viewer named"
    return 35.0, "third person, nobody in the room"


def run(text):
    results = {
        "LENGTH": check_length(text),
        "SPECIFICITY": check_specificity(text),
        "STAKES": check_stakes(text),
        "FRONTLOAD": check_frontload(text),
        "ADDRESS": check_address(text),
    }
    flags = [msg for pattern, msg in DEALBREAKERS if pattern.search(text)]
    scores = [results[c][0] for c in CHECKS]
    overall = clamp(statistics.mean(scores) * 0.6 + min(scores) * 0.4 - len(flags) * 15)
    verdict = "STRONG" if overall >= 70 and min(scores) >= 55 and not flags else ("OK" if overall >= 50 else "WEAK")
    return results, overall, verdict, flags


def bar(score, width=24):
    filled = round(score / 100 * width)
    return "#" * filled + "." * (width - filled)


def render_one(text, results, overall, verdict, flags, out=sys.stdout):
    print("\nHOOK SCORE", file=out)
    print("=" * 62, file=out)
    print(f'  "{text.strip()}"\n', file=out)
    for name in CHECKS:
        score, detail = results[name]
        print(f"  {name:<13} {bar(score)} {score:5.1f}", file=out)
        print(f"  {'':<13} {detail}", file=out)
    print("-" * 62, file=out)
    print(f"  {'HOOK SCORE':<13} {bar(overall)} {overall:5.1f}   {verdict}", file=out)
    for flag in flags:
        print(f"\n  DEALBREAKER  {flag}", file=out)
    if verdict != "STRONG":
        weakest = min(CHECKS, key=lambda key: results[key][0])
        print(f"\n  Weakest property: {weakest}. Fix that one and re-run.", file=out)
    print("", file=out)


def render(rows, out=sys.stdout):
    print("\nHOOK RANKING\n" + "=" * 78, file=out)
    for i, item in enumerate(rows, 1):
        mark = "->" if i == 1 else "  "
        hook = item["hook"] if len(item["hook"]) <= 62 else item["hook"][:59] + "..."
        print(f"{mark} {item['score']:5.1f} {item['verdict']:<7} {hook}", file=out)
        print(f"        weakest: {item['weakest']} ({item['checks'][item['weakest']]['score']:.0f})", file=out)
        for flag in item["flags"]:
            print(f"        dealbreaker: {flag}", file=out)
    print("\nShoot the top one. If the top one is under 50, none of these are the hook.\n", file=out)


def main():
    parser = argparse.ArgumentParser(description="Score a Reel hook on five properties.")
    parser.add_argument("input", nargs="?", default="-", help="file with one hook per line, or -")
    parser.add_argument("--hook", help="score a single hook given on the command line")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.hook:
        lines = [args.hook]
    else:
        raw = sys.stdin.read() if args.input == "-" else open(args.input, encoding="utf-8").read()
        lines = [line.strip() for line in raw.splitlines() if line.strip()]
    if not lines:
        print("nothing to score", file=sys.stderr)
        sys.exit(2)
    payload = []
    for line in lines:
        results, overall, verdict, flags = run(line)
        payload.append({
            "hook": line,
            "checks": {key: {"score": round(value[0], 1), "detail": value[1]} for key, value in results.items()},
            "weakest": min(CHECKS, key=lambda key: results[key][0]),
            "flags": flags,
            "score": round(overall, 1),
            "verdict": verdict,
        })
    if args.json:
        print(json.dumps(payload if len(payload) > 1 else payload[0], indent=2, ensure_ascii=False))
    elif len(payload) == 1:
        results, overall, verdict, flags = run(lines[0])
        render_one(lines[0], results, overall, verdict, flags)
    else:
        render(sorted(payload, key=lambda row: -row["score"]))
    sys.exit(0 if max(item["score"] for item in payload) >= 70 else 1)


if __name__ == "__main__":
    main()
