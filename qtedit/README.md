# qtedit

qtedit is Komodo Edit 12.10 rebuilt on Qt 6 (PySide6) and Scintilla. It
keeps Komodo's look, menus, keybindings, preferences and code
intelligence, and adds the IDE parts Komodo Edit left out: a debugger and
Git. Komodo's XULRunner frontend stays in this repository as the
reference; qtedit reads its skin, menus and language data from the tree
around it.

![Places next to Komodo 12.10](docs/reference/komodo-12.10-places.png)

## Running it

qtedit needs Python 3.11 or newer and runs from this checkout:

```sh
cd qtedit
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/python -m qtedit [files...]
```

On Windows the venv's interpreter is `.venv\Scripts\python.exe`; the
rest is the same.

`qtedit --help` lists Komodo's command line options: `-l 42` or
`file.py#42` opens at a line, `-s 1,5-2,15` selects a range, `-n` opens a
new window. A second `qtedit` for the same profile hands its files to the
one already running and exits.

Some features use programs from the system when they are installed:

| Feature | Needs |
|---|---|
| Check Spelling | Enchant 2 and Hunspell dictionaries |
| Go debugging | delve (`dlv`) |
| Ruby debugging | Ruby 3.1 or newer (the bundled debug gem) |
| PHP debugging | Xdebug, connecting to qtedit's DBGP listener |
| Node.js debugging | Node.js; qtedit downloads Microsoft's js-debug 1.151.0 (MIT) once, after asking |
| Remote server passwords | a keyring (Secret Service, KWallet, macOS Keychain, Windows Credential Locker) |
| Source Control | `git` |

Python debugging comes with qtedit (debugpy is a dependency) and runs the
program under the interpreter chosen in the preferences.

## What is there

The menus, side panes, toolbars, dialogs and preferences follow Komodo
Edit 12.10. Beyond that:

- **Debugger** (Debug menu and toolbar): Python, Go, Ruby, PHP and Node.js
  with breakpoints, conditions, hit counts, exception breakpoints, watched
  variables, call stack, the Inspect shell and Listen for Debugging
  Connections, also through a DBGP proxy (pydbgpproxy).
- **Source Control** (File menu, after Refresh Status, where Komodo IDE
  has it, and in the editor's context menu): diff, blame in the editor
  margin, a branch manager (check out, create, rename, delete, merge) and
  a window that resolves merge conflicts block by block. The Git pane
  and the blame follow commits and checkouts made outside qtedit.
- **Remote files** over SFTP, SCP and FTP. Server passwords live in the
  system keyring; passwords from an older `servers.json` move there on the
  first start. With "Detect when networked files are changed outside
  the environment" on, remote files are checked in the background.
  Places opens remote folders too (Open Remote Directory).
- **Add-ons** in Python, modeled on Komodo's add-on SDK: see
  [docs/addons.md](docs/addons.md).

Left out on purpose:

- Macros other than recorded ones (and the calls add-ons register):
  hand-written Komodo macros use its JavaScript API (`ko.*`) or XPCOM,
  which qtedit doesn't have.
- Debugger spawnpoints: Komodo IDE had them for Tcl only, and qtedit has
  no Tcl debugger.
- Preferences tied to Mozilla or Python 2 (`ui.classic.mode`, the
  SpiderMonkey and Mozilla CSS lint options, pychecker).
- 13 of Komodo's 392 commands, which do nothing in Komodo 12.10 either
  (no controller handles them) and whose work other commands do now: the
  six toolbar toggles from before Komodo 9 (`cmd_viewedittoolbar` and the
  like) and the Komodo 5 project commands (`cmd_addNewFile`,
  `cmd_addNewFileFromTemplate`, `cmd_addFolderPart`,
  `cmd_addRemoteFilePart`, `cmd_importFromFS_Project`,
  `cmd_reimportFromFS_Project`, `cmd_projectOpenRemoteProject`). Every
  other command works under its Komodo name, so key schemes and your own
  key bindings reach it. Three that are dead in Komodo do something here:
  `cmd_printSetup` (Page Setup), `cmd_tabstopClear` (drops leftover
  snippet fields) and `cmd_toolboxExportPackage` (Export as Zip File).

## Tests

```sh
cd qtedit
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q -p no:warnings tests
.venv/bin/python -m flake8 qtedit tests tools
```

`tox` runs the same plus coverage and `pip-audit`. The whole suite takes
about a quarter of an hour. Tests never touch the user's git config,
keyring, SSH agent or `known_hosts`.

## Snap

```sh
cd qtedit
./tools/build_snap.sh
sudo snap install --devmode komodoedit-qt_0.0.1_amd64.snap
```

`build_snap.sh` packs only files that git tracks, so commit new files
first. It copies the parts of the Komodo tree qtedit reads into the snap
(`tools/stage_komodo_data.py`).

## Windows

```bat
cd qtedit
python tools\build_windows.py --installer
```

Run it with the Windows Python to ship (3.11 or newer, from python.org or
the nuget package). It builds `build-windows\qtedit`, a folder that runs
wherever it is copied: a copy of that interpreter with qtedit and its
dependencies, the Komodo data, and `qtedit.exe` to start it. Beside it go
`qtedit.zip` and, with `--installer` and Inno Setup 6 or 7 installed,
`qtedit-0.0.1-setup.exe`. The installer works without administrator
rights and adds Start Menu and Desktop shortcuts, `qtedit` on PATH, and
the Komodo project, package and tool file types.

It runs where Qt 6.12 does: Windows 10 (1809 or newer) and Windows 11,
x64; on ARM64 Windows 11 the x64 build runs emulated. Qt 6.12 is the
last Qt release for Windows 10.

The test suite runs on Windows too. Under Wine it needs the Windows
Python, `QT_QPA_PLATFORM=offscreen` set from inside Python (Wine does not
pass `QT_*` variables on) and an `icuuc.dll` beside `python.exe`, which
Qt loads and Wine lacks.

## macOS

`pip install -e .` and `python -m qtedit`, as on Linux. Komodo's Mac
keybinding schemes apply (Command is "Meta" in a `.kkf`), commands with
"Run in a new console" open in Terminal, and the Memory Usage panel reads
the processes through `ps` and libproc. No macOS package is built yet.

## Keybinding schemes and UDL lexers

Both come from the Komodo sources, no Komodo build needed:
`tools/build_keybinding_schemes.py` preprocesses `src/schemes` for each
platform (`skin/komodo12/schemes`, `-win`, `-mac`), and
`tools/build_udl_lexers.py` compiles `src/udl/udl` with qtedit's port of
Komodo's luddite into `qtedit/udl/lexers`. The tests check that the
shipped files are what the tools make.

## CI

`.github/workflows/qtedit.yml` runs flake8 and the suite on Linux
(Python 3.11 and 3.14), Windows and macOS, and builds the Windows
installer.

## Comparing with Komodo 12.10

`docs/reference/` holds screenshots of Komodo 12.10 that qtedit was
matched against pixel by pixel. Colors, sizes and spacing come from
Komodo's own compiled skin (`qtedit/skin/komodo12/`) wherever Qt allows.
What still differs is text rendering: Qt hints and positions glyphs to
whole pixels, so a label can come out a pixel or two wider than in Gecko.
