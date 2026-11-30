"""Private Blob snapshots using the verified @vercel/blob 2.9.0 v13 protocol."""

import os
import re
import httpx

MAX_IMAGE = 2 * 1024 * 1024
VOICE_BUDGET_KEY = "system:voice-budget:v1"


class WriteConflict(Exception):
    pass


class StorageUnavailable(Exception):
    pass


class BlobStorage:
    def __init__(self, token=None, transport=None):
        self.token = token or os.environ.get("BLOB_READ_WRITE_TOKEN", "")
        parts = self.token.split("_")
        self.store = parts[3] if len(parts) >= 5 else ""
        self.transport = transport

    def key(self, actor):
        cache_key = re.fullmatch(
            r"system:voice-cache:v1:([0-9]|[12][0-9]|3[01])", actor
        )
        if cache_key:
            if not re.fullmatch(r"[a-zA-Z0-9]+", self.store):
                raise StorageUnavailable("Private storage is not configured")
            return "system/voice-cache/v1/" + cache_key[1] + ".bin"
        if actor == VOICE_BUDGET_KEY:
            if not re.fullmatch(r"[a-zA-Z0-9]+", self.store):
                raise StorageUnavailable("Private storage is not configured")
            return "system/voice-budget-v1.json"
        if not re.fullmatch(r"[a-f0-9]{64}", actor):
            raise ValueError("Invalid browser session")
        if not re.fullmatch(r"[a-zA-Z0-9]+", self.store):
            raise StorageUnavailable("Private storage is not configured")
        return "practice/" + actor + "/classroom.bin"

    async def load(self, actor):
        key = self.key(actor)
        url = f"https://{self.store}.private.blob.vercel-storage.com/{key}"
        try:
            async with httpx.AsyncClient(timeout=20, transport=self.transport) as c:
                async with c.stream(
                    "GET",
                    url,
                    params={"cache": "0"},
                    headers={
                        "Authorization": "Bearer " + self.token,
                        "Accept-Encoding": "identity",
                    },
                ) as r:
                    if r.status_code == 404:
                        return None, None
                    r.raise_for_status()
                    result = bytearray()
                    async for chunk in r.aiter_bytes():
                        result.extend(chunk)
                        if len(result) > MAX_IMAGE:
                            raise StorageUnavailable(
                                "Workspace exceeds the practice storage limit"
                            )
                    etag = r.headers.get("etag")
                    if not etag or etag.startswith("W/"):
                        raise StorageUnavailable(
                            "Private storage could not confirm this version. Reconnect before continuing."
                        )
                    return bytes(result), etag
        except httpx.HTTPError:
            raise StorageUnavailable(
                "Private storage is unavailable; your local change remains recoverable"
            ) from None

    async def save(self, actor, data, expected):
        key = self.key(actor)
        if len(data) > MAX_IMAGE:
            raise StorageUnavailable("Practice workspace is full")
        headers = {
            "Authorization": "Bearer " + self.token,
            "x-api-version": "13",
            "x-vercel-blob-store-id": self.store,
            "x-vercel-blob-access": "private",
            "x-content-type": "application/octet-stream",
            "x-add-random-suffix": "0",
            "x-allow-overwrite": "1" if expected else "0",
            "x-cache-control-max-age": "0",
        }
        if expected:
            headers["x-if-match"] = expected
        try:
            async with httpx.AsyncClient(timeout=20, transport=self.transport) as c:
                r = await c.put(
                    "https://vercel.com/api/blob/",
                    params={"pathname": key},
                    headers=headers,
                    content=data,
                )
                if r.status_code == 412 or (
                    r.status_code in [400, 409]
                    and "already exists" in r.text.casefold()
                ):
                    raise WriteConflict(
                        "Another request updated this workspace. Reconnect before retrying."
                    )
                r.raise_for_status()
        except httpx.HTTPError:
            # A lost ACK may have committed. Do not retry blindly; the original
            # app's operation IDs can recover that acknowledgement on reconnect.
            raise StorageUnavailable(
                "The save acknowledgement was unavailable. Reconnect to recover your change."
            ) from None
