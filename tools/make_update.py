"""Package the built application as releases/GTA6Club-vX.Y.Z-update.zip."""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from launcher import __version__
from launcher.updates import make_package


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Alternative output ZIP path")
    options = parser.parse_args()
    destination = options.output or ROOT / "releases" / f"GTA6Club-v{__version__}-update.zip"
    result = make_package(ROOT, destination, __version__)
    print(f"{result} ({result.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()

