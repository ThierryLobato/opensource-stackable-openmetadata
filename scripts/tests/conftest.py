import sys
from pathlib import Path

# The scripts import each other by name, as when they are run.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
