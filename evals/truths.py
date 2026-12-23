"""Score Markdown against the neutral truths of headings and tables (evals/README.md, "The neutral truths").

    uv run python -m evals.truths headings <set folder> <markdown folder> [--against <folder>] [--half dev|holdout]
    uv run python -m evals.truths tables <set folder> <markdown folder> [--against <folder>] [--half dev|holdout]
    uv run python -m evals.truths convert <set folder> <out folder>      # the set's documents, as the scorecard converts

A set folder holds `manifest.json` (id -> path of the PDF relative to the folder, and its half), `headings/<id>.json`
and `tables/<id>.json`. The truths were judged once by a model from the page pictures, twice, and kept where both
judgements agree; the rest is open: a converter is neither rewarded nor charged for it. With `--against` (the Markdown
of the tree before a change) both are scored and the documents that got better or worse are counted; their names are
printed for the dev half only, as the holdout half is run, not read.
"""

from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from difflib import SequenceMatcher
import json
from pathlib import Path
import re
import sys
import unicodedata

from bs4 import BeautifulSoup

from evals.metrics import TAG, table_markup, tables, tables_as_html
from opendockit.cli import _write_output_as_utf8_lines


HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t#]*$")
MARKS = re.compile(r"(\*\*|__|\*|_|`|~~|\\)|!?\[([^\]]*)\]\([^)]*\)")
FITS = 0.8  # how alike a written heading and a heading of the truth must be to be one
MATCH = 0.3  # the share of words a written table must share with a table of the truth to be that table


def squeeze(text: str) -> str:
    """Letters and digits only, folded: what two readings of the same heading share."""
    text = unicodedata.normalize("NFKC", text).casefold()
    return "".join(c for c in text if c.isalnum())


def alike(first: str, second: str) -> float:
    first, second = squeeze(first), squeeze(second)
    if not first or not second:
        return 0.0
    return SequenceMatcher(None, first, second, autojunk=False).ratio()


def fits(mine: str, theirs: str) -> float:
    """How well a written heading is a heading of the truth: alike, or one holding most of the other."""
    score = alike(mine, theirs)
    a, b = squeeze(mine), squeeze(theirs)
    if a and b and (a in b or b in a) and min(len(a), len(b)) >= 0.5 * max(len(a), len(b)):
        score = max(score, 0.9)
    return score


def written(markdown: str) -> list[tuple[int, str]]:
    """(level, text) of every heading a Markdown text holds, outside code fences."""
    out, fenced = [], False
    for line in markdown.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        found = None if fenced else HEADING.match(line.strip())
        if found:
            text = MARKS.sub(lambda m: m.group(2) or "", TAG.sub("", found.group(2)))
            if squeeze(text):
                out.append((len(found.group(1)), text))
    return out


def score_headings(truth: dict, markdown: str) -> dict:
    """Right, wrong and missed headings of one document. A written heading is right when it is a heading of the truth,
    passed over when it is one the truth leaves open, and wrong when it is a line the truth has as text; a piece of a
    heading already found (its number, its second line) is not a second mistake."""
    entries = [dict(e) for e in truth["headings"]] + [
        {"text": u["text"], "label": "open", "level": 0, "role": "heading"} for u in truth["unlisted"]]
    mine = written(markdown)
    pairs = sorted(((fits(text, entry["text"]), i, j) for i, (_, text) in enumerate(mine)
                    for j, entry in enumerate(entries)), reverse=True)
    of_mine: dict[int, int] = {}
    of_theirs: dict[int, int] = {}
    for fit, i, j in pairs:
        if fit < FITS:
            break
        if i not in of_mine and j not in of_theirs:
            of_mine[i], of_theirs[j] = j, i
    right, wrong = [], []
    for i, (level, text) in enumerate(mine):
        if i in of_mine:
            if entries[of_mine[i]]["label"] == "heading":
                right.append((level, entries[of_mine[i]]["level"]))
            continue
        own = squeeze(text)
        if any(len(own) >= 2 and own in squeeze(entries[j]["text"]) for j in of_theirs):
            continue
        if any(e["label"] == "open" and _holds(own, squeeze(e["text"])) for e in entries):
            continue
        wrong.append(text)
    missed = [e["text"] for j, e in enumerate(entries) if e["label"] == "heading" and j not in of_theirs]
    return {"right": len(right), "wrong": wrong, "missed": missed}


def _holds(own: str, theirs: str) -> bool:
    """Whether a written heading and an open entry of the truth are one: one holds the other, and the shorter is two
    characters at least and half the longer (an open '1' does not excuse every heading with a 1 in it)."""
    if len(own) < 2 or len(theirs) < 2 or not (own in theirs or theirs in own):
        return False
    return min(len(own), len(theirs)) >= 0.5 * max(len(own), len(theirs))


def f1(right: int, wrong: int, missed: int) -> float:
    precision = right / (right + wrong) if right + wrong else 1.0
    recall = right / (right + missed) if right + missed else 1.0
    return 2 * precision * recall / (precision + recall) if precision + recall else 0.0


def _tables_of(markdown: str) -> list[str]:
    return [str(table) for table in BeautifulSoup(table_markup(tables_as_html(markdown)), "html.parser").find_all("table")]


def _words_of_html(text: str) -> set[str]:
    return set(BeautifulSoup(text, "html.parser").get_text(" ").lower().split())


def _overlap(first: set[str], second: set[str]) -> float:
    return len(first & second) / max(1, len(first | second))


def score_tables(truth: list[dict], markdown: str) -> dict:
    """TEDS and TEDS-S of each clear table of the truth (0 when no written table is it), and the written tables that are
    no table of the truth (false). A written table that is an open table of the truth is not counted either way."""
    ours = _tables_of(markdown)
    own_words = [_words_of_html(t) for t in ours]
    taken: dict[int, int] = {}
    pairs = sorted(((_overlap(set(t["words"]), own_words[j]), i, j) for i, t in enumerate(truth) for j in range(len(ours))),
                   reverse=True)
    for score, i, j in pairs:
        if score < MATCH:
            break
        if i not in taken and j not in taken.values():
            taken[i] = j
    teds, teds_s = [], []
    for i, table in enumerate(truth):
        if table["clear"]:
            score, structure = tables(table["html"], ours[taken[i]]) if i in taken else (0.0, 0.0)
            teds.append(score or 0.0)
            teds_s.append(structure or 0.0)
    matched = set(taken.values())
    open_matched = {taken[i] for i, t in enumerate(truth) if not t["clear"] and i in taken}
    counted = [j for j in range(len(ours)) if j not in open_matched]
    return {"teds": teds, "teds_s": teds_s, "counted": len(counted), "false": sum(j not in matched for j in counted)}


def _documents(folder: Path, kind: str, half: str) -> list[tuple[str, object]]:
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    out = []
    for ident, entry in sorted(manifest.items()):
        path = folder / kind / f"{ident}.json"
        if entry["half"] != half or not path.exists():
            continue
        truth = json.loads(path.read_text(encoding="utf-8"))
        if kind == "headings" and not truth["suitable"]:
            continue
        out.append((ident, truth if kind == "headings" else truth["tables"]))
    return out


def _markdown(folder: Path, ident: str) -> str:
    path = folder / f"{ident}.md"
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


def heading_card(folder: Path, markdown: Path, half: str) -> dict:
    """The mean F1 over the documents with a heading, the micro precision, recall and F1, and each document's F1 (None
    where the truth has no heading) with its wrong headings."""
    total = Counter()
    per_document = {}
    for ident, truth in _documents(folder, "headings", half):
        scored = score_headings(truth, _markdown(markdown, ident))
        right, wrong, missed = scored["right"], len(scored["wrong"]), len(scored["missed"])
        total.update(right=right, wrong=wrong, missed=missed)
        # a document with no heading in the truth has no F1: the headings written there are only wrong ones
        per_document[ident] = (f1(right, wrong, missed) if right + missed else None, wrong)
    right, wrong, missed = total["right"], total["wrong"], total["missed"]
    scored = [value for value, _ in per_document.values() if value is not None]
    return {"mean_f1": sum(scored) / max(len(scored), 1), "scored": len(scored), "documents": per_document,
            "precision": right / (right + wrong) if right + wrong else 1.0,
            "recall": right / (right + missed) if right + missed else 1.0, "f1": f1(right, wrong, missed)}


def table_card(folder: Path, markdown: Path, half: str) -> dict:
    """TEDS over the clear tables, the precision of the written tables, and each document's mean TEDS and false tables."""
    teds, teds_s, counted, false = [], [], 0, 0
    per_document = {}
    for ident, truth in _documents(folder, "tables", half):
        scored = score_tables(truth, _markdown(markdown, ident))
        teds += scored["teds"]
        teds_s += scored["teds_s"]
        counted += scored["counted"]
        false += scored["false"]
        per_document[ident] = (sum(scored["teds"]) / len(scored["teds"]) if scored["teds"] else None, scored["false"])
    return {"teds": sum(teds) / len(teds) if teds else None, "teds_s": sum(teds_s) / len(teds_s) if teds_s else None,
            "tables": len(teds), "counted": counted, "false": false,
            "precision": (counted - false) / counted if counted else None, "documents": per_document}


def _line(kind: str, card: dict) -> str:
    if kind == "headings":
        return (f"mean F1 {card['mean_f1']:.4f} over {card['scored']} documents with a heading; "
                f"P {card['precision']:.3f} R {card['recall']:.3f} F1 {card['f1']:.3f}")
    number = lambda value: "none" if value is None else f"{value:.4f}"  # noqa: E731
    return (f"TEDS {number(card['teds'])} TEDS-S {number(card['teds_s'])} over {card['tables']} clear tables; "
            f"written tables counted {card['counted']}, false {card['false']} (precision {number(card['precision'])})")


def _moved(kind: str, before: dict, now: dict) -> tuple[list[str], list[str]]:
    better, worse = [], []
    for ident in sorted(before["documents"].keys() & now["documents"].keys()):
        # (F1 or TEDS, wrong headings or false tables): better is a higher score or fewer mistakes, and not the other worse
        (old_score, old_wrong), (new_score, new_wrong) = before["documents"][ident], now["documents"][ident]
        old_score, new_score = old_score or 0.0, new_score or 0.0
        if kind == "headings":  # the F1 decides; where it does not move (or there is none), fewer wrong headings
            up, down = (new_score, -new_wrong) > (old_score, -old_wrong), (new_score, -new_wrong) < (old_score, -old_wrong)
        else:
            up, down = new_score > old_score or new_wrong < old_wrong, new_score < old_score or new_wrong > old_wrong
        (worse if down else better if up else []).append(ident)
    return better, worse


def _convert(job: tuple[str, str, str]) -> str:
    from opendockit import ConvertOptions, convert

    ident, path, out = job
    try:
        result = convert(Path(path).read_bytes(), Path(path).name, ConvertOptions(page_markers=False, extract_images=False))
    except Exception as error:  # noqa: BLE001 - a refusal is an outcome to count
        return f"{ident} {type(error).__name__}"
    Path(out, f"{ident}.md").write_text(result.text, encoding="utf-8", newline="\n")
    return ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("kind", choices=("headings", "tables", "convert"))
    parser.add_argument("set", type=Path, help="the folder of one set of the truths")
    parser.add_argument("markdown", type=Path, help="the folder of the Markdown to score (to write, with convert)")
    parser.add_argument("--against", type=Path, help="the Markdown of the tree before the change, scored beside it")
    parser.add_argument("--half", choices=("dev", "holdout", "both"), default="both")
    args = parser.parse_args(argv)
    if args.kind == "convert":
        manifest = json.loads((args.set / "manifest.json").read_text(encoding="utf-8"))
        args.markdown.mkdir(parents=True, exist_ok=True)
        jobs = [(ident, str(args.set / entry["path"]), str(args.markdown)) for ident, entry in sorted(manifest.items())]
        with ProcessPoolExecutor(4) as pool:
            notes = [note for note in pool.map(_convert, jobs, chunksize=4) if note]
        dev = {ident for ident, entry in manifest.items() if entry["half"] == "dev"}
        shown = [note for note in notes if note.split()[0] in dev]  # a refused holdout document is counted, not named
        print(f"{len(jobs) - len(notes)} of {len(jobs)} converted" + "".join(f"\nrefused: {note}" for note in shown)
              + (f"\nrefused on the holdout half: {len(notes) - len(shown)}" if len(notes) > len(shown) else ""))
        return 0
    card = heading_card if args.kind == "headings" else table_card
    for half in (("dev", "holdout") if args.half == "both" else (args.half,)):
        now = card(args.set, args.markdown, half)
        if args.against is None:
            print(f"{half}: {_line(args.kind, now)}")
            continue
        before = card(args.set, args.against, half)
        better, worse = _moved(args.kind, before, now)
        print(f"{half} before: {_line(args.kind, before)}")
        print(f"{half} now:    {_line(args.kind, now)}")
        print(f"{half}: documents better {len(better)}, worse {len(worse)}")
        if half == "dev":
            print("".join(f"  better {ident}\n" for ident in better) + "".join(f"  worse  {ident}\n" for ident in worse), end="")
    return 0


if __name__ == "__main__":
    _write_output_as_utf8_lines()   # UTF-8 whatever the code page, as the command line (Pinned by: test_evals_output.py)
    sys.exit(main())
