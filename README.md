# NgcFarm Updater

Installs and updates the NgcFarm family of World of Warcraft addons from their GitHub releases.
Works on SteamOS and Windows 11. It finds the game by itself, asks whether the path is correct
and lets you enter your own. The program's messages are in Polish.

## Getting started

Download this repository (Code → Download ZIP), unpack it to a permanent place, then:

- **Windows 11:** double-click `NgcFarm-Update.cmd`. If Python 3.9+ is missing, it offers to install
  it with winget.
- **SteamOS (Desktop Mode):** run `./ngcfarm-update.sh --shortcut` once in Konsole. It adds a shortcut
  named "NgcFarm: aktualizuj addony" to the desktop and the application menu. Python is already
  part of the system.

## Where it looks for the game

- Windows: the registry and the usual folders on all drives.
- SteamOS: Proton prefixes in all Steam libraries, Lutris, Heroic, Bottles, Faugus, `~/.wine`,
  SD cards and other disks.
- Answer `s` when asked for a path to search the disks thoroughly. You can also enter the
  `World of Warcraft`, `_forever_` or `AddOns` folder yourself.

The confirmed path is remembered; next time just press Enter.

## What it does

- Finds new `NgcFarm_*` repositories with a release by itself. It asks once whether to install missing addons.
- Checks the SHA-256 sum, file list and version of every package before changing anything.
- Replaces the whole addon folder. The last three versions are kept in `Interface/.ngcfarm-updater/backups`.
- Leaves alone other addons, game settings (`WTF`), versions newer than the one on GitHub, and folders
  that are links or git repositories.

## Self-update

On start the updater checks the `main` branch of this repository. If `VERSION` in `ngcfarm_update.py`
is higher there, it replaces its own files and restarts. Without a connection it keeps working in the
current version. A copy made with `git clone` is not changed; you only get a reminder to run `git pull`.

## Options

| Option | Effect |
|---|---|
| `--check` | only show what can be updated |
| `--path FOLDER` | use this path, no scanning |
| `--rescan` | search for the game again |
| `--yes` | no questions (updates installed addons; installs all if there are none) |
| `--all` | also install missing addons |
| `--force` | allow replacing a version newer than the one on GitHub |
| `--rollback ADDON ...` | restore the last backup |
| `--no-self-update` | do not update the updater itself |
| `--version` | show the version |
| `--shortcut` | create a shortcut (SteamOS) |

Tests: `python3 -m unittest`
