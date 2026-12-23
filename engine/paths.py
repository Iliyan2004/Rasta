"""Where the data lives. The app copy is read-only; the iPhone app sets RASTA_DATA to a folder it may write to (see main.py)."""
import os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.environ.get("RASTA_DATA") or os.path.join(ROOT, "data")
WEB = os.path.join(ROOT, "web")
