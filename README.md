# Ikemen GO / MUGEN Roster Manager

A desktop app for installing, arranging and removing characters and stages in **Ikemen GO** and **MUGEN**, without editing `select.def` or `system.def` by hand.

![Roster Manager — select screen editor with live preview](docs/preview.png)

## Features

### Installing
- **One-click installs** from `.zip` files. `.7z` and `.rar` work through 7-Zip, WinRAR or Windows' built-in `tar`. Extracted folders work too.
- Detects characters and stages automatically, or you can force *everything is a character* / *everything is a stage*.
- If an archive has no folder of its own, a folder named after the archive is created.
- A review screen comes before anything is copied: rename folders, pick the `.def`, skip items, and choose what happens when a folder already exists.
- Stage file paths (`spr`, `bgmusic`) are fixed automatically after a loose stage is moved into its own folder.
- Archives with Japanese (Shift-JIS) file names extract correctly.

### Roster (`select.def`)
- Add, remove and reorder with drag-and-drop. Empty slots, Random, Replace, and Copy/Paste slots as `select.def` text. Undo and redo.
- **Properties editor** for every parameter MUGEN and Ikemen GO understand, grouped into tabs. Parameters it doesn't know go in a *Custom* tab, so nothing is lost. The editor covers:
  - home stage, music, arcade and survival order, `includestage`, plus the extra music settings for the final round, low life and victory
  - `hidden`, `exclude` and forced AI level
  - versus and victory screens, rounds, time, single and bonus
  - arcade and ratio paths
  - `unlock` (Lua)
  - `select`, `next` and `previous` for characters in a shared slot
- **Stage properties** for stages in the stage select list (music, unlock and more).
- **Several characters in one slot** (Ikemen GO): select characters and click *Share One Slot*, or drag one onto a shared slot.
  - Supports both the older `slot = { … }` syntax and the newer `slot { … }` syntax, and detects which one your files use.
- **Exclude from the grid** (Ikemen `exclude=1`): the character takes no cell but can still appear as an AI opponent.
- **Hidden characters** (`hidden=1/2/3`) are marked in the preview.
- **Locked cells**: lock a cell and its character stays put while you insert, move or remove others.
- Comments and lines you don't touch stay exactly as they were.

### Select screen preview (`system.def`)
- Drawn from your screenpack: the select background, the cell box sprite, the Random icon and every character's portrait.
- Follows the screenpack's scales and per-cell overrides (`cell.<col>-<row>.*`, wildcards included): offsets, spacing, scale, rotation, perspective projection and skips. Tilted or perspective grids look the same as in Ikemen GO.
- **Rows & Columns…**: give every row or column its own offset, spacing, size, tilt and perspective, with Blend, Centre and Stack tools to line perspective grids up.
- **Move / Resize Grid**: drag the grid around the preview, or resize it from its corners and edges like a window. Everything scales together.
- Shows the P1/P2 portrait and name positions, and warns about overflowing slots or a grid that goes off-screen.
- Edit rows, columns, cell size, spacing and position, or let **Auto-Fit** find the largest cells that fit a screen area you choose.
- **Zoom and pan**: use the mouse wheel, the − / + buttons or Ctrl +/−. **Zoom to Grid** fills the view with your grid and **Fit Screen** shows the whole screen. Drag empty space, or middle-drag, to pan.
- Drag cells in the preview to rearrange the roster. Hover a cell to see its details.

### Arcade order
- Characters grouped by arcade or survival order. You can change the order of many characters at once.
- **Max matches** editor for `arcade`, `team`, `timeattack` and `survival` in `[Options]`.
- **Make Arcade Boss…**: right-click a character in the Characters tab, the roster or the preview, or use the button in the Arcade Order tab. Then:
  - choose **Final boss** (the last fight) or **Sub-boss** (the fight before it)
  - pick the boss stage, or **Random stage**
  - optionally set boss music and, in Ikemen GO, hide the boss from the select screen
  - tick the modes the character is boss of: **Arcade**, **Team arcade** and, in Ikemen GO, **Survival**
  - it sets the order and max matches for you, and asks what to do if someone already holds that boss spot
- **Make Survival Boss… (Ikemen)**: the same tool with Survival pre-ticked.
  - Survival is normally endless (`survival.maxmatches = -1`), which never reaches a boss, so you choose how many survival fights come first. Then the boss.
  - MUGEN's survival mode picks opponents at random, so it can't have a boss.
  - **Remove Boss Status** turns the character back into a normal opponent

### Screenpacks, lifebars & modules
- **Install** screenpacks, lifebars and Ikemen GO modules with the same **Install Archive(s)…** button as characters. It detects what's inside automatically.
  - A screenpack goes to `data/<name>/` and a lifebar to `data/<name>/`. Fonts or files they need from elsewhere in the archive (like a `font/` folder) are copied alongside, so the engine finds them.
  - Modules go to `external/mods/`.
  - Characters that come in the same archive are installed into `chars/` as usual.
- **Mix and match**: give any screenpack any lifebar. **Choose Lifebar…** changes that screenpack's `[Files] fight =` line, with a backup first.
- **Test Launch** (Ikemen GO) starts the game with a screenpack and lifebar combination using the engine's `-r` / `-fight` options, without changing any files.
- **Make Default**, **Edit Its Roster** (open that screenpack's own `select.def`), **Open Folder**.
- **Uninstall** screenpacks and lifebars safely:
  - the built-in ones in `data/` and the game's default screenpack can't be removed by accident
  - screenpacks that use a lifebar you remove are switched to another lifebar you pick first
  - files go to the Recycle Bin by default
- **Modules (Ikemen GO)**: everything in `external/mods/`, with Enable/Disable and Uninstall.
  - Disabling uses the engine's own rule: files starting with `-` aren't loaded.
  - Re-enabling only undoes what the app renamed, so a module's own `-helper.lua` libraries stay as they are.

### Updates
- **Built-in updater**: checks this GitHub repo when the app starts (at most every 6 hours), and from **Help → Check for Updates…**
- When a newer version is available, it shows what's new and offers:
  - **Download & Install**: downloads the repo zip from GitHub, unzips it into the program's folder and restarts. Your previous `ikemen_manager.py` is kept as `ikemen_manager.py.bak`, and files of your own in that folder aren't touched.
  - **Download ZIP Only…**: downloads and unzips the update into a folder you choose, then opens it.
- **Skip This Version** stops reminders for that release. Turn off the start-up check in **Settings**.
- If you run the `.exe` build, use **Download ZIP Only…**, then rebuild the exe with `Build EXE.bat`.

### Game tools
- **Launch Game** (Ctrl+M).
- **Make This Screenpack the Default**: writes it into `save/config.ini`, `save/config.json` or `data/mugen.cfg`.
- **Open Screenpack (system.def)…** switches to another screenpack and its own `select.def`.
- **Safe delete**: characters and stages go to the Recycle Bin, and their `select.def` entries are removed in the same step.
- **Automatic backups** of `select.def`, `system.def` and the engine config before every save. You can restore them from inside the app.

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
| **Characters** | Install archives or folders, add to or remove from the select screen, find on the select screen, delete, open the folder, search |
| **Stages** | Install, add to or remove from the stage select, stage properties, delete (files other stages use are kept), fix broken file paths |
| **Select Screen** | Edit the roster on the left; preview and resize the grid on the right. Right-click any cell or row for more options. |
| **Screenpacks & Lifebars** | Install, mix and match, test-launch, make default and uninstall screenpacks and lifebars; enable, disable and uninstall Ikemen GO modules |
| **Arcade Order** | Group characters by arcade or survival order, set the order for many at once, edit max matches |

**Save Changes** (Ctrl+S) writes `select.def` and the grid.

Preview colours: **purple** = shared slot, **gold** = Random, **red** = character not installed, dashed = empty. **H1/H2/H3** marks a hidden character, and a padlock marks a locked cell.

### Shortcuts

| Keys | Action |
| --- | --- |
| Ctrl+S | Save changes |
| Ctrl+Z / Ctrl+Y | Undo / redo |
| Ctrl+O | Install archives |
| Ctrl+M | Launch the game |
| Ctrl+L | Lock or unlock the selected cell |
| Ctrl+C / Ctrl+V | Copy or paste slots (roster or preview) |
| Mouse wheel / Ctrl++ / Ctrl+− | Zoom the preview in or out |
| Ctrl+0 / Ctrl+G | Fit Screen / Zoom to Grid |
| Enter / double-click | Properties |
| Delete | Remove the selected slot |

## Notes

- Ikemen GO and MUGEN don't scroll the select grid. Anything past *rows × columns* doesn't show in-game, and the preview tells you when that happens.
- The screenpack art shows each background layer's first frame, without movement or video. Positions follow the screenpack's values, so treat the background as a close approximation.
- Empty slots are written as `blank` by default. Any name that isn't a character folder leaves the box empty. You can change the word in **Settings**.
- If shared-slot characters don't cycle in-game, switch **Settings → Shared-slot syntax**. The app offers to convert your existing shared slots.
- Locked cells are remembered by the app for each `select.def`. Nothing extra is written into your game files.
- Backups are stored in `<game folder>/_manager_backups/`.

## Publishing a new version (for the maintainer)

The updater compares `APP_VERSION` at the top of `ikemen_manager.py` on the **main** branch with the version the user is running. To release an update:

1. Raise `APP_VERSION`, for example from `1.2.0` to `1.2.1`.
2. Add a `## 1.2.1 — date` section at the top of `CHANGELOG.md`. The updater shows it to users.
3. Upload `ikemen_manager.py` and `CHANGELOG.md` to the main branch.

No GitHub Release is needed.

## Credits

- Made by **OBAOLADE123**.
- The visual select-screen editing features added in 1.1.0 were inspired by **[VSelect](https://vselect.neocities.org)** by *tunglashor*. They are the properties panel, locked cells, excluded characters, the order and max-matches editor, and the screenpack art preview. Roster Manager is a separate project written from scratch in Python; no VSelect code is included.

## Changelog

### 1.5.3 — 2026-12-23
**Fixed**
- **On small screens (like 1366×768 laptops) the Select Screen tab's grid settings were cut off and couldn't be reached** (reported by ScoopsAhoy). Now:
  - the window opens at a size that fits the screen, instead of a fixed 1500×940;
  - the grid settings sit below the preview with a **draggable divider**, and they **scroll** (scrollbar or mouse wheel) when there isn't room, so they're always reachable;
  - the preview shrinks to make room, and on short screens the preview and the log pane start smaller.

### 1.5.2 — 2026-12-20
**Fixed**
- **The select screen preview didn't match Ikemen GO 1.0 for tilted / perspective grids** (reported by splash). Ikemen GO changed what `focallength` means on 2026-12-06 (engine commits b2a041c9 and 1827036b):
  - **1.0 and older:** it's counted in 320×240 game units, and 0 means no perspective.
  - **Nightly builds since that date:** it's counted in the screenpack's own units, and 0 means a default of 512 game units.

  For a 1280×720 screenpack, the same number gives a perspective 3× stronger on nightly. The preview used to draw everything the nightly way; now it draws each version correctly.

**Added**
- **"Draw tilt / perspective like:"** (under the preview) picks the rules: **Auto** (default), **Ikemen GO 1.0 / older**, or **Nightly**. A note next to it shows which rules are used and why. Auto works it out from:
  1. the Ikemen GO .exe's build date (stamped into release builds)
  2. or `ikemen_updater_state.json` written by Ikemen GO Updater
  3. or, when neither is found, the 1.0 rules (the latest release)
- **Convert Focal Lengths…** makes a screenpack look the way it was made on the engine you use now:
  - "made for nightly → 1.0" divides every focallength by the screenpack scale (3 for 1280×720)
  - "made for 1.0 → nightly" multiplies by it

  It covers every focallength in system.def (grid cells, cursors, text…) but not backgrounds. A backup is made first.
- Rows & Columns' Centre and Stack tools, the Move / Resize box and "Zoom to Grid" all use the selected rules.

### 1.5.1 — 2026-12-16
**Added**
- **Fix All Paths…** on the Stages tab checks every stage at once, with no need to select them first. It lists which stages have broken file paths and how many each has, then fixes them all in one go. Each stage's .def is backed up first. Stages whose files are missing from their folder entirely are listed in the log, because those can't be fixed automatically.
- **Ctrl+A** selects every stage on the Stages tab, and every character on the Characters tab.
- Clicking **Fix File Paths** with nothing selected offers to fix all stages instead.

**Changed**
- Fixing many stages is faster, because stages that share a folder (like loose .def files in `stages/`) only search that folder once.
- Fixing several stages ends with a one-line summary in the log.

### 1.5.0 — 2026-12-15
**Added**
- **Rows & Columns…** (under the select grid) gives each row and each column its own settings. Asked for by splash on Discord. The settings are:
  - offset, spacing, scale
  - tilt (X/Y angle) and angle
  - projection, focal length
  - skip

  These are Ikemen GO's `cell.*-<row>.*` and `cell.<col>-*.*` overrides. The preview updates as you type, and an **All cells** line covers `cell.*-*`. The editor's tools are:
  - **Blend First → Last**: set the first and last row, and every row in between gets values that change evenly. This makes perspective "floor" grids easy.
  - **Centre**: lines every row (or column) up on their shared middle, measured on screen, so it works with tilt and perspective.
  - **Stack**: puts each row right under the one before it with the gap you choose, also measured on screen.
  - **Clear All**.
  - A warning when row and column lines overlap, since Ikemen GO uses only one line per cell.
- **Move / Resize Grid** (preview toolbar) draws a box with handles around the grid:
  - drag inside the box to move the grid, or use the arrow keys (Shift = 10)
  - drag a corner to resize it
  - drag an edge to stretch it
  - hold Shift on a corner to stretch freely

  Everything resizes together: position, cell size, spacing, portrait offset/scale, `cell.bg` / `cell.random` / `cell.slot` / cursor scales, and every per-row/column offset, spacing, scale and focal length. Perspective grids keep their look, and the side opposite the handle stays put.
- **Undo Grid** steps back through grid changes made by moving, resizing, Rows & Columns and its tools.

**Changed**
- **Save to system.def** also writes per-row/column settings and the sprite scales changed by resizing, and removes settings you cleared. A backup is made first, as always.
- `cell.size` is always saved as whole numbers, because the engines read it that way. On MUGEN, resizing also keeps position and spacing whole.
- The "grid goes off-screen" warning uses the grid as it's actually drawn, perspective included.

### 1.4.1 — 2026-12-11
**Fixed** (GitHub issue #1, reported by LuigiMario79)
- The select-screen preview now uses `cell.bg.scale`, so cell boxes are drawn at their real size instead of too big or too small. `cell.random.scale` is used for the Random icon too.
- **Per-cell overrides** (`cell.<column>-<row>.<setting>`) are now read, including wildcards such as `cell.*-0` (a whole row), `cell.3-*` (a whole column) and `cell.*-*`. Like the engine, the most specific match wins: exact cell, then column, then row, then `*-*`. Supported settings:
  - `offset`, `spacing` and `scale`
  - `facing`, `angle`, `xangle` and `yangle`
  - `projection` (`orthographic`, `perspective`, `perspective2`) and `focallength`
  - `skip`
- **Tilted and perspective cells** are drawn the way Ikemen GO draws them: the cell box, portrait and Random icon are rotated and projected onto their real shape. Tilted-floor grids like the default IKEMEN screenpack's now look right.
- Portraits are sized like in the engine: `portrait.scale` × the character's `portraitscale` × the screenpack's width ÷ the character's width (320 when not set). HD screenpacks no longer show portraits at the wrong size.
- Skipped cells follow the engine's rules:
  - a skip on an exact cell (`cell.2-0.skip = 1`) gets an automatic empty slot, so characters move past it
  - a skip on a whole row or column hides those cells, but they still use up roster entries
- **Zoom to Grid** frames the cells as they are actually drawn.

**Changed**
- **Fit portraits to cells** is now off by default (it's switched off once when you update) so the preview shows real portrait sizes. Turn it back on under the preview options if you prefer.
- The preview caption says how many per-cell override groups the screenpack uses.

### 1.4.0 — 2026-12-11
**Added**
- **Screenpacks & Lifebars tab** with three lists: Screenpacks, Lifebars and Modules (Ikemen GO). Suggested by mondoeggo on Discord.
- The installer recognises **screenpacks**, **lifebars** and **Ikemen GO modules**, alongside characters and stages:
  - screenpacks and lifebars go into `data/<name>/` (the folder is named after the archive if it has none)
  - files they refer to elsewhere in the archive, such as fonts in a separate `font/` folder, are copied in where the engine looks for them
  - modules go into `external/mods/`
  - the review screen can make a new screenpack the game's default, or put a new lifebar on the screenpack you have open
- **Mix and match lifebars**: **Choose Lifebar…** (on a screenpack) and **Use With Screenpack…** (on a lifebar) set the screenpack's `[Files] fight =`, with a backup first. The app warns when their resolutions differ.
- **Test Launch** (Ikemen GO) uses the engine's `-r` and `-fight` options to try a screenpack/lifebar combination without editing files.
- **Make Default** and **Edit Its Roster** for any screenpack.
- **Uninstall** for screenpacks, lifebars and modules (Recycle Bin by default). It refuses to remove the built-in screenpack/lifebar in `data/` and the game's default screenpack. Screenpacks still using a lifebar you remove are switched to a lifebar you choose.
- **Enable / Disable** for modules, using Ikemen GO's own rule that files starting with `-` aren't loaded. It keeps a record so re-enabling only restores the files the app renamed.
- **Launch with arguments** under the hood, so later features can start the game in specific setups.

**Changed**
- The install review screen counts every kind of item it found (characters, stages, screenpacks, lifebars, modules).
- `fight.def` files are now recognised as lifebars instead of "other".

### 1.3.1 — 2026-12-09
**Added**
- **Survival bosses (Ikemen GO)**: the boss tool now has **Arcade**, **Team arcade** and **Survival** checkboxes, plus a **Make Survival Boss…** menu entry. The Arcade Order tab's button becomes **Make Boss…** and follows the Arcade/Survival switch.
  - A survival boss uses `ordersurvival`.
  - Survival's endless setting (`-1`) is replaced by a number of fights you choose, followed by the boss, because the game never moves past an endless order.
- The updater can now **download and unzip** the update:
  - **Download & Install** fetches the repo zip, unzips it into the program's folder, keeps a `.bak` of the old script and restarts. If the zip can't be used, it falls back to updating just `ikemen_manager.py`.
  - **Download ZIP Only…** unzips the update into a folder you choose, which is also the option for the `.exe` build.

**Fixed**
- The update window's buttons could be pushed out of view by a long changelog. They're now pinned to the bottom, and the changelog scrolls.
- The changelog in the update window is shown formatted (headings, bullets, bold) instead of as raw Markdown.
- A parameter added to a line that already had `unlock=` was read by the game as part of the unlock condition. `unlock=` is now always written last on the line.
- **Remove Boss Status** now also clears a survival boss. When Team max matches doesn't exist yet, it's created from Ikemen's default of 4 normal fights.

### 1.3.0 — 2026-12-09
**Added**
- **Make Arcade Boss…**, available from the Characters tab, the roster, the preview's right-click menu, the Edit menu and the Arcade Order tab. It:
  - makes a character the **final boss** (arcade order 10, the last fight) or the **sub-boss** (order 9, the fight before it)
  - sets the boss stage from your installed stages, or **Random stage**, which leaves the stage empty so the game picks one each run
  - can set optional boss music
  - can hide the boss from the select screen in Ikemen GO (`exclude=1`), so it can't be picked but still fights you
  - updates `arcade.maxmatches` (and optionally `team.maxmatches`) so the boss fight is added after the normal fights
  - asks whether to replace or share the spot when another character is already that boss
  - adds the character to `select.def` if it isn't there yet
- **Remove Boss Status** turns a boss back into a normal opponent, and offers to put a hidden boss back on the grid.
- The Arcade Order tab labels order 10 as *Final boss* and order 9 as *Sub-boss*.

### 1.2.0 — 2026-12-08
**Added**
- **Zoom and pan in the select screen preview**:
  - zoom with the mouse wheel (it zooms toward the cursor), the − / + buttons, Ctrl+plus / Ctrl+minus, or the View menu
  - zoom range 25 % to 1200 %
  - **Fit Screen** (Ctrl+0) and **Zoom to Grid** (Ctrl+G)
  - pan by dragging empty space or with the middle mouse button
- **Auto-updater linked to this GitHub repository**:
  - checks the main branch at start-up (at most every 6 hours) and from **Help → Check for Updates…**
  - shows the new changelog entries, then offers **Update Now**, **Later** or **Skip This Version**
  - downloads the new version, checks that it's complete, keeps a `.bak` copy of the old version and restarts
  - the `.exe` build opens the GitHub page instead
- **Help → Open GitHub Page**, and a Settings option to turn off the start-up update check.

**Changed**
- Big screenpack backgrounds and portraits are drawn at a capped resolution and enlarged by Tk, and backgrounds are cropped to the visible area when zoomed in. Zooming stays responsive even with Screenpack art on.

### 1.1.0 — 2026-12-08
**Added**
- **Properties editor** for roster entries, with tabs:
  - *Common*: character, home stage, music, order, survival order, `includestage` (including Ikemen's "selectable but never random"), `hidden`, `exclude`, `ai`.
  - *Advanced*: versus and victory screens, rounds, time, single, bonus, arcade and ratio paths.
  - *Music*: final round, low life and victory.
  - *Slot*: `select`, plus `next` / `previous` for the classic syntax.
  - *Unlock*: a Lua editor.
  - *Custom*: any other parameters, plus the line's comment.
  - MUGEN folders only show the parameters MUGEN reads.
- **Stage properties** for stage-select entries (music, final/low-life/victory music, order, unlock, custom).
- **Exclude from grid / Restore** for Ikemen `exclude=1` characters. They no longer take a cell in the preview and are listed as *Excluded*.
- **Hidden characters** are marked H1, H2 or H3 in the preview. **View → Show Hidden Characters** controls whether you see them as the game does.
- **Locked cells** (Ctrl+L or right-click):
  - a locked cell's character stays in place when you insert, remove or move other slots
  - you can't drag into or out of a locked cell
  - *Fill empty slots first* skips locked cells
- **Arcade Order** tab with Arcade and Survival modes, bulk *Set Order of Selected*, and a **Max matches** editor for `[Options]`.
- **Screenpack art in the preview**: `[SelectBG]` layers (first frame, tiling, front and back layers), the background colour, `cell.bg.spr` and `cell.random.spr`.
- **Replace…**, **Copy / Paste** slots, **Find on Select Screen**, and cell details in the status bar when you hover.
- **Launch Game** (Ctrl+M), **Make This Screenpack the Default**, **Open Screenpack (system.def)…** and **Edit Engine Config**.
- Menu bar (File, Edit, Game, View, Help) and an About box.

**Changed**
- *Edit…* is now *Properties…*. It also opens with Enter or a double-click. Empty and Random slots can be turned into a character from there.
- Undo and redo now also cover `[Options]` changes.
- Editing max matches keeps the original number of values.

### 1.0.0 — 2026-12-07 (first release)
**Added**
- Install characters and stages from `.zip` (built in), `.7z`/`.rar` (via 7-Zip, WinRAR or Windows `tar`), `.tar.*` files, or an extracted folder. Archives packed inside archives are opened too.
- Automatic character/stage detection, with an option to treat everything as characters or as stages.
- A folder named after the archive is created when the archive has no folder of its own.
- Install review screen:
  - include or exclude items, rename the target folder, and choose the `.def`
  - choose what happens when a folder exists: keep both, replace, merge or skip
  - add characters at the end of the roster or into empty slots
  - add stages to the stage select
  - use a stage that came with a character as its home stage
- Automatic fixing of stage `spr` / `bgmusic` paths after moving loose stages, plus a **Fix File Paths** button.
- Correct extraction of Japanese (Shift-JIS) file names, and protection against archives that try to write files outside their folder.
- `select.def` editor:
  - reorder with ▲/▼ or drag-and-drop
  - add characters, empty slots or Random; edit, make empty and remove
  - undo and redo
  - a warning when an entry points to a character that isn't installed
  - comments and untouched lines kept byte-for-byte, in the file's own encoding and line endings
- Ikemen GO shared slots (**Share One Slot**, **Split Slot**, drag onto a slot), in both `slot = { … }` and `slot { … }` syntax, with auto-detection and an offer to convert existing slots when you change the syntax.
- Live select-screen preview from `system.def`:
  - character portraits read from the characters' sprite files (SFF v1 and v2, including the RLE8, RLE5, LZ5 and PNG formats)
  - P1/P2 portrait and name guides
  - Ikemen `cell.<col>-<row>.skip` / `.offset` support
  - overflow and off-screen warnings
  - drag to swap cells
- Grid editor for `[Select Info]`:
  - rows, columns, position, cell size, spacing, portrait offset and scale, empty boxes and wrapping
  - **+ Row**, **+ Column** and **Rows to Fit Roster**
  - **Auto-Fit** with screen-area presets
  - saves only the values you changed and keeps the cursor start cells inside the grid
- Safe delete of characters and stages (Recycle Bin by default). It removes their `select.def` entries, stage-select entries for stages inside a deleted character's folder, and home-stage references.
- Automatic backups before every save, plus a **Backups…** window to restore them.
- Detects Ikemen GO or MUGEN, and finds the active screenpack and its `select.def` from `save/config.ini`, `save/config.json` or `data/mugen.cfg`. **Paths…** lets you override them.
- Dark interface, a `Run Manager.bat` launcher (drag archives onto it to install), and `Build EXE.bat` for a standalone exe.

## License

[MIT](LICENSE)
