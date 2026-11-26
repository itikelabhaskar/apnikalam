import sys
from pathlib import Path
import os
import tempfile

# Importing the ASGI module must never touch a developer's classroom database.
_implicit_database = tempfile.TemporaryDirectory(prefix="apni-tests-")
os.environ["APNI_DB"] = str(Path(_implicit_database.name) / "implicit.db")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
