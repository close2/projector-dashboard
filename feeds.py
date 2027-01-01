"""Background downloads: keeps the last good answer, so that a short outage does not blank the display."""

import email.utils
import gzip
import random
import sys
import threading
import time
import urllib.error
import urllib.request

MAX_BYTES = 8 * 1024 * 1024


class Feed:
    """Downloads `url` every `interval` seconds, later if the server's Expires header says so."""

    def __init__(self, name, url, parse, interval, user_agent, jitter=0):
        self.name, self.url, self.parse = name, url, parse
        self.interval, self.jitter, self.user_agent = interval, jitter, user_agent
        self.data = None
        self.updated = 0.0  # last time the data was known to be current
        self._last_modified = None

    def start(self):
        threading.Thread(target=self._run, name=self.name, daemon=True).start()

    def _run(self):
        while True:
            time.sleep(self.poll())

    def poll(self):
        """One download. Returns the seconds to wait before the next one."""
        headers = {"User-Agent": self.user_agent, "Accept-Encoding": "gzip"}
        if self._last_modified and self.data is not None:
            headers["If-Modified-Since"] = self._last_modified
        try:
            try:
                with urllib.request.urlopen(urllib.request.Request(self.url, headers=headers), timeout=20) as res:
                    body, answer = res.read(MAX_BYTES), res.headers
                if answer.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
                self.data = self.parse(body)
                self._last_modified = answer.get("Last-Modified")
            except urllib.error.HTTPError as err:
                answer = err.headers
                err.close()
                if err.code != 304:
                    raise
            self.updated = time.time()
        except Exception as err:  # noqa: BLE001 - whatever is wrong, keep the old data and try again
            print(f"{self.name}: {type(err).__name__}: {err}", file=sys.stderr, flush=True)
            refused = isinstance(err, urllib.error.HTTPError) and err.code in (403, 429)
            return 3600 if refused else min(self.interval, 300)
        wait = self.interval
        expires = email.utils.parsedate_to_datetime(answer["Expires"]).timestamp() if self._has_date(answer) else 0
        return max(wait, min(expires - time.time(), 6 * 3600)) + random.uniform(0, self.jitter)

    @staticmethod
    def _has_date(answer):
        try:
            return email.utils.parsedate_to_datetime(answer.get("Expires") or "") is not None
        except (TypeError, ValueError):
            return False
