# S+TTS Reader 1.1 · IT/PL

Mod czyta włoskie i polskie teksty z Wiedźmina 3 i umożliwia wyszukiwanie pełnotekstowe. Głosy włoskie to **Paola** (domyślna) i **Riccardo**, a polskie to **Gosia** (domyślna) i **Darkman**. Synteza działa na procesorze, bez połączenia z internetem. Głosy Piper VITS są uruchamiane przez Sherpa-ONNX.

## Wymagania i instalacja

- Windows x64, Wiedźmin 3 w wersji 5.02 na Steamie uruchomiony w trybie DirectX 12 (wersja pliku wykonywalnego `5.0.17.31492`) i osobno zainstalowany TW3SE 1.4.3. Nowsze wersje TW3SE muszą obsługiwać tę kompilację gry. Tryb DirectX 11, edycja Classic i kompilacje z innych sklepów nie wchodzą w zakres testów zgodności. [TW3SE](https://www.nexusmods.com/witcher3/mods/13837).
- Przed uruchomieniem gry dodaj parametr `-debugscripts`. W Steamie otwórz **Właściwości → Ogólne → Opcje uruchamiania**. W GOG Galaxy wybierz **Zarządzaj instalacją → Konfiguruj → Własne pliki wykonywalne / argumenty** i dodaj parametr do wpisu DX12.
- Zamknij grę i odtwarzacz. Wypakuj całe archiwum ZIP do folderu z prawem zapisu, uruchom `INSTALL.cmd` i wybierz folder gry zawierający katalogi `bin` i `content`. Głosy i środowisko uruchomieniowe są już w archiwum.
- Ustaw **włoski lub polski jako język tekstu** w opcjach gry. Po zmianie języka zamknij grę całkowicie i uruchom ją ponownie przed wczytaniem zapisu. Sama zmiana języka dialogów nie wpływa na głos odtwarzacza.
- TW3SE zwykle uruchamia odtwarzacz automatycznie. Jeśli trzeba uruchomić go ręcznie, użyj pliku `START_READER.cmd` w zainstalowanym folderze `Mods\modSTTSRuntime\reader`. Funkcje natywne TW3SE muszą być włączone.

## Czytanie i wyszukiwanie

- Otwórz książkę lub notatkę z ekwipunku albo wybierz wpis w **Bestiariuszu**, **Postaciach** lub **Książkach** w glosariuszu. Skorzystaj z przycisków **Czytaj**, **Pauza/Wznów** i **Stop**. W menu pod ikoną koła zębatego ustawisz głośność, tempo (0,7–1,7×) i głos. Przed zmianą głosu wstrzymaj odtwarzanie.
- Domyślne klawisze fizyczne według układu US to `[` (czytaj), `\` (pauza lub wznowienie) i `]` (stop). Klawisz **P** otwiera okno książki podczas rozgrywki i pozwala je zamknąć. Pierwszeństwo ma czytana książka, następnie ostatnio otwarty dokument z bieżącego zapisu lub nieprzeczytana książka. Wbudowany w grę skrót **V** dla nowo podniesionych przedmiotów działa osobno.
- Czytanie trwa po zamknięciu książki lub menu. Możesz w tym czasie przeglądać inne wpisy. Aby przeczytać nowy wpis, kliknij przy nim **Czytaj**. Przycisk **Stop** kończy odtwarzanie.
- Wpisz szukaną frazę i zaznacz **Szukaj w tekście**, jeśli pole jest dostępne. W polskim interfejsie znaki diakrytyczne wpiszesz za pomocą **AltGr** i odpowiedniej litery w układzie „Polski (programisty)”. Wyniki wyszukiwania mają złoty kolor. Osobne tło zaznacza aktualnie czytane zdanie, również podczas pauzy.
- Czytanie może rozpocząć się w trakcie generowania nagrania. Po wygenerowaniu całości pojawia się pełny czas trwania. Możesz wtedy kliknąć pasek, aby przewinąć.

## Aktualizacja, zmiana pakietu i odinstalowanie

Zamknij grę i odtwarzacz, wypakuj całe archiwum wybranego pakietu i uruchom `INSTALL.cmd`, wskazując ten sam folder gry. Pakiety IT/PL, PL, EN/RU, FR/ES/DE i CN są alternatywnymi wersjami instalacji. Instalator zastępuje wcześniejszy pakiet i zachowuje obsługiwane ustawienia, w tym zapisane głosy poszczególnych języków. Zachowaj kopie zapasowe z folderu `STTS-Backups`. Aby usunąć mod, uruchom `UNINSTALL.cmd` z zainstalowanego folderu odtwarzacza.

## Rozwiązywanie problemów

- Gra domyślnie zapisuje dziennik `The Witcher 3/scriptslog.txt` w bieżącym folderze Dokumenty systemu Windows. Aby wskazać inny plik, utwórz `work/reader-settings.json` w zainstalowanym folderze odtwarzacza i wpisz pełną ścieżkę, np. `{"script_log_path":"D:/Witcher logs/scriptslog.txt"}`. Po zmianie uruchom odtwarzacz ponownie. Faktycznie używana ścieżka znajduje się w `work/startup.log`.
- Jeśli panel zgłasza brak dziennika, brak dostępu lub brak zdarzeń, sprawdź parametr `-debugscripts`, uprawnienia do pliku i ścieżkę w `startup.log`. Odtwarzacz wznowi odbiór zdarzeń, gdy plik będzie dostępny i gra zapisze nowe wpisy.
- Jeśli odtwarzacz się nie uruchamia lub nie wczytuje głosu, sprawdź wersję gry w trybie DX12, wersję TW3SE oraz pliki `work/startup.log` i `work/reader.log`. Jeśli Windows zgłasza brak biblioteki Visual C++, zainstaluj pakiet redystrybucyjny x64. [Pobierz od firmy Microsoft](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist).
- Jeśli panel prosi o inny pakiet głosowy, sprawdź język tekstu w grze. Wklejanie ze schowka zależy od gry i konfiguracji klawiatury. Wyszukiwarka obejmuje wpisy i filtry dostępne na bieżącym ekranie.
