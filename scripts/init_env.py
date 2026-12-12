"""Create or complete .env from .env.example, giving every empty value a random secret."""

import base64
import secrets
import stat
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Airflow wants a URL-safe key, OpenMetadata a standard base64 one.
KEY_ENCODERS = {
    "AIRFLOW_FERNET_KEY": base64.urlsafe_b64encode,
    "OPENMETADATA_FERNET_KEY": base64.b64encode,
}
COMPLEX_PASSWORDS = {"OPENMETADATA_ADMIN_PASSWORD"}


def generate(name: str) -> str:
    if name in COMPLEX_PASSWORDS:
        # OpenMetadata insists on upper and lower case, a digit and a special character.
        return secrets.token_urlsafe(18) + "aA1!"
    if name in KEY_ENCODERS:
        return KEY_ENCODERS[name](secrets.token_bytes(32)).decode()
    return secrets.token_hex(24)


def setting(line: str) -> str | None:
    name, separator, _ = line.partition("=")
    return name if separator and name.isupper() and name.replace("_", "").isalnum() else None


def render(template: str, existing: str = "") -> str:
    """Return what to write: the whole file, or only the settings `existing` lacks."""
    known = {setting(line) for line in existing.splitlines()}
    lines = []
    for line in template.splitlines():
        name = setting(line)
        if existing and (name is None or name in known):
            continue
        if name and line.endswith("="):
            line = f"{name}={generate(name)}"
        lines.append(line)
    return "\n".join(lines) + "\n" if lines else ""


def main() -> None:
    target = ROOT / ".env"
    template = (ROOT / ".env.example").read_text()
    existing = target.read_text() if target.exists() else ""
    addition = render(template, existing)
    if not addition:
        return
    with target.open("a", newline="\n") as file:
        file.write(addition)
    target.chmod(stat.S_IRUSR | stat.S_IWUSR)
    names = [setting(line) for line in addition.splitlines() if setting(line)]
    print(f"{'Updated' if existing else 'Created'} .env: {', '.join(names)}")


if __name__ == "__main__":
    main()
