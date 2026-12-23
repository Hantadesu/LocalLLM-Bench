"""Report output should contain only measured numbers and fixed labels."""

import unittest
from html.parser import HTMLParser

from llmbench.report import render


def sample(ttft=100, elapsed=1000, tokens=10, rate=10):
    return dict(ttft_ms=ttft, elapsed_ms=elapsed, completion_tokens=tokens, tokens_per_second=rate)


def report(*groups):
    return {
        "demo": True,
        "version": "0.1.0",
        "max_tokens": 128,
        "warmups": 1,
        "series": [{"label": "untrusted", "runs": rows} for rows in groups],
    }


class ReportTests(unittest.TestCase):
    def test_numeric_fields_only(self):
        marker = '<img src="https://invalid.example/untrusted">'
        data = report([dict(sample(), prompt=marker, ttft_ms=marker, elapsed_ms=float("nan"))])
        data.update(version=marker, max_tokens=marker, warmups=True, hostname=marker)
        html = render(data)
        HTMLParser().feed(html)
        for text in ("untrusted", "invalid.example", "nan", "<script", "url(", "True"):
            self.assertNotIn(text, html)
        self.assertIn("default-src 'none'", html)
        self.assertIn("Synthetic demo", html)
        self.assertNotIn("B vs A", html)

    def test_medians_and_comparison(self):
        data = report([sample(100), sample(400), sample(120)], [sample(60, 800, 10, 12.5)])
        data["demo"] = False
        html = render(data)
        self.assertIn("120.00", html)
        self.assertIn("-50.0%", html)
        self.assertIn("+25.0%", html)
        self.assertIn("B · 01", html)
        self.assertNotIn("Synthetic demo", html)

    def test_missing_values(self):
        data = report([sample(0), sample(0, 1000, None, None)], [sample()])
        html = render(data)
        self.assertIn("N/A", html)
        self.assertIn("B vs A</th><td>N/A</td>", html)
        self.assertIn("<td>N/A</td><td>N/A</td></tr>", html)
        self.assertIn("including TTFT", html)


if __name__ == "__main__":
    unittest.main()
