"""The dashboard against responses recorded from a real Teltaq /v1/data (tests/fixtures.json). No key, no network.

Standard library only:  python -m unittest -v
"""
import io
import json
import os
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import dashboard  # noqa: E402

with open(os.path.join(ROOT, "tests", "fixtures.json"), encoding="utf-8") as fh:
    FIX = json.load(fh)
RID = FIX["_report_id"]


def query_fixture(spec):
    for key, value in FIX.items():
        if key.startswith("POST /query "):
            recorded = json.loads(key[len("POST /query "):])["spec"]
            if recorded["metrics"] == spec["metrics"] and recorded.get("dimensions") == spec.get("dimensions") \
                    and recorded.get("time", {}).get("grain", "none") == spec.get("time", {}).get("grain", "none"):
                return value
    return None


class Fake:
    def __init__(self):
        self.calls = []

    def __call__(self, method, url, body, headers):
        self.calls.append((method, url, json.loads(body) if body else None, headers))
        path = url.split("/v1/data", 1)[1].split("?")[0]
        if method == "POST" and path == "/query":
            found = query_fixture(json.loads(body)["spec"])
            return (200, json.dumps(found).encode()) if found and "error" not in found else (
                422, json.dumps(FIX['POST /query {"spec": {"metrics": ["nope"]}}']).encode())
        value = FIX.get(f"{method} {path}")
        return (200, json.dumps(value).encode()) if value is not None else (404, b'{"error": {"code": "not_found"}}')


def run(*argv):
    fake = Fake()
    api = dashboard.Api("tq_sk_test", "https://api.example.test/v1", transport=fake)
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = dashboard.run(list(argv), api)
    return code, out.getvalue(), err.getvalue(), fake


class Commands(unittest.TestCase):
    def test_list(self):
        code, out, _, fake = run("list")
        self.assertEqual(code, 0)
        self.assertIn("Revenue = sum of revenue", out)
        self.assertIn("channel", out)
        self.assertIn("Marketing overview", out)
        self.assertEqual(fake.calls[0][3]["Authorization"], "Bearer tq_sk_test")

    def test_query_sends_a_spec_and_prints_a_table(self):
        code, out, _, fake = run("query", "--metrics", "revenue,spend,roas", "--dimensions", "channel", "--sort=-revenue")
        self.assertEqual(code, 0)
        spec = fake.calls[0][2]["spec"]
        self.assertEqual(spec["sort"], [{"key": "revenue", "direction": "desc"}])
        self.assertEqual(spec["time"]["range"], {"relative": "last_30_days"})
        self.assertRegex(out, r"Paid Search\s+220")

    def test_api_errors_explain_the_fix(self):
        code, _, err, _ = run("query", "--metrics", "nope")
        self.assertEqual(code, 1)
        self.assertIn("unknown_metric", err)
        self.assertIn("Pick one", err)


class Html(unittest.TestCase):
    def html(self, *argv):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "out.html")
            code, _, _, _ = run(*argv, "--html", path)
            self.assertEqual(code, 0)
            with open(path, encoding="utf-8") as fh:
                return fh.read()

    def test_report_renders_every_widget(self):
        text = self.html("report", RID)
        for title in ("Key figures", "Revenue by day", "Revenue by channel", "Channels", "Note", "Missing metric"):
            self.assertIn(title, text)
        self.assertIn("<polyline", text)          # the line chart
        self.assertIn("<rect", text)              # the bar chart
        self.assertIn("Revenue is recorded when an order ships.", text)
        self.assertIn('class="error"', text)      # the broken widget says why
        self.assertIn("<h2>Detail</h2>", text)

    def test_html_is_self_contained_and_holds_no_key(self):
        text = self.html("report", RID)
        self.assertNotIn("tq_sk_test", text)
        self.assertIsNone(re.search(r"<script|https?://(?!www\.w3\.org)", text))

    def test_query_html(self):
        text = self.html("query", "--metrics", "revenue", "--grain", "day", "--range", "last_7_days")
        self.assertIn("<polyline", text)
        self.assertIn("<table>", text)

    def test_text_is_escaped(self):
        card = dashboard.render_widget({"type": "text", "title": "<b>x</b>"}, {"status": "ok", "value": "<script>alert(1)</script>"})
        self.assertNotIn("<script>", card)
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", card)


class Formatting(unittest.TestCase):
    def test_fmt(self):
        self.assertEqual(dashboard.fmt(1234567), "1,234,567")
        self.assertEqual(dashboard.fmt(3.7142857), "3.71")
        self.assertEqual(dashboard.fmt(0.256, {"type": "percent"}), "25.6%")
        self.assertEqual(dashboard.fmt(None), "-")


if __name__ == "__main__":
    unittest.main()
