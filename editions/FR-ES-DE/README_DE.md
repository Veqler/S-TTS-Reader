# S+TTS Reader 1.1 · FR/ES/DE

Offline-Sprachausgabe und Volltextsuche für The Witcher 3.

## Voraussetzungen und Installation

Benötigt werden Windows x64, The Witcher 3 5.02 auf Steam im DirectX-12-Modus (Programmversion `5.0.17.31492`) und separat installiertes TW3SE 1.4.3. Neuere TW3SE-Versionen müssen diese Spielversion unterstützen. DirectX 11 und die Classic-Edition gehören nicht zur getesteten Umgebung. [TW3SE herunterladen und installieren](https://www.nexusmods.com/witcher3/mods/13837).

Silero benötigt das Microsoft Visual C++ Redistributable für x64. Meldet Windows eine fehlende MSVC-Bibliothek, installiere die aktuelle x64-Version. [Microsoft-Download](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist).

Beende Spiel und Vorleseprogramm, entpacke die gesamte ZIP-Datei und starte `INSTALL.cmd`. Gib den Spielordner an, der `bin` und `content` enthält. Starte das Spiel im DX12-Modus. TW3SE startet das Vorleseprogramm normalerweise automatisch. Falls der Lua-Autostart deaktiviert ist, verwende `START_READER.cmd` im Spielordner unter `Mods\modSTTSRuntime\reader`. Die nativen TW3SE-Funktionen müssen aktiviert sein.

## Spielprotokoll und Startoptionen

Füge vor dem Start des Spiels `-debugscripts` hinzu. In Steam findest du die Einstellung unter **Eigenschaften → Allgemein → Startoptionen**. Öffne in GOG Galaxy **Installation verwalten → Konfigurieren → Benutzerdefinierte ausführbare Dateien und Argumente** und füge die Option zum DX12-Starteintrag hinzu. Starte das Spiel danach neu.

Das Vorleseprogramm verwendet standardmäßig `The Witcher 3/scriptslog.txt` im aktuellen Windows-Ordner „Dokumente“. Liegt das Protokoll an einem anderen Ort, erstelle im Installationsordner des Vorleseprogramms die Datei `work/reader-settings.json` mit einem absoluten Pfad, zum Beispiel `{"script_log_path":"D:/Witcher logs/scriptslog.txt"}`. Starte das Vorleseprogramm nach der Änderung neu. Der verwendete Pfad steht in `work/startup.log`. Meldet die Anzeige ein fehlendes oder unzugängliches Protokoll oder keine Spielereignisse, prüfe die Startoption, den Pfad und den Dateizugriff. Das Programm empfängt wieder Ereignisse, sobald es das Protokoll lesen kann und das Spiel neue Einträge schreibt.

## Sprachen und Stimmen

Dieses Paket verwendet Silero auf der CPU.

- Französisch — `fr_0` (Standard), `fr_1`, `fr_2`, `fr_3`, `fr_4`, `fr_5`.
- Spanisch — `es_0` (Standard), `es_1`, `es_2`.
- Deutsch — `bernd_ungerer` (Standard), `eva_k`, `friedrich`, `hokuspokus`, `karlsson`.

Die Sprachausgabe richtet sich nach der **Textsprache** des Spiels. Wenn du sie änderst, beende und starte das Spiel neu, bevor du einen Spielstand lädst. Für den Wechsel zu EN/RU oder CN beendest du Spiel und Vorleseprogramm, entpackst das andere ZIP vollständig und führst dessen `INSTALL.cmd` für denselben Spielordner aus. Das bisherige Paket wird ersetzt. Unterstützte Einstellungen und gespeicherte Stimmoptionen bleiben erhalten.

## Vorlesen und suchen

- Öffne ein Buch oder eine Notiz im Inventar oder wähle einen Eintrag in Bestiarium, Charaktere oder Bücher. Verwende **Lesen**, **Pause/Fortsetzen** und **Stopp**. Über das Zahnrad lassen sich Lautstärke, Tempo (0,7–1,7×) und Stimme einstellen. Pausiere die Wiedergabe vor dem Stimmwechsel.
- Standardmäßig gelten die physischen Tasten des US-Layouts. `[` liest vor, `\` pausiert oder setzt fort, `]` stoppt. **P** öffnet oder schließt das Buchfenster im Spiel. Bevorzugt wird das gerade vorgelesene Buch, danach ein kürzlich geöffnetes Buch aus diesem Spielstand oder ein ungelesenes Buch. Der normale Hinweis mit **V** beim Aufheben eines Gegenstands bleibt separat.
- Nach dem Schließen des Fensters läuft die Wiedergabe im Hintergrund weiter. Du kannst einen anderen Text öffnen. Mit **Lesen** wechselst du zu diesem Eintrag.
- Gib einen Suchbegriff ein. Aktiviere **Im Text suchen**, falls vorhanden, um auch Beschreibungen zu durchsuchen. Treffer im Text sind goldfarben. Der Hintergrund markiert den gerade vorgelesenen Satz innerhalb eines Absatzes und bleibt beim Pausieren sichtbar. Du kannst den Text selbst scrollen.
- Die Wiedergabe kann beginnen, während der Ton noch erzeugt wird. Die Gesamtdauer und das Springen per Klick auf die Zeitleiste stehen zur Verfügung, sobald die vollständige Tonspur fertig ist. Geht der Audiopuffer leer, wird die Wiedergabe mit dem nächsten erzeugten Teil fortgesetzt.

## Aktualisieren, deinstallieren und Fehler beheben

Beende Spiel und Vorleseprogramm vor der Aktualisierung. Entpacke die neue ZIP-Datei vollständig und starte `INSTALL.cmd`. Zur Deinstallation verwende `UNINSTALL.cmd` im installierten Ordner. Bewahre die Sicherungen in `STTS-Backups` auf.

Wenn das Vorlesen nicht verfügbar ist, überprüfe den DX12-Modus, die TW3SE-Version und ihre nativen Funktionen sowie die Aktivierung der Mod. Protokolle liegen unter `work\startup.log` und `work\reader.log` im Ordner des Vorleseprogramms. Wenn der Autostart ausfällt, versuche den manuellen Start. Bei einer fehlenden Stimme installiere das Paket für die Textsprache des Spiels. Das Einfügen aus der Zwischenablage hängt vom Spiel und der Eingabemethode ab. Die Suche berücksichtigt die Filter der geöffneten Ansicht.
