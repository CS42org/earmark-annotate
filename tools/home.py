"""Where this computer keeps Python, the packages, the models and your projects while you work on the app.

They are large and change often, so they can be kept away from a synced folder: write another path in tools/home.txt.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_said = ROOT / "tools/home.txt"
HOME = Path(os.environ.get("APM_HOME") or (_said.read_text("utf-8").strip() if _said.exists() else ROOT / ".home"))
