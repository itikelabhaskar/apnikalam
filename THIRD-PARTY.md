# Third-party notices

Original application/domain/UI code was created for this hackathon. No answer generation service is used.

| Component | Licence / upstream |
|---|---|
| faster-whisper 1.2.1 | MIT · https://github.com/SYSTRAN/faster-whisper |
| CTranslate2 4.6.0 | MIT · https://github.com/OpenNMT/CTranslate2 |
| Whisper large-v3-turbo, CTranslate2 conversion by Dropbox | MIT · https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo/blob/0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf/README.md · https://github.com/openai/whisper |
| Whisper small, CTranslate2 conversion by Systran | MIT · https://huggingface.co/Systran/faster-whisper-small/tree/536b0662742c02347bc0e980a01041f333bce120 · https://github.com/openai/whisper |
| eSpeak NG, Debian package (invoked as a separate executable) | GPL-3.0-or-later · https://github.com/espeak-ng/espeak-ng · source https://sources.debian.org/src/espeak-ng/ |
| Kokoro-82M v1.0, ONNX int8 conversion; English `af_heart` and Hindi `hf_alpha` voices | Apache-2.0 · [model card](https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX/blob/1939ad2a8e416c0acfeecc08a694d14ef25f2231/README.md) · [upstream licence](https://github.com/hexgrad/kokoro/blob/dfb907a02bba8152ca444717ca5d78747ccb4bec/LICENSE) · pins/hashes in [voice manifest](server/voice_manifest.json) |
| axe-core (development checks only) | Mozilla Public License 2.0 · https://github.com/dequelabs/axe-core · pinned in package-lock.json |
| Noto Sans Devanagari variable font | SIL Open Font License 1.1 · bundled licence [web/fonts/OFL.txt](web/fonts/OFL.txt) · https://github.com/google/fonts/tree/main/ofl/notosansdevanagari |
| Lora variable Latin font | SIL Open Font License 1.1 · [bundled licence](web/fonts/lora-OFL.txt) · https://github.com/google/fonts/tree/main/ofl/lora |
| DM Sans variable Latin font | SIL Open Font License 1.1 · [bundled licence](web/fonts/dm-sans-OFL.txt) · https://github.com/google/fonts/tree/main/ofl/dmsans |
| FastAPI / Starlette / Uvicorn / HTTPX | MIT / BSD-3-Clause / BSD-3-Clause / BSD-3-Clause; exact versions in requirements.lock |
| PyAV / ONNX Runtime / NumPy / Hugging Face Hub / tokenizers | BSD-3-Clause / MIT / BSD-3-Clause / Apache-2.0 / Apache-2.0; transitive dependencies pinned in requirements.lock |
| Playwright / pytest (test image only) | Apache-2.0 / MIT |
| Python 3.11 / Debian base | PSF / Debian package licences in `/usr/share/doc` |

Both speech profiles load with CPU int8 inference. Turbo is pinned to revision `0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf`. Its 1,617,884,929-byte published `model.bin` has SHA-256 `e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da`. Small is pinned to revision `536b0662742c02347bc0e980a01041f333bce120`. Its 483,546,902-byte `model.bin` has SHA-256 `3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671`. Startup streams the checksums of cached and downloaded files. Small supporting files are verified against repository Git blob hashes. A failed download can be retried. The [artifact manifest](server/model_manifest.json) retains the MIT Systran base model details for past diagnostic runs.

Noto font and OFL obtained from the official Google Fonts repository. The Docker image includes the distribution's eSpeak copyright/licence files at `/usr/share/doc/espeak-ng/`. Source for its exact packaged version can be obtained using Debian's package source archive above. No deep-learning training framework (such as PyTorch) is installed; inference uses CTranslate2 and ONNX Runtime.
