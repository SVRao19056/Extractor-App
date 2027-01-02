import unittest

from bse.privacy.hasher import PiiHasher
from bse.privacy.rules import builtin_rules
from bse.privacy.scanner import PiiScanner


class RedactionTokenTests(unittest.TestCase):
    def setUp(self):
        self.scanner = PiiScanner(builtin_rules(), PiiHasher(b"k" * 32, "k1", 12), "redact", 3)

    # Flaw F-007: a token whose hex is all digits looks like a long number but must not be masked again.
    def test_existing_token_is_left_alone(self):
        text = "TRF [PII:PHONE:912345678901] SHOP"
        self.assertEqual(text, self.scanner.scan(text, force_redact=True).text)

    # Scanning a scanned description gives the same text, so stored and new descriptions keep matching.
    def test_scanning_twice_changes_nothing(self):
        once = self.scanner.scan("PAY 123456789012 NOW", force_redact=True).text
        self.assertNotIn("123456789012", once)
        self.assertEqual(once, self.scanner.scan(once, force_redact=True).text)

    # A number next to a token, or in brackets that are not a real token, is still masked.
    def test_real_numbers_are_still_masked(self):
        for text in ("[PII:PHONE:912345678901] 123456789012", "[PII:PHONE:123456789012345]"):
            self.assertNotIn(
                " 123456789012" if " " in text else "123456789012345",
                self.scanner.scan(text, force_redact=True).text,
            )


if __name__ == "__main__":
    unittest.main()
