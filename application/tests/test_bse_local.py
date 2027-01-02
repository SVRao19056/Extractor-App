import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "bse_local.py"
spec = importlib.util.spec_from_file_location("bse_local", SCRIPT)
bse_local = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bse_local)


class BseLocalTests(unittest.TestCase):
    # Verifies read_env_file parses CRLF dev.env exports and ignores comments and non-BSE variables.
    def test_reads_key_file_with_windows_line_endings(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "dev.env"
            path.write_bytes(
                b"export BSE_ENV=dev\r\nexport BSE_HMAC_KEY_ID=k1\r\n# note\r\nOTHER=1\r\n"
            )
            self.assertEqual(
                {"BSE_ENV": "dev", "BSE_HMAC_KEY_ID": "k1"}, bse_local.read_env_file(path)
            )


if __name__ == "__main__":
    unittest.main()
