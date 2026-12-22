"""Stdlib tests for planted leaks, the clean night, and the CLI."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

from leak_detector.engine import render_digest, run_reconciliation

ROOT = Path(__file__).resolve().parent.parent
LEAK = ROOT / "data" / "leak_night"
CLEAN = ROOT / "data" / "clean_night"


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "reconcile.py"), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


class LeakNightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.report = run_reconciliation(LEAK)
        cls.by_check = {}
        for item in cls.report["exceptions"]:
            cls.by_check.setdefault(item["check"], []).append(item)

    def test_planted_ingredient_gaps_are_flagged(self) -> None:
        flagged = {
            item["evidence"]["ingredient"] for item in self.by_check["ingredient_recipe"]
        }
        self.assertIn("paneer", flagged)
        self.assertIn("chicken", flagged)
        self.assertIn("butter", flagged)
        self.assertNotIn("cooking_oil", flagged)
        paneer = next(
            item
            for item in self.by_check["ingredient_recipe"]
            if item["evidence"]["ingredient"] == "paneer"
        )
        self.assertGreater(paneer["evidence"]["estimated_unbilled_plates"], 5)
        self.assertGreater(paneer["estimated_gap_inr"], 0)

    def test_unexplained_parcel_containers_are_flagged(self) -> None:
        parcel = self.by_check["parcel_containers"][0]
        self.assertEqual(parcel["evidence"]["unexplained_containers"], 12)
        self.assertEqual(parcel["evidence"]["billed_parcel_orders"], 16)
        self.assertEqual(parcel["evidence"]["billed_delivery_app_orders"], 28)

    def test_late_night_captain_outlier_is_flagged(self) -> None:
        captains = self.by_check["covers_captain"]
        self.assertEqual(len(captains), 1)
        outlier = captains[0]["evidence"]
        self.assertEqual(outlier["captain"], "Ramesh")
        self.assertEqual(outlier["shift"], "late_night")
        self.assertEqual(outlier["unbilled_covers"], 16)
        self.assertGreater(outlier["cash_share"], 0.85)
        self.assertLess(outlier["bill_per_cover_inr"], 200)

    def test_unapproved_kot_deletion_is_flagged(self) -> None:
        deletions = self.by_check["kot_deletion"]
        self.assertEqual(len(deletions), 1)
        self.assertEqual(deletions[0]["evidence"]["kot_id"], "K5842")
        self.assertEqual(deletions[0]["evidence"]["approved_by"], "")

    def test_cash_shortfall_is_flagged(self) -> None:
        cash = self.by_check["cash_close"][0]
        self.assertEqual(cash["evidence"]["shortfall_inr"], 1850)
        self.assertEqual(
            cash["evidence"]["expected_cash_inr"] - cash["evidence"]["declared_cash_inr"],
            1850,
        )


class CleanNightTests(unittest.TestCase):
    def test_clean_night_has_zero_exceptions(self) -> None:
        report = run_reconciliation(CLEAN)
        self.assertTrue(report["all_clear"])
        self.assertEqual(report["exceptions"], [])
        self.assertEqual(report["exception_count"], 0)


class CliTests(unittest.TestCase):
    def test_leak_night_text_exit_code(self) -> None:
        result = run_cli("--data", "data/leak_night")
        self.assertEqual(result.returncode, 1)
        self.assertIn("NIGHTLY OWNER EXCEPTION DIGEST", result.stdout)
        self.assertIn("Ramesh is an outlier", result.stdout)
        self.assertIn("K5842", result.stdout)

    def test_clean_night_text_exit_code(self) -> None:
        result = run_cli("--data", "data/clean_night")
        self.assertEqual(result.returncode, 0)
        self.assertIn("All checks are green", result.stdout)

    def test_json_format(self) -> None:
        result = run_cli("--data", "data/leak_night", "--format", "json")
        self.assertEqual(result.returncode, 1)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["restaurant_name"], "Saffron Leaf Kitchen")
        self.assertGreaterEqual(payload["exception_count"], 6)
        checks = {item["check"] for item in payload["exceptions"]}
        self.assertEqual(
            checks,
            {
                "ingredient_recipe",
                "parcel_containers",
                "covers_captain",
                "kot_deletion",
                "cash_close",
            },
        )

    def test_markdown_format(self) -> None:
        result = run_cli("--data", "data/clean_night", "--format", "markdown")
        self.assertEqual(result.returncode, 0)
        self.assertIn("# Nightly Owner Exception Digest", result.stdout)
        self.assertIn("All checks are green", result.stdout)

    def test_module_entrypoint(self) -> None:
        result = subprocess.run(
            [sys.executable, "-m", "leak_detector", "--data", "data/clean_night"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0)

    def test_missing_folder_exit_code(self) -> None:
        result = run_cli("--data", "data/does_not_exist")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Could not reconcile", result.stderr)

    def test_render_digest_formats(self) -> None:
        report = run_reconciliation(LEAK)
        text = render_digest(report, "text")
        markdown = render_digest(report, "markdown")
        payload = json.loads(render_digest(report, "json"))
        self.assertIn("Review exceptions, not ledgers.", text)
        self.assertTrue(markdown.startswith("# Nightly Owner Exception Digest"))
        self.assertEqual(payload["exception_count"], report["exception_count"])


if __name__ == "__main__":
    unittest.main()
