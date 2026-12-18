"""Turn a Result into text the user can save or paste: Markdown, JSON or CSV.

Pure functions. CSV cells that a spreadsheet would treat as a formula (starting
with =, +, -, @, tab or carriage return) are prefixed with an apostrophe, because
values such as process names come from the system, not from the app.
"""
from __future__ import annotations

import csv
import io
import json

from lcc.core.model import Gauge, KeyValue, Result, Table

FORMATS = {"markdown": ".md", "json": ".json", "csv": ".csv"}


def _md_cell(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")


def to_markdown(title: str, result: Result, when: str = "") -> str:
    lines = [f"# {title}", "", f"**{result.status.label}:** {result.summary}"]
    if when:
        lines += ["", f"_{when}_"]
    for s in result.sections:
        lines.append("")
        if isinstance(s, Table):
            lines += [f"## {s.title}", "", "| " + " | ".join(_md_cell(c) for c in s.columns) + " |",
                      "|" + "---|" * len(s.columns)]
            lines += ["| " + " | ".join(_md_cell(v) for v in row) + " |" for row in s.rows]
        elif isinstance(s, KeyValue):
            lines += [f"## {s.title}", ""] + [f"- **{_md_cell(k)}:** {_md_cell(v)}" for k, v in s.pairs]
        elif isinstance(s, Gauge):
            lines += [f"## {s.title}", "", f"{s.label} ({s.fraction * 100:.0f}%)"]
    if result.technical:
        lines += ["", "## Technical details", "", "```", result.technical, "```"]
    return "\n".join(lines) + "\n"


def to_json(title: str, result: Result, when: str = "") -> str:
    def section(s):
        if isinstance(s, Table):
            return {"type": "table", "title": s.title, "columns": list(s.columns),
                    "rows": [dict(zip(s.columns, row)) for row in s.rows]}
        if isinstance(s, KeyValue):
            return {"type": "values", "title": s.title, "values": dict(s.pairs)}
        return {"type": "gauge", "title": s.title, "label": s.label, "fraction": s.fraction,
                "status": s.status.value}

    doc = {"operation": title, "status": result.status.value, "summary": result.summary,
           "sections": [section(s) for s in result.sections], "technical": result.technical}
    if when:
        doc["time"] = when
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def _csv_cell(value) -> str:
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def to_csv(title: str, result: Result, when: str = "") -> str:
    """Every table, one after another, each under a row naming it. Key/value groups become
    two-column tables. Gauges are written as one row each."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([_csv_cell(title), _csv_cell(result.status.label), _csv_cell(result.summary)])
    for s in result.sections:
        w.writerow([])
        w.writerow([_csv_cell(s.title)])
        if isinstance(s, Table):
            w.writerow([_csv_cell(c) for c in s.columns])
            w.writerows([[_csv_cell(v) for v in row] for row in s.rows])
        elif isinstance(s, KeyValue):
            w.writerows([[_csv_cell(k), _csv_cell(v)] for k, v in s.pairs])
        else:
            w.writerow([_csv_cell(s.label), f"{s.fraction:.4f}"])
    return buf.getvalue()


RENDERERS = {"markdown": to_markdown, "json": to_json, "csv": to_csv}


def render(fmt: str, title: str, result: Result, when: str = "") -> str:
    try:
        return RENDERERS[fmt](title, result, when)
    except KeyError:
        raise ValueError(f"unknown export format {fmt!r}") from None
