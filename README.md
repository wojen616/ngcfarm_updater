# NgcFarm Updater

Instaluje i aktualizuje addony z rodziny NgcFarm z wydań na GitHubie. Działa na SteamOS i Windows 11.
Sam znajduje World of Warcraft, pyta, czy ścieżka jest poprawna, i pozwala wpisać własną.

## Uruchomienie

Pobierz repozytorium (Code → Download ZIP), rozpakuj w stałe miejsce i:

- **Windows 11:** kliknij dwukrotnie `NgcFarm-Update.cmd`. Jeśli nie ma Pythona 3.9+, plik zaproponuje
  instalację przez winget.
- **SteamOS (tryb pulpitu):** raz uruchom w Konsoli `./ngcfarm-update.sh --shortcut`.
  Na pulpicie i w menu pojawi się skrót „NgcFarm: aktualizuj addony”. Python jest już w systemie.

## Gdzie szuka gry

- Windows: rejestr i typowe foldery na wszystkich dyskach.
- SteamOS: prefiksy Protona we wszystkich bibliotekach Steam, Lutris, Heroic, Bottles, Faugus, `~/.wine`, karty SD i inne dyski.
- `s` w pytaniu o ścieżkę przeszukuje dyski dokładnie. Można też podać folder `World of Warcraft`,
  `_forever_` albo `AddOns`.

Potwierdzona ścieżka jest zapamiętywana; przy następnym uruchomieniu wystarczy Enter.

## Co robi

- Nowe repozytoria `NgcFarm_*` z wydaniem wykrywa sam. O instalację brakujących addonów pyta raz.
- Sprawdza sumę SHA-256, listę plików i wersję paczki, zanim cokolwiek zmieni.
- Podmienia cały folder addonu. Trzy ostatnie wersje zostają w `Interface/.ngcfarm-updater/backups`.
- Nie rusza innych addonów, ustawień (`WTF`), wersji nowszych niż na GitHubie ani folderów, które są
  dowiązaniem lub repozytorium git.

## Samoaktualizacja

Przy starcie aktualizator sprawdza gałąź `main` tego repozytorium. Jeśli `VERSION` w `ngcfarm_update.py`
jest tam wyższa, podmienia swoje pliki i uruchamia się ponownie. Bez sieci działa dalej w obecnej wersji.
Kopii pobranej przez `git clone` nie zmienia, tylko przypomina o `git pull`.

## Opcje

| Opcja | Działanie |
|---|---|
| `--check` | tylko pokaż, co jest do aktualizacji |
| `--path FOLDER` | użyj tej ścieżki, bez skanowania |
| `--rescan` | szukaj gry od nowa |
| `--yes` | bez pytań (aktualizuje tylko zainstalowane) |
| `--all` | zainstaluj też brakujące addony |
| `--force` | pozwól zastąpić wersję nowszą niż na GitHubie |
| `--rollback ADDON ...` | przywróć ostatnią kopię |
| `--no-self-update` | nie aktualizuj samego aktualizatora |
| `--version` | pokaż wersję |
| `--shortcut` | utwórz skrót (SteamOS) |

Testy: `python3 -m unittest`
