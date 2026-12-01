# Offline TTS Reader and Full-Text Search

S+TTS Reader adds full-text search to The Witcher 3 and reads books, notes, character entries and bestiary descriptions aloud in Russian or English. Speech synthesis runs locally.

This snapshot covers the Nexus Mods file **Offline TTS Reader and Search 1.0 Beta 4.1**. The matching distribution declares **1.0-beta.4.1-autostart** internally. The Git tag uses the Nexus version, **v1.0-beta.4.1**. This release was tested with The Witcher 3 Remastered 5.01, Windows x64, DirectX 12, and TW3SE 1.3.1 for autostart.

- [Nexus Mods release file listing](https://www.nexusmods.com/witcher3/mods/15629?tab=files)
- Reference archive `S+TTSReader-1.0-beta.4.1-autostart-public-beta.zip`
- Reference SHA-256 `64dab159318d5e0aac85bc7a9ecae02dfe5abe17c961478d0bab9eec4ffc6fd3`

## Architecture

- **Game UI.** The eight ActionScript overrides add search fields and in-game player controls. WitcherScript handles game-side search and relays the selected text and player commands. The game loads those overrides from the mod packages.
- **Game integration.** The mod's Lua bootstrap runs under the separately installed TW3SE and starts the local reader in `Mods/modSTTSRuntime/reader`. WitcherScript logs selected text and commands. Python follows that log and sends player status back through the TW3SE named pipe.
- **Speech and playback.** Python invokes Silero with CPU PyTorch, uses the separate FFmpeg executable for tempo changes, and plays PCM audio through the Windows audio API. The reader also handles keyboard input and playback preferences.
- **Installer.** `payload/INSTALL.cmd` and `payload/UNINSTALL.cmd` call the included Python installer. It verifies the staged files, checks the external TW3SE installation, manages updates and migration from the earlier AppData layout, and preserves user settings.

## Review and build

`payload/` contains the shipped installer, reader, configuration templates, and standalone WitcherScript and Lua sources. These 37 files match the reference ZIP byte for byte. The eight WitcherScript overrides and eight ActionScript classes are represented by patches. The reconstruction tool applies them to locally obtained game and REDkit inputs, then checks the exact source SHA-256 for each output. The search icon is recovered locally from the reference release. The repository carries no unmodified game files, cooked packages, runtimes, weights, TW3SE binaries or SDK.

Run the following command from the repository root with Python 3.12.

```powershell
python -B tools/review_sources.py verify $releaseZip
```

Set `$releaseZip` to the local path of the original Nexus release archive. The command checks the archive itself, source files, shipped WitcherScript, and the SWF extracted from each shipped bundle. It performs no installation and does not execute files from the ZIP.

**No separate compilation is required to review the code or install the released ZIP.** The installer, Python reader and Lua bootstrap are interpreted. The game compiles WitcherScript on startup. Rebuilding the Flash overrides requires FFDec and REDkit packaging.

- [Exact build and run steps](BUILD.md)
- [Third-party dependencies, origins and terms](THIRD_PARTY.md)
