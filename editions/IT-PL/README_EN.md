# S+TTS Reader 1.1 · IT/PL

Offline Italian and Polish narration and full-text search for The Witcher 3. Italian voices are **Paola** (default) and **Riccardo**. Polish voices are **Gosia** (default) and **Darkman**. All four run locally on the CPU using Piper VITS with Sherpa-ONNX.

## Requirements and installation

- Windows x64, The Witcher 3 5.02 on Steam in DirectX 12 (executable version `5.0.17.31492`) and TW3SE 1.4.3 installed separately. Later versions of TW3SE must support the game build. DirectX 11, Classic and other store builds are outside the verified setup. [TW3SE](https://www.nexusmods.com/witcher3/mods/13837).
- Add `-debugscripts` before starting the game. In Steam use **Properties → General → Launch Options**. In GOG Galaxy use **Manage Installation → Configure → Custom executables / arguments** and edit the DX12 launch entry.
- Close the game and the reader. Extract the entire ZIP to a writable folder, run `INSTALL.cmd` and select the game folder containing `bin` and `content`. All four voices and their runtime are included.
- Select **Italian** or **Polish** as the game's **Text Language**. After changing the text language, fully close and restart the game before loading a save. Changing the game's audio language alone has no effect on the reader.
- TW3SE normally starts the reader automatically. For manual startup use `START_READER.cmd` in the installed `Mods\modSTTSRuntime\reader` folder. TW3SE native functions must still be enabled.

## Reading and searching

- Open a book or note from Inventory, or select an entry in **Bestiary**, **Characters** or **Books** in the Glossary. Use **Read**, **Pause/Resume** and **Stop**. In the gear menu you can set the volume and speed (0.7–1.7×) and choose a voice for the active text language. Pause active narration before changing voices.
- Default physical keys on a US layout are `[` (read), `\` (pause/resume), and `]` (stop). **P** opens the book window from gameplay and also closes it. It prefers the book being read, then a recently opened book from the current save or an unread book. The native **V** prompt for newly picked-up items is separate.
- Closing the book or menu keeps the narration playing. You can browse another entry while the first one plays. To switch narration, press **Read** on the new entry. **Stop** ends playback.
- Type in the search box and enable **Search descriptions** where available to search the text. The Italian layout supports accented vowels and apostrophes. In the Polish interface, use **AltGr** with the corresponding letter to enter Polish diacritics on the Polish programmers' keyboard layout. Gold text marks search matches. A separate background marks the current spoken sentence, including during pause.
- Playback may start while audio is being generated. The final duration and seeking are available when the full track is ready. Click the timeline to seek.

## Updates, other language packs and removal

Close the game and reader, extract the complete ZIP for your chosen edition and run its `INSTALL.cmd` on the same game folder. IT/PL, PL, EN/RU, FR/ES/DE and CN are alternative installations. The installer replaces the previous pack and carries over supported settings, including saved per-language voice choices. Keep the installation backups in `STTS-Backups`. To remove the mod, run `UNINSTALL.cmd` from the installed reader folder.

## Troubleshooting

- The game normally writes `The Witcher 3/scriptslog.txt` under the current Windows Documents folder. For a different location, create `work/reader-settings.json` in the installed reader folder with an absolute path, for example `{"script_log_path":"D:/Witcher logs/scriptslog.txt"}`. Restart the reader after editing the file. The actual path is shown in `work/startup.log`.
- If the panel reports a missing or inaccessible log or no events, check `-debugscripts`, Windows file permissions and the path in `startup.log`. Event intake resumes when the log becomes readable and the game writes new events.
- If the reader fails to start or load a voice, check the DX12 build, the TW3SE version and `work/startup.log` and `work/reader.log`. If Windows reports a missing Visual C++ library, install the x64 redistributable. [Microsoft download](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist).
- If the reader requests another language pack, check the game's **Text Language**. Clipboard input depends on the game and keyboard setup. Search uses the entries and filters available on the current screen.
