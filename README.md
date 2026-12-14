# S+TTS Reader v1.1.1

S+TTS Reader adds full-text search and offline narration to The Witcher 3. It reads books, notes, character entries and bestiary descriptions. The player highlights the current sentence and supports background playback, pause, speed adjustment and seeking as audio becomes available.

The release targets The Witcher 3 Remastered 5.02 (Steam, Windows x64, DX12) and requires [TW3SE 1.4.3](https://www.nexusmods.com/witcher3/mods/13837) separately.

## Downloads

Choose one of four full ZIPs covering eight languages and 27 voices from [GitHub Release v1.1.1](https://github.com/Veqler/S-TTS-Reader/releases/tag/v1.1.1). Each contains the fix for the potentially blank Books, Characters and Bestiary tabs. Each ships only the models for its listed languages.

If you already use EN/RU, FR/ES/DE or CN 1.1, download **GlossaryFix** from **Optional Files** on [Nexus Mods](https://www.nexusmods.com/witcher3/mods/15629?tab=files) to keep your current package. IT/PL already includes the fix.

If you installed GlossaryFix by copying files, close the game and restore the six original UI resource files from your backup before using the 1.1 installer to upgrade, switch editions, or uninstall. The installer checks those files against its receipt.

| Edition | Narration | Instructions |
| --- | --- | --- |
| EN/RU | English and Russian, Silero | [English](editions/EN-RU/README_EN.md), [Русский](editions/EN-RU/README_RU.md) |
| FR/ES/DE | French, Spanish and German, Silero | [English](editions/FR-ES-DE/README_EN.md), [Français](editions/FR-ES-DE/README_FR.md), [Español](editions/FR-ES-DE/README_ES.md), [Deutsch](editions/FR-ES-DE/README_DE.md) |
| CN | Simplified Chinese, Kokoro FP32 through Sherpa-ONNX | [English](editions/CN/README_EN.md), [简体中文](editions/CN/README_ZH-CN.md) |
| IT/PL | Italian and Polish, Piper through Sherpa-ONNX | [English](editions/IT-PL/README_EN.md), [Italiano](editions/IT-PL/README_IT.md), [Polski](editions/IT-PL/README_PL.md) |

Extract the ZIP, close the game, then run `INSTALL.cmd`. The installer can switch editions while retaining supported preferences and can roll back a failed installation. Enable `-debugscripts` for game events. The linked instructions show how to configure it in Steam or GOG, as well as how to use playback and search.

## Source and build

The [release record](release-source.json) ties the corrected EN/RU, FR/ES/DE and CN ZIPs to this source version. The [IT/PL release record](editions/IT-PL/release-source.json) ties the combined edition to its matching source and the `v1.1-it-pl` tag. [BUILD.md](BUILD.md) covers verification, source reconstruction from local game files, and staging with the packaged third-party runtime. [CHANGELOG.md](CHANGELOG.md) covers changes since 1.0-beta.4.1. See [Third-party notices](THIRD_PARTY.md) for attribution and component terms.

`payload/` contains the reader, installer, launchers and standalone game integration code. `patches/` contains the changes applied to the original WitcherScript and Scaleform classes. `editions/` contains the shipped configurations and instructions. The release ZIPs include portable runtimes, model weights and modified UI overrides.
