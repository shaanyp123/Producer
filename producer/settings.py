"""Reads and updates the private .env file. Values are never printed or logged."""

from __future__ import annotations

import os
from pathlib import Path


def load_env(path: Path) -> None:
    """Read KEY=value lines from .env into this program's settings."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def save_env_value(path: Path, key: str, value: str) -> None:
    """Set one KEY=value line in .env, keeping everything else as it is."""
    if any(ch in value for ch in "\r\n"):
        raise ValueError("Value cannot contain line breaks.")
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    for index, line in enumerate(lines):
        if line.strip().startswith(f"{key}="):
            lines[index] = f"{key}={value}"
            break
    else:
        lines.append(f"{key}={value}")
    tmp = path.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    os.environ[key] = value
