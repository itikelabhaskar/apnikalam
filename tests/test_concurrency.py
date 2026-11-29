import pytest
from concurrent.futures import ThreadPoolExecutor
from server.db import Store, Conflict
from test_turns import draft, turn, done

pytestmark = pytest.mark.readback_on


def test_simultaneous_approvals_commit_once(tmp_path):
    store = Store(tmp_path / "db")
    d = done(store, turn(store, draft(store), "text", text="एक ही वाक्य"))

    def attempt(_):
        try:
            return turn(
                store,
                d,
                "confirm",
                proposalId=d["proposal"]["id"],
                replyNonce=d["proposal"]["replyNonce"],
                yes=True,
            )
        except Conflict:
            return None

    with ThreadPoolExecutor(2) as executor:
        results = list(executor.map(attempt, range(2)))
    assert sum(r is not None for r in results) == 1
    assert len(store.get(d["id"])["sentences"]) == 1
