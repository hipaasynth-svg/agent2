import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from intelligence import SOURCES, report


class TestIntelligence(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, source, **fields):
        row = {"id": "1", "segment": "original-24x36", **fields}
        (self.root / f"{source}.json").write_text(json.dumps({
            "as_of": "2026-01-01T00:00:00Z", "rows": [row, row],
        }))

    def test_missing(self):
        for name in SOURCES:
            self.assertIsNone(report(name, None)["results"])

    def test_buyer(self):
        self.write("crm", qualified=True, converted=False, opt_out=False)
        self.write("discovery")
        self.write("email", replied=True, opt_out=True)
        self.assertEqual(report("buyer", self.root)["results"], [])
        self.write("email", replied=True, opt_out=False)
        self.assertEqual(len(report("buyer", self.root)["results"]), 1)

    def test_market_profit_and_invalidation(self):
        self.write("inventory", available=True, revenue_cents=1000, cost_cents=650, fees_cents=50)
        self.assertEqual(report("profit", self.root)["results"][0]["contribution_cents"], 300)
        for kind, expected in [("active_listing", 0), ("web_search_result", 0), ("verified_transaction", 1)]:
            self.write("market", kind=kind, currency="USD", price_cents=1000)
            self.assertEqual(report("market", self.root)["results"][0]["records"], 1)
            result = report("opportunity", self.root)["results"][0]
            self.assertEqual(result["comparable_transactions"], expected)

    def test_performance(self):
        self.write("analytics", sessions=20, orders=1)
        self.write("search_console", impressions=120, clicks=8)
        self.assertEqual(report("performance", self.root)["results"]["analytics"]["sessions"], 20)
        self.write("analytics", sessions=True, orders=1)
        self.assertIsNone(report("performance", self.root)["results"])
