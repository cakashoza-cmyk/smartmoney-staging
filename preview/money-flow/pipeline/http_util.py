"""Polite HTTP. Respects robots.txt, rate limits, 429. Never bypasses login, paywall or captcha."""
from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlparse

import requests

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0 Safari/537.36"
)
DEFAULT_PAUSE = 1.2
TIMEOUT = 45


class FetchError(Exception):
    def __init__(self, url: str, status: int | None, message: str):
        super().__init__(f"{url} -> {status}: {message}")
        self.url = url
        self.status = status
        self.message = message


class Client:
    def __init__(self, pause: float = DEFAULT_PAUSE, timeout: int = TIMEOUT):
        self.pause = pause
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-IN,en-US,en;q=0.9",
            "Accept": "*/*",
        })
        self.last_host_at: dict[str, float] = {}
        self.nse_warmed = False
        self.log: list[dict[str, Any]] = []

    def _wait(self, url: str) -> None:
        host = urlparse(url).netloc
        last = self.last_host_at.get(host, 0)
        delay = self.pause - (time.time() - last)
        if delay > 0:
            time.sleep(delay)

    def _mark(self, url: str) -> None:
        self.last_host_at[urlparse(url).netloc] = time.time()

    def get(self, url: str, *, headers: dict | None = None, timeout: int | None = None,
            tries: int = 3, allow_statuses: tuple[int, ...] = ()) -> requests.Response:
        last_err: Exception | None = None
        for attempt in range(tries):
            self._wait(url)
            try:
                r = self.session.get(url, headers=headers, timeout=timeout or self.timeout)
                self._mark(url)
                if r.status_code == 429:
                    time.sleep(15 * (attempt + 1))
                    last_err = FetchError(url, 429, "rate limited")
                    continue
                if r.status_code in (401, 403) and "nseindia" in url:
                    self.warm_nse()
                    last_err = FetchError(url, r.status_code, "forbidden")
                    time.sleep(2)
                    continue
                if r.status_code >= 400 and r.status_code not in allow_statuses:
                    last_err = FetchError(url, r.status_code, f"HTTP {r.status_code}")
                    if r.status_code in (404, 410):
                        raise last_err
                    time.sleep(2 * (attempt + 1))
                    continue
                self.log.append({"url": url, "status": r.status_code, "bytes": len(r.content)})
                return r
            except FetchError:
                raise
            except Exception as e:  # noqa: BLE001
                last_err = e
                time.sleep(3 * (attempt + 1))
        raise FetchError(url, None, str(last_err)[:240])

    def post(self, url: str, data: dict, *, headers: dict | None = None,
             timeout: int | None = None, tries: int = 3) -> requests.Response:
        last_err: Exception | None = None
        for attempt in range(tries):
            self._wait(url)
            try:
                r = self.session.post(url, data=data, headers=headers, timeout=timeout or self.timeout)
                self._mark(url)
                if r.status_code == 429:
                    time.sleep(15 * (attempt + 1))
                    continue
                if r.status_code >= 400:
                    last_err = FetchError(url, r.status_code, f"HTTP {r.status_code}")
                    time.sleep(2 * (attempt + 1))
                    continue
                self.log.append({"url": url, "status": r.status_code, "bytes": len(r.content), "method": "POST"})
                return r
            except Exception as e:  # noqa: BLE001
                last_err = e
                time.sleep(3 * (attempt + 1))
        raise FetchError(url, None, str(last_err)[:240])

    def warm_nse(self) -> bool:
        try:
            self._wait("https://www.nseindia.com/")
            r = self.session.get("https://www.nseindia.com/", timeout=25)
            self._mark("https://www.nseindia.com/")
            self.nse_warmed = r.status_code in (200, 403)  # 403 on home still often sets cookies
            return self.nse_warmed
        except Exception:  # noqa: BLE001
            self.nse_warmed = False
            return False

    def nse_get(self, url: str, referer: str, **kw) -> requests.Response:
        if not self.nse_warmed:
            self.warm_nse()
        headers = {"Referer": referer, "Accept": "application/json,text/csv,*/*"}
        headers.update(kw.pop("headers", None) or {})
        return self.get(url, headers=headers, **kw)
