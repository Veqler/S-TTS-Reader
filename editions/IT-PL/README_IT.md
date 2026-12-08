# S+TTS Reader 1.1 · IT/PL

Lettura vocale offline e ricerca nel testo per The Witcher 3. Il pacchetto contiene due voci italiane, **Paola** (predefinita) e **Riccardo**, e due polacche, **Gosia** (predefinita) e **Darkman**. Le voci Piper VITS funzionano in locale sulla CPU con Sherpa-ONNX.

## Requisiti e installazione

- Windows a 64 bit, The Witcher 3 5.02 su Steam in DirectX 12 (eseguibile `5.0.17.31492`) e TW3SE 1.4.3 installato separatamente. Le versioni successive di TW3SE devono supportare questa versione del gioco. [TW3SE](https://www.nexusmods.com/witcher3/mods/13837).
- Aggiungi `-debugscripts` alle opzioni di avvio. In Steam vai su **Proprietà → Generali → Opzioni di avvio**. In GOG Galaxy usa **Gestisci installazione → Configura** e aggiungi il parametro alla voce di avvio DirectX 12. La configurazione verificata è quella di Steam.
- Chiudi il gioco e il lettore. Estrai tutto lo ZIP, esegui `INSTALL.cmd` e seleziona la cartella del gioco che contiene `bin` e `content`. TW3SE avvia normalmente il lettore. Per avviarlo a mano, esegui `START_READER.cmd` in `Mods\modSTTSRuntime\reader`. Mantieni attive le funzioni native di TW3SE.
- Scegli l’italiano o il polacco come **lingua del testo** nel gioco. Se cambi lingua, chiudi e riavvia il gioco prima di caricare un salvataggio.

## Lettura e ricerca

- Apri un libro o una nota dall’inventario, oppure una voce di **Bestiario**, **Personaggi** o **Libri** nel glossario. Usa **Leggi**, **Pausa**, **Riprendi** e **Ferma**. Nel menu dell’ingranaggio puoi scegliere la voce e regolare volume e velocità (0,7–1,7×). Metti in pausa prima di cambiare voce.
- Le scorciatoie fisiche corrispondono a `[` (leggi), `\` (pausa o riprendi) e `]` (ferma) sulla tastiera US. **P** apre o chiude la finestra del libro.
- La lettura continua quando chiudi la finestra. Per passare a un altro testo, selezionalo e premi **Leggi**. La riproduzione può iniziare mentre la voce viene generata. Quando l’audio è completo puoi spostarti facendo clic sulla barra.
- Attiva **Cerca nel testo** dove disponibile per includere le descrizioni. La ricerca evidenzia in oro le corrispondenze. Uno sfondo evidenzia la frase in lettura. Usa i tasti accentati della tastiera italiana per la ricerca in italiano.

## Aggiornamento, rimozione e problemi

Per aggiornare o cambiare pacchetto, chiudi gioco e lettore ed esegui `INSTALL.cmd` dal nuovo ZIP estratto. L’installazione conserva le impostazioni supportate, comprese le voci selezionate per lingua. Per rimuovere il lettore usa `UNINSTALL.cmd` nella cartella in cui è installato.

Il registro si trova normalmente in `The Witcher 3/scriptslog.txt` nella cartella Documenti di Windows. Puoi indicare un percorso assoluto in `work/reader-settings.json`, ad esempio `{"script_log_path":"D:/Witcher logs/scriptslog.txt"}`. Riavvia il lettore dopo la modifica. Il percorso effettivo è in `work/startup.log`.

Se il registro manca o non è accessibile, controlla `-debugscripts`, il percorso e i permessi. Se la voce non si carica, controlla la versione DX12, TW3SE e `work/reader.log`. Se Windows segnala una libreria Visual C++ mancante, installa il pacchetto x64. [Microsoft](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist).
