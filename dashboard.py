"""Read Teltaq Data Intelligence from outside: list what's there, run a query, or turn a report into one HTML file.

    python dashboard.py list
    python dashboard.py query --metrics revenue,spend --dimensions channel --range last_30_days
    python dashboard.py query --metrics revenue --grain week --range last_90_days --html revenue.html
    python dashboard.py report <report id> --html report.html

Settings: TELTAQ_API_KEY (a key with the ``data`` scope), TELTAQ_BASE_URL (default https://api.teltaq.com/v1),
read from the environment or a .env file next to this script. Standard library only.

The HTML is self-contained (inline SVG charts, no scripts, no external files), so you can email it,
publish it as a static page or open it offline. The API key never goes into it.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence

DEFAULT_BASE = "https://api.teltaq.com/v1"
PALETTE = ["#2563eb", "#f97316", "#16a34a", "#9333ea", "#e11d48", "#0891b2"]
Json = Dict[str, Any]


# -- API ------------------------------------------------------------------------------------------------------


class ApiError(Exception):
    def __init__(self, status: int, error: Json):
        self.status, self.error = status, error
        super().__init__(f"HTTP {status} {error.get('code', '')}: {error.get('message', '')}"
                         + (f" ({error['fix']})" if error.get("fix") else ""))


Transport = Callable[[str, str, Optional[bytes], Dict[str, str]], "tuple[int, bytes]"]


def urllib_transport(method: str, url: str, body: Optional[bytes], headers: Dict[str, str]) -> "tuple[int, bytes]":
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 - the base URL is yours
            return resp.status, resp.read()
    except urllib.error.HTTPError as err:
        return err.code, err.read()


class Api:
    """The /v1/data endpoints: read-only, as the key's owner, in the key's workspace."""

    def __init__(self, key: str, base: str = DEFAULT_BASE, transport: Transport = urllib_transport):
        self.key, self.base, self.transport = key, base.rstrip("/"), transport

    def call(self, method: str, path: str, body: Optional[Json] = None) -> Json:
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json", "User-Agent": "teltaq-data-api-dashboard"}
        status, raw = self.transport(method, f"{self.base}/data{path}", data, headers)
        payload = json.loads(raw or b"{}")
        if status >= 400:
            raise ApiError(status, payload.get("error", {"message": raw[:300].decode("utf-8", "replace")}))
        return payload

    def datasets(self, collection: Optional[str] = None) -> List[Json]:
        return self.call("GET", "/datasets" + (f"?data_collection_id={collection}" if collection else ""))["data"]

    def metrics(self, collection: Optional[str] = None) -> List[Json]:
        return self.call("GET", "/metrics" + (f"?data_collection_id={collection}" if collection else ""))["data"]

    def dimensions(self, collection: Optional[str] = None) -> List[Json]:
        return self.call("GET", "/dimensions" + (f"?data_collection_id={collection}" if collection else ""))["data"]

    def reports(self) -> List[Json]:
        return self.call("GET", "/reports")["data"]

    def report(self, report_id: str) -> Json:
        return self.call("GET", f"/reports/{report_id}")

    def report_data(self, report_id: str, page: Optional[str] = None) -> Json:
        return self.call("POST", f"/reports/{report_id}/data", {"page": page} if page else {})

    def query(self, spec: Json) -> Json:
        return self.call("POST", "/query", {"spec": spec})


# -- numbers and tables ---------------------------------------------------------------------------------------


def fmt(value: Any, column: Optional[Json] = None) -> str:
    if value is None:
        return "-"
    kind = (column or {}).get("type")
    if isinstance(value, (int, float)):
        if kind == "percent":
            return f"{value * 100:.1f}%" if abs(value) <= 1 else f"{value:.1f}%"
        if isinstance(value, float) and not value.is_integer():
            return f"{value:,.2f}"
        return f"{int(value):,}"
    return str(value)


def text_table(columns: Sequence[Json], rows: Sequence[Json]) -> str:
    keys = [c["key"] for c in columns]
    head = [c.get("label") or c["key"] for c in columns]
    body = [[fmt(r.get(k), c) for k, c in zip(keys, columns)] for r in rows]
    widths = [max(len(h), *(len(row[i]) for row in body)) if body else len(h) for i, h in enumerate(head)]
    line = lambda cells: "  ".join(cell.ljust(w) for cell, w in zip(cells, widths))  # noqa: E731
    return "\n".join([line(head), line(["-" * w for w in widths])] + [line(r) for r in body])


# -- HTML -----------------------------------------------------------------------------------------------------


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def split_columns(columns: Sequence[Json]) -> "tuple[Optional[Json], List[Json]]":
    """The axis (period, else the first dimension) and the metric columns."""
    axis = next((c for c in columns if c["kind"] == "period"), None) or next((c for c in columns if c["kind"] == "dimension"), None)
    return axis, [c for c in columns if c["kind"] == "metric"]


def svg_line(columns: Sequence[Json], rows: Sequence[Json], width: int = 640, height: int = 220) -> str:
    axis, metrics = split_columns(columns)
    if axis is None or not rows or not metrics:
        return svg_bars(columns, rows)
    pad_l, pad_b, pad_t = 56, 28, 12
    values = [r.get(m["key"]) for r in rows for m in metrics if isinstance(r.get(m["key"]), (int, float))]
    top = max(values or [1]) or 1
    step = (width - pad_l - 12) / max(1, len(rows) - 1)
    y = lambda v: pad_t + (height - pad_t - pad_b) * (1 - (v or 0) / top)  # noqa: E731
    parts = [f'<line x1="{pad_l}" y1="{height - pad_b}" x2="{width - 8}" y2="{height - pad_b}" class="axis"/>',
             f'<text x="{pad_l - 6}" y="{pad_t + 4}" class="tick" text-anchor="end">{esc(fmt(top))}</text>',
             f'<text x="{pad_l - 6}" y="{height - pad_b}" class="tick" text-anchor="end">0</text>']
    for i, m in enumerate(metrics):
        points = " ".join(f"{pad_l + j * step:.1f},{y(r.get(m['key'])):.1f}" for j, r in enumerate(rows))
        parts.append(f'<polyline points="{points}" fill="none" stroke="{PALETTE[i % len(PALETTE)]}" stroke-width="2.5"/>')
    for j in sorted({0, len(rows) // 2, len(rows) - 1}):
        parts.append(f'<text x="{pad_l + j * step:.1f}" y="{height - 8}" class="tick" text-anchor="middle">'
                     f'{esc(rows[j].get(axis["key"]))}</text>')
    return _svg(width, height, parts, metrics)


def svg_bars(columns: Sequence[Json], rows: Sequence[Json], width: int = 640) -> str:
    axis, metrics = split_columns(columns)
    if not metrics or not rows:
        return '<p class="empty">No data for this period.</p>'
    metric = metrics[0]
    rows = rows[:20]
    top = max((r.get(metric["key"]) or 0 for r in rows), default=1) or 1
    bar_h, gap, label_w = 22, 8, 150
    height = len(rows) * (bar_h + gap) + gap
    parts = []
    for j, r in enumerate(rows):
        value = r.get(metric["key"]) or 0
        w = (width - label_w - 90) * value / top
        yy = gap + j * (bar_h + gap)
        label = r.get(axis["key"]) if axis else metric.get("label")
        parts += [f'<text x="{label_w - 8}" y="{yy + 15}" class="label" text-anchor="end">{esc(label)}</text>',
                  f'<rect x="{label_w}" y="{yy}" width="{max(w, 1):.1f}" height="{bar_h}" rx="3" fill="{PALETTE[0]}"/>',
                  f'<text x="{label_w + w + 6:.1f}" y="{yy + 15}" class="label">{esc(fmt(value, metric))}</text>']
    return _svg(width, height, parts, [metric])


def _svg(width: int, height: int, parts: List[str], metrics: Sequence[Json]) -> str:
    legend = "".join(f'<span><i style="background:{PALETTE[i % len(PALETTE)]}"></i>{esc(m.get("label") or m["key"])}</span>'
                     for i, m in enumerate(metrics))
    return (f'<svg viewBox="0 0 {width} {height}" role="img" preserveAspectRatio="xMinYMin meet">{"".join(parts)}</svg>'
            f'<div class="legend">{legend}</div>')


def html_table(columns: Sequence[Json], rows: Sequence[Json]) -> str:
    head = "".join(f"<th>{esc(c.get('label') or c['key'])}</th>" for c in columns)
    body = "".join("<tr>" + "".join(f'<td class="{"num" if c["kind"] == "metric" else ""}">{esc(fmt(r.get(c["key"]), c))}</td>'
                                    for c in columns) + "</tr>" for r in rows[:200])
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def html_kpis(columns: Sequence[Json], rows: Sequence[Json]) -> str:
    row = rows[0] if rows else {}
    return '<div class="kpis">' + "".join(
        f'<div class="kpi"><span>{esc(c.get("label") or c["key"])}</span><strong>{esc(fmt(row.get(c["key"]), c))}</strong></div>'
        for c in columns if c["kind"] == "metric") + "</div>"


def render_widget(widget: Json, data: Optional[Json]) -> str:
    """One widget's card: its title and what its type calls for."""
    title = f"<h3>{esc(widget.get('title', ''))}</h3>"
    kind = widget.get("type")
    if data is None:
        return f'<section class="card">{title}<p class="empty">No data returned.</p></section>'
    if data.get("status") == "error":
        err = data.get("error") or {}
        return f'<section class="card">{title}<p class="error">{esc(err.get("message", "This widget failed."))}</p></section>'
    if kind == "text":
        return f'<section class="card">{title}<p>{esc(data.get("value", ""))}</p></section>'
    columns, rows = data.get("query_columns") or [], data.get("rows") or []
    if not columns:
        return f'<section class="card">{title}<p class="empty">This widget type isn\'t shown outside Teltaq.</p></section>'
    if data.get("status") == "empty" or not rows:
        body = '<p class="empty">No data for this period.</p>'
    elif kind in ("metric", "kpi_row", "goal", "comparison"):
        body = html_kpis(columns, rows)
    elif kind in ("line", "area"):
        body = svg_line(columns, rows)
    elif kind in ("bar", "pie"):
        body = svg_bars(columns, rows)
    else:
        body = html_table(columns, rows)
    stale = '<p class="note">Some data is out of date.</p>' if data.get("status") == "stale" else ""
    return f'<section class="card {esc(kind)}">{title}{body}{stale}</section>'


CSS = """
body{font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;margin:0;background:#f6f7f9;color:#1d2329}
header{padding:28px 32px 8px}h1{margin:0 0 4px;font-size:24px}h2{margin:28px 32px 8px;font-size:18px}
.meta{color:#5f6b7a;font-size:13px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(380px,1fr));gap:16px;padding:0 32px}
.card{background:#fff;border-radius:12px;padding:16px 20px;box-shadow:0 1px 3px rgb(0 0 0/8%)}h3{margin:0 0 12px;font-size:15px}
svg{width:100%;height:auto}.axis{stroke:#cbd2da}.tick,.label{font-size:12px;fill:#5f6b7a}
.legend{display:flex;gap:14px;font-size:12px;color:#5f6b7a}.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px}
.kpis{display:flex;flex-wrap:wrap;gap:24px}.kpi span{display:block;color:#5f6b7a;font-size:13px}.kpi strong{font-size:26px}
table{border-collapse:collapse;width:100%;font-size:14px}th,td{padding:6px 8px;border-bottom:1px solid #eef0f3;text-align:left}
td.num{text-align:right;font-variant-numeric:tabular-nums}.empty,.note{color:#5f6b7a}.error{color:#c62828}
footer{padding:24px 32px;color:#5f6b7a;font-size:12px}
@media (prefers-color-scheme:dark){body{background:#0f1114;color:#e8eaed}.card{background:#181b20}th,td{border-color:#262a31}}
"""


def page(title: str, sections: List[str], subtitle: str = "") -> str:
    stamp = datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{esc(title)}</title><style>{CSS}</style></head><body><header><h1>{esc(title)}</h1>"
            f'<div class="meta">{esc(subtitle)} · made {stamp} from Teltaq</div></header>{"".join(sections)}'
            f"<footer>Generated with teltaq-data-api-dashboard. Numbers as Teltaq computed them at the time above.</footer></body></html>")


def report_html(report: Json, data: Json) -> str:
    spec = report.get("spec") or {}
    results = {w["id"]: w for w in data.get("widgets", [])}
    pages = spec.get("pages") or [{"id": "", "title": "", "widgets": spec.get("widgets", [])}]
    sections = []
    for p in pages:
        cards = "".join(render_widget(w, results.get(w["id"])) for w in p.get("widgets", []))
        heading = f"<h2>{esc(p['title'])}</h2>" if p.get("title") and len(pages) > 1 else ""
        sections.append(f'{heading}<div class="grid">{cards}</div>')
    return page(report.get("name", "Report"), sections, f"Report version {report.get('version')}")


def query_html(spec: Json, result: Json) -> str:
    columns, rows = result["columns"], result["rows"]
    chart = svg_line(columns, rows) if any(c["kind"] == "period" for c in columns) else svg_bars(columns, rows)
    rng = result.get("range") or {}
    warnings = "".join(f'<p class="note">{esc(w)}</p>' for w in result.get("warnings", []))
    card = (f'<div class="grid"><section class="card"><h3>{esc(", ".join(spec["metrics"]))}</h3>{chart}{warnings}</section>'
            f'<section class="card"><h3>Data</h3>{html_table(columns, rows)}</section></div>')
    return page("Query", [card], f"{rng.get('from') or 'start'} to {rng.get('to') or 'now'}")


# -- command line ---------------------------------------------------------------------------------------------


def load_dotenv(path: str = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")) -> None:
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            key, sep, value = line.strip().partition("=")
            if sep and key and not key.startswith("#") and value.strip():
                os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def build_spec(args: argparse.Namespace) -> Json:
    spec: Json = {"metrics": [m.strip() for m in args.metrics.split(",") if m.strip()],
                  "time": {"range": {"relative": args.range}, "grain": args.grain, "compare": args.compare}}
    if args.dimensions:
        spec["dimensions"] = [d.strip() for d in args.dimensions.split(",") if d.strip()]
    if args.collection:
        spec["data_collection_id"] = args.collection
    if args.sort:
        spec["sort"] = [{"key": args.sort.lstrip("-"), "direction": "asc" if not args.sort.startswith("-") else "desc"}]
    spec["limit"] = args.limit
    return spec


def write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    print(f"Wrote {path}")


def run(argv: Optional[Sequence[str]] = None, api: Optional[Api] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    lst = sub.add_parser("list", help="Datasets, metrics, dimensions and published reports")
    lst.add_argument("--collection", help="A data collection id (default: the workspace's default one)")
    q = sub.add_parser("query", help="Metrics by dimensions over a period")
    q.add_argument("--metrics", required=True, help="Comma-separated metric keys")
    q.add_argument("--dimensions", help="Comma-separated dimension keys")
    q.add_argument("--range", default="last_30_days", help="last_7_days, last_30_days, this_month, year_to_date, …")
    q.add_argument("--grain", default="none", choices=["none", "day", "week", "month", "quarter", "year"])
    q.add_argument("--compare", default="none", choices=["none", "previous_period", "previous_year"])
    q.add_argument("--sort", help="A column key; prefix with - for descending (write --sort=-revenue)")
    q.add_argument("--limit", type=int, default=1000)
    q.add_argument("--collection", help="The data collection whose metric keys you name")
    q.add_argument("--html", help="Also write a chart and table to this HTML file")
    q.add_argument("--json", action="store_true", help="Print the raw result")
    rep = sub.add_parser("report", help="A published report as a self-contained HTML file")
    rep.add_argument("report_id")
    rep.add_argument("--html", default="report.html")
    args = parser.parse_args(argv)

    if api is None:
        load_dotenv()
        key = os.environ.get("TELTAQ_API_KEY")
        if not key:
            print("Set TELTAQ_API_KEY to a key with the 'data' scope (Settings -> API keys).", file=sys.stderr)
            return 2
        api = Api(key, os.environ.get("TELTAQ_BASE_URL", DEFAULT_BASE))
    try:
        if args.command == "list":
            print("Datasets")
            for d in api.datasets(args.collection):
                print(f"  {d['name']}  ({d['freshness']}, fields: {', '.join(f['key'] for f in d['fields'])})  {d['id']}")
            print("Metrics")
            for m in api.metrics(args.collection):
                print(f"  {m['key']:<20} {m['explain']}")
            print("Dimensions")
            for d in api.dimensions(args.collection):
                print(f"  {d['key']:<20} {d['name']}")
            print("Reports (published)")
            for r in api.reports():
                print(f"  {r['name']}  v{r['version']}  {r['id']}")
        elif args.command == "query":
            spec = build_spec(args)
            result = api.query(spec)
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                print(text_table(result["columns"], result["rows"]))
                for warning in result.get("warnings", []):
                    print(f"note: {warning}", file=sys.stderr)
            if args.html:
                write(args.html, query_html(spec, result))
        else:
            report = api.report(args.report_id)
            write(args.html, report_html(report, api.report_data(args.report_id)))
    except ApiError as err:
        print(err, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(run())
