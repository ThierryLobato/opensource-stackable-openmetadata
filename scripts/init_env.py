"""Create or complete .env from .env.example, giving every empty value a random secret."""

import base64
import secrets
import stat
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Airflow wants a URL-safe key, OpenMetadata a standard base64 one.
KEY_ENCODERS = {
    "AIRFLOW_FERNET_KEY": base64.urlsafe_b64encode,
    "OPENMETADATA_FERNET_KEY": base64.b64encode,
}


SIGNING_KEY = "OPENMETADATA_SIGNING_KEY"


def signing_key() -> str:
    """A key pair of this installation's own: private and public, base64 of DER, with a dot.

    ssh-keygen comes with git on every system this runs on; Python has nothing for RSA.
    """
    with tempfile.TemporaryDirectory() as directory:
        file = str(Path(directory) / "key")
        make = ["ssh-keygen", "-q", "-t", "rsa", "-b", "2048", "-m", "PKCS8", "-N", "", "-f", file]
        subprocess.run(make, check=True)
        private = Path(file).read_text()
        show = ["ssh-keygen", "-e", "-m", "PKCS8", "-f", file]
        public = subprocess.run(show, check=True, capture_output=True, text=True).stdout
    return ".".join("".join(pem.strip().splitlines()[1:-1]) for pem in (private, public))


def generate(name: str) -> str:
    if name == SIGNING_KEY:
        return signing_key()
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
