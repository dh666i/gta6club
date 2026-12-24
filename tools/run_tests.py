"""Run launcher tests without treating the developer's game as a test process."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from launcher import runtime


if __name__ == "__main__":
    processes = runtime._processes
    existing = set(processes())

    def test_processes(names=None):
        return {pid:name for pid, name in processes(names).items() if pid not in existing}

    with patch.object(runtime, "_processes", test_processes):
        suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
        result = unittest.TextTestRunner().run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
