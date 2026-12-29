"""Score OpenDocKit's output for a folder of documents against their reference Markdown, and compare with a baseline.

    uv run python -m evals.run --documents <dir> --gold <dir> [--baseline <file>] [--update-baseline] [--out <dir>]
    uv run python -m evals.run --predictions <dir> --gold <dir>      # score Markdown another converter already wrote

A document `<name>.<ext>` is scored against `<gold>/<name>.md`. A reference that is not Markdown is a document itself —
the same text in a format that states its structure, the HWPX of a PDF — and is converted first, so its score says how
far the two readers agree, which is as good as the reader of the reference is. With `--baseline` the run ends with status 1 when the
mean of a metric fell by more than `--tolerance`, and lists the documents that moved either way, so a change to a rule
that guesses structure is judged by all the documents and not by the one it was written for (`evals/README.md`). It
also says how many documents came out as another text than the baseline's, moved or not: a mean can stand still while
the documents under it change.

A fall of a structure metric (`BAND_METRICS`) that is small, made by few documents and not systematic is named as inside
the noise band (`noise_band`); it fails the run all the same unless `--noise-band` is given, which says that the other
conditions of AGENTS.md hold: the neutral truths (`evals.truths`: mean F1 or TEDS, precision, the group headers in
place and the values under their names) fell on neither half of either set and rose on one, and each falling document of a dev card was read and its
cause written in the decision row. Text metrics (`nid`, `nid_s`, `words`) and `paras` have no band, and the fresh round
is not passed by it.
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path
import random
import sys
import time

from evals import line_ends_of
from evals.metrics import score
from opendockit import ConversionError, ConvertOptions, convert
from opendockit.cli import _write_output_as_utf8_lines


METRICS = ("overall", "nid", "nid_s", "teds", "teds_s", "mhs", "mhs_s", "words", "paras")
# Page markers and picture placeholders are OpenDocKit's own marks, not text of the document, so they are left out of
# what is scored; everything else is the default conversion.
OPTIONS = ConvertOptions(page_markers=False, extract_images=False)
# For a reference written without them (`make_twins.py`): no emphasis and no links either
PLAIN_OPTIONS = ConvertOptions(page_markers=False, extract_images=False, keep_emphasis=False, keep_links=False)
WORKERS = 4
MOVED = 0.02  # a document is listed when one of its metrics moved by more than this
CHANGED_SHOWN = 40  # how many of the documents whose text changed without a score moving are named
# The noise band (AGENTS.md, docs/decisions/core.md): a fall of a structure metric that does not fail the run when
# --noise-band is given. Text metrics never have one.
BAND_METRICS = ("overall", "teds", "teds_s", "mhs", "mhs_s")  # paragraphs have no primary truth: no band for `paras`
BAND_FALL = 0.01  # the most a mean may fall inside the band
BAND_DOCUMENT_FALL = 0.5  # the most one document may fall: past it a document is wrecked, not read otherwise
BAND_TEXT = 0.01  # how far `nid` and `words` of a document that fell may fall: a document inside the band keeps its text
BAND_DOCUMENTS = 2  # documents that may fall inside the band, or BAND_SHARE of the card's documents when that is more
BAND_SHARE = 0.02
BAND_RESAMPLES = 2000  # resamplings of the documents for the paired 95 % interval of the change of the mean
ABSENT_SHARE = 0.1  # the share of a baseline's documents a run may lack and still be compared (2 of 60 Korean pairs are gone)


def _convert(path: Path, plain: bool = False) -> tuple[str, float]:
    started = time.perf_counter()
    try:
        text = convert(path.read_bytes(), path.name, PLAIN_OPTIONS if plain else OPTIONS).text
    except ConversionError:
        text = ""
    return text, time.perf_counter() - started


def _digest(text: str) -> str:
    """What stands for the text of a document in a scorecard: enough of its SHA-256 to tell two texts apart."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _score_document(job: tuple[str, str | None, str | None, str, str | None, bool]) -> tuple[str, dict[str, float | None], float, str]:
    name, document, prediction, gold, out, plain = job
    if document is not None:
        text, seconds = _convert(Path(document), plain)
        if out is not None:
            Path(out, f"{name}.md").write_text(text, encoding="utf-8", newline="\n")
    else:
        text, seconds = (Path(prediction).read_text(encoding="utf-8") if prediction and Path(prediction).is_file() else ""), 0.0
    reference = Path(gold).read_text(encoding="utf-8") if gold.endswith(".md") else _convert(Path(gold), plain)[0]
    return name, score(reference, text).as_dict(), seconds, _digest(text)


def _means(documents: dict[str, dict[str, float | None]]) -> dict[str, dict[str, float | int | None]]:
    means: dict[str, dict[str, float | int | None]] = {}
    for metric in METRICS:
        # a baseline written before a metric was added has no number for it
        values = [scores[metric] for scores in documents.values() if scores.get(metric) is not None]
        mean = sum(values) / len(values) if values else None
        if metric == "paras" and values:
            # over the paragraphs, not the documents: one paragraph of a document that has no other would move a mean of
            # documents by a hundredth
            held = [scores.get("paras_held", 1) for scores in documents.values() if scores.get(metric) is not None]
            mean = sum(value * weight for value, weight in zip(values, held, strict=True)) / sum(held)
        means[metric] = {"mean": None if mean is None else round(mean, 4), "documents": len(values)}
    return means


def _mean_of(documents: dict[str, dict[str, float | None]], names: list[str], metric: str) -> float:
    """The mean of a metric over the named documents (a name may stand more than once), weighted as `_means` weighs it."""
    weights = [documents[name].get("paras_held", 1) if metric == "paras" else 1 for name in names]
    total = sum(weights)
    return sum(documents[name][metric] * weight for name, weight in zip(names, weights, strict=True)) / total if total else 0.0


def _band_values(card: dict, baseline: dict, metric: str) -> tuple[list[str], dict, dict]:
    """The documents with the metric in the baseline and present in the run, and the values of both sides; a document
    whose value is gone in the run (no table, no paragraph of the reference left) counts as 0, a fall like any other."""
    before, now = baseline["documents"], card["documents"]
    names = sorted(name for name in before.keys() & now.keys() if before[name].get(metric) is not None)
    after = {name: {**now[name], metric: 0.0 if now[name].get(metric) is None else now[name][metric]} for name in names}
    return names, before, after


def _text_kept(before: dict, now: dict) -> bool:
    """Whether a document kept its text: neither `nid` nor `words` fell by more than BAND_TEXT (or went missing)."""
    for metric in ("nid", "words"):
        old, new = before.get(metric), now.get(metric)
        if old is not None and (new is None or new < old - BAND_TEXT):
            return False
    return True


def noise_band(card: dict, baseline: dict, metric: str, fall: float | None = None) -> tuple[bool, str]:
    """Whether the fall of `metric` against `baseline` is inside the noise band, and a line that says why.

    Inside means all of: at most BAND_DOCUMENTS documents (or BAND_SHARE of them) fell; no document fell by more than
    BAND_DOCUMENT_FALL, and each that fell kept its text (`_text_kept`); the mean fell by at most BAND_FALL, both over
    these documents and as `compare` measured it (`fall`, the change of the means it gated on); and the paired 95 %
    interval of the change of the mean, over BAND_RESAMPLES resamplings of the documents (seeded: the same run gives
    the same interval), reaches zero. A fall that many documents share, however small, is not noise: the interval
    then lies below zero."""
    if metric not in BAND_METRICS:
        return False, f"{metric} has no band: no fall of it passes"
    names, before, now = _band_values(card, baseline, metric)
    if not names:
        return False, f"{metric}: no document has it in the baseline"
    fallen = [name for name in names if now[name][metric] < before[name][metric]]
    change = _mean_of(now, names, metric) - _mean_of(before, names, metric)
    draw = random.Random(f"noise-band/{metric}")
    changes = sorted(_mean_of(now, sample, metric) - _mean_of(before, sample, metric)
                     for sample in ([draw.choice(names) for _ in names] for _ in range(BAND_RESAMPLES)))
    low, high = changes[int(0.025 * BAND_RESAMPLES)], changes[int(0.975 * BAND_RESAMPLES) - 1]
    allowed = max(BAND_DOCUMENTS, int(BAND_SHARE * len(names)))
    worst = max((before[name][metric] - now[name][metric] for name in fallen), default=0.0)
    biggest = min(change, fall if fall is not None else change)
    reasons = [reason for reason, failed in (
        (f"{len(fallen)} documents fell, more than {allowed}", len(fallen) > allowed),
        (f"a document fell by {worst:.4f}, more than {BAND_DOCUMENT_FALL}", worst > BAND_DOCUMENT_FALL),
        ("a document that fell lost text", any(not _text_kept(before[name], now[name]) for name in fallen)),
        (f"the mean fell by {-biggest:.4f}, more than {BAND_FALL}", biggest < -BAND_FALL),
        ("the interval lies below zero", high < 0)) if failed]
    shown = ", ".join(fallen[:CHANGED_SHOWN]) + (" …" if len(fallen) > CHANGED_SHOWN else "")
    figures = (f"{len(fallen)} of {len(names)} documents fell ({shown}), mean {change:+.4f}, "
               f"95 % interval [{low:+.4f}, {high:+.4f}]")
    if reasons:
        return False, f"{metric} outside the noise band: " + "; ".join(reasons) + f" — {figures}"
    return True, f"{metric} inside the noise band: {figures}"


def named(listing: Path) -> frozenset[str]:
    """The document names of a list: one a line, blank lines and lines that start with `#` left out."""
    lines = (line.strip() for line in listing.read_text(encoding="utf-8").splitlines())
    return frozenset(line for line in lines if line and not line.startswith("#"))


def run(gold: Path, documents: Path | None, predictions: Path | None, out: Path | None, plain: bool = False,
        only: frozenset[str] | None = None, without: frozenset[str] = frozenset()) -> dict:
    """Score every document that has a reference — of the names in `only` when it is given, and none of those in
    `without` (the two halves of a benchmark: the documents rules may be written on, and the holdout). Returns the
    scorecard."""
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
    jobs = []
    for reference in sorted(path for path in gold.iterdir() if path.is_file() and not path.name.startswith(".")):
        if reference.stem in without or (only is not None and reference.stem not in only):
            continue
        source = None
        if documents is not None:
            found = sorted(path for path in documents.glob(f"{reference.stem}.*") if path.suffix.lower() != ".md")
            if not found:
                continue
            source = str(found[0])
        prediction = str(predictions / f"{reference.stem}.md") if predictions is not None else None
        jobs.append((reference.stem, source, prediction, str(reference), str(out) if out is not None else None, plain))
    with ProcessPoolExecutor(WORKERS) as pool:
        results = list(pool.map(_score_document, jobs, chunksize=4))
    scored = {name: {metric: None if value is None else round(value, 4) for metric, value in scores.items()}
              for name, scores, _, _ in results}
    return {"means": _means(scored), "seconds": round(sum(seconds for _, _, seconds, _ in results), 1), "documents": scored,
            "texts": {name: digest for name, _, _, digest in results}}


def compare(card: dict, baseline: dict, tolerance: float, gate: tuple[str, ...] = METRICS,
            band: bool = False) -> tuple[list[str], bool]:
    """The lines of a comparison with `baseline`, and whether the mean of a metric in `gate` fell by more than `tolerance`
    (and, with `band`, outside the noise band)."""
    lines, fell, banded = [], False, []
    # A document of the baseline that is not in this run (korea.kr no longer serves it, a folder was left out), or one of
    # the run that is not in the baseline, would move a mean without the reader having changed: the means are then those
    # of the documents in both, on both sides, and the line above the table names the others.
    before_means, now_means = baseline["means"], card["means"]
    absent = sorted(baseline["documents"].keys() - card["documents"].keys())
    added = sorted(card["documents"].keys() - baseline["documents"].keys())
    if absent or added:
        both = baseline["documents"].keys() & card["documents"].keys()
        before_means = _means({name: baseline["documents"][name] for name in both})
        now_means = _means({name: card["documents"][name] for name in both})
        for count, names, where in ((len(absent), absent, "of the baseline not in this run"),
                                    (len(added), added, "of this run not in the baseline")):
            if count:
                shown = ", ".join(names[:CHANGED_SHOWN]) + (f" and {count - CHANGED_SHOWN} more" if count > CHANGED_SHOWN else "")
                lines.append(f"documents {where}: {count} ({shown})")
        # a fetch that broke, or a folder of other documents, would be compared on what little is left, and pass
        if not both or len(absent) > len(baseline["documents"]) * ABSENT_SHARE:
            lines.append(f"too few documents of the baseline in this run to compare: {len(both)} of {len(baseline['documents'])}")
            return lines, True
        lines.append(f"the means below are those of the {len(both)} documents in both")
    lines.append(f"{'metric':8} {'baseline':>9} {'now':>9} {'change':>9}")
    for metric in METRICS:
        # a baseline written before a metric was added has no number for it
        before, now = before_means.get(metric, {}).get("mean"), now_means[metric]["mean"]
        if before is None or now is None:
            continue
        mark = ""
        if now < before - tolerance:
            if metric not in gate:
                mark = "  fell (not gated)"
            else:
                inside, why = noise_band(card, baseline, metric, now - before)
                banded.append(why)
                if inside and band:
                    mark = "  fell (inside the noise band)"
                else:
                    fell, mark = True, "  FELL" + (" (inside the noise band; --noise-band not given)" if inside else "")
        lines.append(f"{metric:8} {before:9.4f} {now:9.4f} {now - before:+9.4f}{mark}")
    lines.extend(banded)
    moved = []
    for name, scores in card["documents"].items():
        old = baseline["documents"].get(name)
        if old is None:
            continue
        changes = [(scores[metric] - old[metric], metric) for metric in ("nid", "teds", "mhs", "words", "paras")
                   if scores[metric] is not None and old.get(metric) is not None and abs(scores[metric] - old[metric]) > MOVED]
        if changes:
            moved.append((min(change for change, _ in changes), name, changes))
    moved.sort()
    # `paras` is a share of the paragraphs the result holds: a document that holds more or fewer of them than it did is
    # named, since its share then speaks of other paragraphs (and of none when it holds none)
    held = sorted(name for name, scores in card["documents"].items()
                  if "paras_held" in baseline["documents"].get(name, {}) and scores["paras_held"] != baseline["documents"][name]["paras_held"])
    if held:
        lines.append(f"documents that hold more or fewer of the reference's paragraphs: {len(held)} ("
                     + ", ".join(f"{name} {baseline['documents'][name]['paras_held']} to {card['documents'][name]['paras_held']}"
                                 for name in held[:CHANGED_SHOWN]) + (" …" if len(held) > CHANGED_SHOWN else "") + ")")
    # a document whose value is gone in this run (a table past the size the metric reads, no paragraph left) has no
    # number to move by and can leave a mean flat: it is named whatever the means did
    gone = sorted(f"{name} {metric}" for name, scores in card["documents"].items() for metric in ("teds", "mhs", "paras")
                  if scores.get(metric) is None and (baseline["documents"].get(name) or {}).get(metric) is not None)
    if gone:
        lines.append(f"documents with a value in the baseline and none now: {len(gone)} (" + ", ".join(gone[:CHANGED_SHOWN]) + ")")
    worse = [entry for entry in moved if entry[0] < 0]
    lines.append(f"documents that moved by more than {MOVED}: {len(moved)} ({len(worse)} with a metric that fell)")
    for _, name, changes in moved:
        lines.append(f"  {name}  " + "  ".join(f"{metric} {change:+.3f}" for change, metric in changes))
    # The text of each document against the baseline's (`texts`, absent from a baseline written before it was kept): a
    # document whose text changed and whose scores did not move by `MOVED` is named, the others are in the list above
    before = baseline.get("texts")
    if before is not None and "texts" in card:
        changed = sorted(name for name, digest in card["texts"].items() if name in before and before[name] != digest)
        quiet = [name for name in changed if name not in {name for _, name, _ in moved}]
        lines.append(f"documents whose text changed: {len(changed)} of {len(card['texts'])} ({len(quiet)} without a score that moved)")
        lines.extend(f"  {name}" for name in quiet[:CHANGED_SHOWN])
        if len(quiet) > CHANGED_SHOWN:
            lines.append(f"  … and {len(quiet) - CHANGED_SHOWN} more")
    return lines, fell


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--gold", type=Path, required=True, help="folder of references, one <name>.md (or a document to convert) per document")
    parser.add_argument("--documents", type=Path, help="folder of documents to convert with OpenDocKit")
    parser.add_argument("--predictions", type=Path, help="folder of Markdown already converted, scored as it is")
    parser.add_argument("--out", type=Path, help="folder to write the converted Markdown and scores.json to")
    parser.add_argument("--baseline", type=Path, help="scorecard to compare with")
    parser.add_argument("--update-baseline", action="store_true", help="write this run to --baseline instead of comparing")
    parser.add_argument("--tolerance", type=float, default=0.002, help="how far the mean of a metric may fall")
    parser.add_argument("--plain", action="store_true", help="convert without emphasis and links, for a reference written without them")
    parser.add_argument("--gate", default=",".join(METRICS), help="the metrics whose fall fails the run, comma-separated (default: all)")
    parser.add_argument("--noise-band", action="store_true",
                        help="a fall of a structure metric inside the noise band does not fail the run: give it only when the "
                             "neutral truths fell on neither half and rose on one, and each falling dev document was read (AGENTS.md)")
    parser.add_argument("--only", type=Path, help="score only the documents named in this list, one name a line")
    parser.add_argument("--without", type=Path, help="score no document named in this list")
    args = parser.parse_args(argv)
    if (args.documents is None) == (args.predictions is None):
        parser.error("give one of --documents and --predictions")

    card = run(args.gold, args.documents, args.predictions, args.out, args.plain,
               None if args.only is None else named(args.only), frozenset() if args.without is None else named(args.without))
    for metric in METRICS:
        mean = card["means"][metric]
        print(f"{metric:8} {'none' if mean['mean'] is None else format(mean['mean'], '.4f'):>7}  over {mean['documents']} documents")
    if args.out is not None:
        (args.out / "scores.json").write_text(json.dumps(card, indent=1) + "\n", encoding="utf-8", newline="\n")
    if args.baseline is None:
        return 0
    if args.update_baseline:
        try:  # a baseline written from a run that lacks documents compares later runs without them
            dropped = sorted(json.loads(args.baseline.read_text(encoding="utf-8"))["documents"].keys() - card["documents"].keys())
        except (OSError, ValueError, KeyError, TypeError, AttributeError):  # none yet, or not one: it is written anew
            dropped = []
        if dropped:
            shown = ", ".join(dropped[:CHANGED_SHOWN]) + (f" and {len(dropped) - CHANGED_SHOWN} more" if len(dropped) > CHANGED_SHOWN else "")
            print(f"documents of the old baseline not in the new one: {len(dropped)} ({shown})")
        args.baseline.parent.mkdir(parents=True, exist_ok=True)
        args.baseline.write_text(json.dumps({key: card[key] for key in ("means", "documents", "texts")}, indent=1) + "\n",
                                 encoding="utf-8", newline=line_ends_of(args.baseline))
        return 0
    lines, fell = compare(card, json.loads(args.baseline.read_text(encoding="utf-8")), args.tolerance, tuple(args.gate.split(",")),
                         args.noise_band)
    print("\n".join(lines))
    return 1 if fell else 0


if __name__ == "__main__":
    _write_output_as_utf8_lines()   # UTF-8 whatever the code page, as the command line (Pinned by: test_evals_output.py)
    sys.exit(main())
