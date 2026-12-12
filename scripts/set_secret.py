"""Save an API key into the git-ignored .env at the repo root, typed without echo.

    src/reelpilot/.venv/bin/python scripts/set_secret.py ANTHROPIC_API_KEY
"""
from __future__ import annotations

import getpass
import re
import sys
from pathlib import Path

ENV = Path(__file__).resolve().parents[1] / ".env"
ALLOWED = {"ANTHROPIC_API_KEY", "YOUTUBE_API_KEY", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET",
           "INSTAGRAM_APP_ID", "INSTAGRAM_APP_SECRET", "INSTAGRAM_CONFIG_ID", "TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET",
           "PADDLE_WEBHOOK_SECRET", "PADDLE_CLIENT_TOKEN", "PADDLE_PRICE_CREATOR", "PADDLE_PRICE_PRO", "SECRET_KEY", "PEXELS_API_KEY", "PIXABAY_API_KEY", "DATABASE_URL"}


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in ALLOWED:
        print("Использование: set_secret.py " + "|".join(sorted(ALLOWED)))
        return 2
    name = sys.argv[1]
    value = getpass.getpass(f"Вставьте {name} (символы не отображаются) и нажмите Enter: ").strip()
    if not value or re.search(r"\s", value):
        print("Пустое значение или пробелы внутри — ничего не сохранено.")
        return 1
    lines = [l for l in (ENV.read_text().splitlines() if ENV.exists() else [])
             if not l.strip().startswith(name + "=")]
    lines.append(f"{name}={value}")
    ENV.write_text("\n".join(lines) + "\n")
    ENV.chmod(0o600)
    print(f"Сохранено в {ENV} (файл в .gitignore, доступ только у вас).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
