# S+TTS Reader 1.1 · FR/ES/DE

Local text-to-speech and full-text search for The Witcher 3. Voice generation runs offline on the CPU.

## Requirements and installation

- Windows x64, The Witcher 3 5.02 on Steam in DirectX 12 (executable version `5.0.17.31492`) and TW3SE 1.4.3 installed separately. Later TW3SE versions must support that game build. DirectX 11 and the Classic edition are outside this release's tested setup. [TW3SE download and instructions](https://www.nexusmods.com/witcher3/mods/13837).
- Silero requires the Microsoft Visual C++ x64 Redistributable. If Windows reports a missing MSVC library, install the current x64 version. [Microsoft download](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist).
- Close the game and any running reader. Extract the whole ZIP to a writable folder and run `INSTALL.cmd`. Select the game folder containing `bin` and `content`. The archive contains the reader runtime, voices and audio tools.
- Start the DX12 game. TW3SE normally starts the reader automatically. If Lua autostart is disabled, use `START_READER.cmd` under `Mods\modSTTSRuntime\reader` in the game folder. TW3SE native functions must still be enabled.

## Game log and launch options

Add `-debugscripts` before starting the game. In Steam, open **Properties → General → Launch Options**. In GOG Galaxy, use **Manage Installation → Configure → Custom executables / arguments** and add it to the DX12 launch entry. Restart the game after changing the option.

The reader uses `The Witcher 3/scriptslog.txt` under the current Windows Documents folder. For a different location, create `work/reader-settings.json` in the installed reader folder with an absolute path, for example `{"script_log_path":"D:/Witcher logs/scriptslog.txt"}`. Restart the reader after editing this file. The actual path is recorded in `work/startup.log`. If the panel reports a missing or inaccessible log or no game events, check the launch option, the path and access to that file. The reader resumes receiving events when the log becomes readable and the game writes new events.

## Voices and language packs

This edition uses Silero with CPU PyTorch.

- **French** — `fr_0`, `fr_1`, `fr_2`, `fr_3`, `fr_4`, `fr_5`. Default `fr_0`.
- **Spanish** — `es_0`, `es_1`, `es_2`. Default `es_0`.
- **German** — `bernd_ungerer`, `eva_k`, `friedrich`, `hokuspokus`, `karlsson`. Default `bernd_ungerer`.

Choose the game's **Text Language** for narration. After changing it, quit and restart the game before loading a save. To switch packs, close the game and reader, extract the other complete ZIP and run its `INSTALL.cmd` against the same game folder. EN/RU, FR/ES/DE and CN are alternative installations. The installer replaces the previous pack and carries over supported settings, including saved per-language voice choices. Only voices included in the active pack are available.

## Reading and searching

- Open a book or note from Inventory or select an entry in Bestiary, Characters or Books in the Glossary. Use **Read**, **Pause/Resume** and **Stop**. In the gear menu, set volume, speed (0.7–1.7×) and choose a voice. Use Pause before changing voices.
- Default physical keys on a US layout are `[` (Read), `\` (Pause/Resume) and `]` (Stop). **P** opens or closes the book window from gameplay. It prefers the book being read when available, then a recent book from the current save or an unread book. The native **V** prompt for newly picked-up items is separate.
- Closing the book or menu keeps the audio playing. Opening another entry lets you browse while the first one plays. Press **Read** on the new entry to switch. **Stop** ends playback.
- Type in the search box. Enable **Search descriptions** where available to look in the text as well as titles. Search matches in displayed descriptions are gold. The background marks the sentence being spoken inside a paragraph, including while paused. Use the scroll controls to follow longer passages.
- Playback can start while audio is still being generated. The final duration and seeking become available when the full track is ready. Click the timeline to seek. Long entries may take longer in Mandarin and can briefly wait for more audio when the buffer runs out.

## Update, remove or troubleshoot

- Update with the complete new ZIP and `INSTALL.cmd`. Close the game and reader first. For removal, run `UNINSTALL.cmd` from the installed reader folder. Keep the installation backups in `STTS-Backups`.
- If the player stays unavailable, check your DX12 build, the TW3SE version and its native functions. Confirm S+TTS components are enabled and inspect `work\startup.log` and `work\reader.log` in the installed reader folder. If autostart still fails, try the manual launcher.
- If the reader asks for another voice pack, install the edition that matches the game's text language. Changing only the audio language in the game does not select a reader voice.
- Clipboard paste and input methods depend on the game and keyboard setup. Chinese clipboard paste has not been verified. Search covers the entries available in the active screen and uses its filters.
