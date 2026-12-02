# Teltaq data API dashboard

[![CI](https://github.com/teltaq/teltaq-data-api-dashboard/actions/workflows/ci.yml/badge.svg)](https://github.com/teltaq/teltaq-data-api-dashboard/actions/workflows/ci.yml)

Read [Teltaq Data Intelligence](https://teltaq.com/docs/data) from your own code: list a workspace's
datasets, metrics and reports, run a query, and turn a published report into **one self-contained
HTML file** that you can email, publish as a static page, or open offline.

```bash
python dashboard.py list
python dashboard.py query --metrics revenue,spend,roas --dimensions channel --range last_30_days --sort=-revenue
python dashboard.py query --metrics revenue --grain week --range last_90_days --html revenue.html
python dashboard.py report 3e9b542a-… --html report.html
```

```text
Channel      Revenue  Spend  ROAS
-----------  -------  -----  ----
Paid Search  220      60     3.67
Organic      30       -      -
Email        10       10     1
```

One Python file, standard library only. The numbers are Teltaq's: each metric is computed by the
workspace's own definitions (the same as in reports and chats), so a script, a report and an agent
never disagree about what "revenue" means.

## What you need

- A Teltaq account on the **Pro** or **Team** plan, with data in Data Intelligence (a dataset and some
  metrics, or a ready-made data package from the Marketplace).
- An API key with the **`data`** scope: **Settings → API keys** (personal workspace) or **Team settings →
  API keys**. The key reads exactly what its owner may read, in its workspace, and nothing else: the
  data API is read-only.
- Python 3.10 or later.

## Run it

```bash
git clone https://github.com/teltaq/teltaq-data-api-dashboard
cd teltaq-data-api-dashboard
cp .env.example .env              # then put your key in .env
python dashboard.py list
```

| Command | Endpoint |
|---|---|
| `list [--collection ID]` | `GET /v1/data/datasets`, `/metrics`, `/dimensions`, `/reports` |
| `query --metrics … [--dimensions …] [--range …] [--grain …] [--compare …] [--sort=…] [--html FILE]` | `POST /v1/data/query` |
| `report ID [--html FILE]` | `GET /v1/data/reports/{id}` (its pages and widgets), `POST /v1/data/reports/{id}/data` (their numbers) |

- `--range`: `last_7_days`, `last_30_days`, `last_90_days`, `this_month`, `last_month`, `this_quarter`,
  `year_to_date`, `all_time` and more.
- `--grain`: `day`, `week`, `month`, `quarter` or `year` gives a time series (a line chart in HTML).
- `--compare previous_period` or `previous_year` adds the earlier period's values.
- `--collection`: metric keys belong to a **data collection**; without it, the workspace's default one.

## The query, in full

A query names **metrics** (never SQL), optional **dimensions** to group by, filters and a period:

```json
POST /v1/data/query
{"spec": {
  "metrics": ["revenue", "spend", "roas"],
  "dimensions": ["channel"],
  "filters": [{"field": "channel", "op": "in", "values": ["Paid Search", "Email"]}],
  "time": {"range": {"relative": "last_30_days"}, "grain": "week", "compare": "previous_period"},
  "sort": [{"key": "revenue", "direction": "desc"}],
  "limit": 100
}}
```

The answer has `columns` (each with `kind`: `period`, `dimension` or `metric`, a label and a type), `rows` (one
object per row, keyed by column), the `range` it covered, and `warnings`. A mistake comes back as an error with a
`code`, a `message` and a `fix` that says what to change, for example `unknown_metric` and the metrics there are.

## Report HTML

`report` draws every page and widget of a published report: figures for metric and KPI widgets, line charts for
time series, bar charts for breakdowns (pie charts are drawn as bars), tables and text. Widgets that read a suite's
app outcomes only exist inside Teltaq and are marked as such. The file has no scripts and no external links (charts
are inline SVG), and never contains your key.

To keep a page up to date, run it on a schedule: [`.github/workflows/report.yml`](.github/workflows/report.yml)
builds a report every Monday on GitHub Actions once you add the `TELTAQ_API_KEY` secret and the `TELTAQ_REPORT_ID`
variable (and uncomment the schedule). For alerts and scheduled e-mails, Teltaq's own monitors and scheduled
reports do it without any code.

## Tests

```bash
python -m unittest -v
```

The tests run against [`tests/fixtures.json`](tests/fixtures.json): responses recorded from a real Teltaq
`/v1/data` with a small marketing dataset (revenue and ad spend by channel).

## Learn more

- [Data Intelligence](https://teltaq.com/docs/data) and the [API](https://teltaq.com/docs/api)
- Send monitor and report results to your systems: [teltaq-webhook-receiver](https://github.com/teltaq/teltaq-webhook-receiver)
- More samples: [github.com/teltaq](https://github.com/teltaq)

## Licence

MIT. See [LICENSE](LICENSE).
