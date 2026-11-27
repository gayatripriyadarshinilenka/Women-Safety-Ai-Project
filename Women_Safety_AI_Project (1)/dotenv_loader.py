from __future__ import annotations

from pathlib import Path
import os


def _strip_quotes(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and ((value[0] == value[-1] == '"') or (value[0] == value[-1] == "'")):
        return value[1:-1]
    return value


def load_dotenv(path: str | os.PathLike[str] = ".env", *, override: bool = False) -> bool:
    """
    Minimal `.env` loader with no external dependencies.

    - Supports KEY=VALUE lines
    - Ignores blank lines and comments starting with '#'
    - When override=False (default), existing environment variables win
    """
    env_path = Path(path)
    if not env_path.exists() or not env_path.is_file():
        return False

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        value = _strip_quotes(value)
        if override:
            os.environ[key] = value
        else:
            os.environ.setdefault(key, value)
    return True

