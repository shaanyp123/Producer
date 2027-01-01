"""Plain web requests to the few outside services Producer talks to. Run off the main loop; answers are JSON.

Kept tiny and in one place so every outside call has a timeout, a size limit, and
can be swapped for a stand-in in tests. Errors never include the request's body or
headers, because those carry sign-in tokens.
"""

from __future__ import annotations

import asyncio
import base64
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

MAX_ANSWER = 2_000_000


class WebError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def _call(method: str, url: str, form: dict[str, Any] | None, body: dict[str, Any] | None,
          headers: dict[str, str], basic: tuple[str, str] | None) -> tuple[int, Any]:
    data = None
    headers = {"Accept": "application/json", "User-Agent": "Producer", **headers}
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if basic:
        headers["Authorization"] = "Basic " + base64.b64encode(f"{basic[0]}:{basic[1]}".encode()).decode()
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=15) as answer:
            status, raw = answer.status, answer.read(MAX_ANSWER)
    except urllib.error.HTTPError as err:
        status, raw = err.code, err.read(MAX_ANSWER)
    except (urllib.error.URLError, OSError, ValueError) as err:
        raise WebError(0, "Couldn't reach the service. Check your internet.") from err
    try:
        parsed = json.loads(raw.decode("utf-8", "replace")) if raw.strip() else {}
    except ValueError:
        parsed = {}
    return status, parsed


async def call(method: str, url: str, *, form: dict[str, Any] | None = None, body: dict[str, Any] | None = None,
               headers: dict[str, str] | None = None, basic: tuple[str, str] | None = None) -> tuple[int, Any]:
    """Make one request. Returns (status code, the JSON answer or {})."""
    return await asyncio.to_thread(_call, method, url, form, body, headers or {}, basic)
