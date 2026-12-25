import tempfile
import unittest
from datetime import date
from pathlib import Path

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from bse.report_naming import next_report_path


class ReportNamingTests(unittest.TestCase):
    # Verifies report naming progresses from MMM.xlsx to MMM-DD.xlsx and then MMM-DD_02.xlsx, MMM-DD_03.xlsx.
    def test_first_and_subsequent_month_names(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            first = next_report_path(directory, date(2026, 12, 19))
            self.assertEqual("Dec.xlsx", first.name)
            first.touch()
            second = next_report_path(directory, date(2026, 12, 19))
            self.assertEqual("Dec-19.xlsx", second.name)
            second.touch()
            third = next_report_path(directory, date(2026, 12, 19))
            self.assertEqual("Dec-19_02.xlsx", third.name)
            third.touch()
            fourth = next_report_path(directory, date(2026, 12, 19))
            self.assertEqual("Dec-19_03.xlsx", fourth.name)

    # Verifies a run on a later day of the same month uses MMM-DD.xlsx when MMM.xlsx already exists.
    def test_different_day_in_existing_month(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            (directory / "Dec.xlsx").touch()
            self.assertEqual("Dec-20.xlsx",
                             next_report_path(directory, date(2026, 12, 20)).name)
