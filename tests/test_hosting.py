"""Hosting-only transport and persistence; no API speech is simulated."""

import hashlib
import threading
import secrets
from fastapi.testclient import TestClient
from hosting.application import hosted_app
from hosting.storage import WriteConflict


class MemoryStorage:
    def __init__(self):
        self.rows = {}
        self.lock = threading.Lock()
        self.fail = False

    async def load(self, actor):
        with self.lock:
            return self.rows.get(actor, (None, None))

    async def save(self, actor, data, expected):
        if self.fail:
            raise WriteConflict("Concurrent update")
        with self.lock:
            current = self.rows.get(actor, (None, None))
            if current[1] != expected:
                raise WriteConflict("Concurrent update")
            self.rows[actor] = (data, hashlib.sha256(data).hexdigest())


def establish(client):
    client.get("/")
    result = client.post("/api/host/session", json={"actor": secrets.token_hex(32)})
    assert result.status_code == 200


def turn(client, d, action, **extra):
    import uuid

    return client.post(
        "/api/drafts/" + d["id"] + "/turns",
        json={
            "eventId": str(uuid.uuid4()),
            "expectedVersion": d["turnSeq"],
            "action": action,
            **extra,
        },
    )


def test_fresh_instances_recover_and_other_browsers_cannot_read():
    store = MemoryStorage()
    a = TestClient(hosted_app(store))
    establish(a)
    d = a.post("/api/workspace", json={}).json()
    d = turn(a, d, "text", text="My exact words.").json()
    # A different application/process has no local file in common.
    resumed = TestClient(hosted_app(store))
    resumed.cookies.update(a.cookies)
    read = resumed.get("/api/drafts/" + d["id"])
    assert (
        read.status_code == 200
        and read.json()["sentences"][0]["text"] == "My exact words."
    )
    stranger = TestClient(hosted_app(store))
    establish(stranger)
    assert stranger.get("/api/drafts/" + d["id"]).status_code in [404, 409]
    assert stranger.get("/api/teacher/submissions").json() == []


def test_failed_durable_write_never_returns_success():
    store = MemoryStorage()
    client = TestClient(hosted_app(store))
    establish(client)
    d = client.post("/api/workspace", json={}).json()
    store.fail = True
    response = turn(client, d, "text", text="Not durable yet.")
    assert response.status_code == 409
    store.fail = False
    assert client.get("/api/drafts/" + d["id"]).json()["sentences"] == []


def test_receipt_feedback_and_print_survive_new_instance():
    store = MemoryStorage()
    c = TestClient(hosted_app(store))
    establish(c)
    d = c.post("/api/workspace", json={}).json()
    d = turn(c, d, "text", text="Exact student text: DNA, dna.").json()
    d = turn(c, d, "submit").json()
    p = d["proposal"]
    d = turn(
        c, d, "confirm", proposalId=p["id"], replyNonce=p["replyNonce"], yes=True
    ).json()
    receipt = d["receipt"]
    other = TestClient(hosted_app(store))
    other.cookies.update(c.cookies)
    assert (
        other.get("/api/teacher/submissions").json()[0]["sha256"] == receipt["sha256"]
    )
    assert (
        "Exact student text: DNA, dna."
        in other.get("/teacher/print/" + receipt["id"]).text
    )


def test_missing_speech_is_explicit_and_typed_flow_still_works():
    c = TestClient(hosted_app(MemoryStorage()))
    health = c.get("/api/health").json()
    assert health["recognition"]["state"] == "unconfigured"
    assert c.get("/api/read/anything/anything").status_code == 503
    assert c.post("/api/speech/retry").status_code == 503
    assert c.get("/api/picker/read").status_code == 503
    assert c.put("/api/drafts/a/audio/b", content=b"not-audio").status_code == 503
    assert c.get("/.env.local").status_code == 404
    assert c.get("/hosting/storage.py").status_code == 404


def test_cross_origin_write_is_refused_and_does_not_create_work():
    store = MemoryStorage()
    c = TestClient(hosted_app(store))
    response = c.post(
        "/api/workspace", headers={"Origin": "https://another.example"}, json={}
    )
    assert response.status_code == 403 and not store.rows


def test_lost_save_ack_can_replay_without_duplicating_words():
    from hosting.storage import StorageUnavailable
    import uuid

    class LostAck(MemoryStorage):
        lose = False

        async def save(self, actor, data, expected):
            await super().save(actor, data, expected)
            if self.lose:
                self.lose = False
                raise StorageUnavailable("Acknowledgement lost")

    store = LostAck()
    c = TestClient(hosted_app(store))
    establish(c)
    d = c.post("/api/workspace", json={}).json()
    event = {
        "eventId": str(uuid.uuid4()),
        "expectedVersion": d["turnSeq"],
        "action": "text",
        "text": "Keep once.",
    }
    store.lose = True
    assert c.post("/api/drafts/" + d["id"] + "/turns", json=event).status_code == 503
    response = c.post("/api/drafts/" + d["id"] + "/turns", json=event)
    assert response.status_code == 200 and response.json()["replayed"]
    current = c.get("/api/drafts/" + d["id"]).json()
    assert (
        len(current["sentences"]) == 1
        and current["sentences"][0]["text"] == "Keep once."
    )


def test_corrupted_and_oversized_storage_are_never_reset():
    import zlib
    from hosting.application import COOKIE

    store = MemoryStorage()
    c = TestClient(hosted_app(store))
    establish(c)
    actor = c.cookies[COOKIE]
    for data in [
        b"broken",
        b"AKDB1" + zlib.compress(b"SQLite format 3\0" + b"x" * 3_000_000),
    ]:
        store.rows[actor] = (data, "old")
        assert c.get("/api/classroom").status_code == 503
        assert store.rows[actor] == (data, "old")


def test_two_simultaneous_writes_cannot_silently_replace_each_other():
    from concurrent.futures import ThreadPoolExecutor
    import asyncio

    class RacingStorage(MemoryStorage):
        barrier = None

        async def load(self, actor):
            result = await super().load(actor)
            if self.barrier:
                await asyncio.to_thread(self.barrier.wait, timeout=10)
            return result

    store = RacingStorage()
    first = TestClient(hosted_app(store))
    establish(first)
    d = first.post("/api/workspace", json={}).json()
    clients = [TestClient(hosted_app(store)) for _ in range(2)]
    for client in clients:
        client.cookies.update(first.cookies)
    store.barrier = threading.Barrier(2)
    with ThreadPoolExecutor(2) as pool:
        results = list(
            pool.map(
                lambda pair: turn(pair[0], d, "text", text=pair[1]),
                zip(clients, ["First text.", "Second text."]),
            )
        )
    store.barrier = None
    assert sorted(r.status_code for r in results) == [200, 409]
    current = first.get("/api/drafts/" + d["id"]).json()
    assert len(current["sentences"]) == 1


def test_blob_protocol_uses_private_uncached_reads_and_conditional_writes():
    import asyncio
    import httpx
    from hosting.storage import BlobStorage

    requests = []

    async def respond(request):
        requests.append(request)
        if request.method == "GET":
            return httpx.Response(
                200, content=b"private-image", headers={"etag": '"v1"'}
            )
        return httpx.Response(412, json={"error": {"code": "precondition_failed"}})

    async def run():
        store = BlobStorage(
            "vercel_blob_rw_TESTSTORE_fake", transport=httpx.MockTransport(respond)
        )
        data, etag = await store.load("a" * 64)
        assert data == b"private-image" and etag == '"v1"'
        try:
            await store.save("a" * 64, b"new-image", etag)
        except WriteConflict:
            pass
        else:
            raise AssertionError("Stale upload did not fail closed")

    asyncio.run(run())
    assert ".private.blob.vercel-storage.com" in str(requests[0].url)
    assert requests[0].url.params["cache"] == "0"
    assert requests[0].headers["accept-encoding"] == "identity"
    assert requests[1].headers["x-if-match"] == '"v1"'
    assert requests[1].headers["x-allow-overwrite"] == "1"


def test_late_navigation_responses_never_replace_the_established_browser_cookie():
    from hosting.application import COOKIE

    store = MemoryStorage()
    c = TestClient(hosted_app(store))
    first = c.get("/")
    second = c.get("/")
    assert COOKIE not in first.cookies and COOKIE not in second.cookies
    assert c.post("/api/workspace", json={}).status_code == 428
    actor = secrets.token_hex(32)
    c.post("/api/host/session", json={"actor": actor})
    d = c.post("/api/workspace", json={}).json()
    d = turn(c, d, "text", text="Keep after late navigation.").json()
    # An outstanding navigation has no identity cookie to overwrite this one.
    c.cookies.update(second.cookies)
    assert (
        c.get("/api/drafts/" + d["id"]).json()["sentences"][0]["text"]
        == "Keep after late navigation."
    )
    bootstrap = c.post("/api/host/session", json={"actor": secrets.token_hex(32)})
    assert bootstrap.json()["actor"] == actor and COOKIE not in bootstrap.cookies
