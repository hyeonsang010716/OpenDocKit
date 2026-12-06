"""Write benchmarks/README.md from results/summary.json, so every number in the report comes from the saved results.

    python make_report.py

The prose lives here; the figures are filled in. If a result changes, rerun this and read the diff.
"""

import json
from pathlib import Path

from probes import COVERAGE, PROBES


ROOT = Path(__file__).parent
TOOLS = ["opendockit", "markitdown", "kreuzberg", "unstructured", "docling", "kordoc", "docvortex"]
NAMES = {"opendockit": "OpenDocKit", "markitdown": "MarkItDown", "kreuzberg": "Kreuzberg", "unstructured": "Unstructured",
         "docling": "Docling", "kordoc": "kordoc", "docvortex": "DocVortex"}
LINKS = {"opendockit": "https://github.com/hyeonsang010716/OpenDocKit", "markitdown": "https://github.com/microsoft/markitdown",
         "kreuzberg": "https://kreuzberg.dev", "unstructured": "https://github.com/Unstructured-IO/unstructured",
         "docling": "https://github.com/docling-project/docling", "kordoc": "https://github.com/chrisryugj/kordoc",
         "docvortex": "https://github.com/myhloli/DocVortex"}
INSTALL = {"opendockit": "`opendockit[heic]`", "markitdown": "`markitdown[all]`", "kreuzberg": "`kreuzberg[all]`",
           "unstructured": "`unstructured[all-docs]`", "docling": "`docling` + `docling-slim[format-opendocument,format-office,format-email]`",
           "kordoc": "`npm install kordoc`", "docvortex": "`docvortex`"}
LICENSES = {"opendockit": "MIT", "markitdown": "MIT", "kreuzberg": "MIT", "unstructured": "Apache-2.0", "docling": "MIT", "kordoc": "MIT",
            "docvortex": "MIT"}
MODELS = {"opendockit": "no", "markitdown": "no", "kreuzberg": "OCR (Tesseract)", "unstructured": "layout and OCR", "docling": "layout, tables and OCR",
          "kordoc": "OCR (ONNX)", "docvortex": "no"}
SYSTEM = {"opendockit": "LibreOffice, optional, for `.doc` / `.ppt`", "markitdown": "none", "kreuzberg": "Tesseract",
          "unstructured": "libmagic, Poppler, Tesseract, LibreOffice, pandoc", "docling": "LibreOffice for legacy Office files", "kordoc": "none",
          "docvortex": "none"}
RUNTIME = {"opendockit": "Python", "markitdown": "Python", "kreuzberg": "Rust core, Python package", "unstructured": "Python", "docling": "Python",
           "kordoc": "Node.js", "docvortex": "Rust core, Python package"}
# Docling runs its layout model on every page, and kordoc's default switches OCR on where a page needs it (its own
# figures: 0.965 by default, 0.939 with OCR off). Unstructured's default takes its fast, model-free path for a PDF with
# a text layer, and Kreuzberg calls Tesseract only for a page without text.
PDF_MODELS = {"docling", "kordoc"}
PAIRS_MIN = 30  # the publisher's site may close the connection to a runner abroad after a few files: too few say nothing
METRIC_NAMES = {"overall": "overall", "nid": "reading order", "teds": "tables", "mhs": "headings"}
TWIN_HIGH = 0.95  # a format twin read without loss scores near 1; under this, something the format states was lost
WORDS = {4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight"}
MARK = {"pass": "✅", "partial": "🟡", "fail": "❌", "missing": "·"}
AREAS = [("Word", ("docx-",)), ("PowerPoint", ("pptx-",)), ("Excel", ("xlsx-",)), ("PDF", ("pdf-",)), ("HTML", ("html-",)),
         ("Email", ("eml-", "mbox-")), ("Korean documents", ("hwp-", "hwpx-", "cp949-")), ("Mislabeled file", ("mislabeled-",))]
FORMATS = ["DOCX", "PPTX", "XLSX", "XLS", "PDF", "HWP", "HWPX", "DOC", "PPT"]


def table(header: list[str], rows: list[list[str]], align: str = "") -> str:
    marks = [":---" if index == 0 or align == "left" else "---:" if align == "right" else ":---:" for index in range(len(header))]
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join(marks) + " |"]
    lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines)


def bold_best(values: dict[str, float], text: dict[str, str], *, lowest: bool = False) -> dict[str, str]:
    best = (min if lowest else max)(values.values())
    return {tool: f"**{text[tool]}**" if values[tool] == best else text[tool] for tool in values}


def main() -> None:  # noqa: C901
    summary = json.loads((ROOT / "results" / "summary.json").read_text())
    environment = json.loads((ROOT / "results" / "environment.json").read_text())
    vision = json.loads((ROOT / "results" / "cases" / "opendockit-vision.json").read_text()) if (
        ROOT / "results" / "cases" / "opendockit-vision.json").exists() else None
    tools = [tool for tool in TOOLS if tool in summary["tools"]]
    head = [NAMES[tool] for tool in tools]

    # ---- numbers ---------------------------------------------------------------------------------------------------
    coverage_pass = {tool: sum(row[tool]["status"] == "pass" for row in summary["coverage"].values()) for tool in tools}
    probe_pass = {tool: sum(bool(row[tool]) for row in summary["probes"].values()) for tool in tools}
    ordinary = summary["ordinary"]
    files = sum(bucket["files"] for bucket in ordinary[tools[0]]["formats"].values())

    def total(tool: str, key: str, suite: str = "ordinary") -> float:
        return sum(bucket[key] for bucket in summary[suite][tool]["formats"].values())

    seconds = {tool: total(tool, "total_seconds") for tool in tools}
    hostile_files = int(total(tools[0], "files", "hostile"))

    from probes import contains
    from report import output  # the vision column is scored with the same rule as every other cell
    vision_status = {}
    for case in COVERAGE:
        if vision and case.file in vision["results"]:
            text = output(ROOT / "results", "cases", "opendockit-vision", case.file)
            found = sum(contains(text, needle) for needle in case.expect)
            vision_status[case.file] = "pass" if found == len(case.expect) else "partial" if found else "fail"
    vision_total = sum((vision_status.get(case.file) or summary["coverage"][case.file]["opendockit"]["status"]) == "pass" for case in COVERAGE)

    # ---- tables ----------------------------------------------------------------------------------------------------
    versions = table(["Tool", "Version", "Installed as", "License"], [
        [f"[{NAMES[tool]}]({LINKS[tool]})", summary["tools"][tool], INSTALL[tool],
         LICENSES[tool]] for tool in tools], "left")

    coverage_rows, group = [], None
    for case in COVERAGE:
        if case.group != group:
            group = case.group
            coverage_rows.append([f"**{group}**"] + [""] * (len(tools) + 1))
        cells = [MARK[summary["coverage"][case.file][tool]["status"]] for tool in tools]
        with_vision = MARK[vision_status[case.file]] if case.file in vision_status else ""
        coverage_rows.append([case.label] + cells[:1] + [with_vision] + cells[1:])
    coverage_rows.append(["**Formats read**"] + [f"**{coverage_pass[tools[0]]}**", f"**{vision_total}**"] + [f"**{coverage_pass[tool]}**" for tool in tools[1:]])
    coverage_table = table(["Format", head[0], "… + vision model", *head[1:]], coverage_rows)

    area_rows = []
    for name, prefixes in AREAS:
        chosen = [probe for probe in PROBES if probe.id.startswith(prefixes)]
        values = {tool: sum(bool(summary["probes"][probe.id][tool]) for probe in chosen) for tool in tools}
        shown = bold_best(values, {tool: str(values[tool]) for tool in tools})
        area_rows.append([f"{name} ({len(chosen)})"] + [shown[tool] for tool in tools])
    shown = bold_best(probe_pass, {tool: str(probe_pass[tool]) for tool in tools})
    area_rows.append([f"**All ({len(PROBES)})**"] + [shown[tool] for tool in tools])
    area_table = table(["Checks", *head], area_rows)

    probe_table = table(["Check", "Document", *head], [
        [probe.question, f"`{probe.file}`"] + ["✅" if summary["probes"][probe.id][tool] else "❌" for tool in tools] for probe in PROBES])

    corpus_rows = []
    for name in FORMATS:
        count = ordinary[tools[0]]["formats"][name]["files"]
        values = {tool: ordinary[tool]["formats"][name]["ok"] for tool in tools}
        shown = bold_best(values, {tool: str(values[tool]) for tool in tools}) if max(values.values()) else dict.fromkeys(tools, "0")
        corpus_rows.append([f"{name} ({count})"] + [shown[tool] for tool in tools])
    values = {tool: int(total(tool, "ok")) for tool in tools}
    corpus_rows.append([f"**All ({files})**"] + [f"**{values[tool]}**" for tool in tools])
    corpus_table = table(["Returned text", *head], corpus_rows)

    problem_rows = [[label] + [str(int(total(tool, key))) for tool in tools]
                    for label, key in (("Error (refused or failed)", "error"), ("No text returned", "empty"), ("Timed out (120 s)", "timeout"),
                                       ("Crashed the process", "crash"))]
    problem_table = table(["Of the same files", *head], problem_rows)

    time_rows = []
    for name in FORMATS:
        values = {tool: ordinary[tool]["formats"][name]["total_seconds"] for tool in tools}
        time_rows.append([f"{name}"] + [f"{values[tool]:,.1f}" for tool in tools])
    shown = bold_best(seconds, {tool: f"{seconds[tool]:,.0f}" for tool in tools}, lowest=True)
    time_rows.append(["**All, seconds**"] + [shown[tool] for tool in tools])
    time_rows.append(["Median PDF, seconds"] + [f"{ordinary[tool]['formats']['PDF']['median_seconds']:.2f}" for tool in tools])
    time_table = table(["Time to convert, seconds", *head], time_rows, "right")

    hostile_rows = [[label] + [str(int(total(tool, key, "hostile"))) for tool in tools]
                    for label, key in (("Returned text", "ok"), ("Refused with an error", "error"), ("No text returned", "empty"),
                                       ("Timed out (60 s)", "timeout"), ("Crashed the process", "crash"), ("Stopped above 6 GB of memory", "memory"))]
    hostile_rows.append(["Slowest single file, seconds"] + [f"{max(b['max_seconds'] for b in summary['hostile'][tool]['formats'].values()):.1f}" for tool in tools])
    hostile_rows.append(["Peak memory on a single file, MB"] + [f"{max(b['peak_rss_mb'] for b in summary['hostile'][tool]['formats'].values()):,}" for tool in tools])
    hostile_table = table([f"{hostile_files} hostile files", *head], hostile_rows)

    install, caches = summary["install"], summary.get("caches", {})
    footprint_table = table(["", *head], [
        ["Installed size, MB"] + [bold_best({t: install[t]["megabytes"] for t in tools}, {t: f"{install[t]['megabytes']:,}" for t in tools}, lowest=True)[tool]
                                  for tool in tools],
        ["Packages installed"] + [str(install[tool]["packages"]) for tool in tools],
        ["Runs models on your machine"] + [MODELS[tool] for tool in tools],
        ["System packages it uses"] + [SYSTEM[tool] for tool in tools],
        ["Runtime"] + [RUNTIME[tool] for tool in tools],
    ])
    cache_names = {".cache/docling": "Docling", ".cache/huggingface": "Hugging Face", ".cache/kordoc": "kordoc", ".cache/kreuzberg": "Kreuzberg"}
    cache_note = ", ".join(f"{cache_names[key]} {caches[key]:,} MB" for key in cache_names if caches.get(key, 0) > 1)

    # ---- the PDF benchmark ---------------------------------------------------------------------------------------------
    pdf = summary["pdfbench"]
    pdf_order = sorted(tools, key=lambda tool: -pdf[tool]["means"]["overall"]["mean"])
    pdf_rows = []
    for label, key in (("**Overall**", "overall"), ("Reading order (NID)", "nid"), ("Tables (TEDS)", "teds"), ("Headings (MHS)", "mhs"),
                       ("Words kept", "words")):
        values = {tool: pdf[tool]["means"][key]["mean"] for tool in tools}
        shown = bold_best(values, {tool: f"{values[tool]:.3f}" for tool in tools})
        pdf_rows.append([label] + [shown[tool] for tool in pdf_order])
    values = {tool: pdf[tool]["total_seconds"] for tool in tools}
    shown = bold_best(values, {tool: f"{values[tool]:,.0f}" for tool in tools}, lowest=True)
    pdf_rows.append(["Time for the 200 files, seconds"] + [shown[tool] for tool in pdf_order])
    values = {tool: pdf[tool]["peak_rss_mb"] for tool in tools}
    shown = bold_best(values, {tool: f"{values[tool]:,}" for tool in tools}, lowest=True)
    pdf_rows.append(["Peak memory, MB"] + [shown[tool] for tool in pdf_order])
    pdf_rows.append(["Ran a model on these files"] + ["yes" if tool in PDF_MODELS else "no" for tool in pdf_order])
    pdf_table = table(["200 PDFs", *[NAMES[tool] for tool in pdf_order]], pdf_rows)
    pdf_documents = pdf["opendockit"]["means"]
    pdf_failed = [NAMES[tool] for tool in tools if set(pdf[tool]["outcomes"]) - {"ok"}]

    # ---- the format twins and the Korean pairs -------------------------------------------------------------------------
    pdf_twins = {name: row for name, row in summary["twins"].items() if name.startswith("pdf")}
    twins = {name: row for name, row in summary["twins"].items() if not name.startswith("pdf")}
    twin_score = {name: {tool: row[tool]["means"]["overall"]["mean"] if row.get(tool, {}).get("read") else None for tool in tools}
                  for name, row in twins.items()}
    twin_rows = []
    for name, row in twin_score.items():
        best = max(value for value in row.values() if value is not None)
        twin_rows.append([f"{name.upper()} ({twins[name]['opendockit']['documents']} files)"] + [
            "reads none" if row[tool] is None else f"**{row[tool]:.3f}**" if round(row[tool], 3) == round(best, 3) else f"{row[tool]:.3f}"
            for tool in tools])
    twin_high = {tool: sum(row[tool] is not None and row[tool] >= TWIN_HIGH for row in twin_score.values()) for tool in tools}
    shown = bold_best(twin_high, {tool: str(twin_high[tool]) for tool in tools})
    twin_rows.append([f"**Formats at {TWIN_HIGH} or above, of {len(twin_score)}**"] + [shown[tool] for tool in tools])
    twins_table = table(["Score against the reference", *head], twin_rows)
    twin_all = [NAMES[tool] for tool in tools if twin_high[tool] == len(twin_score)]
    twin_metrics = table(["OpenDocKit", "Reading order (NID)", "Tables (TEDS)", "Headings (MHS)", "Words kept"], [
        [name.upper()] + [f"{twins[name]['opendockit']['means'][key]['mean']:.3f}" for key in ("nid", "teds", "mhs", "words")] for name in twins])

    pdf_twin_section = ""
    if len(pdf_twins) == 2:
        label = {"pdf": "Saved with tags (LibreOffice's default)", "pdf-untagged": "The same PDFs without tags"}
        rows = []
        for key in ("overall", "nid", "teds", "mhs"):
            for name in ("pdf-untagged", "pdf"):
                values = {tool: pdf_twins[name][tool]["means"][key]["mean"] for tool in tools if pdf_twins[name].get(tool, {}).get("read")}
                best = max(values.values())
                rows.append([f"{label[name]}: {METRIC_NAMES[key]}"] + [
                    "reads none" if tool not in values else f"**{values[tool]:.3f}**" if round(values[tool], 3) == round(best, 3) else f"{values[tool]:.3f}"
                    for tool in tools])
        benchmark = {tool: pdf[tool]["means"]["teds"]["mean"] for tool in tools}
        untagged = {tool: pdf_twins["pdf-untagged"][tool]["means"]["teds"]["mean"] for tool in tools if pdf_twins["pdf-untagged"].get(tool, {}).get("read")}
        pdf_twin_section = PDF_TWINS.format(
            table=table(["New PDFs of the 200 documents", *head], rows), tag_readers="@@TAG_READERS@@",
            same=(" " + join([NAMES[tool] for tool in tools if tool in untagged and pdf_twins["pdf"].get(tool, {}).get("read")
                               and pdf_twins["pdf"][tool]["means"]["overall"]["mean"] == pdf_twins["pdf-untagged"][tool]["means"]["overall"]["mean"]])
                  + " scored the same with tags and without." if any(
                      tool in untagged and pdf_twins["pdf"].get(tool, {}).get("read")
                      and pdf_twins["pdf"][tool]["means"]["overall"]["mean"] == pdf_twins["pdf-untagged"][tool]["means"]["overall"]["mean"] for tool in tools) else ""),
            falls=", ".join(f"{NAMES[tool]} {benchmark[tool]:.3f} → {untagged[tool]:.3f}" for tool in sorted(untagged, key=lambda tool: -benchmark[tool])))

    pairs = summary.get("pairs") or {}
    pairs_section = ""
    if pairs.get("words") and pairs["documents"] >= PAIRS_MIN:
        word_rows = [["Returned text for", *[str(pairs["words"][tool]["read"]) if tool in pairs["words"] else "·" for tool in tools]],
                     ["Words of the HWPX missing from the PDF reading", *[
                         f"{pairs['words'][tool]['missing']:,} of {pairs['words'][tool]['words']:,}" if pairs["words"].get(tool, {}).get("read") else "reads none"
                         for tool in tools]],
                     ["Seconds for the PDFs", *[f"{pairs['words'][tool]['total_seconds']:,.0f}" if tool in pairs["words"] else "·" for tool in tools]]]
        readers = sorted({pairing.split("/")[0] for pairing in pairs["agreement"]}, key=tools.index)
        agreement_rows = []
        for tool in readers:
            own = pairs["agreement"][f"{tool}/{tool}"]
            agreement_rows.append([f"**{NAMES[tool]}**, its PDF against its own HWPX"] + [f"{own[key]['mean']:.3f}" for key in ("overall", "nid", "teds", "mhs")])
        for tool in readers:
            for reference in readers:
                if reference != tool:
                    other = pairs["agreement"][f"{tool}/{reference}"]
                    agreement_rows.append([f"{NAMES[tool]}'s PDF against the HWPX as {NAMES[reference]} reads it"]
                                          + [f"{other[key]['mean']:.3f}" for key in ("overall", "nid", "teds", "mhs")])
        pairs_section = PAIRS.format(
            documents=pairs["documents"], words_table=table([f"{pairs['documents']} Korean PDFs", *head], word_rows),
            agreement_table=table(["", "Overall", "Reading order (NID)", "Tables (TEDS)", "Headings (MHS)"], agreement_rows),
            readers=join([NAMES[tool] for tool in readers]))

    # ---- recall ----------------------------------------------------------------------------------------------------------
    recall = summary["recall"]
    recall_formats = ["DOCX", "PPTX", "XLSX", "HWPX", "HWP"]
    recall_rows = []
    for name in recall_formats:
        row = [f"{name} ({recall['opendockit'][name]['documents']} files)"]
        for tool in tools:
            bucket = recall[tool][name]
            row.append(f"{bucket['missing']:,} of {bucket['words']:,}" if bucket["read"] else "reads none")
        recall_rows.append(row)
    recall_table = table(["Words missing", *head], recall_rows)
    where_rows = []
    for name in recall_formats:
        for tool in tools:
            bucket = recall[tool][name]
            if bucket["missing"]:
                where_rows.append([name, NAMES[tool], str(bucket["read"]), ", ".join(f"`{key}` {count:,}" for key, count in bucket["where"].items())])
    where_table = table(["Format", "Tool", "Files it returned text for", "Where the missing words sit in the source"], where_rows, "left")

    order = sorted(tools, key=lambda tool: -probe_pass[tool])
    speed_order = sorted(tools, key=lambda tool: seconds[tool])
    widest = max(coverage_pass.values())
    widest_tools = [NAMES[tool] for tool in tools if coverage_pass[tool] == widest]
    offline_gaps = [case.label for case in COVERAGE if summary["coverage"][case.file]["opendockit"]["status"] != "pass"]
    if coverage_pass["opendockit"] == widest:
        formats_note = (f"No tool reads more ({', '.join(widest_tools)})." if len(widest_tools) > 1 else f"That is the most of the {WORDS[len(tools)]}.")
    else:
        formats_note = f"**It is not the widest:** {' and '.join(widest_tools)} read{'s' if len(widest_tools) == 1 else ''} {widest}."
    formats_note += (" Without a model it does not read " + ", ".join(offline_gaps) + ": it has no OCR of its own." if offline_gaps else "")
    hangul = [NAMES[tool] for tool in tools if all(summary["coverage"][file][tool]["status"] == "pass" for file in ("table.hwp", "score-table.hwpx"))]
    failed_questions = list(dict.fromkeys(probe.question for probe in PROBES if not summary["probes"][probe.id]["opendockit"]))
    if failed_questions:
        failed = "OpenDocKit fails these:\n\n" + "\n".join(f"- {question}" for question in failed_questions)
    else:
        failed = f"OpenDocKit passes all {len(PROBES)}. Read that with the note on author bias at the end of this page in mind."
    legacy = {name: ordinary["opendockit"]["formats"][name] for name in ("DOC", "PPT")}
    legacy_ok, legacy_files = sum(b["ok"] for b in legacy.values()), sum(b["files"] for b in legacy.values())
    legacy_seconds = sum(b["total_seconds"] for b in legacy.values())
    hostile_us = summary["hostile"]["opendockit"]["formats"]
    over_cap = [NAMES[tool] for tool in tools if total(tool, "memory", "hostile")]
    timed_out = [NAMES[tool] for tool in tools if total(tool, "timeout", "hostile")]
    crashed = [NAMES[tool] for tool in tools if total(tool, "crash", "hostile")]
    clean = [NAMES[tool] for tool in tools if not (total(tool, "memory", "hostile") or total(tool, "timeout", "hostile") or total(tool, "crash", "hostile"))]
    hostile_parts = []
    if over_cap:
        hostile_parts.append(f"{join(over_cap)} went past the 6 GB cap on one file")
    if timed_out:
        hostile_parts.append(f"{join(timed_out)} ran into the 60-second limit on one")
    if crashed:
        hostile_parts.append(f"{join(crashed)} crashed")
    us_pdf, docling_pdf, kordoc_pdf, docvortex_pdf = pdf["opendockit"], pdf["docling"], pdf["kordoc"], pdf["docvortex"]
    fresh = fresh_section(pdf, tools)
    places = ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth"]
    followers = [pdf[tool]["means"]["overall"]["mean"] for tool in pdf_order[1:4]]
    tag_readers = [NAMES[tool] for tool in tools if pdf_twins.get("pdf", {}).get(tool, {}).get("read") and pdf_twins.get("pdf-untagged", {}).get(tool, {}).get("read")
                   and pdf_twins["pdf"][tool]["means"]["teds"]["mean"] > pdf_twins["pdf-untagged"][tool]["means"]["teds"]["mean"] + 0.1]
    pdf_twin_section = pdf_twin_section.replace("@@TAG_READERS@@", join(tag_readers))
    text = TEMPLATE.format(
        cpu=environment["cpu"], cores=environment["cores"], memory=round(environment["memory_mb"] / 1024), platform=environment["platform"],
        commit=environment["commit"][:7], versions=versions, coverage_table=coverage_table, area_table=area_table, probe_table=probe_table,
        corpus_table=corpus_table, problem_table=problem_table, time_table=time_table, hostile_table=hostile_table,
        footprint_table=footprint_table, pdf_table=pdf_table, recall_table=recall_table, where_table=where_table,
        twins_table=twins_table, twin_metrics=twin_metrics, twin_formats_word=WORDS[len(twin_score)],
        twin_all=(f"{join(twin_all)} {'is' if len(twin_all) == 1 else 'are'} at {TWIN_HIGH} or above in all {WORDS[len(twin_score)]}"
                  if twin_all else f"No tool is at {TWIN_HIGH} or above in all {WORDS[len(twin_score)]}"),
        twin_others=(f" Every other tool reads none of one format or falls under {TWIN_HIGH} in one."
                     if twin_all == ["OpenDocKit"] else ""),
        twin_us_low=f"{min(row['opendockit'] for row in twin_score.values()):.3f}", pairs_section=pairs_section,
        pdf_twin_section=pdf_twin_section, fresh_section=fresh, fresh_summary=fresh_summary(tools),
        fresh_note=(" Section 3 ends with a round of documents drawn by a public random number after every tool was released." if fresh else ""),
        fresh_pointer=("; the round at the end of this section is that test" if fresh else ""),
        tool_links=join([f"[{NAMES[tool]}]({LINKS[tool]})" for tool in tools[1:]]),
        pdf_ranking=", ".join(f"{NAMES[tool]} {pdf[tool]['means']['overall']['mean']:.3f}" for tool in pdf_order),
        pdf_us_place=places[pdf_order.index("opendockit")], pdf_second=NAMES[pdf_order[1]], pdf_third=NAMES[pdf_order[2]],
        pdf_fourth=NAMES[pdf_order[3]], pdf_spread=f"{max(followers) - min(followers):.3f}",
        pdf_docvortex_seconds=round(docvortex_pdf["total_seconds"]), pdf_docvortex_teds=f"{docvortex_pdf['means']['teds']['mean']:.3f}",
        non_hangul=WORDS[len(tools) - len(hangul)],
        other_seconds=join([f"{NAMES[tool]} {seconds[tool]:,.0f} s" for tool in speed_order if tool not in ("opendockit", speed_order[0])]),
        probes=len(PROBES), formats=len(COVERAGE), files=files, hostile_files=hostile_files,
        us_probes=probe_pass["opendockit"], second=NAMES[order[1]], second_probes=probe_pass[order[1]],
        us_coverage=coverage_pass["opendockit"], us_vision=vision_total, vision_version=vision["version"] if vision else "",
        fastest=NAMES[speed_order[0]], fastest_seconds=round(seconds[speed_order[0]]), us_seconds=round(seconds["opendockit"]),
        us_rank=speed_order.index("opendockit") + 1, tool_count=len(tools), others=WORDS[len(tools) - 1], all_tools=WORDS[len(tools)],
        hwp_ok=ordinary["opendockit"]["formats"]["HWP"]["ok"] + ordinary["opendockit"]["formats"]["HWPX"]["ok"],
        hwp_files=ordinary["opendockit"]["formats"]["HWP"]["files"] + ordinary["opendockit"]["formats"]["HWPX"]["files"],
        formats_note=formats_note, hangul_tools=join(hangul), legacy_ok=legacy_ok, legacy_files=legacy_files, legacy_seconds=round(legacy_seconds),
        us_hostile_slowest=f"{max(b['max_seconds'] for b in hostile_us.values()):.1f}",
        us_hostile_memory=max(b["peak_rss_mb"] for b in hostile_us.values()),
        hostile_verdict="; ".join(hostile_parts) if hostile_parts else "no tool crashed, hung or ran out of memory",
        hostile_clean=join(clean), over_cap=join(over_cap) if over_cap else "no tool",
        pdf_first=NAMES[pdf_order[0]], pdf_us_seconds=round(us_pdf["total_seconds"]),
        pdf_docling_seconds=f"{docling_pdf['total_seconds']:,.0f}", pdf_kordoc_seconds=round(kordoc_pdf["total_seconds"]),
        pdf_docling_times=round(docling_pdf["total_seconds"] / us_pdf["total_seconds"]),
        pdf_kordoc_times=round(kordoc_pdf["total_seconds"] / us_pdf["total_seconds"]),
        pdf_us_memory=us_pdf["peak_rss_mb"], pdf_tables=pdf_documents["teds"]["documents"], pdf_headings=pdf_documents["mhs"]["documents"],
        pdf_us_teds=f"{us_pdf['means']['teds']['mean']:.3f}", pdf_docling_teds=f"{docling_pdf['means']['teds']['mean']:.3f}",
        pdf_kordoc_teds=f"{kordoc_pdf['means']['teds']['mean']:.3f}",
        pdf_open_documents=us_pdf["halves"]["open"]["documents"], pdf_holdout_documents=us_pdf["halves"]["holdout"]["documents"],
        **{f"pdf_{name}_{half}": f"{data['halves'][half]['mean']:.3f}" for name, data in (("us", us_pdf), ("docling", docling_pdf), ("kordoc", kordoc_pdf), ("docvortex", docvortex_pdf))
           for half in ("holdout", "open")},
        pdf_failures=("Every tool returned text for all 200." if not pdf_failed else f"{join(pdf_failed)} did not return text for every file."),
        us_install=install["opendockit"]["megabytes"], us_packages=install["opendockit"]["packages"], cache_note=cache_note,
        opendockit_build=("built from the commit above (" + summary["tools"]["opendockit"] + " plus what has been merged since)"
                          if environment.get("opendockit") == "checkout" else "installed from PyPI"),
    )
    (ROOT / "README.md").write_text(text.replace("@@FAILED@@", failed), encoding="utf-8")
    print("README.md written;", {tool: (coverage_pass[tool], probe_pass[tool], round(seconds[tool])) for tool in tools}, "vision", vision_total)


def fresh_section(pdf: dict, tools: list[str]) -> str:
    """The section on the fresh round, when one was run (`results/fresh-scores.json`)."""
    path = ROOT / "results" / "fresh-scores.json"
    if not path.exists():
        return ""
    scores = json.loads(path.read_text())
    structure, kept, drawn = scores["structure"], scores["words"], scores["round"]
    ran = [tool for tool in tools if tool in structure]
    order = sorted(ran, key=lambda tool: -structure[tool]["means"]["overall"]["mean"])

    def cell(value: dict, digits: int = 3) -> str:
        return "·" if value["mean"] is None else f"{value['mean']:.{digits}f} ({value['low']:.{digits}f}–{value['high']:.{digits}f})"

    def difference(value: dict) -> str:
        if value["mean"] is None:
            return "·"
        sure = value["high"] < 0 or value["low"] > 0
        text = f"{value['mean']:+.3f} ({value['low']:+.3f} to {value['high']:+.3f})"
        return f"**{text}**" if sure else text

    labels = (("overall", "Overall"), ("nid", "Reading order (NID)"), ("teds", "Tables (TEDS)"), ("mhs", "Headings (MHS)"))
    counts = structure["opendockit"]["means"]
    rows = [[label, *[cell(structure[tool]["means"][metric]) for tool in order]] for metric, label in labels]
    rows.append(["Documents it gave no text for", *[str(len(structure[tool]["no_text"])) for tool in order]])
    runs = {track: {tool: json.loads((ROOT / "results" / f"fresh-{track}" / f"{tool}.json").read_text())["results"] for tool in ran}
            for track in ("structure", "words")}

    def outcomes(track: str, tool: str, outcome: str) -> str:
        return str(sum(reply["outcome"] == outcome for reply in runs[track][tool].values()))

    def taken(track: str, tool: str) -> str:
        return f"{sum(reply.get('seconds', 0.0) for reply in runs[track][tool].values()):,.0f}"

    rows.append(["… stopped at the 300-second limit", *[outcomes("structure", tool, "timeout") for tool in order]])
    rows.append(["… refused with an error", *[outcomes("structure", tool, "error") for tool in order]])
    rows.append(["Seconds for all of them", *[taken("structure", tool) for tool in order]])
    all_table = table([f"{counts['overall']['documents']} documents", *[NAMES[tool] for tool in order]], rows)
    rows = [[label, *[cell(structure[tool]["means_read_by_all"][metric]) for tool in order]] for metric, label in labels]
    read_table = table([f"{scores['structure_read_by_all']} documents every tool gave text for", *[NAMES[tool] for tool in order]], rows)
    others = [tool for tool in order if tool != "opendockit"]
    rows = [[label, *[difference(structure[tool]["against_opendockit_read_by_all"][metric]) for tool in others]] for metric, label in labels]
    against_table = table(["Difference to OpenDocKit, same documents", *[NAMES[tool] for tool in others]], rows)
    word_order = sorted(ran, key=lambda tool: -kept[tool]["means"]["words"]["mean"])
    words_table = table([f"{kept['opendockit']['means']['words']['documents']} PDFs of any kind", *[NAMES[tool] for tool in word_order]], [
        ["Words of the page in the output", *[cell(kept[tool]["means"]["words"]) for tool in word_order]],
        [f"The same, on the {scores['words_read_by_all']} every tool gave text for", *[cell(kept[tool]["means_read_by_all"]["words"]) for tool in word_order]],
        ["Documents it gave no text for", *[str(len(kept[tool]["no_text"])) for tool in word_order]],
        ["… stopped at the 300-second limit", *[outcomes("words", tool, "timeout") for tool in word_order]],
        ["… refused with an error", *[outcomes("words", tool, "error") for tool in word_order]],
        ["Seconds for all of them", *[taken("words", tool) for tool in word_order]]])
    public_order = sorted(ran, key=lambda tool: -pdf[tool]["means"]["overall"]["mean"])
    read_order = sorted(ran, key=lambda tool: -structure[tool]["means_read_by_all"]["overall"]["mean"])
    gap_table = table(["", *[NAMES[tool] for tool in public_order]], [
        ["The 200 public PDFs (section 3)", *[f"{pdf[tool]['means']['overall']['mean']:.3f}" for tool in public_order]],
        ["Rank there", *[str(public_order.index(tool) + 1) for tool in public_order]],
        [f"The fresh round ({scores['structure_read_by_all']} documents every tool gave text for)",
         *[f"{structure[tool]['means_read_by_all']['overall']['mean']:.3f}" for tool in public_order]],
        ["Rank here", *[str(read_order.index(tool) + 1) for tool in public_order]],
        ["Against OpenDocKit on the public PDFs", *["·" if tool == "opendockit" else
                                                    f"{pdf[tool]['means']['overall']['mean'] - pdf['opendockit']['means']['overall']['mean']:+.3f}" for tool in public_order]],
        ["Against OpenDocKit on the fresh round", *["·" if tool == "opendockit" else
                                                    f"{structure[tool]['against_opendockit_read_by_all']['overall']['mean']:+.3f}"
                                                    for tool in public_order]]])
    beacon = drawn.get("beacon") or {}
    seed = (f"round {beacon['round']:,} of the drand beacon, named in [`ROUNDS.md`](ROUNDS.md) before the beacon reached it"
            if beacon.get("named_before") else "a trial seed, not a round named beforehand")
    return FRESH.format(all_table=all_table, read_table=read_table, against_table=against_table, words_table=words_table,
                        gap_table=gap_table, seed=seed, drawn=counts["overall"]["documents"], run=drawn.get("commit", "")[:7], pool=f"{drawn['pool_sizes']['files']:,}", tagged=f"{drawn['pool_sizes']['structure']:,}",
                        tables=counts["teds"]["documents"], headings=counts["mhs"]["documents"],
                        poppler="Poppler's `pdfinfo` (" + drawn.get("poppler", "").replace("pdfinfo ", "") + ")")


def fresh_summary(tools: list[str]) -> str:
    """The line of the summary on the fresh round: the means, and which differences to OpenDocKit the sample can show."""
    path = ROOT / "results" / "fresh-scores.json"
    if not path.exists():
        return ""
    scores = json.loads(path.read_text())
    structure = scores["structure"]
    ran = [tool for tool in tools if tool in structure]
    order = sorted(ran, key=lambda tool: -structure[tool]["means_read_by_all"]["overall"]["mean"])
    ahead, behind, level = [], [], []
    for tool in order:
        if tool != "opendockit":
            value = structure[tool]["against_opendockit_read_by_all"]["overall"]
            (ahead if value["low"] > 0 else behind if value["high"] < 0 else level).append(NAMES[tool])
    parts = [f"behind OpenDocKit by more than chance: {join(behind)}" if behind else "",
             f"ahead of it by more than chance: {join(ahead)}" if ahead else "",
             f"not told apart from it by this sample: {join(level)}" if level else ""]
    verdict = "; ".join(part for part in parts if part)
    kept = scores["words"]
    drawn = structure["opendockit"]["means"]["overall"]["documents"] + kept["opendockit"]["means"]["words"]["documents"]
    silent = {tool: len(structure[tool]["no_text"]) + len(kept[tool]["no_text"]) for tool in ran}
    refused = sorted((tool for tool in ran if silent[tool]), key=lambda tool: -silent[tool])
    silence = (f" Of the {drawn} documents of the round's two draws, OpenDocKit returned text for "
               + ("every one" if not silent["opendockit"] else f"all but {silent['opendockit']}")
               + (f"; no text came from {join([f'{NAMES[tool]} for {silent[tool]}' for tool in refused if tool != 'opendockit'])}." if refused else "."))
    return (f"- **PDF, on documents nobody could prepare for.** {structure['opendockit']['means']['overall']['documents']} tagged office PDFs of the public web, drawn by a\n"
            f"  public random number after every tool was released, with answers from the documents' own tags and every tool\n"
            f"  given the file without them. On the {scores['structure_read_by_all']} every tool gave text for: {', '.join(NAMES[tool] + ' ' + format(structure[tool]['means_read_by_all']['overall']['mean'], '.3f') for tool in order)}.\n"
            f"  {verdict[:1].upper() + verdict[1:]}.{silence} Section 3 has the rules, the limits and the other tables.\n")


def join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1] if names else "none"


PDF_TWINS = """### The same documents as new PDFs

LibreOffice saved each of those DOCX files as a PDF twice: as it does by default, with a structure tree that states
the headings and tables (a tagged PDF, as Word writes too), and without one, so that a reader has only the page.
They are new PDFs of the same 200 documents, with the same answers, and none of the PDFs of section 3.

{table}

- Table scores, on the PDFs of section 3 and then on these PDFs without tags: {falls}. pandoc writes these tables
  without rules, and with no rule and no tag a table is found from the alignment of its text alone.
- A reader that uses the tags gets the tables back from them: {tag_readers} did.
  OpenDocKit reads the structure tree where the page agrees with it.{same}
- OpenDocKit keeps both sets of PDFs as a regression gate too ([`evals/README.md`](../evals/README.md)), and has
  looked at the untagged ones while working on tables. No other tool here was made with them in view.

"""


PAIRS = """### Korean documents published as HWPX and as PDF

Korea's ministries publish a press release as HWPX and as a PDF printed from it. For {documents} of them
([`evals/korean_pairs.tsv`](../evals/korean_pairs.tsv)) every tool read the PDF, and we counted the words the HWPX
states in its own XML that the reading of the PDF does not have ([`score_pairs.py`](score_pairs.py)). The count is the
same measure for every tool and needs no reference Markdown.

{words_table}

{readers} read both formats, so each can be asked how alike it reads one document in two formats: its reading of the
HWPX is taken as the reference for its reading of the PDF, and scored as in section 3.

{agreement_table}

The reference of this second table is a reading too, so a tool agrees best with itself: the rows that cross two tools
are printed to show that, and neither tool's HWPX reading is the right answer. What the first rows say is how far a
tool's PDF reader is from its own reader of the format that states the structure.

"""


FRESH = """### A round nobody could prepare for

The 200 PDFs of section 3 and their answers are public, and a converter can be developed against them until it scores
well there. So we drew documents that did not exist as a test set when any of these tools was released:
{seed}. The number orders {pool} PDFs of the public web (Common Crawl, 2021, as kept by
Digital Corpora); nobody chose it and nobody chose the documents ([`fresh_draw.py`](fresh_draw.py)). The round is a
run of its own on a runner of the same kind, from commit `{run}`.

The answers are not ours either. {tagged} of those PDFs were exported with tags by Word, Excel, PowerPoint, Publisher,
Acrobat PDFMaker or LibreOffice, with 1 to 30 pages and at most 3 MB: the file itself says which lines the author made
headings and which cells form a table. The draw takes them in the order the number gives, passes over a document
whose reference fails a check, and goes on until it has 200 documents, 100 with a table and 100 with headings:
{drawn} documents.
{poppler} reads those tags into a reference ([`fresh_truth.py`](fresh_truth.py)), no converter takes part, and a
reference is used only when checks that look at no converter's output pass. Every tool was then given the PDF with the
tags and the outline taken out ([`fresh_strip.py`](fresh_strip.py)) and scored exactly as in section 3. {tables}
of them have a table and {headings} have headings. In brackets: the range the mean stays in when the documents are
drawn again from the same sample 2,000 times (95%).

{all_table}

A document a tool gave no text for counts as an empty text above. On the documents every tool gave text for:

{read_table}

{against_table}

A difference in bold is one whose range does not include zero; the others may be chance. These are 24 comparisons
read one by one, and a range that ends within 0.005 of zero can fall on either side when the resampling is done again:
read a bold figure at such an edge as "probably".

**Words.** A second draw takes PDFs of any kind (1 to 50 pages, at most 8 MB, with a text layer) and asks how many of the words `pdftotext` reads on the pages are in
each tool's output:

{words_table}

**The same tools on the public set and on the fresh round:**

{gap_table}

![The public PDF benchmark and a round nobody could prepare for](charts/fresh-round.svg)

The last two rows are what the round is for. A lead that comes from having had the public documents has no reason to
hold on documents nobody had. The two sets are also different kinds of document: the public one has more ruled and
hard tables, where a model helps, and the round is office documents. A lead that shrinks is therefore not proof that a
tool was fitted, and a lead that holds is not proof that it was not; the round says who reads unseen office PDFs
best, and only that. [`ROUNDS.md`](ROUNDS.md) has the rules and says plainly what a round cannot show: the references
are the author's styles, not the look of the page; there are no scans and few merged cells; and OpenDocKit's
maintainers wrote it.

"""

TEMPLATE = """# Benchmark: OpenDocKit and {others} other document converters

OpenDocKit and {tool_links} were given the same files on the same machine. This page
reports what came out, including the places where OpenDocKit is not the best choice.

> **Read this first.** OpenDocKit's maintainers wrote this benchmark, so treat it as you would any vendor's. Sections 1
> and 2 use documents and checks we made. Sections 3 and 4 use a PDF benchmark we did not make, and sections 5 and 6 use
> other projects' test files.{fresh_note} A program does the scoring and the results are saved in [`results/`](results/).
> Everything needed to rerun it on a free GitHub runner is in this folder. If a check is unfair to a tool, or a tool
> was set up badly, please open an issue and we will fix the benchmark.

## Summary

- **Formats.** OpenDocKit reads {us_coverage} of the {formats} formats tested ({us_vision} with a vision model for images
  and scans). {formats_note}
- **Structure.** Of {probes} yes/no checks such as "is the merged cell still attached to its row", OpenDocKit passes
  {us_probes} and the next tool, {second}, passes {second_probes}. The checks are ours; section 2 says how to read that.
- **The other formats, on the same documents.** The 200 documents of a PDF benchmark we did not write, written as
  DOCX, ODT, RTF, HTML and EPUB and scored against its references: {twin_all}.{twin_others}
- **PDF, on a public benchmark we did not write.** On the 200 PDFs of
  [opendataloader-bench](https://github.com/opendataloader-project/opendataloader-bench): {pdf_ranking}.
  OpenDocKit is {pdf_us_place} of the {all_tools}. kordoc and Docling run models: kordoc needed {pdf_kordoc_seconds} s and
  Docling {pdf_docling_seconds} s for the 200 files, OpenDocKit {pdf_us_seconds} s and DocVortex {pdf_docvortex_seconds} s. Where
  OpenDocKit loses is tables ({pdf_us_teds} against {pdf_kordoc_teds}, {pdf_docling_teds} and {pdf_docvortex_teds}). The documents
  and their answers are public: kordoc and DocVortex were developed with them at hand, and OpenDocKit keeps them as a
  regression gate (section 3).
{fresh_summary}- **Korean documents.** {hangul_tools} read HWP and HWPX; the other {non_hangul} do not.
- **Speed.** {fastest} is in a class of its own ({fastest_seconds} s for {files} real files). OpenDocKit takes
  {us_seconds} s, of which {legacy_seconds} s goes to {legacy_files} legacy `.doc` and `.ppt` files, read through LibreOffice;
  {other_seconds} on a machine without a GPU.
- **Hostile input.** On {hostile_files} fuzzer findings and attack files, {hostile_verdict}. {hostile_clean} got
  through all of them; OpenDocKit's largest process was {us_hostile_memory} MB.
- **Footprint.** OpenDocKit installs {us_install} MB in {us_packages} packages and downloads no model.

![The same 200 documents in five more formats](charts/formats-scored.svg)

![Structure checks passed](charts/structure-checks.svg)

![Score on the 200 PDFs of opendataloader-bench](charts/pdf-benchmark.svg)

![Seconds to convert the 200 PDFs](charts/pdf-time.svg)

![Formats read without a model or a service](charts/formats.svg)

![Installed size](charts/install-size.svg)

## What was compared

{versions}

Each Python tool was installed in its own virtual environment with the extras its documentation lists for full
document support, and kordoc with `npm install` (see [`setup_tools.sh`](setup_tools.sh)). Each was called through its
default entry point with default options (see [`adapters.py`](adapters.py) and
[`worker_kordoc.mjs`](worker_kordoc.mjs)). No tool was given an API key or a remote model. The system packages that
Unstructured and Kreuzberg use for OCR and legacy formats (Tesseract with English and Korean data, LibreOffice,
pandoc, Poppler, libmagic) were installed for everyone.

Machine: GitHub-hosted runner, {cpu}, {cores} cores, {memory} GB RAM, no GPU, {platform}. Run from commit `{commit}`;
OpenDocKit was {opendockit_build}.

## 1. Which formats does each tool read?

One representative file per format. ✅ means the output contains every piece of text we looked for; 🟡 some of it;
❌ none, an error, or an empty result. The documents are in [`cases/`](cases/) and the expected strings in
[`probes.py`](probes.py).

{coverage_table}

Notes:

- The "… + vision model" column is OpenDocKit with `OpenAIImageDescriber`, run separately
  ([`vision_cases.py`](vision_cases.py)) and not repeated for this report: it was last run with OpenDocKit {vision_version}. It needs
  an API key and costs money, while the tools that read images here do their OCR on the machine for free. Compare
  like with like: without a model, OpenDocKit does not read images or scans.
- kordoc is a converter for Korean office documents and says so. It reads HWP, HWPX, PDF, the Office formats and
  images, and was not built for the rest of this list.
- Not tested, and supported by some of the other tools but not by OpenDocKit: audio and video, YouTube and web URLs,
  ZIP archives, Outlook `.msg`, Apple Pages/Numbers/Keynote, LaTeX, XBRL.
- A ✅ here only says the text came through. How well the structure survived is the next section.

## 2. How much of the structure survives?

{probes} yes/no questions about documents whose content we know exactly, because we generated them
([`make_cases.py`](make_cases.py)). Each question is a few lines of code in [`probes.py`](probes.py); matching ignores
case, whitespace, Markdown escapes and emphasis markers, and accepts both Markdown and HTML tables.

{area_table}

@@FAILED@@

These are the same {probes} checks, unchanged, that were published with the report for OpenDocKit 0.1.0, which passed 43
of them. Every release since was written with the checks known, so the score says those gaps are closed. It does not
say OpenDocKit would do as well on checks somebody else wrote; section 3 is the closest this page comes to that.

<details>
<summary>Every check, every tool</summary>

{probe_table}

</details>

Some checks encode an opinion about what is right for LLM input rather than a fact about the document: dropping
navigation and hidden elements, leaving hidden sheets out, removing running headers and page numbers, and showing a
cell the way Excel displays it (`46.4%`) instead of its stored value (`0.464459`). A tool that deliberately does the
opposite fails those checks by design, not by mistake.

## 3. A PDF benchmark we did not write

[opendataloader-bench](https://github.com/opendataloader-project/opendataloader-bench) is 200 PDFs, mostly English
reports and papers, each with a hand-checked Markdown reference. It scores reading order (NID), tables (TEDS,
{pdf_tables} documents have one) and headings (MHS, {pdf_headings} documents), and averages the three. We ran all {all_tools}
tools on those PDFs in this run and scored every output with the same program
([`score_pdfbench.py`](score_pdfbench.py), which calls OpenDocKit's scorer in [`evals/`](../evals/README.md); that
scorer was checked against the per-document scores the benchmark itself publishes).

{pdf_table}

- {pdf_failures}
- **{pdf_first} is the best of the {all_tools} here, and by a clear margin.** {pdf_second}, {pdf_third} and {pdf_fourth} follow
  within {pdf_spread} of one another, OpenDocKit {pdf_us_place}. kordoc and Docling read a page with models as well as
  with rules; DocVortex and OpenDocKit have only rules. OpenDocKit's weakest row is tables.
- **The price of a model is time and memory.** kordoc took {pdf_kordoc_times} times as long as OpenDocKit and Docling
  {pdf_docling_times} times, on a machine without a GPU; OpenDocKit's largest process was {pdf_us_memory} MB.
- **Three of these scores are not blind tests.** kordoc's
  [changelog](https://github.com/chrisryugj/kordoc/blob/main/docs/benchmarks.md) tracks these 200 documents one by
  one. DocVortex's repository keeps at least 85 of them as test files, with the note that their expected results
  come from the look of the pages and not from the benchmark's answers
  ([`tests/unittest/pdfs/flash_review_20261003`](https://github.com/myhloli/DocVortex/tree/main/tests/unittest/pdfs/flash_review_20261003),
  [`tests/fixtures/benchmark_native_manifest.json`](https://github.com/myhloli/DocVortex/blob/main/tests/fixtures/benchmark_native_manifest.json)).
  OpenDocKit keeps the 200 as a regression gate (no change may lower a mean,
  [`evals/README.md`](../evals/README.md)). All three are likely to score higher here than on PDFs none of them has
  seen{fresh_pointer}.
- **Half of them OpenDocKit only runs.** Since November 2026 its rules are written on {pdf_open_documents} of the
  documents and the other {pdf_holdout_documents} are scored but never read
  ([`evals/pdf_benchmark_holdout.txt`](../evals/pdf_benchmark_holdout.txt); before that, all 200 were open). On that
  half OpenDocKit scores {pdf_us_holdout}, Docling {pdf_docling_holdout}, DocVortex {pdf_docvortex_holdout} and kordoc {pdf_kordoc_holdout}; on the open
  half {pdf_us_open}, {pdf_docling_open}, {pdf_docvortex_open} and {pdf_kordoc_open}. The half is held out from OpenDocKit only: the other
  tools' authors had all 200.
- The benchmark is English: it says little about Korean PDFs, which is what kordoc is built for.
- The benchmark's own leaderboard lists engines we did not run (OpenDataLoader, Marker, MinerU and others). Their
  published figures are in its README; the scores here are from this run only, with each tool's current version.
- OpenDocKit ran with page markers and image placeholders switched off, as in its own scorecard: they are marks it
  adds, not text of the document ([`adapters.py`](adapters.py)).

{fresh_section}## 4. The same documents in {twin_formats_word} more formats

The references of that benchmark are Markdown, so the same 200 documents can be written in other formats and scored
against the same right answer. pandoc wrote each reference as a DOCX, an HTML page and an EPUB, and LibreOffice saved
the DOCX as ODT and RTF ([`evals/make_twins.py`](../evals/make_twins.py)). Each tool read all of them, and each output
was scored as in section 3 ([`score_twins.py`](score_twins.py)).

{twins_table}

- {twin_all}. OpenDocKit's lowest is {twin_us_low}.
- "reads none" means the tool returned text for none of the 200 files of that format.
- What the low scores are, from the saved outputs of this run: MarkItDown returns an RTF file as its source, control
  words and all; Kreuzberg and Unstructured read the text and tables of the RTF files and write none of their
  headings; Kreuzberg opens each HTML page with the metadata of its head, the title as a heading among it. We did
  not look into the others.
- These are clean documents written by a program: headings carry heading styles and tables are tables. A score near 1
  says a reader loses nothing the format states. It does not say how a reader copes with a document a person
  made, where a heading is often only a bold line; section 5 looks at real files.
- OpenDocKit keeps these twins as a regression gate, as it does the PDFs of section 3
  ([`evals/README.md`](../evals/README.md)), so its scores here are not a blind test either.

<details>
<summary>OpenDocKit, measure by measure</summary>

{twin_metrics}

</details>

{pdf_twin_section}{pairs_section}## 5. Real files from other projects

{files} documents taken from the test suites of Apache POI, pdfplumber, hwplib and hwpxlib
([`corpus.py`](corpus.py) picks up to 100 per format at even intervals). Nobody here wrote or chose these files for a
particular tool. We do not know their correct output, so this section counts what happened, and then counts words.

{corpus_table}

{problem_table}

- "Returned text" means the result was not empty, nothing more. Many of these test files are blank pages, pictures or
  shapes, so "no text" is often the right answer: of the {hwp_files} Hangul files OpenDocKit returned text for
  {hwp_ok}, and the rest state no text in their own records. kordoc returns a short placeholder for some of the same
  files, which this table counts as text. The word counts below are the fairer comparison.
- OpenDocKit reads legacy `.doc` and `.ppt` by handing them to LibreOffice where a machine has it, as this one does:
  {legacy_ok} of {legacy_files} returned text. Without LibreOffice it reads them with its own readers, which were not
  measured here.
- Kreuzberg accepts `.hwp` files but returned no text for any of them.

### How many words of the source are in the output?

A DOCX, PPTX, XLSX or HWPX states its text in its own XML, and an HWP 5 file in its paragraph records. For every file
of the corpus that a tool returned text for, we looked up each word of the source in that tool's output
([`recall_corpus.py`](recall_corpus.py)). Nobody has to know the right Markdown for this.

{recall_table}

A word left out on purpose counts exactly like a word that was lost, so the number needs the place beside it:

<details>
<summary>Where the missing words sit</summary>

{where_table}

</details>

- OpenDocKit's missing words are almost all left out by design: placeholder prompts ("click here to enter text",
  `sdtContent` in DOCX, and one template each in HWP and HWPX), page headers and footers in DOCX
  (`include_headers_footers` brings them back), a hidden sheet in XLSX (`include_hidden_sheets`), and the date and
  footer placeholders of notes pages in PPTX. One DOCX is a measuring artefact: its `ﬁ` ligatures are written as two
  letters, and the count takes `identified` for a different word.
- We have not gone through the other tools' missing words one by one. The places say most of it: speaker notes in
  PPTX, footnotes, headers and footers in DOCX, and text inside table cells and boxes (`subList`) in HWPX.

### Time

{time_table}

Three workers per tool ran in parallel on the 4-core machine; times are the sum over files of the time inside the
conversion call. Docling, Unstructured and kordoc run layout or OCR models, which is why they are slow on a machine
without a GPU and why they can read scans that OpenDocKit, without a model, cannot.

## 6. Hostile input

The {hostile_files} files those same projects keep as fuzzer findings and proof-of-concept attacks (ClusterFuzz test
cases, XML bombs, deeply nested tables). Each file ran in a fresh process with a 60-second limit and a 6 GB memory cap.

{hostile_table}

The clear difference is `poc-shared-strings.xlsx`, an Excel file whose shared-string table expands enormously: it
pushed {over_cap} past the 6 GB cap. OpenDocKit bounds what it unpacks; its slowest file took {us_hostile_slowest} s
and its largest process was {us_hostile_memory} MB. This is a small sample. It shows the absence of obvious problems,
not robustness in general.

## 7. Footprint

{footprint_table}

Sizes were measured on the runner after installing each tool as above, with every extra the comparison uses; a tool
installed without its extras is smaller. A model that is downloaded on first use is not in those sizes; after this
run the caches held {cache_note}.

## Which one should you use?

- **Many formats through one function, on a server that takes uploads from strangers, with no GPU** → OpenDocKit.
- **Korean office documents (HWP, HWPX)** → OpenDocKit or kordoc. kordoc if you work in Node.js, need OCR on the
  machine, or want to write HWPX as well as read it; OpenDocKit if you work in Python or the same pipeline also takes
  the other formats.
- **Scanned PDFs and images, without calling a service** → kordoc or Docling. They run models on the machine;
  OpenDocKit needs a vision-model API for scans.
- **PDFs like those of the public benchmark, with ruled and hard tables** → kordoc scores highest there; DocVortex is
  second, without a model and as fast as OpenDocKit. On the fresh round of office PDFs neither is ahead of OpenDocKit.
- **Sheer throughput** → Kreuzberg.
- **Audio, video, web URLs, archives, Outlook `.msg`** → MarkItDown or Unstructured; OpenDocKit does not read them.

## Run it yourself

On GitHub: fork the repository, open **Actions → Benchmark → Run workflow**. It takes about an hour on a free runner
and uploads the raw results as an artifact.

Locally, on an x86-64 Linux machine (the ML-based tools crash under Docker on Apple silicon):

```bash
docker build -t opendockit-bench benchmarks
sh benchmarks/fetch_corpus.sh /tmp/corpus
docker run --rm -v "$PWD/benchmarks":/bench -v /tmp/corpus:/corpus:ro opendockit-bench sh run_all.sh
python benchmarks/make_report.py && python benchmarks/charts.py
```

The container holds the six Python tools. kordoc needs Node.js 20 or newer and the PDF benchmark needs its documents
(`sh evals/fetch_corpus.sh <dir>`, then `PDFBENCH=<dir>/opendataloader-bench`); the workflow sets up both.

| File | What it does |
| --- | --- |
| [`setup_tools.sh`](setup_tools.sh) | Installs the {all_tools} tools, pinned, each in its own environment, and measures their size |
| [`adapters.py`](adapters.py), [`worker_kordoc.mjs`](worker_kordoc.mjs) | The one function per tool that the benchmark calls |
| [`make_cases.py`](make_cases.py), [`make_legacy_cases.sh`](make_legacy_cases.sh) | Build the documents in [`cases/`](cases/) |
| [`probes.py`](probes.py) | The expected text per format and the structure checks |
| [`corpus.py`](corpus.py), [`fetch_corpus.sh`](fetch_corpus.sh) | Select and download the public test files, at fixed revisions |
| [`harness.py`](harness.py), [`worker.py`](worker.py) | Run each tool in worker processes with time and memory limits |
| [`score_pdfbench.py`](score_pdfbench.py), [`score_twins.py`](score_twins.py), [`score_pairs.py`](score_pairs.py), [`recall_corpus.py`](recall_corpus.py) | Score the PDF benchmark, the format twins and the Korean pairs, and count the missing words |
| [`fresh_draw.py`](fresh_draw.py), [`fresh_truth.py`](fresh_truth.py), [`fresh_strip.py`](fresh_strip.py), [`score_fresh.py`](score_fresh.py), [`ROUNDS.md`](ROUNDS.md) | Draw a fresh round by a public random number, write its references from the documents' tags, take the tags out, score it; the rules and every round |
| [`report.py`](report.py), [`make_report.py`](make_report.py), [`charts.py`](charts.py) | Score the saved outputs, write this page and the charts |
| [`results/`](results/) | Raw results: per-file outcomes, timings, scores, and each tool's output for every case |

## Limits of this benchmark

- **Author bias.** We chose the documents and wrote the checks of sections 1 and 2, and a maintainer of another tool
  would have picked different ones. OpenDocKit was developed with all of them in view, which no other tool here was.
- **Small and synthetic.** The documents of sections 1 and 2 are {formats} files we generated. They are realistic but
  not real, and several tools were not built for the Korean formats that make up part of the set.
- **Defaults only.** Each tool ran with default options. Docling, Unstructured, kordoc and DocVortex in particular have settings
  (OCR engines, table modes, a GPU) that change both quality and speed.
- **One kind of machine, no GPU.** Timings come from one run on a shared 4-core runner (the fresh round from a second
  one); treat differences under 2× as noise.
  The suite of section 4 was run a second time on another runner and gave the same scores. With a GPU the model-based tools are faster.
- **Little Korean.** The PDF benchmark is English, and the Hangul files of section 5 are small library samples, not
  the long official documents people actually convert.
- **A snapshot.** The other tools are pinned to what was current on 2026-11-30 (DocVortex: 2026-12-03). All {all_tools} projects move quickly.
"""


if __name__ == "__main__":
    main()
