# Changelog

All notable changes to Ikemen GO / MUGEN Roster Manager.

## 1.5.3 — 2026-12-23
**Fixed**
- **On small screens (like 1366×768 laptops) the Select Screen tab's grid settings were cut off and couldn't be reached** (reported by ScoopsAhoy). Now:
  - the window opens at a size that fits the screen, instead of a fixed 1500×940;
  - the grid settings sit below the preview with a **draggable divider**, and they **scroll** (scrollbar or mouse wheel) when there isn't room, so they're always reachable;
  - the preview shrinks to make room, and on short screens the preview and the log pane start smaller.

## 1.5.2 — 2026-12-20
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

## 1.5.1 — 2026-12-16
**Added**
- **Fix All Paths…** on the Stages tab checks every stage at once, with no need to select them first. It lists which stages have broken file paths and how many each has, then fixes them all in one go. Each stage's .def is backed up first. Stages whose files are missing from their folder entirely are listed in the log, because those can't be fixed automatically.
- **Ctrl+A** selects every stage on the Stages tab, and every character on the Characters tab.
- Clicking **Fix File Paths** with nothing selected offers to fix all stages instead.

**Changed**
- Fixing many stages is faster, because stages that share a folder (like loose .def files in `stages/`) only search that folder once.
- Fixing several stages ends with a one-line summary in the log.

## 1.5.0 — 2026-12-15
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

## 1.4.1 — 2026-12-11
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

## 1.4.0 — 2026-12-11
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

## 1.3.1 — 2026-12-09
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

## 1.3.0 — 2026-12-09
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

## 1.2.0 — 2026-12-08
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

## 1.1.0 — 2026-12-08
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

## 1.0.0 — 2026-12-07 (first release)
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
