#!/usr/bin/env python3
"""Aktualizator addonow z rodziny NgcFarm (GitHub -> Interface/AddOns).

SteamOS / Linux i Windows 11, Python 3.9+, bez dodatkowych bibliotek.
"""
import argparse
import concurrent.futures
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

VERSION = '1.1.1'  # raising it on main makes every copy update itself
OWNER = 'wojen616'
HERE = Path(__file__).resolve().parent
SELF_REPO = 'ngcfarm_updater'
SCRIPT = 'ngcfarm_update.py'
# The script goes last: when an earlier file fails, the version stays old and the next start tries again.
SELF_FILES = ['README.md', 'ngcfarm-update.sh', 'NgcFarm-Update.cmd', SCRIPT]
# Used when the repository list cannot be read; new NgcFarm_* repositories are found automatically.
KNOWN = ['NgcFarm', 'NgcFarm_Bags', 'NgcFarm_Buff', 'NgcFarm_Destroyer', 'NgcFarm_Finances', 'NgcFarm_Mailer',
         'NgcFarm_Restocker', 'NgcFarm_Switcher']
# Old folder names: both versions side by side would clash in the game.
OLD_NAMES = {'NgcFarm_Destroyer': 'NgcDestroyer', 'NgcFarm_Finances': 'NgcFinances'}
NAME_RE = re.compile(r'NgcFarm(?:_[A-Za-z0-9]+)?')
TAG_RE = re.compile(r'build-(\d+\.\d+\.\d+(?:[-.][0-9A-Za-z.-]+)?)-([0-9a-f]{7})')
FLAVOR_RE = re.compile(r'_[a-z0-9_]+_', re.IGNORECASE)
EXE_RE = re.compile(r'wow[a-z-]*\.exe', re.IGNORECASE)
GAME_FLAVOR = '_forever_'  # the client these addons are made for
MAX_BYTES = 100 * 1024 * 1024
KEEP_BACKUPS = 3
WORK_DIR = '.ngcfarm-updater'  # inside Interface: same disk as AddOns, not read by the game
WINDOWS = os.name == 'nt'


class UpdateError(Exception):
    """Problem with a message for the user."""


# ---------------------------------------------------------------- config

def config_path():
    if WINDOWS:
        base = os.environ.get('APPDATA') or Path.home() / 'AppData/Roaming'
    else:
        base = os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config'
    return Path(base) / 'ngcfarm-updater' / 'config.json'


def load_config():
    try:
        data = json.loads(config_path().read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(data):
    path = config_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix('.tmp')
        temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')
        os.replace(temp, path)
    except OSError as error:
        print(f'Uwaga: nie udało się zapisać konfiguracji ({error}).')


# ---------------------------------------------------------------- finding the game

def subdirs(path):
    """Real subfolders (no links); unreadable folders count as empty."""
    try:
        with os.scandir(path) as entries:
            return [e for e in entries if e.is_dir(follow_symlinks=False)]
    except OSError:
        return []


def child(path, name):
    """Child folder, ignoring letter case (Wine does the same, Linux does not)."""
    if (path / name).is_dir():
        return path / name
    try:
        for entry in path.iterdir():
            if entry.name.lower() == name.lower() and entry.is_dir():
                return entry
    except OSError:
        pass
    return path / name


def is_flavor(path):
    """Folder of one game version, e.g. _forever_: holds Wow*.exe."""
    try:
        return any(EXE_RE.fullmatch(name) for name in os.listdir(path))
    except OSError:
        return False


def flavors(root):
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    return [Path(root) / n for n in names if FLAVOR_RE.fullmatch(n) and is_flavor(Path(root) / n)]


def addons_of(flavor):
    return child(child(flavor, 'Interface'), 'AddOns')


def resolve_input(path):
    """AddOns folders meant by a path to WoW, a game version, Interface or AddOns."""
    path = Path(path)
    if not path.is_dir():
        return []
    if path.name.lower() == 'addons':
        return [path]
    if path.name.lower() == 'interface':
        return [child(path, 'AddOns')]
    if is_flavor(path):
        return [addons_of(path)]
    found = flavors(path)
    if not found:
        found = flavors(child(path, 'World of Warcraft'))
    return [addons_of(f) for f in found]


def walk_for_games(root, depth):
    """WoW folders below root, recognised by content, whatever they are called."""
    skip = {'windows', '$recycle.bin', 'system volume information', 'node_modules', 'proc', 'sys', 'dev',
            '.git', '.cache', 'shadercache', 'winsxs', WORK_DIR}
    stack = [(str(root), depth)]
    while stack:
        path, left = stack.pop()
        children = subdirs(path)
        if any(FLAVOR_RE.fullmatch(c.name) for c in children) and flavors(path):
            yield Path(path)
            continue
        if left > 0:
            stack.extend((c.path, left - 1) for c in children if c.name.lower() not in skip)


def windows_drives():
    import ctypes
    kernel = ctypes.windll.kernel32
    mask = kernel.GetLogicalDrives()
    letters = [chr(65 + i) for i in range(26) if mask >> i & 1]
    # 2 = removable, 3 = fixed; network drives and CDs are left out
    return [Path(f'{x}:\\') for x in letters if kernel.GetDriveTypeW(f'{x}:\\') in (2, 3)]


def windows_registry():
    import winreg
    found = []

    def value(key, name):
        try:
            data = winreg.QueryValueEx(key, name)[0]
            return data if isinstance(data, str) else ''
        except OSError:
            return ''

    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for base in ('SOFTWARE\\WOW6432Node', 'SOFTWARE'):
            try:
                with winreg.OpenKey(hive, base + '\\Blizzard Entertainment\\World of Warcraft') as key:
                    found.append(value(key, 'InstallPath'))
            except OSError:
                pass
            try:
                with winreg.OpenKey(hive, base + '\\Microsoft\\Windows\\CurrentVersion\\Uninstall') as key:
                    for index in range(winreg.QueryInfoKey(key)[0]):
                        try:
                            with winreg.OpenKey(key, winreg.EnumKey(key, index)) as item:
                                if 'world of warcraft' in value(item, 'DisplayName').lower():
                                    found.append(value(item, 'InstallLocation'))
                        except OSError:
                            continue
            except OSError:
                pass
    return [Path(p.strip('"')) for p in found if p]


def steam_libraries(home):
    libraries = []
    for steam in (home / '.local/share/Steam', home / '.steam/steam', home / '.steam/root',
                  home / '.var/app/com.valvesoftware.Steam/.local/share/Steam'):
        if not steam.is_dir():
            continue
        libraries.append(steam)
        try:
            text = (steam / 'steamapps/libraryfolders.vdf').read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        libraries += [Path(p.replace('\\\\', '\\')) for p in re.findall(r'"path"\s+"([^"]+)"', text)]
    return libraries


def linux_drive_roots(home):
    """drive_c of every Wine/Proton prefix in the usual places, and SD cards / other disks."""
    prefixes = []
    for library in steam_libraries(home):
        prefixes += [Path(e.path) / 'pfx' for e in subdirs(library / 'steamapps/compatdata')]
    prefixes.append(home / '.wine')
    for parent in ('Games', 'Games/Heroic/Prefixes', 'Games/Heroic/Prefixes/default', 'Faugus', '.local/share/wineprefixes',
                   '.local/share/bottles/bottles', '.var/app/com.usebottles.bottles/data/bottles/bottles'):
        for entry in subdirs(home / parent):
            prefixes += [Path(entry.path), Path(entry.path) / 'pfx']
    roots = [p / 'drive_c' for p in prefixes if (p / 'drive_c').is_dir()]
    roots += [home, home / 'Games']
    return roots + linux_disks()


def linux_disks():
    disks = []
    for parent in ('/run/media', '/media', '/mnt'):
        for entry in subdirs(parent):
            disks.append(Path(entry.path))
            disks += [Path(e.path) for e in subdirs(entry.path)]
    return disks


def scan(deep=False):
    """AddOns folders of the WoW installations found, the most likely first."""
    home = Path.home()
    games = []
    roots = windows_drives() if WINDOWS else linux_drive_roots(home)
    if WINDOWS:
        for path in windows_registry():
            games += [path, path.parent]  # the registry may point at _retail_ itself
    for root in roots:
        for parent in ('Program Files (x86)', 'Program Files', '', 'Games', 'Gry', 'Blizzard', 'Battle.net'):
            games.append(root / parent / 'World of Warcraft')
    if deep:
        places = roots if WINDOWS else [home] + linux_disks()
        for place in places:
            print(f'  przeszukuję {place} ...', flush=True)
            games += walk_for_games(place, 6 if WINDOWS else 11)
    found, seen = [], set()
    for game in games:
        for flavor in flavors(game):
            key = os.path.normcase(os.path.realpath(flavor))
            if key not in seen:
                seen.add(key)
                found.append(addons_of(flavor))
    return sorted(found, key=lambda a: (not (a / 'NgcFarm').is_dir(), a.parent.parent.name.lower() != GAME_FLAVOR))


# ---------------------------------------------------------------- questions

def ask(prompt):
    try:
        return input(prompt).strip()
    except EOFError:
        raise UpdateError('Brak odpowiedzi (wejście zamknięte). Bez pytań: --yes, ewentualnie z --path.') from None


def confirm(prompt, default=True):
    while True:
        answer = ask(f'{prompt} [{"T/n" if default else "t/N"}]: ').lower()
        if not answer:
            return default
        if answer in ('t', 'tak', 'y', 'yes'):
            return True
        if answer in ('n', 'nie', 'no'):
            return False
        print('Wpisz t (tak) albo n (nie).')


def clean_path(text):
    """Path as typed, pasted or dropped on the terminal."""
    text = text.strip()
    if len(text) > 1 and text[0] == text[-1] and text[0] in '"\'':
        text = text[1:-1]
    if text.startswith('file://'):
        text = urllib.request.url2pathname(text[7:])
    if not WINDOWS and not os.path.isdir(os.path.expanduser(text)):
        text = re.sub(r'\\(.)', r'\1', text)  # "World\ of\ Warcraft"
    return Path(os.path.expandvars(os.path.expanduser(text)))


def describe(addons):
    version = toc_version(addons / 'NgcFarm', 'NgcFarm')
    note = f'NgcFarm {version}' if version else 'bez NgcFarm'
    return f'{addons}  ({note})'


def choose_from(found):
    """Chosen folder, or None when the user wants something else."""
    if len(found) == 1:
        print(f'\nZnaleziona instalacja:\n  {describe(found[0])}')
        return found[0] if confirm('Czy to poprawna ścieżka?') else None
    print('\nZnalezione instalacje:')
    for number, addons in enumerate(found, 1):
        print(f'  {number}. {describe(addons)}')
    while True:
        answer = ask('Numer właściwej (Enter = 1, n = żadna z nich): ').lower()
        if answer in ('n', 'nie'):
            return None
        if answer == '':
            return found[0]
        if answer.isdigit() and 1 <= int(answer) <= len(found):
            return found[int(answer) - 1]
        print(f'Wpisz liczbę od 1 do {len(found)} albo n.')


def choose_addons(saved=None):
    if saved and saved.parent.parent.is_dir():
        print(f'Zapamiętana ścieżka:\n  {describe(saved)}')
        if confirm('Czy to poprawna ścieżka?'):
            return saved
    print('\nSzukam instalacji World of Warcraft ...')
    found = scan()
    if not found:
        print('Nic w typowych miejscach.')
    while True:
        if found:
            chosen = choose_from(found)
            if chosen:
                return chosen
        print('\nPodaj folder gry (World of Warcraft, _forever_ albo AddOns).')
        answer = ask('Ścieżka (s = przeszukaj dokładnie dyski, q = koniec): ')
        if answer.lower() == 'q':
            raise UpdateError('Przerwano. Nic nie zmieniono.')
        if answer.lower() == 's':
            found = scan(deep=True)
            if not found:
                print('Nie znaleziono żadnej instalacji.')
        elif answer:
            found = resolve_input(clean_path(answer))
            if not found:
                print('To nie wygląda na folder WoW: brak podfolderu wersji (np. _forever_) z Wow.exe.')


# ---------------------------------------------------------------- GitHub

def fetch(url, limit=MAX_BYTES):
    """(final address, content)"""
    request = urllib.request.Request(url, headers={'User-Agent': 'ngcfarm-updater'})
    with urllib.request.urlopen(request, timeout=30) as response:
        if urllib.parse.urlsplit(response.geturl()).scheme != 'https':
            raise UpdateError('przekierowanie na nieszyfrowany adres')
        data = response.read(limit + 1)
        if len(data) > limit:
            raise UpdateError('plik jest za duży')
        return response.geturl(), data


def readable(error):
    if isinstance(error, urllib.error.HTTPError):
        return f'GitHub odpowiedział {error.code}'
    if isinstance(error, urllib.error.URLError):
        return f'brak połączenia z GitHubem ({error.reason})'
    if isinstance(error, PermissionError):
        return f'brak dostępu do pliku lub plik w użyciu ({error.filename})'
    return str(error) or type(error).__name__


def list_repos():
    try:
        repos = json.loads(fetch(f'https://api.github.com/users/{OWNER}/repos?per_page=100')[1])
        names = [r['name'] for r in repos if NAME_RE.fullmatch(r['name']) and not r.get('archived')]
    except (OSError, ValueError, KeyError, TypeError, UpdateError):
        names = []  # e.g. the hourly API limit; releases below do not use the API
    return KNOWN + sorted(set(names) - set(KNOWN))


def latest_release(name):
    """(version, commit, manifest) of the newest release, None when there is none."""
    # The web address redirects to the tag and, unlike the API, has no 60-per-hour limit.
    base = f'https://github.com/{OWNER}/{name}/releases'
    try:
        final = fetch(base + '/latest')[0]
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise
    tag = urllib.parse.unquote(final.rstrip('/').rsplit('/', 1)[-1])
    match = TAG_RE.fullmatch(tag)
    if not match:
        return None
    version, short = match.groups()
    stem = f'{base}/download/{tag}/{name}-{version}-{short}'
    manifest = json.loads(fetch(stem + '.json', 1024 * 1024)[1])
    if (manifest.get('name'), manifest.get('version'), manifest.get('tag')) != (name, version, tag):
        raise UpdateError('opis paczki nie pasuje do wydania')
    return version, stem + '.zip', manifest


def download(name):
    """(version, {relative path: content}) after checking the package; None without a release."""
    release = latest_release(name)
    if release is None:
        return None
    version, url, manifest = release
    data = fetch(url)[1]
    if hashlib.sha256(data).hexdigest() != manifest.get('sha256'):
        raise UpdateError('zła suma SHA-256 paczki')
    return version, unpack(name, version, data, manifest.get('files'))


def unpack(name, version, data, expected):
    files, total = {}, 0
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        if [e.filename for e in entries] != expected:
            raise UpdateError('zawartość paczki inna niż w opisie')
        for entry in entries:
            parts = entry.filename.split('/')
            if (len(parts) < 2 or parts[0] != name or re.search(r'[\\:*?"<>|\x00-\x1f]', entry.filename)
                    or any(p.startswith('.') or p.endswith(('.', ' ')) or not p for p in parts)):
                raise UpdateError(f'niedozwolona ścieżka w paczce: {entry.filename!r}')
            total += entry.file_size
            if total > MAX_BYTES:
                raise UpdateError('paczka jest za duża')
            files['/'.join(parts[1:])] = archive.read(entry)
    if parse_version(files.get(f'{name}.toc', b'')) != version:
        raise UpdateError('wersja w paczce inna niż w wydaniu')
    return files


# ---------------------------------------------------------------- installing

def parse_version(toc):
    match = re.search(rb'^##[ \t]*Version[ \t]*:[ \t]*(\S+)', toc, re.MULTILINE)
    return match.group(1).decode('utf-8', 'replace') if match else None


def toc_version(folder, name):
    try:
        return parse_version((folder / f'{name}.toc').read_bytes())
    except OSError:
        return None


def version_key(version):
    return tuple(int(n) for n in re.findall(r'\d+', version or '')[:3])


def same_files(folder, files):
    present = {p.relative_to(folder).as_posix() for p in folder.rglob('*') if not p.is_dir()}
    return present == set(files) and all((folder / rel).read_bytes() == data for rel, data in files.items())


def developer_copy(folder):
    is_junction = getattr(os.path, 'isjunction', lambda p: False)
    return folder.is_symlink() or is_junction(folder) or (folder / '.git').exists()


def rename(source, target):
    """os.rename with patience: on Windows antivirus or Explorer may hold a folder for a moment."""
    for attempt in range(5):
        try:
            return os.rename(source, target)
        except PermissionError:
            if not WINDOWS or attempt == 4:
                raise
            time.sleep(0.5)


def backup_dir(addons, name):
    return addons.parent / WORK_DIR / 'backups' / name


def backups(addons, name):
    return sorted((Path(e.path) for e in subdirs(backup_dir(addons, name)) if e.name.isdigit()),
                  key=lambda p: int(p.name))


def swap_in(addons, name, prepared):
    """Put the prepared folder in place; the previous one becomes a backup."""
    target = addons / name
    saved = None
    if target.exists():
        saved = backup_dir(addons, name) / str(time.time_ns())
        saved.parent.mkdir(parents=True, exist_ok=True)
        rename(target, saved)
    try:
        rename(prepared, target)
    except BaseException:
        if saved:
            rename(saved, target)
        raise


def install(addons, name, files):
    work = addons.parent / WORK_DIR
    work.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='stage-', dir=work))
    try:
        prepared = stage / name
        for rel, data in files.items():
            path = prepared / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        swap_in(addons, name, prepared)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    for old in backups(addons, name)[:-KEEP_BACKUPS]:
        shutil.rmtree(old, ignore_errors=True)


def rollback(addons, names):
    failed = False
    for name in names:
        saved = backups(addons, name)
        if not NAME_RE.fullmatch(name) or not saved:
            print(f'  BŁĄD {name}: brak kopii')
            failed = True
            continue
        before = toc_version(addons / name, name)
        try:
            if developer_copy(addons / name):
                raise UpdateError('to dowiązanie albo repozytorium git')
            swap_in(addons, name, saved[-1])
        except (OSError, UpdateError) as error:
            print(f'  BŁĄD {name}: {readable(error)}')
            failed = True
            continue
        print(f'  {name}: {before or "brak"} -> {toc_version(addons / name, name)} (z kopii)')
    return 1 if failed else 0


def update(addons, config, args):
    print('\nSprawdzam GitHuba ...')
    names = list_repos()
    installed = [n for n in names if (addons / n).is_dir()]
    missing = [n for n in names if n not in installed]
    declined = config.get('declined', [])
    offered = missing if args.all else [n for n in missing if n not in declined]
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        jobs = {n: pool.submit(download, n) for n in names if n in installed or n in offered}
    changes, failed = [], False
    for name, job in jobs.items():
        folder = addons / name
        try:
            package = job.result()
            if package is None:
                if name in KNOWN:
                    raise UpdateError('brak wydania na GitHubie')
                offered = [n for n in offered if n != name]
                continue
            version, files = package
            old = OLD_NAMES.get(name)
            if old and (addons / old).is_dir():
                raise UpdateError(f'jest jeszcze stary folder {old}; najpierw przenieś go i jego zapisy')
            if name not in installed:
                changes.append((name, None, version, files))
                continue
            current = toc_version(folder, name)
            if developer_copy(folder):
                print(f'  {name}: pominięty (dowiązanie albo repozytorium git)')
            elif same_files(folder, files):
                print(f'  {name}: {version}, aktualny')
            elif version_key(current) > version_key(version) and not args.force:
                print(f'  {name}: pominięty, masz nowszą wersję {current} (GitHub: {version}; wymuś: --force)')
            else:
                changes.append((name, current or '?', version, files))
        except Exception as error:  # one bad addon must not stop the others
            print(f'  BŁĄD {name}: {readable(error)}')
            failed = True

    for name, current, version, _ in changes:
        if current == version:
            print(f'  {name}: {version}, pliki różnią się od wydania')
        else:
            print(f'  {name}: {current or "niezainstalowany"} -> {version}')
    if args.check:
        print('\nTylko sprawdzenie: nic nie zmieniono.')
        return 1 if failed else 0

    new = [c[0] for c in changes if c[1] is None]
    if new and not args.all:
        # Without questions only installed addons are updated, except on a fresh start.
        wanted = not installed if args.yes else confirm(f'\nZainstalować brakujące ({", ".join(new)})?')
        if not wanted:
            changes = [c for c in changes if c[1] is not None]
            if not args.yes:
                config['declined'] = sorted(set(declined) | set(new))
                save_config(config)
                print('Nie będę o nie więcej pytać. Instalacja później: --all')
    done = 0
    if changes:
        print('\nInstaluję ...')
        addons.mkdir(parents=True, exist_ok=True)
    for name, current, version, files in changes:
        try:
            install(addons, name, files)
            print(f'  {name} {version}: OK')
            done += 1
        except OSError as error:
            print(f'  BŁĄD {name}: {readable(error)}')
            failed = True
    if done:
        print(f'\nZaktualizowano: {done}. Kopie poprzednich wersji: {addons.parent / WORK_DIR / "backups"}')
        print('Jeśli WoW jest uruchomiony, uruchom go ponownie (samo /reload nie widzi nowych plików).')
    elif not failed:
        print('\nWszystko aktualne.')
    if failed:
        print('\nCzęść addonów pominięto z powodu błędów (powyżej). Pozostały bez zmian.')
    return 1 if failed else 0


# ---------------------------------------------------------------- the updater itself

def newer_self():
    """(version, {file: content}) when main on GitHub holds a newer updater, else None."""
    data = fetch(f'https://github.com/{OWNER}/{SELF_REPO}/archive/refs/heads/main.zip', 5 * 1024 * 1024)[1]
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        files = {name: archive.read(f'{SELF_REPO}-main/{name}') for name in SELF_FILES}
    match = re.search(rb"^VERSION = '(\d+\.\d+\.\d+)'", files[SCRIPT], re.MULTILINE)
    if not match:
        raise UpdateError('nieczytelna wersja aktualizatora')
    version = match.group(1).decode()
    return (version, files) if version_key(version) > version_key(VERSION) else None


def replace_self(version, files):
    stage = Path(tempfile.mkdtemp(prefix='.update-', dir=HERE))
    try:
        for name, data in files.items():
            (stage / name).write_bytes(data)
            if name.endswith('.sh'):
                (stage / name).chmod(0o755)
        # The new script must at least start here before it replaces this one.
        test = subprocess.run([sys.executable, str(stage / SCRIPT), '--version'], capture_output=True,
                              text=True, timeout=30)
        if test.returncode or test.stdout.strip() != version:
            raise UpdateError('nowa wersja się nie uruchamia')
        for name in SELF_FILES:
            if not (HERE / name).is_file() or (HERE / name).read_bytes() != files[name]:
                os.replace(stage / name, HERE / name)
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def self_update(check_only):
    """True when the files were replaced and the updater has to start again."""
    try:
        newer = newer_self()
        if not newer:
            return False
        version, files = newer
        if check_only or (HERE / '.git').exists():
            how = 'git pull' if (HERE / '.git').exists() else 'uruchom bez --check'
            print(f'Jest nowsza wersja aktualizatora: {VERSION} -> {version} ({how}).\n')
            return False
        replace_self(version, files)
        print(f'Zaktualizowano aktualizator: {VERSION} -> {version}\n', flush=True)
        return True
    except Exception as error:  # never a reason not to update the addons
        print(f'Aktualizator zostaje w wersji {VERSION}: {readable(error)}\n')
        return False


# ---------------------------------------------------------------- SteamOS shortcut

def make_shortcut():
    if WINDOWS:
        raise UpdateError('Na Windowsie: prawy przycisk na NgcFarm-Update.cmd -> Wyślij do -> Pulpit.')
    script = HERE / 'ngcfarm-update.sh'

    def quoted(value):
        value = re.sub(r'(["`$\\])', r'\\\1', str(value))
        return '"' + value.replace('\\', '\\\\').replace('%', '%%') + '"'

    text = '\n'.join(['[Desktop Entry]', 'Type=Application', 'Name=NgcFarm: aktualizuj addony',
                      f'Exec=konsole -e /bin/bash {quoted(script)}', 'Icon=system-software-update',
                      'Terminal=false', 'Categories=Game;', ''])
    desktop = Path.home() / 'Desktop'
    try:
        dirs = (Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'user-dirs.dirs').read_text()
        match = re.search(r'^XDG_DESKTOP_DIR="(.+)"', dirs, re.MULTILINE)
        if match:
            desktop = Path(match.group(1).replace('$HOME', str(Path.home())))
    except OSError:
        pass
    for folder in (desktop, Path.home() / '.local/share/applications'):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / 'ngcfarm-update.desktop'
        path.write_text(text, encoding='utf-8')
        path.chmod(0o755)
        print(f'Utworzono skrót: {path}')


# ---------------------------------------------------------------- main

def run(args):
    if args.shortcut:
        make_shortcut()
        return 0
    config = load_config()
    saved = Path(config['addons']) if isinstance(config.get('addons'), str) else None
    if args.path:
        found = resolve_input(clean_path(args.path))
        if not found:
            raise UpdateError(f'To nie jest folder WoW: {args.path}')
        if len(found) > 1:
            preferred = [a for a in found if a.parent.parent.name.lower() == GAME_FLAVOR]
            if len(preferred) != 1:
                raise UpdateError('Kilka wersji gry pod tą ścieżką. Podaj dokładną:\n  '
                                  + '\n  '.join(map(str, found)))
            found = preferred
        addons = found[0]
    elif args.yes:
        if saved and saved.parent.parent.is_dir():
            addons = saved
        else:
            found = scan()
            if len(found) != 1:
                raise UpdateError(f'Znalezione instalacje: {len(found)}. Wskaż właściwą przez --path:\n  '
                                  + '\n  '.join(map(str, found)))
            addons = found[0]
    else:
        addons = choose_addons(None if args.rescan else saved)
    addons = Path(os.path.abspath(addons))
    print(f'\nFolder addonów: {addons}')
    if addons.parent.parent.name.lower() != GAME_FLAVOR:
        print(f'Uwaga: addony NgcFarm są robione dla wersji {GAME_FLAVOR}.')
        if not (args.yes or args.check or confirm('Kontynuować mimo to?', default=False)):
            raise UpdateError('Przerwano. Nic nie zmieniono.')
    if config.get('addons') != str(addons) and not args.check:
        config['addons'] = str(addons)
        config.pop('declined', None)
        save_config(config)
    if args.rollback:
        return rollback(addons, args.rollback)
    return update(addons, config, args)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Aktualizator addonów NgcFarm z GitHuba')
    parser.add_argument('--path', help='folder WoW, wersji gry albo AddOns (bez skanowania)')
    parser.add_argument('--rescan', action='store_true', help='pomiń zapamiętaną ścieżkę i szukaj od nowa')
    parser.add_argument('--check', action='store_true', help='tylko pokaż, co jest do aktualizacji')
    parser.add_argument('--yes', action='store_true', help='bez pytań')
    parser.add_argument('--all', action='store_true', help='zainstaluj też brakujące addony rodziny')
    parser.add_argument('--force', action='store_true', help='pozwól cofnąć wersję nowszą niż na GitHubie')
    parser.add_argument('--rollback', nargs='+', metavar='ADDON', help='przywróć ostatnią kopię addonu')
    parser.add_argument('--shortcut', action='store_true', help='SteamOS: utwórz skrót na pulpicie i w menu')
    parser.add_argument('--no-self-update', action='store_true', help='nie aktualizuj samego aktualizatora')
    parser.add_argument('--version', action='version', version=VERSION)
    parser.add_argument('--pause', action='store_true', help=argparse.SUPPRESS)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='replace')
    argv = sys.argv[1:] if argv is None else argv
    args = parser.parse_args(argv)
    try:
        if not (args.no_self_update or args.shortcut or args.rollback) and self_update(args.check):
            return subprocess.call([sys.executable, str(HERE / SCRIPT), *argv, '--no-self-update'])
        code = run(args)
    except KeyboardInterrupt:
        print('\nPrzerwano.')
        code = 130
    except (UpdateError, OSError) as error:
        print(f'\n{readable(error)}')
        code = 1
    if args.pause:
        try:
            input('\nNaciśnij Enter, aby zamknąć ...')
        except (EOFError, KeyboardInterrupt):
            pass
    return code


if __name__ == '__main__':
    sys.exit(main())
