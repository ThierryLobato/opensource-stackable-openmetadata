"""Which jobs of CI a change needs, from the paths it touches.

    git diff --name-only <base>...HEAD | python scripts/ci_areas.py >> "$GITHUB_OUTPUT"

Prints a line `<job>=true` or `<job>=false` per job. A pattern ending in / is a directory,
one starting with * a suffix, anything else a whole path. Lint and unit tests are not here:
they run on every change.
"""

import sys

# A change to how CI itself decides or runs, or to the tooling every job installs.
EVERYTHING = (".github/workflows/", "scripts/ci_areas.py", "pyproject.toml", "uv.lock")

RUNS = ("platform/", "dbt/", "products/", "apps/", "vending/", "docker-compose.yml")

AREAS: dict[str, tuple[str, ...]] = {
    "contracts": ("products/", "vending/"),
    "policy": ("platform/opa/",),
    "static": ("*.sh",),
    "images": (*RUNS, "deploy/", "*.env.example"),
    "stack": (
        *RUNS,
        "scripts/health.py",
        "scripts/probes/",
        "scripts/init_env.py",
        "*.env.example",
    ),
}


def matches(path: str, pattern: str) -> bool:
    if pattern.endswith("/"):
        return path.startswith(pattern)
    if pattern.startswith("*"):
        return path.endswith(pattern[1:])
    return path == pattern


def touched(paths: list[str], patterns: tuple[str, ...]) -> bool:
    return any(matches(path, pattern) for path in paths for pattern in patterns)


def areas(paths: list[str]) -> dict[str, bool]:
    everything = touched(paths, EVERYTHING)
    return {name: everything or touched(paths, patterns) for name, patterns in AREAS.items()}


def main() -> None:
    paths = [line.strip() for line in sys.stdin if line.strip()]
    for name, wanted in areas(paths).items():
        print(f"{name}={str(wanted).lower()}")


if __name__ == "__main__":
    main()
