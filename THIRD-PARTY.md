# Third-party notices

Original application/domain/UI code was created for this hackathon. No answer generation service is used.

| Component | Licence / upstream |
|---|---|
| faster-whisper 1.2.1 | MIT · https://github.com/SYSTRAN/faster-whisper |
| CTranslate2 4.6.0 | MIT · https://github.com/OpenNMT/CTranslate2 |
| Whisper multilingual base, converted by Systran | MIT · https://huggingface.co/Systran/faster-whisper-base · https://github.com/openai/whisper |
| eSpeak NG, Debian package (invoked as a separate executable) | GPL-3.0-or-later · https://github.com/espeak-ng/espeak-ng · source https://sources.debian.org/src/espeak-ng/ |
| Noto Sans Devanagari variable font | SIL Open Font License 1.1 · bundled licence [web/fonts/OFL.txt](web/fonts/OFL.txt) · https://github.com/google/fonts/tree/main/ofl/notosansdevanagari |
| FastAPI / Starlette / Uvicorn / HTTPX | MIT / BSD-3-Clause / BSD-3-Clause / BSD-3-Clause; exact versions in requirements.lock |
| PyAV / ONNX Runtime / NumPy / Hugging Face Hub / tokenizers | BSD-3-Clause / MIT / BSD-3-Clause / Apache-2.0 / Apache-2.0; transitive dependencies pinned in requirements.lock |
| Playwright / pytest (test image only) | Apache-2.0 / MIT |
| Python 3.11 / Debian base | PSF / Debian package licences in `/usr/share/doc` |

The speech model source is pinned to revision `ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66`. The 145,217,532-byte `model.bin` SHA-256 is `d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9`. Smaller files are checked against their Git blob SHA-1 IDs from the official repository API. Startup verifies every cached file; invalid downloads are rejected and a retry is offered. [server/model_manifest.json](server/model_manifest.json) is the complete artifact manifest.

Noto font and OFL obtained from the official Google Fonts repository. The Docker image includes the distribution's eSpeak copyright/licence files at `/usr/share/doc/espeak-ng/`. Source for its exact packaged version can be obtained using Debian's package source archive above. No deep-learning training framework (such as PyTorch) is installed; inference uses CTranslate2 and ONNX Runtime.
