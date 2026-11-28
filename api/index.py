"""Vercel serverless entrypoint. Exposes the FastAPI app as `app`.

Vercel's filesystem is read-only except /tmp, so the database and evaluation output go to /tmp unless
DATA_DIR is set. Fault injection is disabled by default here because the deployment has no authentication.
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("DATA_DIR", "/tmp/raapid-data")
os.environ.setdefault("ALLOW_FAULT_INJECTION", "false")
os.environ.setdefault("ALLOW_LLM_CONFIG_UPDATES", "false")  # no remote changes to model endpoint or key on the public deployment

from app.api import create_app  # noqa: E402
from app.config import get_settings  # noqa: E402

app = create_app(get_settings())
