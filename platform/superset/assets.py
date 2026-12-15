"""Write what Superset should show of the products, as files in its import format.

Runs on vend's Python, apart from Superset's; sync.py then loads the files.
"""

import os
import sys
from pathlib import Path

from vend import superset
from vend.product import load_valid_products

PLATFORM = Path(os.environ.get("PLATFORM_DIR", "/opt/platform"))
TRINO_URI = os.environ.get("SUPERSET_TRINO_URI", "trino://trino:8443/lake")
TRINO_CA = os.environ.get("TRINO_CA", "/opt/platform/tls/ca.pem")


def main(target: Path) -> int:
    products = load_valid_products(PLATFORM / "products")
    files = superset.assets(products, TRINO_URI, TRINO_CA)
    for name, content in files.items():
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    print(f"superset assets: {len(files) - 2} datasets from {len(products)} products")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
