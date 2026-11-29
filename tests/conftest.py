import sys
from pathlib import Path
import os
import tempfile
import pytest

# Importing the ASGI module must never touch a developer's classroom database.
_implicit_database = tempfile.TemporaryDirectory(prefix="apni-tests-")
os.environ["APNI_DB"] = str(Path(_implicit_database.name) / "implicit.db")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(autouse=True)
def configured_readback_contract(request, monkeypatch):
    """Existing approval/recovery tests explicitly exercise optional read-back ON.

    Unmarked default-flow tests exercise the real OFF default. This configures the
    initial fixture state; the reducer, API, nonce and storage paths stay real.
    """
    if not request.node.get_closest_marker("readback_on"):
        return
    from server import db

    original = db.initial

    def configured(*args, **kwargs):
        draft = original(*args, **kwargs)
        draft["readbackEnabled"] = True
        return draft

    monkeypatch.setattr(db, "initial", configured)
