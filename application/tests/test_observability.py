import io
import logging
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from bse import logs


class LoggingTests(unittest.TestCase):
    # Verifies structured logging keeps allow-listed fields, counts dropped fields and omits secret values.
    def test_configure_log_filters_unknown_fields(self):
        stderr = io.StringIO()
        with patch("sys.stderr", stderr):
            logs.configure("WARNING")
            logs.log("warning", "TEST_EVENT", run_id="run-1", secret="drop-me")

        output = stderr.getvalue()
        self.assertIn('"event": "TEST_EVENT"', output)
        self.assertIn('"run_id": "run-1"', output)
        self.assertIn('"dropped_fields": 1', output)
        self.assertNotIn("drop-me", output)

    def tearDown(self):
        logs._logger.handlers.clear()
        logs._logger.propagate = False


if __name__ == "__main__":
    unittest.main()
