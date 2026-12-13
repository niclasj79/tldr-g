"""Ensure standalone or monorepo pytest runs resolve the local swarm_factory package."""
import sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[1])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
