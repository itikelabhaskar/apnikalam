"""Pinned artifact and profile selection checks without starting inference."""

import hashlib
import json
from pathlib import Path

import pytest

from server import speech


def test_model_specs_pin_two_supported_profiles():
    specs = json.loads(
        Path(speech.__file__).with_name("model_manifest.json").read_text()
    )
    assert speech.DEFAULT_PROFILE == "turbo"
    assert set(specs["profiles"]) == {"turbo", "small"}
    for model in specs["profiles"].values():
        assert len(model["revision"]) == 40
        assert len(model["files"]["model.bin"]) == 64
        assert model["license"] == "MIT"


@pytest.mark.parametrize("git_blob", [False, True])
def test_model_checks_use_streams_and_validate_the_download(
    tmp_path, monkeypatch, git_blob
):
    contents = b"faithful fixture content"
    target = tmp_path / "tokenizer.bin"
    target.write_bytes(contents)
    checksum = (
        hashlib.sha1(b"blob 24\0" + contents).hexdigest()
        if git_blob
        else hashlib.sha256(contents).hexdigest()
    )
    monkeypatch.setattr(
        Path,
        "read_bytes",
        lambda _: pytest.fail("model verification must avoid a full file allocation"),
    )
    assert speech.matches_checksum(target, checksum)
    target.write_bytes(b"corrupt fixture")
    assert not speech.matches_checksum(target, checksum)


def test_configured_profiles_report_distinct_loading_models(monkeypatch):
    for profile, label in [("turbo", "large-v3-turbo"), ("small", "small")]:
        monkeypatch.setenv("APNI_ASR_PROFILE", profile)
        settings = speech.profile_settings()
        assert settings["profile"] == profile
        assert label in settings["model"]
        assert settings["revision"]
    monkeypatch.setenv("APNI_ASR_PROFILE", "not-pinned")
    with pytest.raises(ValueError, match="turbo.*small"):
        speech.profile_settings()
