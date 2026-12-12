"""Create .env from .env.example, filling every empty value with a random secret."""

import base64
import secrets
import stat
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FERNET_KEY = "AIRFLOW_FERNET_KEY"


def generate(name: str) -> str:
    if name == FERNET_KEY:
        return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    return secrets.token_hex(24)


def render(template: str) -> str:
    lines = []
    for line in template.splitlines():
        name, separator, value = line.partition("=")
        if separator and not value and name.isupper():
            line = f"{name}={generate(name)}"
        lines.append(line)
    return "\n".join(lines) + "\n"


def main() -> None:
    target = ROOT / ".env"
    if target.exists():
        return
    target.write_text(render((ROOT / ".env.example").read_text()), newline="\n")
    target.chmod(stat.S_IRUSR | stat.S_IWUSR)
    print("Created .env with generated secrets.")


if __name__ == "__main__":
    main()
