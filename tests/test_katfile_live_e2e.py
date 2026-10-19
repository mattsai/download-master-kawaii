"""Opt-in, resolver-only checks against the Katfile URLs reported by a user.

Run manually with ``KATFILE_LIVE_E2E=1 python -m unittest
tests.test_katfile_live_e2e -v``.  These checks intentionally stop after Katfile
issues a one-shot URL: downloading a payload can be large and consumes that URL.
Set ``KATFILE_LIVE_E2E_DOWNLOAD=1`` only when a follow-up transfer probe is wanted.
"""

from __future__ import annotations

import os
import unittest
from contextlib import closing
from unittest.mock import patch
from urllib.request import ProxyHandler, Request, build_opener

from src.host_resolvers import KatfileAccessError, PROXY_KEY, resolve_link


LIVE_URLS = {
    "lunch012_1080p": "https://katfile.online/orvlt16k156l/[yrfunt9s]lunch012_1080p.mp4",
    "small_daoshe": "https://katfile.online/6lruljso7t0l/[znejsm56]small_daoshe.zip",
    "15246844": "https://katfile.online/sv5r6mo40tb0/[xiceikjs]15246844.mp4",
}


def _outcome(error: KatfileAccessError) -> str:
    """Map a host response to the stable live-suite outcome vocabulary."""
    message = str(error).lower()
    if error.retry_after is not None or "free-download wait" in message:
        return "rate-limited"
    if "turnstile" in message or "captcha" in message:
        return "captcha-blocked"
    return "link-unavailable"


def _report(name: str, outcome: str, detail: str = "") -> None:
    # Kept deliberately machine-readable for CI logs without a test-report plugin.
    suffix = f" detail={detail!r}" if detail else ""
    print(f"KATFILE_E2E_OUTCOME name={name} outcome={outcome}{suffix}")


@unittest.skipUnless(
    os.environ.get("KATFILE_LIVE_E2E") == "1",
    "Set KATFILE_LIVE_E2E=1 to run live Katfile E2E checks.",
)
class KatfileLiveE2ETests(unittest.TestCase):
    """Live checks never use configured debrid credentials or download by default."""

    def _resolve(self, name: str) -> None:
        url = LIVE_URLS[name]
        # Exercise resolve_link (the application-facing resolver) while forcing the
        # host's free path: a test must not spend a contributor's debrid allowance.
        with patch("src.host_resolvers.debrid_tokens", return_value={}):
            try:
                links = resolve_link(url, debrid=True)
            except KatfileAccessError as error:
                outcome = _outcome(error)
                _report(name, outcome, str(error))
                self.skipTest(f"Katfile live E2E outcome: {outcome}: {error}")

        if not links:
            _report(name, "link-unavailable", "resolver returned no one-shot URL")
            self.skipTest("Katfile live E2E outcome: link-unavailable: resolver returned no URL")

        media_url, headers = links[0]
        self.assertTrue(media_url.startswith(("http://", "https://")))
        self.assertIn("/d/", media_url)
        self.assertIn("Referer", headers)
        _report(name, "passed", "one-shot URL resolved")

        if os.environ.get("KATFILE_LIVE_E2E_DOWNLOAD") == "1":
            self._read_small_prefix(media_url, headers)

    def _read_small_prefix(self, media_url: str, headers: dict[str, str]) -> None:
        """Optional 1 KiB transfer probe; never saves a user payload to disk."""
        proxy = headers.get(PROXY_KEY)
        safe_headers = {key: value for key, value in headers.items() if key != PROXY_KEY}
        safe_headers["Range"] = "bytes=0-1023"
        opener = build_opener(ProxyHandler({"http": proxy, "https": proxy}) if proxy else {})
        with closing(opener.open(Request(media_url, headers=safe_headers), timeout=60)) as response:
            prefix = response.read(1024)
        self.assertTrue(prefix, "Katfile one-shot URL returned an empty transfer prefix")

    def test_lunch012_1080p(self) -> None:
        self._resolve("lunch012_1080p")

    def test_small_daoshe(self) -> None:
        self._resolve("small_daoshe")

    def test_15246844(self) -> None:
        self._resolve("15246844")


class KatfileLiveOutcomeTests(unittest.TestCase):
    """Keep the live outcome taxonomy stable without requiring network access."""

    def test_outcome_classification(self) -> None:
        self.assertEqual(_outcome(KatfileAccessError("Katfile free-download wait: 1 hour", retry_after=3600)), "rate-limited")
        self.assertEqual(_outcome(KatfileAccessError("Katfile requires a Turnstile CAPTCHA")), "captcha-blocked")
        self.assertEqual(_outcome(KatfileAccessError("Katfile free download unavailable: file gone")), "link-unavailable")
