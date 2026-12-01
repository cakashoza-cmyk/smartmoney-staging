"""Polite HTTP helper. Respects 429, never bypasses login, paywall or captcha."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests

USER_AGENT = (
    "LendingRadarBot/0.1 "
    "(+https://cakashoza-cmyk.github.io/smartmoney-staging/preview/lending-radar-v2/; "
    "research; rate-limited; respects robots.txt)"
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
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en-IN,en;q=0.9"})
        self.last_host_at: dict[str, float] = {}
        self.log: list[dict[str, Any]] = []

    def _wait(self, url: str) -> None:
        host = urlparse(url).netloc
        last = self.last_host_at.get(host, 0)
        delay = self.pause - (time.time() - last)
        if delay > 0:
            time.sleep(delay)

    def get(
        self,
        url: str,
        *,
        headers: dict | None = None,
        timeout: int | None = None,
        tries: int = 4,
        allow_404: bool = False,
    ) -> requests.Response:
        self._wait(url)
        last_err: Exception | None = None
        for attempt in range(tries):
            try:
                r = self.session.get(url, headers=headers, timeout=timeout or self.timeout)
                self.last_host_at[urlparse(url).netloc] = time.time()
                if r.status_code == 429:
                    wait = int(r.headers.get("Retry-After") or (5 * (attempt + 1)))
                    wait = min(max(wait, 5), 60)
                    time.sleep(wait)
                    last_err = FetchError(url, 429, "rate limited")
                    continue
                if r.status_code in (403, 401):
                    raise FetchError(url, r.status_code, "blocked or login required (not bypassed)")
                if r.status_code == 404 and not allow_404:
                    raise FetchError(url, 404, "not found")
                if r.status_code >= 400:
                    raise FetchError(url, r.status_code, r.reason or "http error")
                # captcha / challenge pages
                ctype = (r.headers.get("content-type") or "").lower()
                text_head = r.text[:2000].lower() if "html" in ctype else ""
                if any(s in text_head for s in ("hcaptcha", "cf-challenge", "g-recaptcha-response", "attention required | cloudflare")):
                    raise FetchError(url, r.status_code, "captcha or bot-challenge page (not bypassed)")
                self.log.append({"url": url, "status": r.status_code, "bytes": len(r.content)})
                return r
            except FetchError:
                raise
            except requests.RequestException as e:
                last_err = e
                time.sleep(3 * (attempt + 1))
        raise FetchError(url, None, str(last_err) if last_err else "failed")

    def get_json(self, url: str, **kw) -> Any:
        r = self.get(url, **kw)
        return r.json()

    def get_text(self, url: str, **kw) -> str:
        return self.get(url, **kw).text


def save_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def load_json(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))
