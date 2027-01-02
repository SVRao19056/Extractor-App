"""Browser tests (Selenium) for the temporary loopback identity page. Synthetic users only.

Skipped when Selenium or a browser is not available. Set SELENIUM_HEADED=1 to watch the browser.
"""

import os
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from bse import identity_devserver  # noqa: E402
from bse.identity.crypto import totp_code  # noqa: E402

try:
    from selenium import webdriver
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
except ImportError:
    webdriver = None


def open_browser():
    """Chrome first, then Edge. SELENIUM_CHROME_BINARY / SELENIUM_CHROMEDRIVER override the automatic lookup."""
    errors = []
    for name in ("Chrome", "Edge"):
        options = getattr(webdriver, f"{name}Options")()
        if not os.environ.get("SELENIUM_HEADED"):
            options.add_argument("--headless=new")
        extra = {}
        if name == "Chrome" and os.environ.get("SELENIUM_CHROME_BINARY"):
            options.binary_location = os.environ["SELENIUM_CHROME_BINARY"]
            options.add_argument("--no-sandbox")
        if name == "Chrome" and os.environ.get("SELENIUM_CHROMEDRIVER"):
            extra["service"] = webdriver.ChromeService(os.environ["SELENIUM_CHROMEDRIVER"])
        try:
            return getattr(webdriver, name)(options=options, **extra)
        except Exception as exc:  # noqa: BLE001 - any start-up failure means "try the next one"
            errors.append(f"{name}: {type(exc).__name__}")
    raise unittest.SkipTest("no browser could be started: " + ", ".join(errors))


@unittest.skipIf(webdriver is None, "selenium is not installed")
class IdentityUiTests(unittest.TestCase):
    PASSWORD = "Synthetic-Passw0rd!"

    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), identity_devserver.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)
        cls.browser = open_browser()
        cls.addClassCleanup(cls.browser.quit)
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    def fill(self, **fields):
        for name, value in fields.items():
            self.browser.find_element(By.NAME, name).send_keys(value)

    def submit(self, expected: str):
        self.browser.find_element(By.CSS_SELECTOR, "button[type=submit]").click()
        WebDriverWait(self.browser, 10).until(lambda b: expected in b.page_source)

    def register(self, email: str) -> str:
        self.browser.get(self.url + "/")
        self.fill(email=email, phone="+351910000000", password=self.PASSWORD)
        self.submit("Registration succeeded.")
        secret = self.browser.find_element(By.TAG_NAME, "pre").text
        self.submit("Profile confirmation succeeded.")
        return secret

    # Verifies end-to-end browser registration, profile confirmation and TOTP sign-in succeed in the dev UI.
    def test_register_confirm_and_sign_in(self):
        secret = self.register("first@example.test")
        self.browser.get(self.url + "/signin")
        self.fill(email="first@example.test", password=self.PASSWORD, code=totp_code(secret))
        self.submit("Sign-in succeeded.")

    # Verifies sign-in with an incorrect password is rejected in the dev UI and prompts to retry.
    def test_wrong_password_is_rejected(self):
        secret = self.register("second@example.test")
        self.browser.get(self.url + "/signin")
        self.fill(email="second@example.test", password="Wrong-Passw0rd!!", code=totp_code(secret))
        self.submit("Try sign-in again")
        self.assertNotIn("Sign-in succeeded.", self.browser.page_source)


if __name__ == "__main__":
    unittest.main()
