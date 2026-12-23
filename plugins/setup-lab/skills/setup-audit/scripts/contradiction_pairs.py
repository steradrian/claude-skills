#!/usr/bin/env python3
"""Candidate pairs for the contradiction search (references/02-triage-enforcement.md §2.5).
Standard library only.

  python3 -I contradiction_pairs.py --units RUN/triage/units.jsonl \
      [--extra RUN/triage/contradiction-extra.jsonl] [--flows RUN/preflight/flows.json] \
      [--batch-size 40] --out RUN/triage/contradiction-candidates.jsonl

Input rows need `id` and `text`: the P2.2 units, plus (in --extra) memory files and
skill, agent and command text split into paragraphs for this check only.

This is a recall-oriented prefilter: it must never miss a real conflict, and the opus
pass decides which candidates really conflict. Matching works on normalised text, not
on raw words, because raw keyword matching regressed twice (a backticked `style` and a
plural broke a term). Normalising strips Markdown, backticks and quotes, splits
camelCase and `4px`, case-folds, and reduces each word to a simple stem, so "styles",
"`style`", "Styling" and "inline style=" all reach the stem of "style".

Two units are a candidate pair when they share a subject group, or when one has a
subject on the left of a CROSS pair and the other the subject on its right, and both
read as rules (CROSS pairs only: a unit with no directive word is a description, not a
rule). Each output row is {a, b, subjects, fidelity_relevant, flows}. `fidelity_relevant`
marks pairs that may be spec-vs-default or handoff-vs-rule conflicts (design values,
spec fidelity, handoff, or a unit from an in-scope delegation flow): G2 requires a
`fidelity_candidate` decision, true or false, for every one of them.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from itertools import combinations

# Plain words and phrases; each is normalised and stemmed exactly like the unit text.
SUBJECTS: dict[str, list[str]] = {
    "package-managers": ["npm", "pnpm", "yarn", "bun", "pip", "uv", "poetry", "npx", "package manager"],
    "styling": ["inline", "style", "styles", "styling", "stylesheet", "class", "classes", "classname",
                "tailwind", "utility class", "arbitrary value", "css", "scss", "sass", "cn", "cva"],
    "design-values": ["token", "hex", "px", "rem", "spacing", "padding", "margin", "gap", "figma", "exact",
                      "exactly", "pixel", "color", "colour", "font size", "typography", "radius", "shadow",
                      "exact value", "design value", "scale"],
    "spec-fidelity": ["spec", "specification", "frame", "mockup", "mock up", "guideline", "exact", "exactly",
                      "match", "adapt", "adaptation", "close enough", "pixel", "pixel perfect", "faithful",
                      "faithfully", "verbatim", "approximate", "approximation", "deviate", "deviation",
                      "the design", "design spec", "as designed"],
    "handoff": ["summarise", "summary", "paraphrase", "condense", "verbatim", "hand off", "handoff",
                "hand back", "pass on", "forward", "brief"],
    "components": ["reuse", "existing component", "new component", "component library", "primitive",
                   "design system", "shadcn", "radix"],
    "commits": ["commit", "push", "git add", "stage", "amend", "rebase", "force push"],
    "versions": ["version", "changeset", "bump", "semver", "minor", "major", "patch", "release"],
    "tests": ["test", "vitest", "jest", "pytest", "playwright", "coverage", "e2e"],
    "change-scope": ["small", "minimal", "smallest", "refactor", "rewrite", "root cause", "symptom", "large",
                     "band aid", "workaround", "surgical", "scope"],
    "comments": ["comment"],
    "types": ["type", "interface", "ts ignore", "ts expect error", "cast"],
    "delegation": ["subagent", "sub agent", "agent", "brief", "delegate", "delegation", "delegated", "spawn",
                   "dispatch", "route", "routing", "hand off", "handoff", "worker", "specialist"],
    "communication": ["explain", "explanation", "detail", "short", "concise", "sentence", "verbose",
                      "verbosity", "terse", "word", "reasoning", "answer", "response", "brief"],
}
# Subject groups that commonly conflict across groups. Recall first: the opus pass prunes.
CROSS = [
    ("delegation", "design-values"), ("delegation", "spec-fidelity"),
    ("handoff", "design-values"), ("handoff", "spec-fidelity"),
    ("styling", "design-values"), ("styling", "spec-fidelity"),
    ("components", "design-values"), ("components", "spec-fidelity"),
    ("commits", "versions"),
]
FIDELITY_SUBJECTS = {"design-values", "spec-fidelity", "handoff"}
# A unit with none of these reads as a description, not a rule; it is not crossed.
DIRECTIVES = ["never", "always", "must", "should", "shall", "dont", "do not", "not", "no", "only", "avoid",
              "prefer", "use", "keep", "treat", "match", "follow", "give", "pass", "copy", "implement",
              "summarise", "include", "require", "need", "ensure", "make", "write", "run", "check", "verify",
              "add", "remove", "put", "let", "tell", "ask", "report", "focus", "important", "critical",
              "mandatory", "instead", "unless", "before", "after", "try", "where possible", "spawn",
              "dispatch", "commit", "push", "explain", "send", "hand"]

_SUFFIXES = ("ations", "ation", "ings", "ing", "ies", "ied", "edly", "ed", "es", "ly", "s", "e")


def stem(w: str) -> str:
    """A small suffix-stripping stemmer: consistent, not linguistic. Terms and text use the same one."""
    w = re.sub(r"iz(e|es|ed|ing|ation|ations)$", r"is\1", w)
    for _ in range(2):
        if len(w) <= 3:
            break
        for suf in _SUFFIXES:
            if not w.endswith(suf) or len(w) - len(suf) < 3:
                continue
            if suf == "s" and w.endswith("ss"):
                continue
            w = w[: -len(suf)] + ("y" if suf in ("ies", "ied") else "")
            if suf in ("ing", "ed", "ings") and len(w) > 3 and w[-1] == w[-2] and w[-1] not in "lsz":
                w = w[:-1]
            break
        else:
            break
    return w


def normalise(text: str) -> list[str]:
    """Stems of the text with Markdown, quotes and case removed."""
    t = text or ""
    t = re.sub(r"#[0-9A-Fa-f]{3,8}\b", " hex ", t)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)          # [text](url) -> text
    t = t.replace("\u2019", "'").replace("\u2018", "'")
    t = re.sub(r"(?<=[A-Za-z])'(?=[A-Za-z])", "", t)        # don't -> dont
    t = re.sub(r"([a-z])([A-Z])", r"\1 \2", t)              # className -> class Name
    t = re.sub(r"(\d)([A-Za-z])", r"\1 \2", t)              # 4px -> 4 px
    t = t.casefold()
    return [stem(w) for w in re.findall(r"[a-z0-9]+", t)]


def _phrase(term: str) -> tuple[str, ...]:
    return tuple(normalise(term))


_TERMS = {name: [_phrase(t) for t in terms] for name, terms in SUBJECTS.items()}
_DIRECTIVES = [_phrase(t) for t in DIRECTIVES]


def _has(stems: list[str], phrase: tuple[str, ...]) -> bool:
    if not phrase:
        return False
    if len(phrase) == 1:
        return phrase[0] in stems
    n = len(phrase)
    return any(tuple(stems[i:i + n]) == phrase for i in range(len(stems) - n + 1))


def subjects(text: str) -> set[str]:
    stems = normalise(text)
    return {name for name, terms in _TERMS.items() if any(_has(stems, p) for p in terms)}


def is_rule(text: str) -> bool:
    stems = normalise(text)
    return any(_has(stems, p) for p in _DIRECTIVES)


def pair_subjects(a: set[str], b: set[str], crossed: bool = True) -> list[str]:
    out = set(a & b)
    if crossed:
        for left, right in CROSS:
            if (left in a and right in b) or (right in a and left in b):
                out.add(f"{left}x{right}")
    return sorted(out)


def flow_units(flows: list) -> dict[str, str]:
    """Item-ID prefix -> flow ID, for the dispatcher and dispatched agents of in-scope flows."""
    out: dict[str, str] = {}
    for f in flows or []:
        if not isinstance(f, dict) or not f.get("in_scope") or not f.get("flow"):
            continue
        out[f"u:{f['flow']}#"] = f["flow"]
        for d in f.get("dispatches") or []:
            agent = (d or {}).get("agent") or ""
            if ":" in agent:
                plugin, name = agent.split(":", 1)
                out[f"u:ag:{plugin}:{name}#"] = f["flow"]
            elif agent:
                out[f"u:ag:user:{agent}#"] = f["flow"]
    return out


def candidates(rows: list[dict], flows: list | None = None) -> list[dict]:
    prefixes = flow_units(flows or [])
    tagged = []
    for r in rows:
        if not r.get("id"):
            continue
        text = r.get("text", "")
        fl = sorted({fid for pre, fid in prefixes.items() if r["id"].startswith(pre)})
        tagged.append((r["id"], subjects(text), is_rule(text), fl))
    out = []
    for (ia, sa, ra, fa), (ib, sb, rb, fb) in combinations(tagged, 2):
        shared = pair_subjects(sa, sb, crossed=ra and rb)
        if not shared:
            continue
        parts = set()
        for s in shared:
            parts.update(s.split("x") if "x" in s and s not in SUBJECTS else [s])
        fl = sorted(set(fa) | set(fb))
        out.append({"a": ia, "b": ib, "subjects": shared,
                    "fidelity_relevant": bool(parts & FIDELITY_SUBJECTS) or bool(fl), "flows": fl})
    return out


def _read(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        return [json.loads(x) for x in fh if x.strip()]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--units", required=True)
    ap.add_argument("--extra", action="append", default=[])
    ap.add_argument("--flows")
    ap.add_argument("--batch-size", type=int, default=40)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    try:
        rows = _read(a.units)
        for e in a.extra:
            rows += _read(e)
        flows = []
        if a.flows:
            with open(a.flows, encoding="utf-8") as fh:
                flows = json.load(fh)
    except (OSError, ValueError) as e:
        print(f"contradiction_pairs: {e}", file=sys.stderr)
        return 2
    pairs = candidates(rows, flows)
    with open(a.out, "w", encoding="utf-8") as fh:
        fh.writelines(json.dumps(p) + "\n" for p in pairs)
    by = Counter(s for p in pairs for s in p["subjects"])
    batches = math.ceil(len(pairs) / max(1, a.batch_size))
    print(f"contradiction_pairs: {len(rows)} units; {len(pairs)} candidate pairs "
          f"({sum(p['fidelity_relevant'] for p in pairs)} fidelity-relevant); "
          f"{batches} batches of {a.batch_size}")
    print("by subject: " + ", ".join(f"{k} {v}" for k, v in by.most_common()), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
