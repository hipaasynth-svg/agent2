import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from research_ledger import provision, reconcile, reserve


class TestLedger(TestCase):
    def test_concurrent_ceiling(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "ledger"
            with self.assertRaises(sqlite3.OperationalError):
                reserve(path, "missing", "search", 10)
            provision(path)

            def attempt(i):
                try:
                    return reserve(path, str(i), "model", 1_000_000)
                except PermissionError:
                    return None

            with ThreadPoolExecutor(12) as pool:
                results = list(pool.map(attempt, range(40)))
            accepted = [i for i, r in enumerate(results) if r]
            self.assertEqual(len(accepted), 20)
            self.assertEqual(max(r["warnings_usd"] for r in results if r), [10, 15, 18])
            key = str(accepted[0])
            with self.assertRaises(ValueError):
                reconcile(path, key, None)
            self.assertIsNone(attempt(50))
            for _ in range(2):
                self.assertEqual(reconcile(path, key, 1)["remaining_microusd"], 999999)
            with self.assertRaises(ValueError):
                reconcile(path, key, 0)
            with self.assertRaises(sqlite3.IntegrityError):
                reserve(path, key, "model", 1)
