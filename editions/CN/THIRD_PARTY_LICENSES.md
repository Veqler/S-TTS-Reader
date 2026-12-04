# Third-party notices and credits · S+TTS Reader 1.1

This is an unofficial noncommercial mod for The Witcher 3. CD PROJEKT RED and its licensors own the game material in the modified UI overrides. See the [REDkit EULA](https://www.thewitcher.com/us/en/redkit/user-agreement) and [Fan Content Guidelines](https://www.cdprojektred.com/en/fan-content). The project does not claim ownership of game material.

TW3SE by MaximDeWinter is required separately. [TW3SE](https://www.nexusmods.com/witcher3/mods/13837).

The portable Windows x64 runtime includes components from Python Software Foundation, Microsoft, OpenSSL, SQLite, zlib, Tcl/Tk, and other contributors. Their original notices are in `licenses/` and in the runtime. FFmpeg is a separate LGPLv3-or-later audio executable with replaceable libraries. The corresponding archives, pinned build recipe, rebuild information and notices are under `licenses/FFmpeg/`. See [FFmpeg licensing](https://ffmpeg.org/legal.html).

These are notices for third-party components. Individual licenses remain with their corresponding components.

## Chinese edition

Kokoro v1.1 Chinese by hexgrad uses the Apache 2.0 license. The converted model and voice table are distributed as provided by the Sherpa-ONNX project. The model license accompanies the model files. The model card, source index and exact checksums are in `licenses/Sherpa-ONNX/`. [Kokoro model card](https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh).

Sherpa-ONNX 1.12.39 by k2-fsa contributors includes the piper-phonemize integration and GPLv3-or-later eSpeak NG code and data. Their original terms, and the inputs pinned by the Sherpa-ONNX build, are retained in the corresponding source archives under `licenses/Sherpa-ONNX/`. The separate ONNX Runtime 1.24.4 library retains its MIT license and third-party notices. The reader invokes this runtime through its separate synthesis process.

The ONNX Runtime DLL matches the win-x64 MT Release build pinned by Sherpa-ONNX. Its build identifies commit `2d924974ef147392ced8409d36bd6d2e7fcc8a74`. [Pinned ONNX Runtime source archive](https://codeload.github.com/csukuangfj/onnxruntime/tar.gz/2d924974ef147392ced8409d36bd6d2e7fcc8a74).
