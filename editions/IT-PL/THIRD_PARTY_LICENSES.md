# Third-party notices and credits · S+TTS Reader 1.1

This is an unofficial noncommercial mod for The Witcher 3. CD PROJEKT RED and its licensors own the game material in the modified UI overrides. See the [REDkit EULA](https://www.thewitcher.com/us/en/redkit/user-agreement) and [Fan Content Guidelines](https://www.cdprojektred.com/en/fan-content). The project does not claim ownership of game material.

TW3SE by MaximDeWinter is required separately. [TW3SE](https://www.nexusmods.com/witcher3/mods/13837).

The portable Windows x64 runtime includes components from Python Software Foundation, Microsoft, OpenSSL, SQLite, zlib, Tcl/Tk, and other contributors. Their original notices are in `licenses/` and in the runtime. FFmpeg is a separate LGPLv3-or-later audio executable with replaceable libraries. The corresponding archives, pinned build recipe, rebuild information and notices are under `licenses/FFmpeg/`. See [FFmpeg licensing](https://ffmpeg.org/legal.html).

These are notices for third-party components. Individual licenses remain with their corresponding components.

## Polish edition

The **Gosia** and **Darkman** Piper voices are from Rhasspy's Piper voice distribution. The upstream repository declares the MIT license. The pinned upstream README, Piper's MIT license text, original model cards, original inference configurations and model checksums are included under `licenses/Piper-PL/` and in `licenses/model-provenance.json`. This package adds ONNX runtime metadata and derives single-code-point token tables from the original voice configurations. The trained weights are unchanged. [Pinned Piper voice distribution](https://huggingface.co/rhasspy/piper-voices/tree/0ca208afc2a2ee102b1e961e72e0a7e4907be3d0).

The Polish training data comes from OHF-Voice/voice-datasets (CC0 1.0). Darkman was fine-tuned from the Flemish rdh model identified by the upstream card as CC0. Gosia was fine-tuned from the hifi_tts_92 model trained on Cori Samuel's recordings in the Hi-Fi TTS dataset by Evelina Bakhturina, Vitaly Lavrukhin, Boris Ginsburg and Yang Zhang (CC BY 4.0). The license texts accompany these notices. [Polish data](https://github.com/OHF-Voice/voice-datasets) · [Hi-Fi TTS data and attribution](https://www.openslr.org/109/).

Sherpa-ONNX 1.12.39 includes the piper-phonemize integration and GPLv3-or-later eSpeak NG code and data. The Polish dictionary and language definition are distributed with the shared eSpeak phoneme tables. The corresponding source archives, build inputs, notices and checksums are under `licenses/Sherpa-ONNX/`. ONNX Runtime 1.24.4 retains its MIT license and third-party notices. Its binary matches the Windows x64 MT Release build pinned by Sherpa-ONNX. [Pinned ONNX Runtime source](https://codeload.github.com/csukuangfj/onnxruntime/tar.gz/2d924974ef147392ced8409d36bd6d2e7fcc8a74).

## Italian voices

Paola and Riccardo are distributed by the Piper voice project. The upstream cards, inference settings and source checksums are included. Paola uses the OHF-Voice Italian CC0 recordings and the Hi-Fi TTS base credited above. Riccardo was trained from scratch on the M-AILABS Speech Dataset. Its original attribution and terms are in `licenses/Piper-IT/M-AILABS-README.md`. The conversion adds Sherpa metadata and token tables while retaining the original weights. [Pinned Italian models](https://huggingface.co/rhasspy/piper-voices/tree/6b9cfaacb4fb2e02a9621227e3c1a48bec9710c3/it/it_IT) · [M-AILABS terms](https://github.com/i-celeste-aurora/m-ailabs-dataset#license).
