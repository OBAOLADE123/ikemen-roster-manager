# Ikemen GO / MUGEN Roster Manager

A desktop app for installing, arranging and removing characters and stages in **Ikemen GO** and **MUGEN**, without editing `select.def` or `system.def` by hand.

![Roster Manager — select screen editor with live preview](docs/preview.png)

## Features

- **One-click installs** from `.zip` files. `.7z` and `.rar` work through 7-Zip, WinRAR or Windows' built-in `tar`. Extracted folders work too.
  - Detects characters and stages automatically, or you can force *everything is a character* / *everything is a stage*.
  - If an archive has no folder of its own, a folder named after the archive is created.
  - A review screen comes before anything is copied: rename folders, pick the `.def`, skip items, and choose what happens when a folder already exists.
  - Stage file paths (`spr`, `bgmusic`) are fixed automatically after a loose stage is moved into its own folder.
  - Archives with Japanese (Shift-JIS) file names extract correctly.
- **select.def editor**
  - Add, remove and reorder with drag-and-drop. Empty slots, Random, home stages and parameters. Undo and redo.
  - Comments and lines you don't touch stay exactly as they were.
- **Several characters in one slot** (Ikemen GO): select characters and click *Share One Slot*, or drag one onto a shared slot.
  - Supports both the older `slot = { … }` syntax and the newer `slot { … }` syntax, and detects which one your files use.
- **Live select-screen preview** from your screenpack's `system.def`.
  - Shows real character portraits, the P1/P2 portrait and name positions, and warns about overflowing slots or a grid that goes off-screen.
  - Edit rows, columns, cell size, spacing and position, or let **Auto-Fit** find the largest cells that fit a screen area you choose.
  - Drag cells in the preview to rearrange the roster.
- **Safe delete**: characters and stages go to the Recycle Bin, and their `select.def` entries are removed in the same step.
- **Automatic backups** of `select.def` and `system.def` before every save, which you can restore from inside the app.

## Requirements

- Windows, Linux or macOS
- [Python 3.8+](https://www.python.org/downloads/). On Windows, tick **"Add python.exe to PATH"**. Tkinter is included in the python.org installer.
- Optional: [7-Zip](https://www.7-zip.org/) for `.7z` and `.rar` archives

There are no other dependencies.

## Getting started

1. Download this repository (**Code → Download ZIP**) and unzip it anywhere.
2. Double-click **`Run Manager.bat`**. On Linux or macOS, run `./run_manager.sh`.
3. Click **Open Game Folder…** and choose your Ikemen GO or MUGEN folder, the one containing `chars/`, `stages/` and `data/`.

You can also drag archives onto `Run Manager.bat` to install them straight away.

### Make a standalone .exe (optional)

Double-click **`Build EXE.bat`**. It installs PyInstaller and builds `dist/Ikemen Roster Manager.exe`.

## How to use it

| Tab | What you can do |
| --- | --- |
| **Characters** | Install archives or folders, add to or remove from the select screen, delete, open the folder, search |
| **Stages** | Install, add to or remove from the stage select, delete (files other stages use are kept), fix broken file paths |
| **Select Screen** | Edit the roster on the left; preview and resize the grid on the right. **Save Changes** (Ctrl+S) writes `select.def` and the grid. |

Preview colours: **purple** = shared slot, **gold** = Random, **red** = character not installed, dashed = empty.

## Notes

- Ikemen GO and MUGEN don't scroll the select grid. Anything past *rows × columns* doesn't show in-game, and the preview tells you when that happens.
- Empty slots are written as `blank` by default. Any name that isn't a character folder leaves the box empty. You can change the word in **Settings**.
- If shared-slot characters don't cycle in-game, switch **Settings → Shared-slot syntax**. The app offers to convert your existing shared slots.
- Screenpacks with their own `select.def` are found through `system.def`, or you can set the path in **Paths…**
- Backups are stored in `<game folder>/_manager_backups/`.

## License

[MIT](LICENSE)
