import os
from pathlib import Path

MONOBANK_TOKEN = os.environ["MONOBANK_TOKEN"]
MCP_TOKEN = os.environ["MCP_TOKEN"]
DATA_DIR = Path(os.environ.get("DATA_DIR", "data"))
if not MCP_TOKEN:
    raise SystemExit("MCP_TOKEN must not be empty")
