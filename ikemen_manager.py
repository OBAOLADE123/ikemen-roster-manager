#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ikemen GO / MUGEN Character & Stage Manager
==========================================

A graphical installer and manager for Ikemen GO and MUGEN characters and stages.

* Installs characters/stages from .zip (built in), .7z / .rar (via 7-Zip, WinRAR
  or Windows' built-in tar) or from an already extracted folder.
* Creates the character/stage folder (named after the archive) when the archive
  has no folder of its own.
* Detects automatically whether an archive holds characters or stages, or lets
  you force "everything is a character" / "everything is a stage".
* Edits select.def: add / remove / reorder / empty slots / random slots, put
  several characters into one slot (Ikemen GO "slot" feature), undo / redo.
* Edits the select grid in system.def ([Select Info]: rows, columns, cell size,
  spacing, position...) with a live preview of the select screen, including the
  characters' small portraits, so new slots never become a jumbled mess.
* Deletes characters and stages safely (Recycle Bin by default) and removes them
  from select.def in the same step.
* Every save of select.def / system.def is backed up first in
  <game>/_manager_backups/.

Needs only Python 3.8+ with Tkinter (included in the python.org Windows installer).
Run:  python ikemen_manager.py            (or double-click "Run Manager.bat")
You can also drag archives onto the script / exe to install them.
"""
from __future__ import annotations

import base64
import io
import copy
import datetime
import json
import math
import os
import queue
import re
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
import zipfile
import zlib
from pathlib import Path

APP_NAME = "Ikemen GO / MUGEN Character & Stage Manager"
APP_VERSION = "1.5.3"
IS_WIN = os.name == "nt"
GITHUB_REPO = "OBAOLADE123/ikemen-roster-manager"
GITHUB_BRANCH = "main"
REPO_URL = f"https://github.com/{GITHUB_REPO}"
RAW_BASE = f"https://raw.githubusercontent.com/{GITHUB_REPO}/{GITHUB_BRANCH}/"
ZIP_URL = f"https://github.com/{GITHUB_REPO}/archive/refs/heads/{GITHUB_BRANCH}.zip"
SETTINGS_FILE = Path.home() / ".ikemen_char_stage_manager.json"
JUNK_NAMES = {"__macosx", ".ds_store", "thumbs.db", "desktop.ini"}
ARCHIVE_EXTS = (".zip", ".7z", ".rar", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".tbz2", ".txz")
STAGE_FILE_EXTS = {".sff", ".mp3", ".ogg", ".wav", ".mid", ".midi", ".flac", ".mod", ".xm",
                   ".s3m", ".it", ".glb", ".gltf", ".snd", ".opus", ".m4a", ".zss", ".lua"}
BLANK_WORDS = {"blank", "empty", "emptyslot", "blankslot", "nochar", "x"}

DEFAULT_SETTINGS = {
    "last_game": "",
    "games": {},                 # per game folder overrides: engine/select/system
    "blank_keyword": "blank",    # word written for an empty select slot
    "slot_syntax": "auto",       # auto | classic | new
    "classic_prev": "d",         # previous= key added in classic slot groups
    "classic_next": "w",         # next= key added in classic slot groups
    "delete_mode": "trash",      # trash | permanent
    "add_position": "end",       # end | first_blank
    "keep_blank_on_remove": False,
    "show_portraits": True,
    "fit_portraits": False,
    "focal_rules": "auto",
    "show_names": True,
    "show_guides": True,
    "max_backups": 30,
    "check_updates": True,       # look for a newer version on GitHub at start-up
    "last_update_check": 0,
    "skip_version": "",
}


class Settings(dict):
    @classmethod
    def load(cls):
        s = cls(copy.deepcopy(DEFAULT_SETTINGS))
        try:
            data = json.loads(SETTINGS_FILE.read_text("utf-8"))
            if isinstance(data, dict):
                s.update(data)
        except (OSError, ValueError):
            pass
        return s

    def save(self):
        try:
            SETTINGS_FILE.write_text(json.dumps(self, indent=2), "utf-8")
        except OSError:
            pass

    def game_overrides(self, root) -> dict:
        return self.setdefault("games", {}).setdefault(str(root), {})


# ============================================================================
# Text helpers
# ============================================================================
SECTION_RE = re.compile(r"^\s*\[\s*([^\]]*?)\s*\]")


def decode_best(data: bytes) -> str:
    """Decode text for *display / reading only*."""
    if data[:3] == b"\xef\xbb\xbf":
        data = data[3:]
    for enc in ("utf-8", "cp932", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def read_text_best(path) -> str:
    try:
        return decode_best(Path(path).read_bytes())
    except OSError:
        return ""


def split_comment(line: str):
    """Split 'key = value ; comment' -> ('key = value ', '; comment')."""
    inq = False
    for i, ch in enumerate(line):
        if ch == '"':
            inq = not inq
        elif ch == ";" and not inq:
            return line[:i], line[i:]
    return line, ""


def unquote(v) -> str:
    if v is None:
        return ""
    v = v.strip()
    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        v = v[1:-1]
    return v.strip()


def sanitize_folder(name: str) -> str:
    name = re.sub(r'[,;<>:"/\\|?*\x00-\x1f]', "_", name or "").strip(" .")
    return name or "unnamed"


def is_within(path, parent) -> bool:
    try:
        Path(path).resolve().relative_to(Path(parent).resolve())
        return True
    except ValueError:
        return False


class TextFile:
    """A text file that round-trips byte-exactly (UTF-8 or Latin-1), keeping BOM
    and newline style, so untouched lines are never altered."""

    def __init__(self, path):
        self.path = Path(path)
        data = self.path.read_bytes() if self.path.is_file() else b""
        self.bom = data.startswith(b"\xef\xbb\xbf")
        if self.bom:
            data = data[3:]
        try:
            text = data.decode("utf-8")
            self.encoding = "utf-8"
        except UnicodeDecodeError:
            text = data.decode("latin-1")
            self.encoding = "latin-1"
        self.newline = "\r\n" if "\r\n" in text else "\n"
        self.lines = text.replace("\r\n", "\n").split("\n")

    def text(self) -> str:
        return self.newline.join(self.lines)

    def save(self):
        data = self.text().encode(self.encoding, errors="replace")
        if self.bom:
            data = b"\xef\xbb\xbf" + data
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, self.path)


class IniDoc:
    """Minimal MUGEN-style ini reader (first value wins, keys lower-cased)."""

    def __init__(self, text: str):
        self.entries = []
        self.sections = []
        sec = ""
        for n, line in enumerate(text.splitlines()):
            body, _ = split_comment(line)
            m = SECTION_RE.match(body)
            if m:
                sec = m.group(1).strip().lower()
                self.sections.append(sec)
                continue
            if "=" in body:
                k, v = body.split("=", 1)
                self.entries.append((sec, k.strip().lower(), v.strip(), n))

    def get(self, section, key, default=None):
        for s, k, v, _ in self.entries:
            if s == section and k == key:
                return v
        return default

    def keys(self, section) -> set:
        return {k for s, k, _, _ in self.entries if s == section}


def classify_def(text: str):
    """Return (kind, IniDoc). kind: char | stage | storyboard | screenpack | select | other"""
    ini = IniDoc(text)
    secs = set(ini.sections)
    if "scenedef" in secs:
        return "storyboard", ini
    if secs & {"stageinfo", "bgdef", "camera", "playerinfo"}:
        return "stage", ini
    fk = ini.keys("files")
    if fk & {"cmd", "cns", "anim", "sprite", "st", "stcommon"} and fk & {"sprite", "anim", "cmd", "cns"}:
        return "char", ini
    if secs & {"characters", "extrastages"}:
        return "select", ini
    if secs & {"select info", "title info", "vs screen"} or fk & {"select", "fight"}:
        return "screenpack", ini
    if "files" in secs and secs & {"lifebar", "powerbar", "round", "winicon", "simul lifebar", "combo"}:
        return "lifebar", ini
    return "other", ini


def char_info_from_ini(ini: IniDoc) -> dict:
    def g(k):
        return unquote(ini.get("info", k, ""))
    return {
        "name": g("name"), "displayname": g("displayname"), "author": g("author"),
        "versiondate": g("versiondate"), "mugenversion": g("mugenversion"),
        "localcoord": g("localcoord"), "portraitscale": g("portraitscale"),
        "sprite": unquote(ini.get("files", "sprite", "")),
        "pal1": unquote(ini.get("files", "pal1", "")),
    }


def find_file_ci(folder: Path, rel: str):
    """Find folder/rel, case-insensitively if needed."""
    if not rel:
        return None
    rel = rel.replace("\\", "/").strip()
    p = folder / rel
    if p.is_file():
        return p
    cur = folder
    for part in [x for x in rel.split("/") if x]:
        try:
            match = next((c for c in cur.iterdir() if c.name.lower() == part.lower()), None)
        except OSError:
            return None
        if match is None:
            return None
        cur = match
    return cur if cur.is_file() else None


# ============================================================================
# SFF (sprite file) reading -> small RGBA portraits, PNG encode for Tk
# ============================================================================
def _pal_from_rgb(data, step=3):
    pal = []
    for i in range(256):
        o = i * step
        if o + 3 <= len(data):
            pal.append((data[o], data[o + 1], data[o + 2]))
        else:
            pal.append((i, i, i))
    return pal


def _pal_from_act(data):
    pal = []
    for i in range(256):
        o = (255 - i) * 3
        pal.append(tuple(data[o:o + 3]) if o + 3 <= len(data) else (i, i, i))
    return pal


def indexed_to_rgba(px, w, h, pal) -> bytes:
    table = [bytes((r, g, b, 255)) for (r, g, b) in pal]
    table[0] = b"\x00\x00\x00\x00"
    n = w * h
    px = bytes(px[:n]) if len(px) >= n else bytes(px) + bytes(n - len(px))
    return b"".join(map(table.__getitem__, px))


def decode_pcx(data):
    if len(data) < 128:
        return None
    bpp = data[3]
    xmin, ymin, xmax, ymax = struct.unpack_from("<HHHH", data, 4)
    nplanes = data[65]
    bpl = struct.unpack_from("<H", data, 66)[0]
    w, h = xmax - xmin + 1, ymax - ymin + 1
    if bpp != 8 or nplanes != 1 or w <= 0 or h <= 0 or w > 8192 or h > 8192:
        return None
    total = bpl * h
    buf = bytearray(total)
    i, j, n = 128, 0, len(data)
    while j < total and i < n:
        b = data[i]
        i += 1
        if b & 0xC0 == 0xC0:
            cnt = b & 0x3F
            if i >= n:
                break
            v = data[i]
            i += 1
            k = min(cnt, total - j)
            buf[j:j + k] = bytes((v,)) * k
            j += cnt
        else:
            buf[j] = b
            j += 1
    out = bytearray(w * h)
    for row in range(h):
        out[row * w:(row + 1) * w] = buf[row * bpl:row * bpl + w]
    return w, h, bytes(out)


def rle8_decode(src, n):
    out = bytearray(n)
    i = j = 0
    L = len(src)
    while j < n and i < L:
        d = src[i]
        i += 1
        if d & 0xC0 == 0x40:
            cnt = d & 0x3F
            if i >= L:
                break
            d = src[i]
            i += 1
        else:
            cnt = 1
        k = min(cnt, n - j)
        out[j:j + k] = bytes((d,)) * k
        j += cnt
    return bytes(out)


def rle5_decode(src, n):
    out = bytearray(n)
    i = j = 0
    try:
        while j < n and i < len(src):
            rl = src[i]
            i += 1
            dl = src[i] & 0x7F
            c = 0
            if src[i] >> 7:
                i += 1
                c = src[i]
            i += 1
            while True:
                if j < n:
                    out[j] = c
                    j += 1
                rl -= 1
                if rl < 0:
                    dl -= 1
                    if dl < 0:
                        break
                    c = src[i] & 0x1F
                    rl = src[i] >> 5
                    i += 1
    except IndexError:
        pass
    return bytes(out)


def lz5_decode(src, n):
    out = bytearray(n)
    L = len(src)
    if L == 0:
        return bytes(out)
    i = 0
    ct = src[0]
    cts = 0
    rb = 0
    rbc = 0
    if i < L - 1:
        i += 1
    j = 0
    while j < n:
        d = src[i]
        if i < L - 1:
            i += 1
        if ct & (1 << cts):
            if d & 0x3F == 0:
                d = ((d << 2) | src[i]) + 1
                if i < L - 1:
                    i += 1
                cnt = src[i] + 2
                if i < L - 1:
                    i += 1
            else:
                rb |= (d & 0xC0) >> rbc
                rbc += 2
                cnt = d & 0x3F
                if rbc < 8:
                    d = src[i] + 1
                    if i < L - 1:
                        i += 1
                else:
                    d = rb + 1
                    rb = rbc = 0
            while True:
                if j < n:
                    out[j] = out[j - d] if j - d >= 0 else 0
                    j += 1
                cnt -= 1
                if cnt < 0:
                    break
        else:
            if d & 0xE0 == 0:
                cnt = src[i] + 8
                if i < L - 1:
                    i += 1
            else:
                cnt = d >> 5
                d &= 0x1F
            while cnt > 0:
                if j < n:
                    out[j] = d
                    j += 1
                cnt -= 1
        cts += 1
        if cts >= 8:
            ct = src[i]
            cts = 0
            if i < L - 1:
                i += 1
    return bytes(out)


PNG_SIG = b"\x89PNG\r\n\x1a\n"


def png_decode(data):
    if data[:8] != PNG_SIG:
        return None
    pos, idat, plte, trns, hdr = 8, [], None, None, None
    while pos + 8 <= len(data):
        ln, typ = struct.unpack_from(">I4s", data, pos)
        body = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            hdr = struct.unpack(">IIBBBBB", body[:13])
        elif typ == b"PLTE":
            plte = body
        elif typ == b"tRNS":
            trns = body
        elif typ == b"IDAT":
            idat.append(body)
        elif typ == b"IEND":
            break
    if not hdr:
        return None
    w, h, bd, ct, _, _, il = hdr
    ch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ct)
    if il or ch is None or bd not in (1, 2, 4, 8) or (bd < 8 and ct not in (0, 3)):
        return None
    raw = zlib.decompress(b"".join(idat))
    bpp = max(1, (ch * bd) // 8)
    stride = (w * ch * bd + 7) // 8
    rows, prev, p = [], bytearray(stride), 0
    for _ in range(h):
        f = raw[p]
        line = bytearray(raw[p + 1:p + 1 + stride])
        p += 1 + stride
        if f == 1:
            for x in range(bpp, stride):
                line[x] = (line[x] + line[x - bpp]) & 255
        elif f == 2:
            for x in range(stride):
                line[x] = (line[x] + prev[x]) & 255
        elif f == 3:
            for x in range(stride):
                a = line[x - bpp] if x >= bpp else 0
                line[x] = (line[x] + ((a + prev[x]) >> 1)) & 255
        elif f == 4:
            for x in range(stride):
                a = line[x - bpp] if x >= bpp else 0
                b = prev[x]
                c = prev[x - bpp] if x >= bpp else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[x] = (line[x] + pr) & 255
        rows.append(line)
        prev = line
    return w, h, ct, bd, rows, plte, trns


def png_pixels(dec):
    """-> ('idx', bytes) for palette images, ('rgba', bytes) otherwise."""
    w, h, ct, bd, rows, plte, trns = dec
    if ct == 3:
        out = bytearray(w * h)
        mask = (1 << bd) - 1
        for y, row in enumerate(rows):
            if bd == 8:
                out[y * w:(y + 1) * w] = row[:w]
            else:
                for x in range(w):
                    bit = x * bd
                    out[y * w + x] = (row[bit // 8] >> (8 - bd - bit % 8)) & mask
        return "idx", bytes(out)
    out = bytearray()
    for row in rows:
        if ct == 6:
            out += row[:w * 4]
        elif ct == 2:
            for x in range(w):
                out += row[x * 3:x * 3 + 3] + b"\xff"
        elif ct == 0:
            for x in range(w):
                v = row[x]
                out += bytes((v, v, v, 255))
        elif ct == 4:
            for x in range(w):
                v, a = row[x * 2], row[x * 2 + 1]
                out += bytes((v, v, v, a))
    return "rgba", bytes(out)


def png_encode_rgba(w, h, rgba) -> bytes:
    stride = w * 4
    raw = b"".join(b"\x00" + rgba[y * stride:(y + 1) * stride] for y in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (PNG_SIG + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def scale_rgba(w, h, rgba, nw, nh) -> bytes:
    if nw == w and nh == h:
        return rgba
    xs = [((x * w) // nw) * 4 for x in range(nw)]
    out = []
    for y in range(nh):
        base = ((y * h) // nh) * w * 4
        out.append(b"".join(rgba[base + xx:base + xx + 4] for xx in xs))
    return b"".join(out)


def _sff1_sprite(f, hdr, group, number, act_path):
    nimg, first = struct.unpack_from("<II", hdr, 20)
    entries, target, off = [], None, first
    for i in range(min(nimg, 300000)):
        f.seek(off)
        sh = f.read(32)
        if len(sh) < 19:
            break
        nxt, ln, x, y, g, n, link, same = struct.unpack_from("<IIhhHHHB", sh)
        entries.append((off, ln, x, y, link, same))
        if g == group and n == number:
            target = i
            break
        if nxt <= off:
            break
        off = nxt
    if target is None:
        return None
    idx, hops = target, 0
    while entries[idx][1] == 0 and hops < 16:
        link = entries[idx][4]
        if link >= len(entries) or link == idx:
            return None
        idx, hops = link, hops + 1
    off, ln, _, _, _, same = entries[idx]
    ax, ay = entries[target][2], entries[target][3]
    f.seek(off + 32)
    data = f.read(ln)
    dec = decode_pcx(data)
    if not dec:
        return None
    w, h, px = dec
    pal = None
    if not same and len(data) >= 128 + 769 and data[-769] == 0x0C:
        pal = _pal_from_rgb(data[-768:])
    if pal is None and act_path and Path(act_path).is_file():
        try:
            pal = _pal_from_act(Path(act_path).read_bytes())
        except OSError:
            pal = None
    if pal is None:
        for k in range(idx - 1, -1, -1):
            o2, l2, _, _, _, s2 = entries[k]
            if l2 > 769 and not s2:
                f.seek(o2 + 32 + l2 - 769)
                tail = f.read(769)
                if tail[:1] == b"\x0c":
                    pal = _pal_from_rgb(tail[1:])
                break
    if pal is None:
        pal = [(i, i, i) for i in range(256)]
    return w, h, indexed_to_rgba(px, w, h, pal), ax, ay


def _sff2_palette(f, pal_off, npal, lofs, idx):
    hops = 0
    while 0 <= idx < npal and hops < 16:
        f.seek(pal_off + idx * 16)
        b = f.read(16)
        if len(b) < 16:
            break
        _, _, _, link, pofs, plen = struct.unpack("<HHHHII", b)
        if plen == 0 and link != idx:
            idx, hops = link, hops + 1
            continue
        f.seek(lofs + pofs)
        return _pal_from_rgb(f.read(plen), 4)
    return [(i, i, i) for i in range(256)]


def _sff2_sprite(f, hdr, group, number):
    if len(hdr) < 64:
        return None
    spr_off, nspr, pal_off, npal, lofs, _llen, tofs = struct.unpack_from("<IIIIIII", hdr, 36)
    if nspr > 500000:
        return None
    f.seek(spr_off)
    raw = f.read(28 * nspr)
    count = len(raw) // 28
    target = None
    for i in range(count):
        g, n = struct.unpack_from("<HH", raw, i * 28)
        if g == group and n == number:
            target = i
            break
    if target is None:
        return None
    _, _, w, h, ax, ay, link, fmt, _d, ofs, size, palidx, flags = struct.unpack_from(
        "<HHHHhhHBBIIHH", raw, target * 28)
    idx, hops = target, 0
    while size == 0 and hops < 16 and link < count and link != idx:
        idx = link
        _, _, w, h, _, _, link, fmt, _d, ofs, size, palidx, flags = struct.unpack_from(
            "<HHHHhhHBBIIHH", raw, idx * 28)
        hops += 1
    if size == 0 or w == 0 or h == 0:
        return None
    f.seek((tofs if flags & 1 else lofs) + ofs)
    blob = f.read(size)
    npx = w * h
    if fmt == 0:
        px = blob[4:4 + npx] if len(blob) >= npx + 4 else blob[:npx]
    elif fmt == 2:
        px = rle8_decode(blob[4:], npx)
    elif fmt == 3:
        px = rle5_decode(blob[4:], npx)
    elif fmt == 4:
        px = lz5_decode(blob[4:], npx)
    elif fmt in (10, 11, 12):
        dec = png_decode(blob[4:])
        if not dec:
            return None
        kind, pix = png_pixels(dec)
        w, h = dec[0], dec[1]
        if kind == "rgba":
            return w, h, pix, ax, ay
        px = pix
    else:
        return None
    pal = _sff2_palette(f, pal_off, npal, lofs, palidx)
    return w, h, indexed_to_rgba(px, w, h, pal), ax, ay


def load_sff_sprite(path, group, number, act_path=None):
    """Return (w, h, rgba_bytes, axis_x, axis_y) or None."""
    try:
        with open(path, "rb") as f:
            hdr = f.read(64)
            if len(hdr) < 36 or hdr[:12] != b"ElecbyteSpr\x00":
                return None
            if hdr[15] == 1:
                return _sff1_sprite(f, hdr, group, number, act_path)
            if hdr[15] == 2:
                return _sff2_sprite(f, hdr, group, number)
    except (OSError, struct.error, zlib.error, IndexError, ValueError):
        return None
    return None


# ============================================================================
# Game folder
# ============================================================================
def detect_engine(root) -> str:
    root = Path(root)
    try:
        names = [n.lower() for n in os.listdir(root)]
    except OSError:
        return "ikemen"
    if (any(n.startswith("ikemen") for n in names) or (root / "external").is_dir()
            or (root / "save" / "config.json").exists() or (root / "save" / "config.ini").exists()):
        return "ikemen"
    if "mugen.exe" in names or (root / "data" / "mugen.cfg").exists():
        return "mugen"
    return "ikemen"


class Game:
    def __init__(self, root, settings: Settings):
        self.root = Path(root).resolve()
        ov = settings.game_overrides(self.root)
        self.engine = ov.get("engine") or detect_engine(self.root)
        self.chars_dir = self.root / "chars"
        self.stages_dir = self.root / "stages"
        self.system_def = Path(ov["system"]) if ov.get("system") else self.find_motif()
        self.select_def = Path(ov["select"]) if ov.get("select") else self.find_select()

    @property
    def is_ikemen(self):
        return self.engine == "ikemen"

    @property
    def engine_label(self):
        return "Ikemen GO" if self.is_ikemen else "MUGEN"

    def find_motif(self) -> Path:
        cands = []
        ini = self.root / "save" / "config.ini"
        if ini.is_file():
            m = re.search(r"(?im)^\s*motif\s*=\s*(.+?)\s*$", read_text_best(ini))
            if m:
                cands.append(m.group(1))
        js = self.root / "save" / "config.json"
        if js.is_file():
            try:
                data = json.loads(read_text_best(js))
                if isinstance(data, dict) and data.get("Motif"):
                    cands.append(str(data["Motif"]))
            except ValueError:
                pass
        cfg = self.root / "data" / "mugen.cfg"
        if cfg.is_file():
            v = IniDoc(read_text_best(cfg)).get("options", "motif")
            if v:
                cands.append(v)
        cands.append("data/system.def")
        for c in cands:
            p = self.root / unquote(c).replace("\\", "/")
            if p.is_file():
                return p
        return self.root / "data" / "system.def"

    def motif_file(self, name, motif=None) -> Path:
        name = unquote(name).replace("\\", "/")
        base = Path(motif or self.system_def).parent
        for d in (base, self.root / "data", self.root):
            p = d / name
            if p.is_file():
                return p
        return base / name

    def find_select(self) -> Path:
        name = "select.def"
        if self.system_def.is_file():
            ini = IniDoc(read_text_best(self.system_def))
            name = unquote(ini.get("files", "select", "select.def")) or "select.def"
        return self.motif_file(name)

    def rel(self, p) -> str:
        try:
            return Path(p).resolve().relative_to(self.root).as_posix()
        except ValueError:
            return str(p)

    @property
    def backups_dir(self):
        return self.root / "_manager_backups"


def make_backup(path, game_root, keep=30):
    path = Path(path)
    if not path.is_file():
        return None
    bdir = Path(game_root) / "_manager_backups"
    bdir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    dst = bdir / f"{path.stem}_{stamp}{path.suffix}"
    k = 2
    while dst.exists():
        dst = bdir / f"{path.stem}_{stamp}-{k}{path.suffix}"
        k += 1
    shutil.copy2(path, dst)
    olds = sorted(bdir.glob(f"{path.stem}_*{path.suffix}"))
    for o in olds[:-max(1, int(keep))]:
        try:
            o.unlink()
        except OSError:
            pass
    return dst


# ============================================================================
# Installed characters / stages
# ============================================================================
class CharInfo:
    def __init__(self, folder, path, defs, main_def, info):
        self.folder = folder          # relative to chars/, e.g. "Ryu" or "DC/Batman"
        self.path = Path(path)
        self.defs = defs              # def file names inside the folder
        self.main_def = main_def
        self.info = info

    @property
    def name(self):
        return self.info.get("displayname") or self.info.get("name") or self.folder

    @property
    def token(self):
        if "/" not in self.folder and Path(self.main_def).stem.lower() == self.folder.lower():
            return self.folder
        return f"{self.folder}/{self.main_def}"

    def token_for(self, d):
        if "/" not in self.folder and Path(d).stem.lower() == self.folder.lower():
            return self.folder
        return f"{self.folder}/{d}"

    def def_key(self, d=None):
        return f"{self.folder}/{d or self.main_def}".lower()

    @property
    def def_path(self):
        return self.path / self.main_def

    def sprite_path(self):
        return find_file_ci(self.path, self.info.get("sprite", ""))

    def act_path(self):
        return find_file_ci(self.path, self.info.get("pal1", ""))

    def localcoord_w(self):
        try:
            return float(re.split(r"[,\s]+", self.info.get("localcoord", "").strip())[0])
        except (ValueError, IndexError):
            return 0.0


class StageInfo:
    def __init__(self, relpath, path, ini):
        self.relpath = relpath        # root-relative, e.g. "stages/kfm.def"
        self.path = Path(path)
        self.name = unquote(ini.get("info", "name", "")) or self.path.stem
        self.author = unquote(ini.get("info", "author", ""))
        self.spr = unquote(ini.get("bgdef", "spr", ""))
        self.bgmusic = unquote(ini.get("music", "bgmusic", ""))

    @property
    def key(self):
        return self.relpath.lower()


def _scan_char_dir(d: Path, folder: str):
    defs = []
    try:
        files = sorted([f for f in d.iterdir() if f.is_file() and f.suffix.lower() == ".def"],
                       key=lambda p: p.name.lower())
    except OSError:
        return None
    for f in files:
        kind, ini = classify_def(read_text_best(f))
        if kind == "char":
            defs.append((f.name, ini))
    if not defs:
        return None
    main = next((n for n, _ in defs if Path(n).stem.lower() == d.name.lower()), None)
    if main is None:
        main = sorted((n for n, _ in defs), key=lambda n: (len(n), n.lower()))[0]
    ini = dict(defs)[main]
    return CharInfo(folder, d, [n for n, _ in defs], main, char_info_from_ini(ini))


def scan_chars(game: Game):
    out = []
    if not game.chars_dir.is_dir():
        return out
    for top in sorted(game.chars_dir.iterdir(), key=lambda p: p.name.lower()):
        if not top.is_dir() or top.name.lower() in JUNK_NAMES or top.name.startswith("_"):
            continue
        ci = _scan_char_dir(top, top.name)
        if ci:
            out.append(ci)
            continue
        try:
            subs = sorted([s for s in top.iterdir() if s.is_dir()], key=lambda p: p.name.lower())
        except OSError:
            subs = []
        for sub in subs:
            ci = _scan_char_dir(sub, f"{top.name}/{sub.name}")
            if ci:
                out.append(ci)
    return out


def scan_stages(game: Game):
    out = []
    if not game.stages_dir.is_dir():
        return out
    base_depth = len(game.stages_dir.parts)
    for dp, dns, fns in os.walk(game.stages_dir):
        dns[:] = sorted(d for d in dns if d.lower() not in JUNK_NAMES)
        if len(Path(dp).parts) - base_depth >= 4:
            dns[:] = []
        for fn in sorted(fns, key=str.lower):
            if not fn.lower().endswith(".def"):
                continue
            p = Path(dp) / fn
            kind, ini = classify_def(read_text_best(p))
            if kind == "stage":
                out.append(StageInfo(game.rel(p), p, ini))
    return out


def char_token_key(token: str) -> str:
    """Normalise a select.def character token to 'folder/file.def' (lower case)."""
    t = unquote(token).replace("\\", "/").strip().strip("/")
    if t.lower().startswith("chars/"):
        t = t[6:]
    if t.lower().endswith((".def", ".zip")):
        return t.lower()
    base = t.rsplit("/", 1)[-1]
    return f"{t}/{base}.def".lower()


def stage_token_key(token: str) -> str:
    t = unquote(token).replace("\\", "/").strip()
    while t.startswith("./"):
        t = t[2:]
    return t.lower()


# ============================================================================
# select.def model
# ============================================================================
PARAM_RE = re.compile(r"^\s*([A-Za-z_][\w.]*)\s*=(.*)$", re.S)
GROUP_OPEN_RE = re.compile(r"^\s*slot\s*(=)?\s*\{\s*$", re.I)
GROUP_CLOSE_RE = re.compile(r"^\s*\}\s*,?\s*$")


class Raw:
    def __init__(self, text):
        self.text = text


class Entry:
    def __init__(self, token="", stage="", params=None, comment="", indent="", stage_section=False):
        self.raw = None
        self.token = token
        self.stage = stage
        self.params = params or []
        self.comment = comment
        self.indent = indent
        self.stage_section = stage_section

    @classmethod
    def parse(cls, line, stage_section=False, blank_words=BLANK_WORDS):
        body, comment = split_comment(line)
        indent = line[:len(line) - len(line.lstrip())]
        toks = [t.strip() for t in body.strip().split(",")]
        e = cls(token=toks[0], comment=comment.strip(), indent=indent, stage_section=stage_section)
        e.raw = line
        stage_set = stage_section
        in_unlock = False
        for t in toks[1:]:
            m = PARAM_RE.match(t)
            if in_unlock:
                e.params[-1][1] += ", " + t
            elif m:
                e.params.append([m.group(1), m.group(2).strip()])
                in_unlock = m.group(1).lower() == "unlock"
            elif not stage_set and not e.params:
                e.stage = t
                stage_set = True
            elif e.params and t:
                e.params[-1][1] += ", " + t
        return e

    @property
    def dirty(self):
        return self.raw is None

    def touch(self):
        self.raw = None

    def kind(self, blank_words=BLANK_WORDS):
        if self.stage_section:
            return "stage"
        t = self.token.strip().lower()
        if t == "randomselect":
            return "random"
        if t in blank_words or not t:
            return "blank"
        return "char"

    def text(self):
        if self.raw is not None:
            return self.raw
        parts = [self.token]
        if self.stage and not self.stage_section:
            parts.append(self.stage)
        # unlock= swallows everything after it (it's Lua that may contain commas), so it always goes last
        params = sorted(self.params, key=lambda kv: kv[0].lower() == "unlock")
        parts += [f"{k}={v}" for k, v in params]
        s = self.indent + ", ".join(parts)
        if self.comment:
            s += "   " + self.comment
        return s

    def get_param(self, key):
        for k, v in self.params:
            if k.lower() == key.lower():
                return v
        return None

    def set_param(self, key, value):
        for p in self.params:
            if p[0].lower() == key.lower():
                p[1] = value
                self.touch()
                return
        self.params.append([key, value])
        self.touch()

    def del_param(self, key):
        n = len(self.params)
        self.params = [p for p in self.params if p[0].lower() != key.lower()]
        if len(self.params) != n:
            self.touch()

    def params_text(self):
        return ", ".join(f"{k}={v}" for k, v in self.params)

    def set_params_text(self, text):
        e = Entry.parse("x, " + text if text.strip() else "x", stage_section=True)
        self.params = e.params
        self.touch()


class Group:
    def __init__(self, members=None, style="classic", header=None, footer="}", indent=""):
        self.members = members or []
        self.style = style
        self.header_raw = header
        self.footer_raw = footer
        self.indent = indent

    def entries(self):
        return [m for m in self.members if isinstance(m, Entry)]

    def set_style(self, style):
        if style != self.style:
            self.style = style
            self.header_raw = None

    def lines(self):
        hdr = self.header_raw if self.header_raw is not None else (
            self.indent + ("slot = {" if self.style == "classic" else "slot {"))
        out = [hdr]
        for m in self.members:
            out.append(m.text() if isinstance(m, Entry) else m.text)
        if self.footer_raw is not None:
            out.append(self.footer_raw)
        return out


def parse_items(lines, stage_section=False):
    items, i, n = [], 0, len(lines)
    while i < n:
        line = lines[i]
        body, _ = split_comment(line)
        m = GROUP_OPEN_RE.match(body)
        if m:
            g = Group(style="classic" if m.group(1) else "new", header=line, footer=None,
                      indent=line[:len(line) - len(line.lstrip())])
            i += 1
            while i < n:
                l2 = lines[i]
                b2, _ = split_comment(l2)
                if GROUP_CLOSE_RE.match(b2):
                    g.footer_raw = l2
                    i += 1
                    break
                if SECTION_RE.match(b2):
                    break
                g.members.append(Entry.parse(l2, stage_section) if b2.strip() else Raw(l2))
                i += 1
            items.append(g)
            continue
        items.append(Entry.parse(line, stage_section) if body.strip() else Raw(line))
        i += 1
    return items


def serialize_items(items):
    out = []
    for it in items:
        if isinstance(it, Group):
            out += it.lines()
        elif isinstance(it, Entry):
            out.append(it.text())
        else:
            out.append(it.text)
    return out


class SelectDef:
    def __init__(self, path):
        self.path = Path(path)
        self.tf = TextFile(self.path)
        self.blocks = []
        cur = [None, None, []]
        for line in self.tf.lines:
            m = SECTION_RE.match(split_comment(line)[0])
            if m:
                self.blocks.append(cur)
                cur = [m.group(1).strip().lower(), line, []]
            else:
                cur[2].append(line)
        self.blocks.append(cur)
        b = self._block("characters")
        self.chars = parse_items(b[2], False) if b else []
        b = self._block("extrastages")
        self.stages = parse_items(b[2], True) if b else []

    def _block(self, name):
        return next((b for b in self.blocks if b[0] == name), None)

    # ---- serialisation
    def to_lines(self):
        out, have_c, have_s = [], False, False
        for name, header, body in self.blocks:
            if header is not None:
                out.append(header)
            if name == "characters" and not have_c:
                out += serialize_items(self.chars)
                have_c = True
            elif name == "extrastages" and not have_s:
                out += serialize_items(self.stages)
                have_s = True
            else:
                out += body
        trailing = bool(out) and out[-1] == ""
        if trailing:
            out.pop()
        added = False
        if not have_c and self.chars:
            out += ["", "[Characters]"] + serialize_items(self.chars)
            added = True
        if not have_s and self.stages:
            out += ["", "[ExtraStages]"] + serialize_items(self.stages)
            added = True
        if trailing or added:
            out.append("")
        return out

    def save(self, game_root=None, keep=30):
        if game_root is not None:
            make_backup(self.path, game_root, keep)
        self.tf.lines = self.to_lines()
        self.tf.save()

    # ---- slot helpers (characters)
    def slots(self, stages=False):
        items = self.stages if stages else self.chars
        return [it for it in items if isinstance(it, (Entry, Group))]

    def items_of(self, stages=False):
        return self.stages if stages else self.chars

    def append_index(self, stages=False):
        items = self.items_of(stages)
        last = -1
        for i, it in enumerate(items):
            if isinstance(it, (Entry, Group)):
                last = i
        if last >= 0:
            return last + 1
        idx = len(items)
        while idx > 0 and isinstance(items[idx - 1], Raw) and not items[idx - 1].text.strip():
            idx -= 1
        return idx

    def append(self, obj, stages=False):
        self.items_of(stages).insert(self.append_index(stages), obj)

    def insert_after(self, ref, obj, stages=False):
        items = self.items_of(stages)
        items.insert(items.index(ref) + 1, obj)

    def insert_before(self, ref, obj, stages=False):
        items = self.items_of(stages)
        items.insert(items.index(ref), obj)

    def replace(self, old, new, stages=False):
        items = self.items_of(stages)
        items[items.index(old)] = new

    def remove(self, obj, stages=False):
        self.items_of(stages).remove(obj)

    def swap(self, a, b, stages=False):
        items = self.items_of(stages)
        i, j = items.index(a), items.index(b)
        items[i], items[j] = b, a

    def first_blank(self, blank_words):
        for it in self.chars:
            if isinstance(it, Entry) and it.kind(blank_words) == "blank":
                return it
        return None

    def all_char_entries(self):
        """Yield (entry, group_or_None) for every character line."""
        for it in self.chars:
            if isinstance(it, Entry):
                yield it, None
            elif isinstance(it, Group):
                for m in it.entries():
                    yield m, it

    def all_stage_entries(self):
        for it in self.stages:
            if isinstance(it, Entry):
                yield it, None
            elif isinstance(it, Group):
                for m in it.entries():
                    yield m, it

    def remove_member(self, entry, group, stages=False, blank_token=None):
        """Remove an entry (top-level or inside a slot group)."""
        if group is None:
            if blank_token and not stages:
                self.replace(entry, Entry(token=blank_token, indent=entry.indent), stages)
            else:
                self.remove(entry, stages)
            return
        group.members.remove(entry)
        ents = group.entries()
        if not ents:
            if blank_token and not stages:
                self.replace(group, Entry(token=blank_token, indent=group.indent), stages)
            else:
                self.remove(group, stages)
        elif len(ents) == 1:
            single = ents[0]
            single.del_param("next")
            single.del_param("previous")
            single.indent = group.indent
            single.touch()
            self.replace(group, single, stages)

    # ---- [Options] section (arcade.maxmatches etc.)
    def option_get(self, key):
        b = self._block("options")
        if not b:
            return None
        for line in b[2]:
            body, _ = split_comment(line)
            if "=" in body and body.split("=", 1)[0].strip().lower() == key.lower():
                return body.split("=", 1)[1].strip()
        return None

    def option_set(self, key, value):
        b = self._block("options")
        if b is None:
            last = self.blocks[-1][2]
            trailing = bool(last) and last[-1] == ""
            if trailing:
                last.pop()
            self.blocks.append(["options", "[Options]", [f"{key} = {value}"] + ([""] if trailing else [])])
            return
        for i, line in enumerate(b[2]):
            body, _ = split_comment(line)
            if "=" in body and body.split("=", 1)[0].strip().lower() == key.lower():
                m = VAL_RE.match(line)
                if m:
                    b[2][i] = m.group(1) + value + m.group(3)
                    return
        idx = max((i for i, ln in enumerate(b[2]) if "=" in split_comment(ln)[0]), default=-1) + 1
        b[2].insert(idx, f"{key} = {value}")

    def detected_style(self):
        for it in self.chars + self.stages:
            if isinstance(it, Group):
                return it.style
        text = "\n".join(self.tf.lines)
        if re.search(r"slot\s*=\s*\{", text):
            return "classic"
        if re.search(r"(?m)^\s*;?\s*slot\s*\{", text):
            return "new"
        return None


# ============================================================================
# system.def [Select Info]
# ============================================================================
VAL_RE = re.compile(r"^(\s*[^=;]*?=[ \t]*)(.*?)([ \t]*(?:;.*)?)$")


class SystemDef:
    def __init__(self, path):
        self.path = Path(path)
        self.exists = self.path.is_file()
        self.tf = TextFile(self.path) if self.exists else None
        self._parse()

    def _parse(self):
        self.values, self.lines_idx, self.sec_range = {}, {}, None
        self.localcoord = (320.0, 240.0)
        self.ini = IniDoc("")
        self.text = ""
        if not self.tf:
            return
        self.text = self.tf.text()
        self.ini = IniDoc(self.text)
        sec, start = None, None
        for i, line in enumerate(self.tf.lines):
            body, _ = split_comment(line)
            m = SECTION_RE.match(body)
            if m:
                if sec == "select info" and self.sec_range is None:
                    self.sec_range = (start, i)
                sec = m.group(1).strip().lower()
                if sec == "select info" and start is None:
                    start = i
                continue
            if "=" in body:
                k, v = body.split("=", 1)
                k, v = k.strip().lower(), v.strip()
                if sec == "select info" and (self.sec_range is None):
                    self.values.setdefault(k, v)
                    self.lines_idx.setdefault(k, []).append(i)
                elif sec == "info" and k == "localcoord":
                    try:
                        a, b = [float(x) for x in re.split(r"[,\s]+", v)[:2]]
                        if a > 0 and b > 0:
                            self.localcoord = (a, b)
                    except ValueError:
                        pass
        if sec == "select info" and self.sec_range is None and start is not None:
            self.sec_range = (start, len(self.tf.lines))

    def nums(self, key, n, default, repeat=False):
        v = self.values.get(key)
        if v is None:
            return list(default)
        parts = [p for p in re.split(r"[,\s]+", v.strip()) if p]
        out = []
        for i in range(n):
            try:
                out.append(float(parts[i]))
            except (IndexError, ValueError):
                if repeat and out:
                    out.append(out[0])
                else:
                    out.append(default[i] if i < len(default) else 0.0)
        return out

    CELL_OVR_RE = re.compile(r"^cell\.([0-9*]+)-([0-9*]+)\.([a-z]+)$")

    def cell_overrides(self):
        """Ikemen GO per-cell overrides: {"col-row": {prop: value}}; col/row may be "*"."""
        out = {}
        for k, v in self.values.items():
            m = self.CELL_OVR_RE.match(k)
            if not m:
                continue
            d = out.setdefault(f"{m.group(1)}-{m.group(2)}", {})
            prop, val = m.group(3), v.strip()
            if prop in ("offset", "spacing", "scale"):
                d[prop] = tuple(numlist(val, 2, [0, 0]))
            elif prop == "facing":
                d[prop] = int(numlist(val, 1, [0])[0])
            elif prop == "skip":
                d[prop] = val not in ("", "0")
            elif prop in ("xshear", "angle", "xangle", "yangle", "focallength"):
                d[prop] = numlist(val, 1, [0])[0]
            elif prop == "projection":
                d[prop] = unquote(val).lower()
        return out

    def base_transform(self, prefix):
        """Scale/facing/rotation/projection of a [Select Info] sprite element such as cell.bg or portrait."""
        v = self.values
        return {"scale": tuple(self.nums(prefix + ".scale", 2, [1, 1], repeat=True)),
                "facing": int(self.nums(prefix + ".facing", 1, [1])[0]) or 1,
                "angle": self.nums(prefix + ".angle", 1, [0])[0],
                "xangle": self.nums(prefix + ".xangle", 1, [0])[0],
                "yangle": self.nums(prefix + ".yangle", 1, [0])[0],
                "projection": unquote(v.get(prefix + ".projection", "")).lower(),
                "focallength": self.nums(prefix + ".focallength", 1, [0])[0]}

    def cell_mods(self):
        skip, offsets = set(), {}
        for k, v in self.values.items():
            m = re.match(r"^cell\.(\d+)-(\d+)\.(skip|offset)$", k)
            if not m:
                continue
            c, r = int(m.group(1)), int(m.group(2))
            if m.group(3) == "skip":
                if v.strip() not in ("0", ""):
                    skip.add((c, r))
            else:
                try:
                    xs = [float(x) for x in re.split(r"[,\s]+", v.strip())[:2]]
                    offsets[(c, r)] = (xs[0], xs[1] if len(xs) > 1 else 0.0)
                except ValueError:
                    pass
        return skip, offsets

    def set(self, key, value):
        key = key.lower()
        idxs = self.lines_idx.get(key)
        if idxs:
            for i in idxs:
                m = VAL_RE.match(self.tf.lines[i])
                if m:
                    self.tf.lines[i] = m.group(1) + value + m.group(3)
        else:
            if self.sec_range is None:
                if self.tf.lines and self.tf.lines[-1] == "":
                    self.tf.lines.insert(len(self.tf.lines) - 1, "[Select Info]")
                else:
                    self.tf.lines.append("[Select Info]")
                self._parse()
            s, e = self.sec_range
            ins = e
            while ins - 1 > s and not split_comment(self.tf.lines[ins - 1])[0].strip():
                ins -= 1
            self.tf.lines.insert(ins, f"{key} = {value}")
        self._parse()

    def remove(self, key):
        """Delete every line that sets `key` (used when a per-cell override is cleared)."""
        idxs = sorted(self.lines_idx.get(key.lower(), []), reverse=True)
        for i in idxs:
            del self.tf.lines[i]
        if idxs:
            self._parse()

    def save(self, game_root=None, keep=30):
        if game_root is not None:
            make_backup(self.path, game_root, keep)
        self.tf.save()


OVR_FIELDS = ("offset", "spacing", "scale", "facing", "angle", "xangle", "yangle", "projection", "focallength",
              "skip")


def fnum(v, nd=4):
    v = round(float(v), nd)
    return fmtnum(0 if v == 0 else v)


def format_override(prop, v):
    if prop in ("offset", "spacing", "scale"):
        return f"{fnum(v[0])}, {fnum(v[1])}"
    if prop == "skip":
        return "1" if v else "0"
    if prop == "facing":
        return str(int(v))
    if prop == "projection":
        return str(v)
    return fnum(v)


def same_override(a, b):
    if isinstance(a, tuple) or isinstance(b, tuple):
        try:
            return all(abs(float(x) - float(y)) < 1e-6 for x, y in zip(a, b))
        except (TypeError, ValueError):
            return False
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return abs(a - b) < 1e-6
    return a == b


def override_changes(old, new):
    """Per-cell override keys to write ({sysdef key: value}) and to delete ([sysdef key]) to turn old into new."""
    sets, dels = {}, []
    for k in sorted(set(old) | set(new)):
        o, n = old.get(k, {}), new.get(k, {})
        for prop in OVR_FIELDS:
            key = f"cell.{k}.{prop}"
            if prop in n and (prop not in o or not same_override(o[prop], n[prop])):
                sets[key] = format_override(prop, n[prop])
            elif prop in o and prop not in n:
                dels.append(key)
    return sets, dels


def cell_override(L, c, r):
    """The override table Ikemen uses for a cell: exact, then column, then row, then *-* (first match only)."""
    ov = L.get("overrides") or {}
    return ov.get(f"{c}-{r}") or ov.get(f"{c}-*") or ov.get(f"*-{r}") or ov.get("*-*")


def cell_spacing(L, ov):
    if ov and "spacing" in ov:
        a, b = ov["spacing"]
        if a != 0:
            return (a, a) if b == 0 else (a, b)
        if b != 0:
            return (a, b)
    return L["spacing"]


def exact_skips(L):
    return {k for k, d in (L.get("overrides") or {}).items() if d.get("skip") and "*" not in k}


def compute_cells(L):
    """Cells in roster order as (row, col, x, y). Like Ikemen, a cell skipped by its exact key gets an automatic
    skipslot (so roster entries flow past it); a cell skipped only by a wildcard still uses up an entry."""
    cells = []
    skips = exact_skips(L)
    for r in range(int(L["rows"])):
        for c in range(int(L["cols"])):
            if f"{c}-{r}" in skips:
                continue
            ov = cell_override(L, c, r)
            sp = cell_spacing(L, ov)
            off = ov.get("offset", (0.0, 0.0)) if ov else (0.0, 0.0)
            x = L["pos"][0] + c * (L["cell"][0] + sp[0]) + off[0]
            y = L["pos"][1] + r * (L["cell"][1] + sp[1]) + off[1]
            cells.append((r, c, x, y))
    return cells


def cell_transform(base, ov, L=None):
    """Ikemen's getCellTransform: a non-zero / non-empty override value wins over the element's own value.
    With L, the focal length is also turned into screenpack units by the engine's rules (see FOCAL_CHANGE)."""
    t = _cell_transform(base, ov)
    if L is not None and is_perspective(t):
        f = t.get("focallength", 0) or 0
        ls = engine_local_scale(L["localcoord"])
        if L.get("focal_rules") == "old":
            t["focallength"] = f * ls if f > 0 else 0  # 1.0: game units; 0 can't project (drawn flat here)
        else:
            t["focallength"] = f if f > 0 else 512 * ls  # nightly: localcoord units; 0 = 512 game units
    return t


def _cell_transform(base, ov):
    t = dict(base)
    if ov:
        if "scale" in ov and (ov["scale"][0] != 0 or ov["scale"][1] != 0):
            t["scale"] = ov["scale"]
        if ov.get("facing"):
            t["facing"] = ov["facing"]
        for k in ("angle", "xangle", "yangle", "focallength"):
            if ov.get(k):
                t[k] = ov[k]
        if ov.get("projection"):
            t["projection"] = ov["projection"]
    return t


def _mat3_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _rotation(xangle, yangle, angle):
    """Same order as Ikemen's renderer: Rx(-xangle) * Ry(yangle) * Rz(angle), y pointing up."""
    def rx(t):
        c, s_ = math.cos(t), math.sin(t)
        return [[1, 0, 0], [0, c, -s_], [0, s_, c]]

    def ry(t):
        c, s_ = math.cos(t), math.sin(t)
        return [[c, 0, s_], [0, 1, 0], [-s_, 0, c]]

    def rz(t):
        c, s_ = math.cos(t), math.sin(t)
        return [[c, -s_, 0], [s_, c, 0], [0, 0, 1]]
    d = math.pi / 180.0
    return _mat3_mul(_mat3_mul(rx(-xangle * d), ry(yangle * d)), rz(angle * d))


def needs_warp(t):
    return bool(t.get("angle") or t.get("xangle") or t.get("yangle") or (t.get("facing", 1) < 0)
                or (is_perspective(t) and t.get("focallength", 0) > 0))


def is_perspective(t):
    return (t.get("projection") or "") in ("perspective", "perspective2", "1", "2")


def sprite_homography(px, py, ax, ay, t, lw, lh):
    """3x3 matrix taking sprite pixel (u, v, 1) to screen (X*D, Y*D, D) in screenpack units, following
    Ikemen's renderer: scale & facing about the axis, rotate about the draw point, then (for perspective)
    project from a camera at the screen centre that is `focallength` away."""
    sx, sy = t["scale"]
    fac = -1 if t.get("facing", 1) < 0 else 1
    local = [[fac * sx, 0, -fac * ax * sx], [0, -sy, ay * sy], [0, 0, 0]]  # -> (dx, dy_up, 0)
    a = _mat3_mul(_rotation(t.get("xangle", 0), t.get("yangle", 0), t.get("angle", 0)), local)
    xs = [a[0][0], a[0][1], a[0][2] + px]
    ys = [-a[1][0], -a[1][1], -a[1][2] + py]
    z = a[2]
    f = t.get("focallength", 0)
    if is_perspective(t) and f > 0:
        cx, cy = (px, py) if t.get("projection") in ("perspective2", "2") else (lw / 2, lh / 2)
        d = [-z[0], -z[1], f - z[2]]
        return [[cx * d[0] + f * xs[0], cx * d[1] + f * xs[1], cx * d[2] + f * (xs[2] - cx)],
                [cy * d[0] + f * ys[0], cy * d[1] + f * ys[1], cy * d[2] + f * (ys[2] - cy)],
                d]
    return [xs, ys, [0, 0, 1]]


def apply_h(hm, u, v):
    xn = hm[0][0] * u + hm[0][1] * v + hm[0][2]
    yn = hm[1][0] * u + hm[1][1] * v + hm[1][2]
    d = hm[2][0] * u + hm[2][1] * v + hm[2][2]
    if abs(d) < 1e-9:
        return None
    return xn / d, yn / d, d


def inv3(m):
    a, b, c = m[0]
    d, e, f = m[1]
    g, h, i = m[2]
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if abs(det) < 1e-12:
        return None
    k = 1.0 / det
    return [[(e * i - f * h) * k, (c * h - b * i) * k, (b * f - c * e) * k],
            [(f * g - d * i) * k, (a * i - c * g) * k, (c * d - a * f) * k],
            [(d * h - e * g) * k, (b * g - a * h) * k, (a * e - b * d) * k]]


def warp_rgba(w, h, rgba, hinv, x0, y0, bw, bh, step):
    """Render a sprite through the inverse homography into a bw x bh RGBA box (nearest neighbour)."""
    out = bytearray(bw * bh * 4)
    h00, h01, h02 = hinv[0]
    h10, h11, h12 = hinv[1]
    h20, h21, h22 = hinv[2]
    w4 = w * 4
    o = 0
    for j in range(bh):
        yl = y0 + (j + 0.5) * step
        a = h01 * yl + h02
        b = h11 * yl + h12
        c = h21 * yl + h22
        for i in range(bw):
            xl = x0 + (i + 0.5) * step
            d = h20 * xl + c
            if d > 1e-9:
                u = (h00 * xl + a) / d
                v = (h10 * xl + b) / d
                if 0 <= u < w and 0 <= v < h:
                    k = int(v) * w4 + int(u) * 4
                    out[o:o + 4] = rgba[k:k + 4]
            o += 4
    return bytes(out)


def box_transform(tr_bg0, ov, L=None):
    """Transform of a cell's box (cell.size): the per-cell scale relative to cell.bg.scale, plus rotation."""
    t = cell_transform(tr_bg0, ov, L)
    b = tr_bg0["scale"]
    return dict(t, scale=(t["scale"][0] / b[0] if b[0] else 1.0, t["scale"][1] / b[1] if b[1] else 1.0))


def cell_corners(L, tr_bg0, r, c, x, y):
    """The four corners of a cell's box on screen, in screenpack units (perspective included)."""
    cw, ch = L["cell"]
    t = box_transform(tr_bg0, cell_override(L, c, r), L)
    if not needs_warp(t):
        w, h = cw * t["scale"][0], ch * t["scale"][1]
        return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    lw, lh = L["localcoord"]
    hm = sprite_homography(x, y, 0, 0, t, lw, lh)
    out = []
    for u, v in ((0, 0), (cw, 0), (cw, ch), (0, ch)):
        p = apply_h(hm, u, v)
        if p is None or p[2] <= 0:
            return [(x, y), (x + cw, y), (x + cw, y + ch), (x, y + ch)]
        out.append(p[:2])
    return out


def grid_bounds(L, tr_bg0, rows=None, cols=None):
    """Bounding box (x0, y0, x1, y1) of the drawn grid, or of some rows / columns of it."""
    xs, ys = [], []
    for r, c, x, y in compute_cells(L):
        if (rows is not None and r not in rows) or (cols is not None and c not in cols):
            continue
        ov = cell_override(L, c, r)
        if ov and ov.get("skip"):
            continue
        for px, py in cell_corners(L, tr_bg0, r, c, x, y):
            xs.append(px)
            ys.append(py)
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def settle_1d(measure, shift, target, iters=12, tol=0.01):
    """Move something (shift) until measure() reaches target. Uses the measured slope (secant), because
    perspective makes a 1-unit move show up as more or less than 1 unit on screen. Returns "ok", "close" or
    "stuck" (moving had no effect, e.g. another override controls those cells)."""
    cur, slope = measure(), 1.0
    for _ in range(iters):
        err = target - cur
        if abs(err) < tol:
            return "ok"
        step = err / slope
        shift(step)
        new = measure()
        sl = (new - cur) / step
        if abs(sl) < 1e-6:
            shift(-step)
            return "stuck"
        slope = max(0.2, min(5.0, sl))
        cur = new
    return "ok" if abs(target - cur) < tol else "close"


def scale_grid_state(st, kx, ky, ax, ay):
    """Scale a whole select grid about the point (ax, ay): positions, cell size, spacing, offsets, sprite scales
    and per-cell overrides all change together so the grid keeps its look."""
    o = dict(st["lv"])
    o["pos_x"] = ax + (st["lv"]["pos_x"] - ax) * kx
    o["pos_y"] = ay + (st["lv"]["pos_y"] - ay) * ky
    for kk, f in (("cell_w", kx), ("cell_h", ky), ("sp_x", kx), ("sp_y", ky), ("po_x", kx), ("po_y", ky),
                  ("ps_x", kx), ("ps_y", ky)):
        o[kk] = st["lv"][kk] * f
    km = math.sqrt(abs(kx * ky))
    ovr = {}
    for key, d in st["ovr"].items():
        n = dict(d)
        if "offset" in d:
            n["offset"] = (d["offset"][0] * kx, d["offset"][1] * ky)
        if "spacing" in d:
            a, b = d["spacing"]
            if a != 0 and b == 0:
                n["spacing"] = (a * kx, 0.0) if abs(kx - ky) < 1e-9 else (a * kx, a * ky)
            else:
                n["spacing"] = (a * kx, b * ky)
        if "scale" in d:
            n["scale"] = (d["scale"][0] * kx, d["scale"][1] * ky)
        if d.get("focallength"):
            n["focallength"] = d["focallength"] * km
        ovr[key] = n
    sc = {p: (v[0] * kx, v[1] * ky) for p, v in st["scales"].items()}
    return {"lv": o, "ovr": ovr, "scales": sc}


def interpolate_override_lines(lines):
    """Blend per-row (or per-column) settings from the first line to the last: numbers change evenly, and the
    first line's projection is copied. `lines` is a list of override dicts (or None); returns the new list."""
    n = len(lines)
    if n < 3:
        return lines
    a, b = lines[0] or {}, lines[-1] or {}
    out = [dict(x) if x else {} for x in lines]
    for i in range(1, n - 1):
        f = i / (n - 1)
        d = out[i]
        for prop in ("offset", "spacing", "scale"):
            if prop in a and prop in b:
                d[prop] = tuple(a[prop][j] + (b[prop][j] - a[prop][j]) * f for j in range(2))
        for prop in ("angle", "xangle", "yangle", "focallength"):
            if prop in a and prop in b:
                d[prop] = a[prop] + (b[prop] - a[prop]) * f
        for prop in ("projection", "facing"):
            if prop in a:
                d[prop] = a[prop]
    return out


def autofit(n, area, ratio, keep_cols=None, square=True):
    """Best rows/cols/cell size to fit n cells into area=(x,y,w,h)."""
    ax, ay, aw, ah = area
    best = None
    col_range = [keep_cols] if keep_cols else range(1, max(1, n) + 1)
    for cols in col_range:
        rows = max(1, math.ceil(n / cols))
        cw = aw / (cols + (cols - 1) * ratio)
        chh = ah / (rows + (rows - 1) * ratio)
        if square:
            cw = chh = min(cw, chh)
        size = cw * chh
        if best is None or size > best[0] + 1e-9:
            best = (size, rows, cols, cw, chh)
    _, rows, cols, cw, chh = best
    cw, chh = max(1, math.floor(cw)), max(1, math.floor(chh))
    sp = round(min(cw, chh) * ratio)
    gw = cols * cw + (cols - 1) * sp
    gh = rows * chh + (rows - 1) * sp
    px = round(ax + (aw - gw) / 2)
    py = round(ay + (ah - gh) / 2)
    return {"rows": rows, "cols": cols, "cell": (cw, chh), "spacing": (sp, sp), "pos": (px, py)}


def numlist(text, n, default):
    parts = [p for p in re.split(r"[,\s]+", (text or "").strip()) if p]
    out = []
    for i in range(n):
        try:
            out.append(float(parts[i]))
        except (IndexError, ValueError):
            out.append(default[i] if i < len(default) else 0.0)
    return out


def motif_sprite_path(game, sysdef):
    if not sysdef or not sysdef.exists:
        return None
    spr = unquote(sysdef.ini.get("files", "spr", ""))
    if not spr:
        return None
    p = game.motif_file(spr, sysdef.path)
    return p if p.is_file() else None


def action_first_frame(text, action_no):
    """(group, number, x, y) of the first frame of [Begin Action N] in a def/air text."""
    cur = None
    for line in text.split("\n"):
        b = split_comment(line)[0].strip()
        m = re.match(r"^\[\s*begin\s+action\s+(-?\d+)\s*\]", b, re.I)
        if m:
            cur = int(m.group(1))
            continue
        if b.startswith("["):
            cur = None
            continue
        if cur == action_no and b and "=" not in b and ":" not in b \
                and not b.lower().startswith(("loopstart", "interpolate")):
            parts = [p.strip() for p in b.split(",")]
            try:
                return (int(float(parts[0])), int(float(parts[1])),
                        float(parts[2] or 0) if len(parts) > 2 else 0.0,
                        float(parts[3] or 0) if len(parts) > 3 else 0.0)
            except (ValueError, IndexError):
                continue
    return None


def select_bg_elements(sysdef):
    """Static view of the screenpack's [SelectBG *] layers (first frame, no motion)."""
    out = []
    if not sysdef or not sysdef.exists:
        return out
    ini, seen = sysdef.ini, set()
    for sec in ini.sections:
        if not sec.startswith("selectbg ") or sec in seen:
            continue
        seen.add(sec)
        typ = (ini.get(sec, "type", "normal") or "normal").strip().lower()
        if typ in ("dummy", "video"):
            continue
        ox = oy = 0.0
        if typ == "anim":
            try:
                fr = action_first_frame(sysdef.text, int(float(ini.get(sec, "actionno", "-1"))))
            except ValueError:
                fr = None
            if not fr or fr[0] < 0:
                continue
            g, n, ox, oy = fr
        else:
            g, n = [int(v) for v in numlist(ini.get(sec, "spriteno"), 2, [-1, 0])]
            if g < 0:
                continue
        sx, sy = numlist(ini.get(sec, "start"), 2, [0, 0])
        tx, ty = numlist(ini.get(sec, "tile"), 2, [0, 0])
        layer = int(numlist(ini.get(sec, "layerno"), 1, [0])[0])
        out.append({"spr": (g, n), "start": (sx + ox, sy + oy), "tile": (int(tx), int(ty)), "layer": layer})
    return out


ENGINE_EXE_NAMES = ["Ikemen_GO.exe", "Ikemen_GO_x64.exe", "Ikemen GO.exe", "Ikemen_GO_686.exe", "mugen.exe",
                    "winmugen.exe", "Ikemen_GO_Linux", "Ikemen_GO", "Ikemen_GO_MacOS", "Ikemen_GO.command"]


def find_engine_exe(game):
    root = game.root
    try:
        names = {n.lower(): n for n in os.listdir(root)}
    except OSError:
        return None
    order = ENGINE_EXE_NAMES if game.is_ikemen else ENGINE_EXE_NAMES[4:6] + ENGINE_EXE_NAMES[:4] + ENGINE_EXE_NAMES[6:]
    for n in order:
        if n.lower() in names and (root / names[n.lower()]).is_file():
            return root / names[n.lower()]
    for low, real in sorted(names.items()):
        if low.endswith(".exe") and ("ikemen" in low or "mugen" in low) and (root / real).is_file():
            return root / real
    return None


# Ikemen GO changed the unit of screenpack "focallength" on 2026-12-06 (commits b2a041c9 / 1827036b):
# before (v1.0.0 and older): the number is in 320x240 game units, and 0 can't project;
# after (nightly builds since then): the number is in the screenpack's localcoord units, and 0 means 512 game units.
FOCAL_CHANGE = datetime.datetime(2026, 12, 6, 16, 28, 41, tzinfo=datetime.timezone.utc)
FOCAL_RULE_LABELS = {"auto": "Auto (detect)", "old": "Ikemen GO 1.0 / older", "new": "Nightly (Dec 6 2026 or newer)"}
_BUILD_DATE_CACHE = {}


def engine_local_scale(localcoord):
    """Ikemen's localScale for a screenpack: its width (or 4:3 width for widescreen) divided by 320."""
    lw, lh = localcoord
    v = lw
    if lw * 3 > lh * 4:
        v = lh * 4 / 3
    return (v / 320.0) or 1.0


def exe_build_date(path):
    """The "BuildDate" (YYYY.MM.DD) Ikemen GO's release builds stamp into the exe's version info, or None."""
    try:
        st = path.stat()
    except OSError:
        return None
    ck = (str(path), st.st_mtime, st.st_size)
    if ck in _BUILD_DATE_CACHE:
        return _BUILD_DATE_CACHE[ck]
    key = "BuildDate".encode("utf-16-le") + b"\0\0"
    found = None
    try:
        with open(path, "rb") as fh:
            size = st.st_size
            for start in (max(0, size - 8 * 1024 * 1024), 0):  # resources sit near the end of the file
                fh.seek(start)
                data = fh.read()
                i = data.find(key)
                if i >= 0:
                    j = i + len(key)
                    while data[j:j + 2] == b"\0\0" and j < i + 64:
                        j += 2
                    end = j
                    while end + 1 < len(data) and data[end:end + 2] != b"\0\0" and end < j + 64:
                        end += 2
                    txt = data[j:end].decode("utf-16-le", "ignore")
                    m = re.search(r"(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})", txt)
                    if m:
                        found = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                    break
                if start == 0:
                    break
    except OSError:
        found = None
    _BUILD_DATE_CACHE[ck] = found
    return found


def _parse_when(txt):
    try:
        d = datetime.datetime.fromisoformat(str(txt).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)


def detect_focal_rules(game):
    """Which Ikemen GO focal-length rules the installed engine uses: ("old" | "new" | None, reason)."""
    if not game or not game.is_ikemen:
        return None, "not Ikemen GO"
    exe = find_engine_exe(game)
    if exe is not None:
        bd = exe_build_date(exe)
        if bd is not None:
            return ("new" if bd >= FOCAL_CHANGE.date() else "old"), f"{exe.name} built {bd:%Y-%m-%d}"
    try:
        state = json.loads((game.root / "ikemen_updater_state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = None
    if isinstance(state, dict):
        tag = str(state.get("tag") or "")
        when = _parse_when(state.get("asset_updated") or "") or _parse_when(state.get("published_at") or "")
        if when is not None:
            return ("new" if when >= FOCAL_CHANGE else "old"), f"{tag or 'build'} from {when:%Y-%m-%d} (Ikemen GO Updater)"
        m = re.match(r"v?(\d+)\.(\d+)\.(\d+)", tag)
        if m and tuple(int(x) for x in m.groups()) <= (1, 0, 0):
            return "old", f"{tag} (Ikemen GO Updater)"
        if tag.lower() == "nightly":
            return "new", "nightly (Ikemen GO Updater)"
    return None, "engine version unknown"


def launch_engine(game, args=None):
    exe = find_engine_exe(game)
    if not exe:
        raise RuntimeError("Couldn't find Ikemen_GO.exe / mugen.exe in the game folder.")
    cmd = [str(exe)] + list(args or [])
    if IS_WIN:
        subprocess.Popen(cmd, cwd=str(game.root), creationflags=0x00000008)  # DETACHED_PROCESS
    else:
        subprocess.Popen(cmd, cwd=str(game.root), start_new_session=True)
    return exe


def engine_config_path(game):
    for p in (game.root / "save" / "config.ini", game.root / "save" / "config.json", game.root / "data" / "mugen.cfg"):
        if p.is_file():
            return p
    return None


def current_default_motif(game):
    cfg = engine_config_path(game)
    if not cfg:
        return None
    text = read_text_best(cfg)
    if cfg.suffix.lower() == ".json":
        try:
            return json.loads(text).get("Motif")
        except (ValueError, AttributeError):
            return None
    m = re.search(r"(?im)^\s*motif\s*=\s*(.+?)\s*(?:;.*)?$", text)
    return unquote(m.group(1)) if m else None


def set_default_motif(game, motif_path, keep=30):
    """Make motif_path the engine's default screenpack. Returns the config file changed."""
    cfg = engine_config_path(game)
    if not cfg:
        raise RuntimeError("No engine config found (save/config.ini, save/config.json or data/mugen.cfg). "
                           "Run the game once so it creates one.")
    rel = game.rel(motif_path)
    make_backup(cfg, game.root, keep)
    if cfg.suffix.lower() == ".json":
        data = json.loads(read_text_best(cfg))
        data["Motif"] = rel
        cfg.write_text(json.dumps(data, indent=2), "utf-8")
        return cfg
    tf = TextFile(cfg)
    for i, line in enumerate(tf.lines):
        body = split_comment(line)[0]
        if "=" in body and body.split("=", 1)[0].strip().lower() == "motif":
            m = VAL_RE.match(line)
            tf.lines[i] = (m.group(1) + rel + m.group(3)) if m else f"motif = {rel}"
            tf.save()
            return cfg
    sec = "config" if cfg.suffix.lower() == ".ini" else "options"
    for i, line in enumerate(tf.lines):
        m = SECTION_RE.match(split_comment(line)[0])
        if m and m.group(1).strip().lower() == sec:
            tf.lines.insert(i + 1, ("Motif" if sec == "config" else "motif") + f" = {rel}")
            tf.save()
            return cfg
    raise RuntimeError(f"Couldn't find where to put the motif setting in {cfg.name}.")


# ============================================================================
# Archives, analysis and installation
# ============================================================================
def safe_rel(name: str) -> str:
    name = name.replace("\\", "/")
    parts = [p for p in name.split("/") if p not in ("", ".", "..")]
    if parts and re.match(r"^[A-Za-z]:$", parts[0]):
        parts = parts[1:]
    parts = [re.sub(r'[<>:"|?*\x00-\x1f]', "_", p).rstrip(" .") or "_" for p in parts]
    return "/".join(parts)


def zip_member_name(info) -> str:
    name = info.filename
    if not (info.flag_bits & 0x800):
        try:
            raw = name.encode("cp437")
        except UnicodeEncodeError:
            return name
        for enc in ("utf-8", "cp932"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                continue
    return name


def extract_zip(path, dest: Path):
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            orig = zip_member_name(info)
            rel = safe_rel(orig)
            if not rel or any(p.lower() in JUNK_NAMES for p in rel.split("/")):
                continue
            target = dest / rel
            if info.is_dir() or orig.endswith(("/", "\\")):
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)


def extract_tar(path, dest: Path):
    with tarfile.open(path) as tf:
        for m in tf.getmembers():
            rel = safe_rel(m.name)
            if not rel or not (m.isfile() or m.isdir()):
                continue
            target = dest / rel
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            src = tf.extractfile(m)
            if src:
                with src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)


def _run(cmd, timeout=600):
    kw = {}
    if IS_WIN:
        kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, **kw)


def find_7z():
    for n in ("7z", "7za", "7zz", "7z.exe"):
        w = shutil.which(n)
        if w:
            return w
    for p in (r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe",
              r"C:\Program Files\NanaZip\7z.exe"):
        if Path(p).is_file():
            return p
    return None


def find_unrar():
    for n in ("unrar", "UnRAR.exe"):
        w = shutil.which(n)
        if w:
            return w
    for p in (r"C:\Program Files\WinRAR\UnRAR.exe", r"C:\Program Files (x86)\WinRAR\UnRAR.exe"):
        if Path(p).is_file():
            return p
    return None


def _clear_dir(d: Path):
    for c in list(d.iterdir()):
        if c.is_dir():
            shutil.rmtree(c, ignore_errors=True)
        else:
            try:
                c.unlink()
            except OSError:
                pass


def extract_archive(path, dest: Path, log=print):
    path = Path(path)
    dest.mkdir(parents=True, exist_ok=True)
    if zipfile.is_zipfile(path):
        extract_zip(path, dest)
        return
    try:
        if tarfile.is_tarfile(path):
            extract_tar(path, dest)
            return
    except (OSError, tarfile.TarError):
        pass
    cmds = []
    sz = find_7z()
    if sz:
        cmds.append([sz, "x", "-y", f"-o{dest}", str(path)])
    if path.suffix.lower() == ".rar":
        ur = find_unrar()
        if ur:
            cmds.append([ur, "x", "-y", "-o+", str(path), str(dest) + os.sep])
    tar = shutil.which("tar")
    if tar:
        cmds.append([tar, "-xf", str(path), "-C", str(dest)])
    for cmd in cmds:
        try:
            r = _run(cmd)
        except (OSError, subprocess.SubprocessError):
            continue
        if r.returncode == 0 and any(dest.iterdir()):
            return
        _clear_dir(dest)
    raise RuntimeError(
        f"Could not open '{path.name}'. ZIP files work out of the box; for .7z / .rar please "
        "install 7-Zip (https://www.7-zip.org) and try again.")


def iter_files(root):
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d.lower() not in JUNK_NAMES]
        for f in fns:
            if f.lower() in JUNK_NAMES or f.startswith("._"):
                continue
            yield Path(dp) / f


def extract_nested(root: Path, log=print, depth=2):
    """If no .def files are present, open archives found inside (one level)."""
    for _ in range(depth):
        if any(p.suffix.lower() == ".def" for p in iter_files(root)):
            return
        inner = [p for p in iter_files(root) if p.suffix.lower() in ARCHIVE_EXTS]
        if not inner:
            return
        for a in inner:
            try:
                extract_archive(a, a.parent / (a.stem + "_extracted"), log)
                log(f"Opened inner archive {a.name}")
            except Exception as e:  # noqa: BLE001
                log(f"Could not open inner archive {a.name}: {e}")


class InstallItem:
    def __init__(self, kind, src_dir, defs, main_def, name, target, loose, source_label):
        self.kind = kind
        self.src_dir = Path(src_dir)
        self.defs = defs
        self.main_def = main_def
        self.name = name
        self.target = target
        self.loose = loose
        self.source_label = source_label
        self.include = True
        self.parent = None          # stage living inside a character folder
        self.copy_files = None      # explicit file list for loose stages
        self.extra = []             # referenced files from outside the stage folder
        self.final_target = None
        self.registered = []        # select.def tokens / stage paths after install

    @property
    def label_kind(self):
        return {"char": "Character", "stage": "Stage", "screenpack": "Screenpack", "lifebar": "Lifebar",
                "module": "Module"}.get(self.kind, self.kind.title())

    @property
    def base_rel(self):
        """Where this kind of item is installed, relative to the game folder."""
        return {"char": "chars", "stage": "stages", "screenpack": "data", "lifebar": "data",
                "module": "external/mods"}[self.kind]


def _resolve_ref(value, def_dir: Path, root: Path, all_files):
    v = value.replace("\\", "/").strip()
    while v.startswith("./"):
        v = v[2:]
    cands = [def_dir / v, def_dir.parent / v, root / v]
    if v.lower().startswith("stages/"):
        cands.append(def_dir / v[7:])
    for c in cands:
        if c.is_file():
            return c
    base = v.rsplit("/", 1)[-1].lower()
    for f in all_files:
        if f.name.lower() == base:
            return f
    return None


def stage_refs(text):
    """Yield (line_index, key, value) for file references in a stage def."""
    for i, line in enumerate(text.split("\n")):
        body, _ = split_comment(line)
        if "=" not in body:
            continue
        k, v = body.split("=", 1)
        v = unquote(v)
        if v and len(v) < 260 and Path(v.replace("\\", "/")).suffix.lower() in STAGE_FILE_EXTS:
            yield i, k.strip().lower(), v


def analyze_source(root, stem, mode="auto", source_label=""):
    """Find characters and stages inside an extracted archive / folder."""
    root = Path(root)
    stem = sanitize_folder(stem)
    all_files = list(iter_files(root))
    defs = [p for p in all_files if p.suffix.lower() == ".def"]
    kinds, inis = {}, {}
    for p in defs:
        k, ini = classify_def(read_text_best(p))
        inis[p] = ini
        if mode in ("char", "stage") and k in ("char", "stage", "other"):
            k = mode
        kinds[p] = k
    char_defs = sorted([p for p in defs if kinds[p] == "char"],
                       key=lambda p: (len(p.relative_to(root).parts), str(p).lower()))
    char_items = []
    for p in char_defs:
        d = p.parent
        owner = next((it for it in char_items if is_within(d, it.src_dir)), None)
        if owner:
            owner.defs.append(p.relative_to(owner.src_dir).as_posix())
            continue
        loose = d == root or d.name.lower() == "chars"
        target = stem if loose else sanitize_folder(d.name)
        char_items.append(InstallItem("char", d, [p.name], p.name, "", target, loose, source_label))
    for it in char_items:
        direct = [x for x in it.defs if "/" not in x]
        pref = [x for x in direct if Path(x).stem.lower() in (it.target.lower(), it.src_dir.name.lower())]
        it.main_def = pref[0] if pref else sorted(direct or it.defs, key=lambda n: (len(n), n.lower()))[0]
        info = char_info_from_ini(inis.get(it.src_dir / it.main_def) or IniDoc(""))
        it.name = info["displayname"] or info["name"] or it.target

    stage_items = []
    groups = {}
    for p in sorted([p for p in defs if kinds[p] == "stage"], key=lambda p: str(p).lower()):
        owner = next((it for it in char_items if is_within(p, it.src_dir)), None)
        if owner:
            st = InstallItem("stage", owner.src_dir, [p.relative_to(owner.src_dir).as_posix()],
                             p.relative_to(owner.src_dir).as_posix(),
                             unquote(inis[p].get("info", "name", "")) or p.stem,
                             "", False, source_label)
            st.parent = owner
            stage_items.append(st)
            continue
        groups.setdefault(p.parent, []).append(p)
    for d, ps in groups.items():
        loose = d == root or d.name.lower() in ("stages", "stage")
        target = stem if loose else sanitize_folder(d.name)
        if loose and len(ps) == 1 and len(groups) > 1:
            target = sanitize_folder(ps[0].stem)
        it = InstallItem("stage", d, [p.name for p in ps], ps[0].name,
                         unquote(inis[ps[0]].get("info", "name", "")) or ps[0].stem,
                         target, loose, source_label)
        if loose:
            files = set(ps)
            for f in d.iterdir():
                if f.is_file() and f.suffix.lower() != ".def" and f.name.lower() not in JUNK_NAMES:
                    files.add(f)
        else:
            files = None
        extra = []
        for p in ps:
            for _, _, v in stage_refs(read_text_best(p)):
                src = _resolve_ref(v, p.parent, root, all_files)
                if not src:
                    continue
                inside = (src in files) if files is not None else is_within(src, d)
                if not inside and src not in extra:
                    extra.append(src)
        it.copy_files = sorted(files) if files is not None else None
        it.extra = extra
        stage_items.append(it)
    return char_items + stage_items + analyze_addons(root, stem, defs, kinds, all_files, char_items + stage_items,
                                                     source_label)


GAME_DIR_NAMES = {"chars", "stages", "sound", "font", "external", "save", "plugins", "data"}
ADDON_REF_EXTS = {".sff", ".snd", ".fnt", ".def", ".air", ".png", ".ttf", ".otf", ".mp3", ".ogg", ".wav", ".flac",
                  ".lua", ".zss", ".mp4", ".webm", ".glsl", ".frag", ".vert", ".act", ".pcx", ".cns", ".cmd"}


def addon_refs(text):
    """File references in a screenpack / lifebar / storyboard def."""
    for i, line in enumerate(text.split("\n")):
        body, _ = split_comment(line)
        if "=" not in body:
            continue
        k, v = body.split("=", 1)
        for part in v.split(","):
            part = unquote(part)
            if part and len(part) < 260 and Path(part.replace("\\", "/")).suffix.lower() in ADDON_REF_EXTS:
                yield i, k.strip().lower(), part


def _addon_extras(def_paths, item_dir, root, all_files):
    """Files a screenpack/lifebar refers to that live outside its folder in the archive.
    Returns [(source_path, relative_destination)] so the engine finds them from the item's folder."""
    out, seen = [], set()
    todo = [(p, "", 0) for p in def_paths]   # (def file, its folder inside the installed item, depth)
    while todo:
        p, rel_dir, depth = todo.pop()
        for _, _, v in addon_refs(read_text_best(p)):
            norm = v.replace("\\", "/").lstrip("/")
            if ".." in norm.split("/") or re.match(r"^[A-Za-z]:", norm):
                continue
            if (p.parent / norm).is_file() and is_within(p.parent / norm, item_dir):
                src = p.parent / norm
                child_dir = src.parent.relative_to(item_dir).as_posix() if src.parent != item_dir else ""
            else:
                cands = [p.parent / norm, root / norm, root / "data" / norm, root / "font" / norm,
                         root / "sound" / norm]
                src = next((c for c in cands if c.is_file()), None)
                if src is None:
                    base = norm.rsplit("/", 1)[-1].lower()
                    src = next((f for f in all_files if f.name.lower() == base), None)
                if src is None or is_within(src, item_dir):
                    continue
                rel = safe_rel(f"{rel_dir}/{norm}" if rel_dir else norm)
                if not rel:
                    continue
                if (src, rel) not in seen:
                    seen.add((src, rel))
                    out.append((src, rel))
                child_dir = rel.rsplit("/", 1)[0] if "/" in rel else ""
            if src.suffix.lower() == ".def" and depth < 2:
                todo.append((src, child_dir, depth + 1))
    return out


def analyze_addons(root, stem, defs, kinds, all_files, other_items, source_label):
    items = []
    claimed = [it.src_dir for it in other_items if it.kind == "char"]
    # screenpacks: folder holding a system.def-style file
    sp_dirs = {}
    for p in defs:
        if kinds.get(p) == "screenpack" and not p.name.startswith("+"):
            sp_dirs.setdefault(p.parent, []).append(p)
    for d, ps in sp_dirs.items():
        loose = d == root or d.name.lower() == "data"
        main = next((p for p in ps if p.name.lower() == "system.def"), ps[0])
        ini = IniDoc(read_text_best(main))
        it = InstallItem("screenpack", d, [p.name for p in ps], main.name,
                         unquote(ini.get("info", "name", "")) or (stem if loose else d.name),
                         stem if loose else sanitize_folder(d.name), loose, source_label)
        it.extra = _addon_extras(ps, d, root, all_files)
        it.skip_dirs = [c for c in claimed if is_within(c, d)]
        if loose:
            it.skip_dirs += [d / n for n in os.listdir(d) if (d / n).is_dir() and n.lower() in GAME_DIR_NAMES]
        items.append(it)
    # lifebars that aren't part of a screenpack folder
    lb_dirs = {}
    for p in defs:
        if kinds.get(p) == "lifebar" and not any(is_within(p, d) for d in sp_dirs):
            lb_dirs.setdefault(p.parent, []).append(p)
    for d, ps in lb_dirs.items():
        loose = d == root or d.name.lower() == "data"
        main = next((p for p in ps if p.name.lower() == "fight.def"), ps[0])
        ini = IniDoc(read_text_best(main))
        it = InstallItem("lifebar", d, [p.name for p in ps], main.name,
                         unquote(ini.get("info", "name", "")) or (stem if loose else d.name),
                         stem if loose else sanitize_folder(d.name), loose, source_label)
        it.extra = _addon_extras(ps, d, root, all_files)
        it.skip_dirs = [c for c in claimed if is_within(c, d)]
        if loose:
            it.skip_dirs += [d / n for n in os.listdir(d) if (d / n).is_dir() and n.lower() in GAME_DIR_NAMES]
        items.append(it)
    # Ikemen modules: an external/mods tree, or Lua files with nothing else recognisable
    mods_dirs = sorted({p.parent for p in all_files if p.parent.name.lower() == "mods"
                        and p.parent.parent.name.lower() == "external"} |
                       {d for d in (root / "external" / "mods",) if d.is_dir()}, key=str)
    if mods_dirs:
        for md in mods_dirs:
            for child in sorted(md.iterdir(), key=lambda c: c.name.lower()):
                if child.name.lower() in JUNK_NAMES:
                    continue
                it = InstallItem("module", child if child.is_dir() else md, [child.name], child.name,
                                 child.stem if child.is_file() else child.name, child.name, False, source_label)
                it.module_file = child if child.is_file() else None
                items.append(it)
    elif not other_items and not items:
        luas = [p for p in all_files if p.suffix.lower() == ".lua" or p.name.lower() == "+system.def"]
        if luas:
            tops = {p.relative_to(root).parts[0] for p in all_files}
            if len(tops) == 1 and (root / next(iter(tops))).is_dir():
                src = root / next(iter(tops))
                name = src.name
            else:
                src, name = root, stem
            it = InstallItem("module", src, [p.name for p in luas], luas[0].name, name, sanitize_folder(name),
                             src == root, source_label)
            it.module_file = None
            items.append(it)
    return items


def unique_target(base_dir: Path, name: str) -> str:
    if not (base_dir / name).exists():
        return name
    i = 2
    while (base_dir / f"{name}_{i}").exists():
        i += 1
    return f"{name}_{i}"


def _ignore_junk(_d, names):
    return [n for n in names if n.lower() in JUNK_NAMES or n.startswith("._")]


def fix_stage_paths(game: Game, def_path: Path, search_root: Path, backup=False, keep=30, dry_run=False,
                    files=None):
    """Rewrite file references in a stage def that no longer resolve.
    Returns (changed_count, missing_values). With dry_run nothing is written (the count is what would change).
    `files` can pass a ready list of the files under search_root (saves re-walking a shared folder)."""
    tf = TextFile(def_path)
    if files is None:
        files = list(iter_files(search_root))
    changed, missing = 0, []
    for i, line in enumerate(tf.lines):
        body, comment = split_comment(line)
        if "=" not in body:
            continue
        key, val = body.split("=", 1)
        v = unquote(val)
        if not v or Path(v.replace("\\", "/")).suffix.lower() not in STAGE_FILE_EXTS:
            continue
        norm = v.replace("\\", "/")
        if (def_path.parent / norm).is_file() or (game.root / norm).is_file():
            continue
        base = norm.rsplit("/", 1)[-1].lower()
        found = next((f for f in files if f.name.lower() == base), None)
        if not found:
            missing.append(v)
            continue
        new = game.rel(found)
        trail = body[len(body.rstrip()):]
        prefix = re.match(r"^(\s*[^=]*=[ \t]*)", body).group(1)
        tf.lines[i] = prefix + new + trail + comment
        changed += 1
    if changed and not dry_run:
        if backup:
            make_backup(def_path, game.root, keep)
        tf.save()
    return changed, missing


def install_items(game: Game, items, conflict="rename", log=print, trash=None):
    """Copy items into the game. conflict: rename | overwrite | merge | skip"""
    done = []
    for it in [i for i in items if i.include and i.kind == "char"]:
        game.chars_dir.mkdir(parents=True, exist_ok=True)
        name = sanitize_folder(it.target)
        dest = game.chars_dir / name
        merge = False
        if dest.exists():
            if conflict == "skip":
                log(f"Skipped character '{name}' (folder already exists).")
                continue
            if conflict == "rename":
                name = unique_target(game.chars_dir, name)
                dest = game.chars_dir / name
            elif conflict == "overwrite":
                (trash or (lambda p: shutil.rmtree(p)))(dest)
            else:
                merge = True
        shutil.copytree(it.src_dir, dest, ignore=_ignore_junk, dirs_exist_ok=merge)
        it.final_target = name
        main = it.main_def
        tok = name if ("/" not in main and Path(main).stem.lower() == name.lower()) else f"{name}/{main}"
        it.registered = [tok]
        log(f"Installed character '{it.name}' -> chars/{name}")
        done.append(it)
    for it in [i for i in items if i.include and i.kind == "stage"]:
        if it.parent is not None:
            if not it.parent.include or not it.parent.final_target:
                continue
            folder = game.chars_dir / it.parent.final_target
            dpath = folder / it.defs[0]
            if dpath.is_file():
                fix_stage_paths(game, dpath, folder)
                it.registered = [game.rel(dpath)]
                it.final_target = it.parent.final_target
                log(f"Stage '{it.name}' found inside character folder -> {it.registered[0]}")
                done.append(it)
            continue
        game.stages_dir.mkdir(parents=True, exist_ok=True)
        name = sanitize_folder(it.target)
        dest = game.stages_dir / name
        merge = False
        if dest.exists():
            if conflict == "skip":
                log(f"Skipped stage '{name}' (folder already exists).")
                continue
            if conflict == "rename":
                name = unique_target(game.stages_dir, name)
                dest = game.stages_dir / name
            elif conflict == "overwrite":
                (trash or (lambda p: shutil.rmtree(p)))(dest)
            else:
                merge = True
        if it.copy_files is not None:
            dest.mkdir(parents=True, exist_ok=True)
            for f in it.copy_files:
                shutil.copy2(f, dest / f.name)
        else:
            shutil.copytree(it.src_dir, dest, ignore=_ignore_junk, dirs_exist_ok=merge)
        for f in it.extra:
            if not (dest / f.name).exists():
                shutil.copy2(f, dest / f.name)
        it.final_target = name
        it.registered = []
        for d in it.defs:
            dp = dest / d
            n, missing = fix_stage_paths(game, dp, dest)
            if n:
                log(f"  fixed {n} file path(s) in {d}")
            for m in missing:
                log(f"  note: {d} refers to '{m}', which was not included in the archive")
            it.registered.append(game.rel(dp))
        log(f"Installed stage '{it.name}' -> stages/{name}")
        done.append(it)
    for it in [i for i in items if i.include and i.kind in ("screenpack", "lifebar", "module")]:
        base = game.root / it.base_rel
        base.mkdir(parents=True, exist_ok=True)
        if it.kind == "module" and getattr(it, "module_file", None) is not None:
            name = it.module_file.name
            dest = base / name
            if dest.exists() and conflict == "skip":
                log(f"Skipped module '{name}' (already installed).")
                continue
            if dest.exists() and conflict == "rename":
                name = unique_target(base, Path(name).stem) + it.module_file.suffix
                dest = base / name
            shutil.copy2(it.module_file, dest)
            it.final_target, it.registered = name, [game.rel(dest)]
            log(f"Installed module '{it.name}' -> {it.base_rel}/{name}")
            done.append(it)
            continue
        name = sanitize_folder(it.target)
        dest = base / name
        merge = False
        if dest.exists():
            if conflict == "skip":
                log(f"Skipped {it.label_kind.lower()} '{name}' (folder already exists).")
                continue
            if conflict == "rename":
                name = unique_target(base, name)
                dest = base / name
            elif conflict == "overwrite":
                (trash or (lambda p: shutil.rmtree(p)))(dest)
            else:
                merge = True
        skip = {Path(x).resolve() for x in getattr(it, "skip_dirs", [])}

        def ignore(d, names, skip=skip):
            out = _ignore_junk(d, names)
            for n in names:
                try:
                    if (Path(d) / n).resolve() in skip:
                        out.append(n)
                except OSError:
                    pass
            return out
        shutil.copytree(it.src_dir, dest, ignore=ignore, dirs_exist_ok=merge)
        for src, rel in getattr(it, "extra", []):
            out = dest / rel
            if not out.exists():
                out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, out)
        it.final_target = name
        it.registered = [game.rel(dest / d) for d in it.defs if it.kind != "module"] or [game.rel(dest)]
        extra = f" (+{len(it.extra)} file(s) it needs from elsewhere in the archive)" if getattr(it, "extra", None) \
            else ""
        log(f"Installed {it.label_kind.lower()} '{it.name}' -> {it.base_rel}/{name}{extra}")
        done.append(it)
    return done


# ============================================================================
# Screenpacks, lifebars and modules
# ============================================================================
class AddonInfo:
    def __init__(self, kind, path, ini, game):
        self.kind = kind
        self.path = Path(path)
        self.relpath = game.rel(self.path)
        self.name = unquote(ini.get("info", "name", "")) or (self.path.parent.name if self.path.parent != game.root / "data"
                                                             else self.path.stem)
        self.author = unquote(ini.get("info", "author", ""))
        lc = numlist(ini.get("info", "localcoord"), 2, [320, 240])
        self.localcoord = f"{int(lc[0])}×{int(lc[1])}"
        self.fight_value = unquote(ini.get("files", "fight", "")) if kind == "screenpack" else ""

    @property
    def key(self):
        return self.relpath.lower()


def _walk_defs(folder: Path, max_depth=3):
    if not folder.is_dir():
        return
    base = len(folder.parts)
    for dp, dns, fns in os.walk(folder):
        dns[:] = sorted(d for d in dns if d.lower() not in JUNK_NAMES and not d.startswith("_"))
        if len(Path(dp).parts) - base >= max_depth:
            dns[:] = []
        for fn in sorted(fns, key=str.lower):
            if fn.lower().endswith(".def") and not fn.startswith("+"):
                yield Path(dp) / fn


def scan_addons(game):
    """(screenpacks, lifebars) found under data/."""
    sps, lbs = [], []
    for p in _walk_defs(game.root / "data"):
        kind, ini = classify_def(read_text_best(p))
        if kind == "screenpack":
            sps.append(AddonInfo("screenpack", p, ini, game))
        elif kind == "lifebar":
            lbs.append(AddonInfo("lifebar", p, ini, game))
    return sps, lbs


def resolve_motif_file(game, motif_path, value, default="fight.def"):
    """Find a file named in a screenpack the way the engines do (screenpack folder, game folder, data/)."""
    v = (unquote(value) or default).replace("\\", "/")
    for base in (Path(motif_path).parent, game.root, game.root / "data"):
        f = find_file_ci(base, v)
        if f:
            return f
    return None


def screenpack_lifebar(game, sp):
    return resolve_motif_file(game, sp.path, sp.fight_value)


def ini_set_value(path, section, key, value, game_root=None, keep=30):
    """Set key=value in [section] of an ini-style file, keeping everything else byte-for-byte."""
    tf = TextFile(path)
    sec, start, end, hit = None, None, None, None
    for i, line in enumerate(tf.lines):
        body = split_comment(line)[0]
        m = SECTION_RE.match(body)
        if m:
            if sec == section.lower() and end is None:
                end = i
            sec = m.group(1).strip().lower()
            if sec == section.lower() and start is None:
                start = i
            continue
        if sec == section.lower() and hit is None and "=" in body and \
                body.split("=", 1)[0].strip().lower() == key.lower():
            hit = i
    if game_root is not None:
        make_backup(path, game_root, keep)
    if hit is not None:
        m = VAL_RE.match(tf.lines[hit])
        tf.lines[hit] = (m.group(1) + value + m.group(3)) if m else f"{key} = {value}"
    elif start is not None:
        end = end if end is not None else len(tf.lines)
        ins = end
        while ins - 1 > start and not split_comment(tf.lines[ins - 1])[0].strip():
            ins -= 1
        tf.lines.insert(ins, f"{key} = {value}")
    else:
        at = len(tf.lines) - 1 if tf.lines and tf.lines[-1] == "" else len(tf.lines)
        tf.lines[at:at] = ["", f"[{section}]", f"{key} = {value}"]
    tf.save()


def set_screenpack_lifebar(game, sp_path, fight_path, keep=30):
    sp_path, fight_path = Path(sp_path), Path(fight_path)
    value = fight_path.name if fight_path.parent.resolve() == sp_path.parent.resolve() else game.rel(fight_path)
    ini_set_value(sp_path, "Files", "fight", value, game.root, keep)
    return value


# ---- Ikemen modules (external/mods). The engine skips Lua files whose name starts with "-".
DISABLED_LIST = ".roster_manager_disabled.json"


class ModuleInfo:
    def __init__(self, path, game):
        self.path = Path(path)
        self.name = self.path.name
        self.relpath = game.rel(self.path)
        files = module_files(self.path)
        self.lua = [f for f in files if f.suffix.lower() == ".lua"]
        self.patches = [f for f in files if f.name.lower() in ("+system.def", "-+system.def")]
        self.enabled = any(not f.name.startswith("-") for f in self.lua + self.patches)
        self.kind = "Screenpack patch" if self.patches and not self.lua else ("Lua module" if self.lua else "Files")
        self.count = len(files)


def module_files(path):
    path = Path(path)
    if path.is_file():
        return [path]
    return [f for f in iter_files(path)]


def scan_modules(game):
    mods = game.root / "external" / "mods"
    if not mods.is_dir():
        return []
    return [ModuleInfo(c, game) for c in sorted(mods.iterdir(), key=lambda c: c.name.lower())
            if c.name.lower() not in JUNK_NAMES and c.name != DISABLED_LIST]


def _disabled_record(game):
    p = game.root / "external" / "mods" / DISABLED_LIST
    try:
        return p, json.loads(p.read_text("utf-8"))
    except (OSError, ValueError):
        return p, {}


def set_module_enabled(game, mod, enabled):
    """Disable by adding the engine's '-' prefix to its Lua files / +system.def; enable by undoing it."""
    rec_path, rec = _disabled_record(game)
    changed = 0
    if not enabled:
        for f in mod.lua + mod.patches:
            if not f.name.startswith("-"):
                new = f.with_name("-" + f.name)
                f.rename(new)
                rec[game.rel(new)] = f.name
                changed += 1
    else:
        mine = {k: v for k, v in rec.items() if (game.root / k).exists() and is_within(game.root / k, mod.path)
                or (game.root / k) == mod.path}
        for k, orig in mine.items():
            (game.root / k).rename((game.root / k).with_name(orig))
            rec.pop(k, None)
            changed += 1
        if not mine:  # disabled by hand: undo the prefix on the module's own files
            for f in mod.lua + mod.patches:
                if f.name.startswith("-") and (mod.path.is_file() or f.name.lower() == "-+system.def"
                                               or len(mod.lua) == 1):
                    f.rename(f.with_name(f.name[1:]))
                    changed += 1
    rec_path.parent.mkdir(parents=True, exist_ok=True)
    if rec:
        rec_path.write_text(json.dumps(rec, indent=1), "utf-8")
    elif rec_path.exists():
        rec_path.unlink()
    return changed


# ============================================================================
# Deleting
# ============================================================================
def _rm_readonly(func, p, _exc):
    try:
        os.chmod(p, stat.S_IWRITE)
        func(p)
    except OSError:
        pass


def _win_recycle(path: Path) -> bool:
    from ctypes import wintypes
    import ctypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort),
                    ("fAnyOperationsAborted", wintypes.BOOL), ("hNameMappings", ctypes.c_void_p),
                    ("lpszProgressTitle", wintypes.LPCWSTR)]
    op = SHFILEOPSTRUCTW()
    op.wFunc = 3  # FO_DELETE
    op.pFrom = str(path) + "\0"
    op.fFlags = 0x40 | 0x10 | 0x04 | 0x400  # ALLOWUNDO | NOCONFIRMATION | SILENT | NOERRORUI
    res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return res == 0 and not op.fAnyOperationsAborted and not path.exists()


def send_to_trash(path, game_root) -> str:
    path = Path(path).resolve()
    if not path.exists():
        return "already gone"
    if IS_WIN:
        try:
            if _win_recycle(path):
                return "sent to the Recycle Bin"
        except Exception:  # noqa: BLE001
            pass
    else:
        for cmd in (["gio", "trash", str(path)], ["trash-put", str(path)]):
            if shutil.which(cmd[0]):
                try:
                    _run(cmd, 60)
                except (OSError, subprocess.SubprocessError):
                    continue
                if not path.exists():
                    return "moved to the trash"
    tdir = Path(game_root) / "_manager_trash" / datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    tdir.mkdir(parents=True, exist_ok=True)
    shutil.move(str(path), str(tdir / path.name))
    return f"moved to {tdir}"


def delete_path(path, mode, game_root) -> str:
    path = Path(path)
    if mode == "permanent":
        if path.is_dir():
            if sys.version_info >= (3, 12):
                shutil.rmtree(path, onexc=_rm_readonly)
            else:
                shutil.rmtree(path, onerror=_rm_readonly)
        elif path.exists():
            path.unlink()
        return "deleted permanently"
    return send_to_trash(path, game_root)


def stage_delete_targets(game: Game, stage: StageInfo, all_stages):
    """Files/folders to remove for a stage, without touching files other stages use."""
    sdir = stage.path.parent
    if sdir != game.stages_dir and is_within(sdir, game.stages_dir):
        top = game.stages_dir / Path(game.rel(sdir)).parts[1]
        others = [s for s in all_stages if s is not stage and is_within(s.path, top)]
        if not others:
            return [top]
    others_refs = set()
    for s in all_stages:
        if s is stage:
            continue
        for _, _, v in stage_refs(read_text_best(s.path)):
            r = _resolve_ref(v, s.path.parent, game.root, [])
            if r:
                others_refs.add(r.resolve())
    targets = [stage.path]
    for _, _, v in stage_refs(read_text_best(stage.path)):
        r = _resolve_ref(v, stage.path.parent, game.root, [])
        if r and is_within(r, game.stages_dir) and r.resolve() not in others_refs and r not in targets:
            targets.append(r)
    return targets


def open_path(p):
    p = str(p)
    if IS_WIN:
        os.startfile(p)  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", p])
    else:
        subprocess.Popen(["xdg-open", p])


def open_in_editor(p):
    if IS_WIN:
        subprocess.Popen(["notepad.exe", str(p)])
    else:
        open_path(p)


# ============================================================================
# Updates from GitHub
# ============================================================================
def parse_version(v) -> tuple:
    nums = [int(x) for x in re.findall(r"\d+", str(v))[:4]]
    return tuple(nums) if nums else (0,)


def http_get(url, timeout=20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"IkemenRosterManager/{APP_VERSION}",
                                               "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
        return r.read()


def fetch_latest():
    """Return (remote_version, script_bytes, changelog_text) from the GitHub main branch."""
    src = http_get(RAW_BASE + "ikemen_manager.py")
    m = re.search(rb'^APP_VERSION\s*=\s*"([^"]+)"', src, re.M)
    if not m:
        raise RuntimeError("The file on GitHub doesn't look like Roster Manager.")
    notes = ""
    try:
        notes = http_get(RAW_BASE + "CHANGELOG.md").decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        pass
    return m.group(1).decode(), src, notes


def changelog_since(text, current):
    """Changelog sections newer than `current` (sections start with '## <version>')."""
    out, keep = [], False
    for line in text.replace("\r\n", "\n").split("\n"):
        m = re.match(r"^#{2,3}\s*\[?v?(\d+(?:\.\d+)*)", line)
        if m:
            keep = parse_version(m.group(1)) > parse_version(current)
        if keep:
            out.append(line)
    return "\n".join(out).strip()


def running_script():
    if getattr(sys, "frozen", False):
        return None
    try:
        return Path(__file__).resolve()
    except NameError:
        return None


def download_update_zip() -> bytes:
    data = http_get(ZIP_URL, timeout=60)
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise RuntimeError("GitHub didn't send a zip file.")
    return data


def _zip_members(data):
    """Yield (relative_path, ZipInfo) for files in a GitHub branch zip (top folder stripped)."""
    zf = zipfile.ZipFile(io.BytesIO(data))
    names = [i.filename for i in zf.infolist() if not i.is_dir()]
    top = names[0].split("/", 1)[0] + "/" if names and all("/" in n for n in names) else ""
    for info in zf.infolist():
        if info.is_dir() or not info.filename.startswith(top):
            continue
        rel = safe_rel(info.filename[len(top):])
        if rel:
            yield rel, info, zf


def install_zip_update(data: bytes, app_dir: Path):
    """Unzip a downloaded update over the app folder. Returns (updated_files, backup_of_script)."""
    members = list(_zip_members(data))
    script = next(((r, i, z) for r, i, z in members if r.lower() == "ikemen_manager.py"), None)
    if script is None:
        raise RuntimeError("The downloaded zip has no ikemen_manager.py.")
    src = script[2].read(script[1])
    compile(src, "ikemen_manager.py", "exec")
    if b"def main(" not in src or b"APP_VERSION" not in src:
        raise RuntimeError("The downloaded ikemen_manager.py is incomplete.")
    backup = None
    target = app_dir / "ikemen_manager.py"
    if target.is_file():
        backup = target.with_name(target.name + ".bak")
        shutil.copy2(target, backup)
    updated = []
    for rel, info, zf in members:
        if rel.split("/", 1)[0].lower() in (".git", ".github"):
            continue
        dest = app_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".new")
        tmp.write_bytes(zf.read(info))
        os.replace(tmp, dest)
        updated.append(rel)
    return updated, backup


def extract_update_zip(data: bytes, dest_parent: Path, version: str) -> Path:
    """Unzip a downloaded update into dest_parent/ikemen-roster-manager-<version>/."""
    dest = dest_parent / f"ikemen-roster-manager-{version}"
    for rel, info, zf in _zip_members(data):
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(zf.read(info))
    return dest


def install_update(src: bytes, target: Path) -> Path:
    """Replace the running script with src (after checking it), keeping a .bak copy."""
    compile(src, str(target), "exec")
    if b"def main(" not in src or b"APP_VERSION" not in src:
        raise RuntimeError("The downloaded file is incomplete.")
    backup = target.with_name(target.name + ".bak")
    shutil.copy2(target, backup)
    tmp = target.with_name(target.name + ".new")
    tmp.write_bytes(src)
    os.replace(tmp, target)
    return backup


class PortraitLoader:
    """Background loader for small portraits (keeps the GUI responsive)."""

    def __init__(self):
        self.cache = {}
        self.pending = set()
        self.q = queue.Queue()
        self.out = queue.Queue()
        self.thread = None

    def get(self, key):
        return self.cache.get(key)

    def request(self, key, sff, act, group, number):
        if key in self.cache or key in self.pending:
            return
        self.pending.add(key)
        self.q.put((key, sff, act, group, number))
        if self.thread is None or not self.thread.is_alive():
            self.thread = threading.Thread(target=self._work, daemon=True)
            self.thread.start()

    def _work(self):
        while True:
            try:
                key, sff, act, g, n = self.q.get(timeout=5)
            except queue.Empty:
                return
            try:
                res = load_sff_sprite(sff, g, n, act) if sff else None
            except Exception:  # noqa: BLE001
                res = None
            self.out.put((key, res or False))

    def poll(self) -> bool:
        changed = False
        while True:
            try:
                key, res = self.out.get_nowait()
            except queue.Empty:
                break
            self.cache[key] = res
            self.pending.discard(key)
            changed = True
        return changed

    def clear(self):
        self.cache.clear()


# ============================================================================
# GUI
# ============================================================================
import tkinter as tk  # noqa: E402
import tkinter.font as tkfont  # noqa: E402
from tkinter import filedialog, messagebox, ttk  # noqa: E402

C = {
    "bg": "#181a20", "panel": "#20232b", "panel2": "#2a2e38", "fg": "#e8e9ee",
    "muted": "#98a1b3", "accent": "#f2a93b", "accent_hi": "#ffbe5c", "accent2": "#4aa8ff",
    "danger": "#e5534b", "ok": "#57c785", "warn": "#e9b949", "sel": "#34507c",
    "entry": "#2b2f3a", "border": "#3a3f4c", "purple": "#a68cff", "canvas": "#0b0d12",
}
UI_FONT = "Segoe UI" if IS_WIN else ("Helvetica" if sys.platform == "darwin" else "DejaVu Sans")
MONO_FONT = "Consolas" if IS_WIN else ("Menlo" if sys.platform == "darwin" else "DejaVu Sans Mono")


def setup_style(root):
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            tkfont.nametofont(name).configure(family=UI_FONT, size=10)
        except tk.TclError:
            pass
    st = ttk.Style(root)
    st.theme_use("clam")
    st.configure(".", background=C["bg"], foreground=C["fg"], fieldbackground=C["entry"],
                 bordercolor=C["border"], lightcolor=C["panel2"], darkcolor=C["panel"],
                 troughcolor=C["panel"], selectbackground=C["sel"], selectforeground="#ffffff",
                 insertcolor=C["fg"], arrowcolor=C["fg"], focuscolor=C["accent"])
    st.configure("TFrame", background=C["bg"])
    st.configure("Card.TFrame", background=C["panel"])
    st.configure("TLabel", background=C["bg"], foreground=C["fg"])
    st.configure("Card.TLabel", background=C["panel"])
    st.configure("Muted.TLabel", foreground=C["muted"])
    st.configure("Title.TLabel", font=(UI_FONT, 15, "bold"), foreground=C["accent"])
    st.configure("H.TLabel", font=(UI_FONT, 11, "bold"))
    st.configure("TButton", background=C["panel2"], foreground=C["fg"], padding=(10, 5), borderwidth=1)
    st.map("TButton", background=[("pressed", C["sel"]), ("active", "#363b47"), ("disabled", C["panel"])],
           foreground=[("disabled", "#5f6573")])
    st.configure("Accent.TButton", background=C["accent"], foreground="#1b1305", font=(UI_FONT, 10, "bold"))
    st.map("Accent.TButton", background=[("pressed", "#d18b1f"), ("active", C["accent_hi"]),
                                         ("disabled", "#5a4a2c")])
    st.configure("Danger.TButton", background="#5b2525")
    st.map("Danger.TButton", background=[("pressed", "#8a2f2f"), ("active", "#7a2d2d")])
    st.configure("Treeview", background=C["panel"], fieldbackground=C["panel"], foreground=C["fg"],
                 rowheight=24, borderwidth=0)
    st.map("Treeview", background=[("selected", C["sel"])], foreground=[("selected", "#ffffff")])
    st.configure("Treeview.Heading", background=C["panel2"], foreground=C["muted"], relief="flat",
                 padding=(6, 4), font=(UI_FONT, 9, "bold"))
    st.map("Treeview.Heading", background=[("active", "#363b47")])
    st.configure("TNotebook", background=C["bg"], borderwidth=0, tabmargins=(8, 6, 8, 0))
    st.configure("TNotebook.Tab", background=C["panel"], foreground=C["muted"], padding=(20, 8),
                 font=(UI_FONT, 10, "bold"))
    st.map("TNotebook.Tab", background=[("selected", C["panel2"])], foreground=[("selected", C["accent"])])
    st.configure("TLabelframe", background=C["bg"], bordercolor=C["border"])
    st.configure("TLabelframe.Label", background=C["bg"], foreground=C["accent"], font=(UI_FONT, 10, "bold"))
    for w in ("TCheckbutton", "TRadiobutton"):
        st.configure(w, background=C["bg"], foreground=C["fg"])
        st.map(w, background=[("active", C["bg"])],
               indicatorcolor=[("selected", C["accent"]), ("!selected", C["entry"])])
    st.configure("TEntry", fieldbackground=C["entry"], foreground=C["fg"])
    st.configure("TSpinbox", fieldbackground=C["entry"], foreground=C["fg"], arrowsize=11)
    st.configure("TCombobox", fieldbackground=C["entry"], foreground=C["fg"], background=C["panel2"])
    st.map("TCombobox", fieldbackground=[("readonly", C["entry"])], foreground=[("readonly", C["fg"])],
           selectbackground=[("readonly", C["entry"])], selectforeground=[("readonly", C["fg"])])
    root.option_add("*TCombobox*Listbox.background", C["entry"])
    root.option_add("*TCombobox*Listbox.foreground", C["fg"])
    root.option_add("*TCombobox*Listbox.selectBackground", C["sel"])
    st.configure("Vertical.TScrollbar", background=C["panel2"], troughcolor=C["bg"], bordercolor=C["bg"],
                 arrowcolor=C["muted"])
    st.configure("Horizontal.TScrollbar", background=C["panel2"], troughcolor=C["bg"], bordercolor=C["bg"],
                 arrowcolor=C["muted"])
    st.configure("TPanedwindow", background=C["bg"])
    st.configure("TSeparator", background=C["border"])


def center_on(win, parent):
    win.update_idletasks()
    w, h = win.winfo_reqwidth(), win.winfo_reqheight()
    try:
        px, py = parent.winfo_rootx(), parent.winfo_rooty()
        pw, ph = parent.winfo_width(), parent.winfo_height()
    except tk.TclError:
        px = py = 0
        pw, ph = win.winfo_screenwidth(), win.winfo_screenheight()
    win.geometry(f"+{max(0, px + (pw - w) // 2)}+{max(0, py + (ph - h) // 3)}")


def show_modal(win, parent, focus=None):
    center_on(win, parent)
    win.deiconify()
    try:
        win.wait_visibility()
    except tk.TclError:
        pass
    try:
        win.grab_set()
    except tk.TclError:
        pass
    if focus is not None:
        focus.focus_set()
    win.wait_window()


def make_tree(parent, columns, headings, widths, show="headings", selectmode="extended", stretch=None):
    frame = ttk.Frame(parent)
    tree = ttk.Treeview(frame, columns=columns, show=show, selectmode=selectmode)
    vs = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=vs.set)
    tree.grid(row=0, column=0, sticky="nsew")
    vs.grid(row=0, column=1, sticky="ns")
    frame.rowconfigure(0, weight=1)
    frame.columnconfigure(0, weight=1)
    for c, h, w in zip(columns, headings, widths):
        tree.heading(c, text=h, command=lambda c=c: tree_sort(tree, c))
        tree.column(c, width=w, minwidth=40, stretch=(stretch is None or c in stretch))
    return frame, tree


def tree_sort(tree, col):
    rev = getattr(tree, "_sort_rev", {}).get(col, False)
    rows = [(tree.set(i, col), i) for i in tree.get_children("")]

    def k(r):
        m = re.match(r"#?(\d+)", r[0])
        return (0, int(m.group(1)), "") if m else (1, 0, r[0].lower())
    rows.sort(key=k, reverse=rev)
    for n, (_, i) in enumerate(rows):
        tree.move(i, "", n)
    tree._sort_rev = {col: not rev}


def dark_menu(parent):
    return tk.Menu(parent, tearoff=0, bg=C["panel2"], fg=C["fg"], activebackground=C["sel"],
                   activeforeground="#ffffff", bd=0)


def _num(s, default=0.0):
    try:
        return float(str(s).strip())
    except (TypeError, ValueError):
        return default


def fmtnum(v):
    v = float(v)
    return str(int(v)) if v.is_integer() else f"{v:g}"


def archive_stem(p: Path) -> str:
    name = p.name
    changed = True
    while changed:
        changed = False
        for ext in (".tar", ".zip", ".7z", ".rar", ".gz", ".tgz", ".bz2", ".xz", ".tbz2", ".txz"):
            if name.lower().endswith(ext) and len(name) > len(ext):
                name = name[:-len(ext)]
                changed = True
    return name


class FormDialog(tk.Toplevel):
    """Small reusable form. fields: dicts with key, label, kind(entry|combo|choice|check|info),
    value, options, browse(file|dir), help."""

    def __init__(self, parent, title, fields, note=None, ok_text="OK", danger=False, width=470):
        super().__init__(parent)
        self.withdraw()
        self.title(title)
        self.configure(bg=C["bg"])
        self.transient(parent)
        self.result = None
        self.vars, self._maps = {}, {}
        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        r = 0
        if note:
            ttk.Label(body, text=note, wraplength=width, justify="left").grid(
                row=r, column=0, columnspan=3, sticky="w", pady=(0, 12))
            r += 1
        first = None
        for f in fields:
            kind, key = f.get("kind", "entry"), f.get("key")
            if kind == "info":
                ttk.Label(body, text=f["label"], style="Muted.TLabel", wraplength=width, justify="left").grid(
                    row=r, column=0, columnspan=3, sticky="w", pady=(2, 6))
                r += 1
                continue
            if kind == "check":
                v = tk.BooleanVar(value=bool(f.get("value")))
                ttk.Checkbutton(body, text=f["label"], variable=v).grid(row=r, column=0, columnspan=3,
                                                                       sticky="w", pady=3)
            else:
                ttk.Label(body, text=f["label"]).grid(row=r, column=0, sticky="w", padx=(0, 10), pady=3)
                opts = f.get("options", [])
                if kind == "choice":
                    pairs = [o if isinstance(o, tuple) else (o, o) for o in opts]
                    labels = [lbl for _, lbl in pairs]
                    self._maps[key] = {lbl: val for val, lbl in pairs}
                    cur = next((lbl for val, lbl in pairs if str(val) == str(f.get("value"))),
                               labels[0] if labels else "")
                    v = tk.StringVar(value=cur)
                    w = ttk.Combobox(body, textvariable=v, values=labels, state="readonly",
                                     width=f.get("width", 46))
                elif kind == "combo":
                    v = tk.StringVar(value=str(f.get("value", "")))
                    w = ttk.Combobox(body, textvariable=v, values=[str(o) for o in opts], width=f.get("width", 46))
                else:
                    v = tk.StringVar(value=str(f.get("value", "")))
                    w = ttk.Entry(body, textvariable=v, width=f.get("width", 48))
                w.grid(row=r, column=1, sticky="ew", pady=3)
                if f.get("browse"):
                    ttk.Button(body, text="Browse…",
                               command=lambda v=v, b=f["browse"]: self._browse(v, b)).grid(row=r, column=2, padx=(6, 0))
                if first is None:
                    first = w
            self.vars[key] = v
            r += 1
            if f.get("help"):
                ttk.Label(body, text=f["help"], style="Muted.TLabel", wraplength=width, justify="left").grid(
                    row=r, column=1, columnspan=2, sticky="w", pady=(0, 4))
                r += 1
        body.columnconfigure(1, weight=1)
        bar = ttk.Frame(self, padding=(16, 0, 16, 14))
        bar.pack(fill="x")
        ttk.Button(bar, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(bar, text=ok_text, style="Danger.TButton" if danger else "Accent.TButton",
                   command=self._ok).pack(side="right", padx=(0, 8))
        self.bind("<Return>", lambda e: self._ok())
        self.bind("<Escape>", lambda e: self.destroy())
        show_modal(self, parent, first)

    def _browse(self, var, kind):
        if kind == "dir":
            p = filedialog.askdirectory(parent=self, initialdir=var.get() or None)
        else:
            p = filedialog.askopenfilename(parent=self, initialdir=str(Path(var.get()).parent) if var.get() else None,
                                           filetypes=[("DEF files", "*.def"), ("All files", "*.*")])
        if p:
            var.set(p)

    def _ok(self):
        res = {}
        for k, v in self.vars.items():
            val = v.get()
            if k in self._maps:
                val = self._maps[k].get(val, val)
            res[k] = val
        self.result = res
        self.destroy()


# ----------------------------------------------------------------------------
class InstallReviewDialog(tk.Toplevel):
    CONFLICT = [("rename", "Keep both (the new one gets a _2 suffix)"),
                ("overwrite", "Replace the old folder (old one goes to the Recycle Bin)"),
                ("merge", "Merge the new files into the old folder"),
                ("skip", "Skip it")]
    PLACEMENT = [("end", "Add at the end of the roster"),
                 ("first_blank", "Fill empty slots first, then add at the end"),
                 ("none", "Don't add them to the select screen")]

    def __init__(self, app, sources):
        super().__init__(app)
        self.withdraw()
        self.app, self.sources, self.items, self.result = app, sources, [], None
        self.title("Install — review what was found")
        self.configure(bg=C["bg"])
        self.transient(app)
        self.geometry("1040x640")
        self.mode = tk.StringVar(value="auto")
        top = ttk.Frame(self, padding=(16, 14, 16, 4))
        top.pack(fill="x")
        self.summary = ttk.Label(top, text="", style="H.TLabel")
        self.summary.pack(anchor="w")
        modes = ttk.Frame(top)
        modes.pack(anchor="w", pady=(8, 0))
        ttk.Label(modes, text="What's inside?").pack(side="left", padx=(0, 10))
        for val, txt in (("auto", "Detect automatically"), ("char", "Treat everything as characters"),
                         ("stage", "Treat everything as stages")):
            ttk.Radiobutton(modes, text=txt, value=val, variable=self.mode, command=self.analyze).pack(side="left", padx=6)
        mid = ttk.Frame(self, padding=(16, 6))
        mid.pack(fill="both", expand=True)
        frame, self.tree = make_tree(
            mid, ("use", "type", "name", "target", "def", "source", "status"),
            ("Install", "Type", "Name", "Will be installed to", "Def file", "From", "Status"),
            (64, 86, 170, 250, 150, 170, 140))
        frame.pack(fill="both", expand=True)
        self.tree.tag_configure("off", foreground="#6c7282")
        self.tree.tag_configure("warn", foreground=C["warn"])
        self.tree.bind("<Double-1>", lambda e: self.edit_item())
        tb = ttk.Frame(mid)
        tb.pack(fill="x", pady=(6, 0))
        ttk.Button(tb, text="Include / Exclude", command=self.toggle).pack(side="left")
        ttk.Button(tb, text="Rename Folder…", command=self.rename).pack(side="left", padx=6)
        ttk.Button(tb, text="Choose Def File…", command=self.choose_def).pack(side="left")
        ttk.Label(tb, text="Tip: double-click a row to change it.", style="Muted.TLabel").pack(side="right")

        opts = ttk.LabelFrame(self, text="Options", padding=10)
        opts.pack(fill="x", padx=16, pady=6)
        s = app.settings
        self.placement = tk.StringVar()
        self.conflict = tk.StringVar()
        self.add_stages = tk.BooleanVar(value=True)
        self.home_stage = tk.BooleanVar(value=True)
        ttk.Label(opts, text="New characters:").grid(row=0, column=0, sticky="w")
        cb = ttk.Combobox(opts, state="readonly", width=46, textvariable=self.placement,
                          values=[lbl for _, lbl in self.PLACEMENT])
        cb.grid(row=0, column=1, sticky="w", padx=8, pady=2)
        self.placement.set(dict(self.PLACEMENT).get(s.get("add_position", "end"), self.PLACEMENT[0][1]))
        ttk.Label(opts, text="If the folder already exists:").grid(row=1, column=0, sticky="w")
        cb2 = ttk.Combobox(opts, state="readonly", width=46, textvariable=self.conflict,
                           values=[lbl for _, lbl in self.CONFLICT])
        cb2.grid(row=1, column=1, sticky="w", padx=8, pady=2)
        self.conflict.set(self.CONFLICT[0][1])
        cb2.bind("<<ComboboxSelected>>", lambda e: self.refill())
        ttk.Checkbutton(opts, text="Add new stages to the stage select list ([ExtraStages])",
                        variable=self.add_stages).grid(row=0, column=2, sticky="w", padx=(20, 0))
        self.sp_default = tk.BooleanVar(value=False)
        self.lb_use = tk.BooleanVar(value=False)
        ttk.Checkbutton(opts, text="Make a new screenpack the game's default",
                        variable=self.sp_default).grid(row=3, column=2, sticky="w", padx=(20, 0))
        ttk.Checkbutton(opts, text="Use a new lifebar with the screenpack open in Roster Manager",
                        variable=self.lb_use).grid(row=4, column=2, sticky="w", padx=(20, 0))
        ttk.Checkbutton(opts, text="Use a stage that came with a character as its home stage",
                        variable=self.home_stage).grid(row=1, column=2, sticky="w", padx=(20, 0))
        if app.select_dirty:
            ttk.Label(opts, text="Note: select.def is saved right after installing, together with your other "
                                 "unsaved roster changes (a backup is made first).",
                      style="Muted.TLabel").grid(row=2, column=0, columnspan=3, sticky="w", pady=(6, 0))
        bar = ttk.Frame(self, padding=(16, 4, 16, 14))
        bar.pack(fill="x")
        ttk.Button(bar, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(bar, text="Install", style="Accent.TButton", command=self.ok).pack(side="right", padx=8)
        self.bind("<Escape>", lambda e: self.destroy())
        self.analyze()
        show_modal(self, app)

    def analyze(self):
        self.items = []
        for label, root, stem in self.sources:
            try:
                self.items += analyze_source(root, stem, self.mode.get(), label)
            except Exception as e:  # noqa: BLE001
                self.app.log(f"Could not read {label}: {e}", "err")
        self.refill()

    def _conflict_value(self):
        return {lbl: v for v, lbl in self.CONFLICT}.get(self.conflict.get(), "rename")

    def refill(self):
        sel = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        game = self.app.game
        counts = {}
        for i in self.items:
            counts[i.label_kind] = counts.get(i.label_kind, 0) + 1
        if not self.items:
            self.summary.configure(text="Nothing installable was found. Try 'Treat everything as characters' "
                                        "or 'Treat everything as stages'.")
        else:
            found = ", ".join(f"{n} {k.lower()}{'s' if n != 1 else ''}" for k, n in counts.items())
            self.summary.configure(text=f"Found {found} in {len(self.sources)} source(s)")
        conflict = self._conflict_value()
        for n, it in enumerate(self.items):
            tags = () if it.include else ("off",)
            if it.kind == "stage" and it.parent is not None:
                target = f"inside chars/{it.parent.target}/"
                status = "stays in character folder"
            else:
                base = game.root / it.base_rel
                single = it.kind == "module" and getattr(it, "module_file", None) is not None
                target = f"{it.base_rel}/{it.target}" + ("" if single else "/")
                if (base / it.target).exists():
                    status = {"rename": f"exists → {unique_target(base, it.target)}", "overwrite": "exists → replace",
                              "merge": "exists → merge", "skip": "exists → skip"}[conflict]
                    tags = tags + ("warn",)
                else:
                    status = "new folder" if it.loose else "new"
                if it.loose:
                    target += "  (folder created)"
            if not game.is_ikemen and any(ord(ch) > 127 for ch in it.target):
                status += " ⚠ non-English name"
                tags = tags + ("warn",)
            self.tree.insert("", "end", iid=str(n), tags=tags, values=(
                "✔" if it.include else "✖", it.label_kind, it.name, target,
                it.main_def if it.kind == "char" else ", ".join(it.defs), it.source_label, status))
        for i in sel:
            if self.tree.exists(i):
                self.tree.selection_add(i)

    def _sel(self):
        return [self.items[int(i)] for i in self.tree.selection()]

    def toggle(self):
        for it in self._sel():
            it.include = not it.include
        self.refill()

    def rename(self):
        its = [i for i in self._sel() if i.parent is None]
        if len(its) != 1:
            messagebox.showinfo("Rename", "Select one character or stage first.", parent=self)
            return
        it = its[0]
        r = FormDialog(self, "Rename folder", [{"key": "name", "label": "Folder name", "value": it.target}]).result
        if r and r["name"].strip():
            it.target = sanitize_folder(r["name"])
            self.refill()

    def choose_def(self):
        its = [i for i in self._sel() if i.kind == "char"]
        if len(its) != 1:
            messagebox.showinfo("Def file", "Select one character first.", parent=self)
            return
        it = its[0]
        r = FormDialog(self, "Choose def file", [
            {"key": "d", "label": "Def file used in select.def", "kind": "choice", "options": it.defs,
             "value": it.main_def}]).result
        if r:
            it.main_def = r["d"]
            self.refill()

    def edit_item(self):
        its = self._sel()
        if len(its) != 1:
            return
        it = its[0]
        fields = [{"key": "inc", "label": "Install this item", "kind": "check", "value": it.include}]
        if it.parent is None:
            fields.append({"key": "name", "label": "Folder name", "value": it.target})
        if it.kind == "char" and len(it.defs) > 1:
            fields.append({"key": "d", "label": "Def file", "kind": "choice", "options": it.defs, "value": it.main_def})
        r = FormDialog(self, f"{it.label_kind}: {it.name}", fields).result
        if r:
            it.include = r["inc"]
            if "name" in r and r["name"].strip():
                it.target = sanitize_folder(r["name"])
            if "d" in r:
                it.main_def = r["d"]
            self.refill()

    def ok(self):
        if not any(i.include for i in self.items):
            messagebox.showinfo("Install", "Nothing is selected to install.", parent=self)
            return
        self.result = {"sp_default": self.sp_default.get(), "lb_use": self.lb_use.get(),
                       "items": self.items, "conflict": self._conflict_value(),
                       "placement": {lbl: v for v, lbl in self.PLACEMENT}.get(self.placement.get(), "end"),
                       "add_stages": self.add_stages.get(), "home_stage": self.home_stage.get()}
        self.destroy()


# ----------------------------------------------------------------------------
class AddCharDialog(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.withdraw()
        self.app, self.result = app, None
        self.title("Add characters to the select screen")
        self.configure(bg=C["bg"])
        self.transient(app)
        self.geometry("760x600")
        body = ttk.Frame(self, padding=14)
        body.pack(fill="both", expand=True)
        row = ttk.Frame(body)
        row.pack(fill="x")
        ttk.Label(row, text="Search:").pack(side="left")
        self.q = tk.StringVar()
        e = ttk.Entry(row, textvariable=self.q, width=30)
        e.pack(side="left", padx=6)
        self.hide_used = tk.BooleanVar(value=True)
        ttk.Checkbutton(row, text="Hide characters already on the select screen", variable=self.hide_used,
                        command=self.fill).pack(side="left", padx=10)
        self.q.trace_add("write", lambda *a: self.fill())
        frame, self.tree = make_tree(body, ("name", "folder", "author"), ("Name", "Folder", "Author"), (220, 260, 160))
        frame.pack(fill="both", expand=True, pady=8)
        self.tree.bind("<Double-1>", lambda e: self.ok())
        opt = ttk.LabelFrame(body, text="Where", padding=8)
        opt.pack(fill="x")
        self.placement = tk.StringVar(value="after" if app.selected_top_slots() else "end")
        for v, t in (("after", "After the selected slot"), ("first_blank", "Into empty slots first"),
                     ("end", "At the end")):
            ttk.Radiobutton(opt, text=t, value=v, variable=self.placement).pack(side="left", padx=6)
        opt2 = ttk.LabelFrame(body, text="Share a slot (Ikemen GO)", padding=8)
        opt2.pack(fill="x", pady=(6, 0))
        self.share = tk.StringVar(value="no")
        state = "normal" if app.game and app.game.is_ikemen else "disabled"
        ttk.Radiobutton(opt2, text="Each character gets its own slot", value="no", variable=self.share).pack(anchor="w")
        ttk.Radiobutton(opt2, text="Put all chosen characters together in ONE new slot", value="one",
                        variable=self.share, state=state).pack(anchor="w")
        sel_ok = state == "normal" and len(app.selected_top_slots()) == 1
        ttk.Radiobutton(opt2, text="Add them into the selected slot (they share it with what's there)",
                        value="into", variable=self.share, state="normal" if sel_ok else "disabled").pack(anchor="w")
        srow = ttk.Frame(body)
        srow.pack(fill="x", pady=(8, 0))
        ttk.Label(srow, text="Home stage (optional):").pack(side="left")
        self.stage = tk.StringVar(value="")
        ttk.Combobox(srow, textvariable=self.stage, width=50,
                     values=[""] + [s.relpath for s in app.stages]).pack(side="left", padx=6)
        bar = ttk.Frame(self, padding=(14, 0, 14, 14))
        bar.pack(fill="x")
        ttk.Button(bar, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(bar, text="Add", style="Accent.TButton", command=self.ok).pack(side="right", padx=8)
        self.bind("<Escape>", lambda e: self.destroy())
        self.fill()
        show_modal(self, app, e)

    def fill(self):
        self.tree.delete(*self.tree.get_children())
        usage = self.app.char_usage()
        q = self.q.get().strip().lower()
        for n, ci in enumerate(self.app.chars):
            if self.hide_used.get() and usage.get(id(ci)):
                continue
            if q and q not in f"{ci.name} {ci.folder} {ci.info.get('author', '')}".lower():
                continue
            self.tree.insert("", "end", iid=str(n), values=(ci.name, ci.folder, ci.info.get("author", "")))

    def ok(self):
        chars = [self.app.chars[int(i)] for i in self.tree.selection()]
        if not chars:
            messagebox.showinfo("Add", "Pick at least one character.", parent=self)
            return
        self.result = {"chars": chars, "placement": self.placement.get(), "share": self.share.get(),
                       "stage": self.stage.get().strip()}
        self.destroy()


# ----------------------------------------------------------------------------
class AutoFitDialog(tk.Toplevel):
    def __init__(self, app, L, n_slots):
        super().__init__(app)
        self.withdraw()
        self.app, self.L, self.res = app, L, None
        self.title("Auto-fit the select grid")
        self.configure(bg=C["bg"])
        self.transient(app)
        cells = compute_cells(L)
        lw, lh = L["localcoord"]
        if cells:
            x0 = min(c[2] for c in cells)
            y0 = min(c[3] for c in cells)
            x1 = max(c[2] for c in cells) + L["cell"][0]
            y1 = max(c[3] for c in cells) + L["cell"][1]
        else:
            x0, y0, x1, y1 = lw * 0.1, lh * 0.6, lw * 0.9, lh * 0.95
        sp = L["spacing"][0] / max(1.0, L["cell"][0]) * 100
        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Pick how many slots you need and the screen area the grid may use. "
                             "The tool finds the biggest cells that fit.", wraplength=460,
                  justify="left").grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 10))
        self.v = {}
        specs = [("n", "Slots needed", max(1, n_slots)), ("sp", "Spacing (% of cell)", round(sp)),
                 ("x", "Area left (X)", round(x0)), ("y", "Area top (Y)", round(y0)),
                 ("w", "Area width", round(x1 - x0)), ("h", "Area height", round(y1 - y0))]
        for k, (key, label, val) in enumerate(specs):
            r, c = 1 + k // 2, (k % 2) * 2
            ttk.Label(body, text=label).grid(row=r, column=c, sticky="w", padx=(0, 8), pady=3)
            var = tk.StringVar(value=str(val))
            ttk.Spinbox(body, from_=-9999, to=99999, textvariable=var, width=8).grid(row=r, column=c + 1, sticky="w",
                                                                                   padx=(0, 18))
            var.trace_add("write", lambda *a: self.compute())
            self.v[key] = var
        prow = ttk.Frame(body)
        prow.grid(row=4, column=0, columnspan=4, sticky="w", pady=(6, 2))
        ttk.Label(prow, text="Quick area:").pack(side="left", padx=(0, 6))
        cur = (round(x0), round(y0), round(x1 - x0), round(y1 - y0))
        presets = [("Current grid", cur), ("Lower third", (lw * .2, lh * .64, lw * .6, lh * .30)),
                   ("Lower half", (lw * .16, lh * .5, lw * .68, lh * .45)),
                   ("Center band", (lw * .22, lh * .25, lw * .56, lh * .5)),
                   ("Full width, bottom", (lw * .03, lh * .58, lw * .94, lh * .38))]
        for name, area in presets:
            ttk.Button(prow, text=name, command=lambda a=area: self._preset(a)).pack(side="left", padx=2)
        self.keep_cols = tk.BooleanVar(value=False)
        self.square = tk.BooleanVar(value=True)
        self.scale_p = tk.BooleanVar(value=True)
        for i, (var, txt) in enumerate(((self.keep_cols, f"Keep the current number of columns ({int(L['cols'])})"),
                                        (self.square, "Square cells"),
                                        (self.scale_p, "Scale portraits together with the cells"))):
            ttk.Checkbutton(body, text=txt, variable=var, command=self.compute).grid(
                row=5 + i, column=0, columnspan=4, sticky="w", pady=2)
        self.out = ttk.Label(body, text="", style="H.TLabel")
        self.out.grid(row=8, column=0, columnspan=4, sticky="w", pady=(10, 0))
        bar = ttk.Frame(self, padding=(16, 0, 16, 14))
        bar.pack(fill="x")
        ttk.Button(bar, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(bar, text="Apply to preview", style="Accent.TButton", command=self.apply).pack(side="right", padx=8)
        self.compute()
        show_modal(self, app)

    def _preset(self, area):
        for k, v in zip(("x", "y", "w", "h"), area):
            self.v[k].set(str(round(v)))

    def compute(self):
        if not hasattr(self, "out"):
            return
        try:
            n = max(1, int(_num(self.v["n"].get(), 1)))
            area = tuple(max(1.0, _num(self.v[k].get(), 1)) if k in "wh" else _num(self.v[k].get(), 0)
                         for k in ("x", "y", "w", "h"))
            ratio = max(0.0, _num(self.v["sp"].get(), 10) / 100)
            self.res = autofit(n, area, ratio, int(self.L["cols"]) if self.keep_cols.get() else None,
                               self.square.get())
            r = self.res
            self.out.configure(text=f"{r['rows']} rows × {r['cols']} columns = {r['rows'] * r['cols']} cells, "
                                    f"cell {r['cell'][0]}×{r['cell'][1]}, spacing {r['spacing'][0]}")
        except (ValueError, ZeroDivisionError):
            self.res = None

    def apply(self):
        if self.res:
            self.app.apply_layout(self.res, self.scale_p.get())
        self.destroy()


# ----------------------------------------------------------------------------
class RowsColsDialog(tk.Toplevel):
    """Per-row and per-column settings (Ikemen GO's cell.*-<row>.* and cell.<col>-*.* overrides)."""
    FIELDS = [("ox", "Offset X", 7), ("oy", "Offset Y", 7), ("sx", "Spacing X", 7), ("sy", "Spacing Y", 7),
              ("sc", "Scale", 9), ("xa", "Tilt X°", 6), ("ya", "Tilt Y°", 6), ("an", "Angle°", 6),
              ("pj", "Projection", 12), ("fl", "Focal length", 8)]
    PROJECTIONS = ["", "orthographic", "perspective", "perspective2"]
    MANAGED = ("offset", "spacing", "scale", "xangle", "yangle", "angle", "projection", "focallength", "skip")

    def __init__(self, app):
        super().__init__(app)
        self.withdraw()
        self.app = app
        self._loading = False
        self.title("Rows & Columns")
        self.configure(bg=C["bg"])
        self.transient(app)
        app.push_grid_undo()
        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)
        ttk.Label(body, wraplength=900, justify="left", text=(
            "Give each row or column its own position, spacing, size, tilt and perspective. The preview updates as "
            "you type. Leave a box empty to use the main grid settings. Spacing Y left empty means \"same as "
            "Spacing X\" (Ikemen GO's rule). Scale takes one number, or two (x, y). Use Centre and Stack to line "
            "rows back up after changing their sizes, even in perspective.")).pack(anchor="w")
        self.note = ttk.Label(body, text="", style="Muted.TLabel", wraplength=900, justify="left")
        self.note.pack(anchor="w", pady=(4, 6))
        self.nb = ttk.Notebook(body)
        self.nb.pack(fill="both", expand=True)
        self.tabs = {}
        for kind in ("row", "col"):
            self._build_tab(kind)
        bar = ttk.Frame(body)
        bar.pack(fill="x", pady=(10, 0))
        ttk.Button(bar, text="Undo Grid Change", command=self.undo).pack(side="left")
        ttk.Button(bar, text="Close", command=self.destroy).pack(side="right")
        ttk.Button(bar, text="Save to system.def", style="Accent.TButton",
                   command=lambda: self.app.save_layout()).pack(side="right", padx=(0, 6))
        self.geometry("1000x560")
        center_on(self, app)
        self.deiconify()

    # ---------------------------------------------------------------- building
    def _keys(self, kind):
        L = self.app.current_layout()
        n = L["rows"] if kind == "row" else L["cols"]
        keys = [f"*-{i}" if kind == "row" else f"{i}-*" for i in range(n)]
        return keys

    def _build_tab(self, kind):
        word = "row" if kind == "row" else "column"
        frame = ttk.Frame(self.nb, padding=8)
        self.nb.add(frame, text="Rows" if kind == "row" else "Columns")
        tools = ttk.Frame(frame)
        tools.pack(fill="x", pady=(0, 6))
        gap = tk.StringVar(value="2")
        ttk.Button(tools, text="Blend First → Last", command=lambda: self.blend(kind)).pack(side="left")
        ttk.Button(tools, text="Centre", command=lambda: self.centre(kind)).pack(side="left", padx=(6, 0))
        ttk.Button(tools, text="Stack", command=lambda: self.stack(kind)).pack(side="left", padx=(6, 0))
        ttk.Label(tools, text="gap").pack(side="left", padx=(6, 2))
        ttk.Spinbox(tools, from_=-500, to=500, increment=1, textvariable=gap, width=5).pack(side="left")
        ttk.Button(tools, text=f"Clear All {word.title()}s", command=lambda: self.clear(kind)).pack(side="right")
        hint = {"row": "Blend fills the rows between the first and last from their values. Centre lines each row up "
                       "on the grid's middle; Stack puts each row under the one before with this gap.",
                "col": "Blend fills the columns between the first and last. Centre lines each column up on the "
                       "grid's middle vertically; Stack puts each column right of the one before."}[kind]
        ttk.Label(frame, text=hint, style="Muted.TLabel", wraplength=900, justify="left").pack(anchor="w")
        holder = ttk.Frame(frame)
        holder.pack(fill="both", expand=True, pady=(6, 0))
        canvas = tk.Canvas(holder, bg=C["bg"], highlightthickness=0)
        sb = ttk.Scrollbar(holder, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        inner = ttk.Frame(canvas)
        canvas.create_window(0, 0, window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<MouseWheel>", lambda e: canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        self.tabs[kind] = {"inner": inner, "canvas": canvas, "gap": gap, "vars": {}, "keys": []}
        self._fill(kind)

    def _fill(self, kind):
        tab = self.tabs[kind]
        inner = tab["inner"]
        for w in inner.winfo_children():
            w.destroy()
        self._loading = True
        try:
            ttk.Label(inner, text="Row" if kind == "row" else "Column", style="Muted.TLabel").grid(
                row=0, column=0, sticky="w", padx=(0, 8))
            for j, (_k, label, _w) in enumerate(self.FIELDS):
                ttk.Label(inner, text=label, style="Muted.TLabel").grid(row=0, column=1 + j, sticky="w", padx=2)
            ttk.Label(inner, text="Skip", style="Muted.TLabel").grid(row=0, column=1 + len(self.FIELDS), padx=2)
            keys = self._keys(kind)
            if kind == "row":
                keys = ["*-*"] + keys
            tab["keys"] = keys
            tab["vars"] = {}
            ov = self.app._fixed.get("overrides") or {}
            for i, key in enumerate(keys):
                if key == "*-*":
                    label = "All cells"
                else:
                    n = int(key.split("-")[1] if kind == "row" else key.split("-")[0])
                    label = f"{'Row' if kind == 'row' else 'Column'} {n + 1}  ({key})"
                ttk.Label(inner, text=label).grid(row=1 + i, column=0, sticky="w", padx=(0, 8), pady=1)
                vals = self._display(ov.get(key) or {})
                vs = {}
                for j, (fk, _label, width) in enumerate(self.FIELDS):
                    v = tk.StringVar(value=vals[fk])
                    if fk == "pj":
                        w = ttk.Combobox(inner, textvariable=v, values=self.PROJECTIONS, width=width,
                                         state="readonly")
                    else:
                        w = ttk.Entry(inner, textvariable=v, width=width)
                    w.grid(row=1 + i, column=1 + j, sticky="w", padx=2, pady=1)
                    v.trace_add("write", lambda *a, k=key, kd=kind: self._on_edit(kd, k))
                    vs[fk] = v
                b = tk.BooleanVar(value=bool(vals["skip"]))
                ttk.Checkbutton(inner, variable=b, command=lambda k=key, kd=kind: self._on_edit(kd, k)).grid(
                    row=1 + i, column=1 + len(self.FIELDS), padx=2)
                vs["skip"] = b
                tab["vars"][key] = vs
        finally:
            self._loading = False
        self._update_note()

    def refresh(self):
        for kind in self.tabs:
            self._fill(kind)

    def sync_counts(self):
        """Called by the app when the grid changes: rebuild the lists if the number of rows/columns changed."""
        if self._loading:
            return
        for kind, tab in self.tabs.items():
            keys = self._keys(kind)
            if kind == "row":
                keys = ["*-*"] + keys
            if keys != tab["keys"]:
                self._fill(kind)
        self._update_note()

    @staticmethod
    def _display(d):
        out = {k: "" for k, _l, _w in RowsColsDialog.FIELDS}
        out["skip"] = bool(d.get("skip"))
        if "offset" in d:
            out["ox"], out["oy"] = fnum(d["offset"][0], 3), fnum(d["offset"][1], 3)
        if "spacing" in d:
            a, b = d["spacing"]
            out["sx"] = fnum(a, 3)
            out["sy"] = fnum(b, 3) if b != 0 else ""
        if "scale" in d:
            a, b = d["scale"]
            out["sc"] = fnum(a, 4) if abs(a - b) < 1e-9 else f"{fnum(a, 4)}, {fnum(b, 4)}"
        for fk, prop in (("xa", "xangle"), ("ya", "yangle"), ("an", "angle"), ("fl", "focallength")):
            if prop in d:
                out[fk] = fnum(d[prop], 3)
        out["pj"] = d.get("projection", "")
        return out

    def _parse(self, vs, old):
        def num(t):
            t = t.strip()
            if not t:
                return None
            try:
                return float(t)
            except ValueError:
                return None
        d = {k: v for k, v in (old or {}).items() if k not in self.MANAGED}
        ox, oy = num(vs["ox"].get()), num(vs["oy"].get())
        if ox is not None or oy is not None:
            d["offset"] = (ox or 0.0, oy or 0.0)
        sx, sy = num(vs["sx"].get()), num(vs["sy"].get())
        if sx is not None or sy is not None:
            d["spacing"] = (sx or 0.0, sy or 0.0)
        sc = [x for x in re.split(r"[,\s]+", vs["sc"].get().strip()) if x]
        try:
            scv = [float(x) for x in sc]
        except ValueError:
            scv = []
        if scv:
            d["scale"] = (scv[0], scv[1] if len(scv) > 1 else scv[0])
        for fk, prop in (("xa", "xangle"), ("ya", "yangle"), ("an", "angle"), ("fl", "focallength")):
            v = num(vs[fk].get())
            if v is not None:
                d[prop] = v
        pj = vs["pj"].get().strip()
        if pj:
            d["projection"] = pj
        if vs["skip"].get():
            d["skip"] = True
        return d

    def _on_edit(self, kind, key):
        if self._loading:
            return
        ov = self.app._fixed.setdefault("overrides", {})
        d = self._parse(self.tabs[kind]["vars"][key], ov.get(key))
        if d:
            ov[key] = d
        else:
            ov.pop(key, None)
        self._loading = True
        try:
            self.app._overrides_changed()
        finally:
            self._loading = False
        self._update_note()

    def _update_note(self):
        ov = self.app._fixed.get("overrides") or {}
        rows = [k for k in ov if k.startswith("*-") and k != "*-*"]
        cols = [k for k in ov if k.endswith("-*") and k != "*-*"]
        exact = [k for k in ov if "*" not in k]
        bits = []
        if rows and cols:
            bits.append("⚠ Both row and column lines are set. Ikemen GO uses only one line per cell (single cell, "
                        "then column, then row, then All), so where a column line applies, the row line is ignored "
                        "for those cells instead of being added to it.")
        if exact:
            bits.append(f"{len(exact)} single-cell line(s) (cell.C-R.*) are kept as they are and win over these.")
        if not self.app.game or not self.app.game.is_ikemen:
            bits.append("⚠ Per-row and per-column settings are an Ikemen GO feature; MUGEN ignores them.")
        try:
            self.note.configure(text="   ".join(bits))
        except tk.TclError:
            pass

    # ---------------------------------------------------------------- tools
    def _line_keys(self, kind):
        return self._keys(kind)

    def _ctx(self):
        L = self.app.current_layout()
        return L, self.app._fixed.get("tr_bg") or {"scale": (1.0, 1.0), "facing": 1}

    def blend(self, kind):
        keys = self._line_keys(kind)
        ov = self.app._fixed.setdefault("overrides", {})
        if len(keys) < 3 or not ov.get(keys[0]) or not ov.get(keys[-1]):
            word = "row" if kind == "row" else "column"
            messagebox.showinfo("Blend", f"Fill in the first and last {word} first, then Blend sets every {word} "
                                         "in between so the change is gradual.", parent=self)
            return
        self.app.push_grid_undo()
        new = interpolate_override_lines([ov.get(k) for k in keys])
        for k, d in zip(keys, new):
            if d:
                ov[k] = d
        self.app._overrides_changed()
        self.refresh()
        self.app.log(f"Blended the {'rows' if kind == 'row' else 'columns'} from first to last (not saved yet)")

    def _align(self, kind, mode):
        L, tr = self._ctx()
        keys = self._line_keys(kind)
        ov = self.app._fixed.setdefault("overrides", {})
        try:
            gap = float(self.tabs[kind]["gap"].get())
        except ValueError:
            gap = 0.0

        def sel(i):
            return {"rows": {i}} if kind == "row" else {"cols": {i}}
        present = [i for i in range(len(keys)) if grid_bounds(L, tr, **sel(i))]
        if not present:
            return
        if mode == "centre":
            # line every row/column up on their shared middle, so the grid as a whole stays where it is
            mids = [(lambda b: (b[0] + b[2]) / 2 if kind == "row" else (b[1] + b[3]) / 2)(grid_bounds(L, tr, **sel(i)))
                    for i in present]
            target_mid = sum(mids) / len(mids)
        self.app.push_grid_undo()
        stuck, prev = [], None
        for i in present:
            key = keys[i]
            if mode == "stack" and prev is None:
                prev = grid_bounds(L, tr, **sel(i))
                continue
            created = key not in ov
            vertical = (kind == "row") == (mode == "stack")
            if mode == "centre":
                idx = (0, 2) if kind == "row" else (1, 3)
                target = target_mid

                def measure(i=i, idx=idx):
                    b = grid_bounds(L, tr, **sel(i))
                    return (b[idx[0]] + b[idx[1]]) / 2
            else:
                target = (prev[3] if kind == "row" else prev[2]) + gap

                def measure(i=i):
                    b = grid_bounds(L, tr, **sel(i))
                    return b[1] if kind == "row" else b[0]

            def shift(d, key=key, vertical=vertical):
                self._shift(key, 0.0 if vertical else d, d if vertical else 0.0)
            if settle_1d(measure, shift, target, tol=0.02) == "stuck":
                if created and ov.get(key) == {"offset": (0.0, 0.0)}:
                    ov.pop(key, None)
                stuck.append(i + 1)
            prev = grid_bounds(L, tr, **sel(i))
        for key in keys:
            d = ov.get(key)
            if d and "offset" in d:
                d["offset"] = (round(d["offset"][0], 2), round(d["offset"][1], 2))
        self.app._overrides_changed()
        self.refresh()
        word = "rows" if kind == "row" else "columns"
        self.app.log(f"{'Centred' if mode == 'centre' else 'Stacked'} the {word} (not saved yet)")
        if stuck:
            messagebox.showinfo("Rows & Columns", f"Some {word} couldn't be moved ({', '.join(map(str, stuck))}) "
                                "because a column or single-cell line controls their cells.", parent=self)

    def _shift(self, key, dx, dy):
        ov = self.app._fixed.setdefault("overrides", {})
        d = ov.setdefault(key, {})
        o = d.get("offset", (0.0, 0.0))
        d["offset"] = (o[0] + dx, o[1] + dy)

    def centre(self, kind):
        self._align(kind, "centre")

    def stack(self, kind):
        self._align(kind, "stack")

    def clear(self, kind):
        word = "row" if kind == "row" else "column"
        ov = self.app._fixed.setdefault("overrides", {})
        keys = [k for k in self._line_keys(kind) if k in ov]
        if not keys:
            return
        if not messagebox.askyesno("Clear", f"Remove the settings of all {len(keys)} {word}(s)? They go back to "
                                            "the main grid settings. (Undo Grid Change brings them back.)",
                                   parent=self):
            return
        self.app.push_grid_undo()
        for k in keys:
            ov.pop(k, None)
        self.app._overrides_changed()
        self.refresh()

    def undo(self):
        self.app.undo_grid()
        self.refresh()

    def destroy(self):
        if getattr(self.app, "_rc_dialog", None) is self:
            self.app._rc_dialog = None
        super().destroy()


class BackupsDialog(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.withdraw()
        self.app = app
        self.title("Backups")
        self.configure(bg=C["bg"])
        self.transient(app)
        self.geometry("640x420")
        body = ttk.Frame(self, padding=14)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Every time select.def or system.def is saved, the previous version is copied "
                             "here first. Pick one to restore it.", wraplength=600,
                  style="Muted.TLabel").pack(anchor="w")
        frame, self.tree = make_tree(body, ("file", "date", "size"), ("Backup", "Saved", "Size"), (300, 180, 90),
                                     selectmode="browse")
        frame.pack(fill="both", expand=True, pady=8)
        bar = ttk.Frame(body)
        bar.pack(fill="x")
        ttk.Button(bar, text="Close", command=self.destroy).pack(side="right")
        ttk.Button(bar, text="Restore Selected", style="Accent.TButton", command=self.restore).pack(side="right", padx=8)
        ttk.Button(bar, text="Open Backup Folder", command=lambda: app.safe_open(app.game.backups_dir)).pack(side="left")
        self.fill()
        show_modal(self, app)

    def fill(self):
        self.tree.delete(*self.tree.get_children())
        d = self.app.game.backups_dir
        if not d.is_dir():
            return
        for p in sorted(d.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if p.is_file():
                st = p.stat()
                self.tree.insert("", "end", iid=str(p), values=(
                    p.name, datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                    f"{st.st_size / 1024:.1f} KB"))

    def restore(self):
        sel = self.tree.selection()
        if not sel:
            return
        src = Path(sel[0])
        g = self.app.game
        target = None
        for p in (g.select_def, g.system_def):
            if src.name.lower().startswith(p.stem.lower() + "_") and src.suffix.lower() == p.suffix.lower():
                target = p
                break
        if target is None:
            messagebox.showerror("Restore", "Can't tell which file this backup belongs to.", parent=self)
            return
        if not messagebox.askyesno("Restore backup", f"Replace\n{target}\nwith\n{src.name}?\n\n"
                                   "The current file is backed up first.", parent=self):
            return
        make_backup(target, g.root, self.app.settings.get("max_backups", 30))
        shutil.copy2(src, target)
        self.app.log(f"Restored {target.name} from {src.name}", "ok")
        self.app.load_game_files(ask=False)
        self.fill()




# ============================================================================
# 1.1.0 — VSelect-style features (properties editor, locks, order, art, menus)
# Feature ideas inspired by VSelect by tunglashor (https://vselect.neocities.org).
# ============================================================================
ZOOM_STEPS = [0.25, 0.33, 0.5, 0.67, 0.75, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 12.0]


def crop_scale_rgba(w, h, rgba, sx0, sy0, sx1, sy1, tw, th):
    """Nearest-neighbour scale of the source rectangle (sx0,sy0)-(sx1,sy1) to tw x th."""
    xs = [min(w - 1, max(0, int(sx0 + (x + 0.5) * (sx1 - sx0) / tw))) * 4 for x in range(tw)]
    out = []
    for y in range(th):
        base = min(h - 1, max(0, int(sy0 + (y + 0.5) * (sy1 - sy0) / th))) * w * 4
        out.append(b"".join(rgba[base + xx:base + xx + 4] for xx in xs))
    return b"".join(out)


def rgba_photo(w, h, rgba, tw, th, crop=None, limit=400_000):
    """PhotoImage of the sprite scaled to tw x th. Big results are built at a lower resolution
    and enlarged by Tk (fast), so zooming never stalls for long."""
    m = math.ceil(math.sqrt(tw * th / limit)) if tw * th > limit else 1
    bw, bh = max(1, round(tw / m)), max(1, round(th / m))
    if crop:
        px = crop_scale_rgba(w, h, rgba, *crop, bw, bh)
    else:
        px = scale_rgba(w, h, rgba, bw, bh)
    ph = tk.PhotoImage(data=base64.b64encode(png_encode_rgba(bw, bh, px)).decode("ascii"), format="png")
    return ph.zoom(m) if m > 1 else ph


ORDER_CHOICES = [("", "Default (1)")] + [(str(i), str(i)) for i in range(1, 11)]
CHAR_SPECS = [
    # key, label, kind, options, ikemen_only, tab, help
    ("music", "Music", "entry", None, False, "Common", "Plays when this character's home stage is picked"),
    ("order", "Arcade order", "choice", ORDER_CHOICES, False, "Common", None),
    ("includestage", "Home stage in stage select", "choice",
     [("", "Included"), ("-1", "Selectable but never random (Ikemen)"), ("0", "Not in stage select")],
     False, "Common", None),
    ("ordersurvival", "Survival order", "choice", ORDER_CHOICES, True, "Common", None),
    ("hidden", "Hidden", "choice", [("", "Visible"), ("1", "1 - cursor can move there, no portrait"),
                                    ("2", "2 - locked, art not drawn"), ("3", "3 - acts as Random until unlocked")],
     True, "Common", None),
    ("exclude", "Exclude from select screen", "choice",
     [("", "No"), ("1", "Yes - not selectable, still appears as an AI opponent")], True, "Common", None),
    ("ai", "Force AI level", "choice", [("", "Default")] + [(str(i), str(i)) for i in range(1, 9)], True,
     "Common", None),
    ("vsscreen", "Versus screen", "choice", [("", "Default"), ("0", "Skip"), ("1", "Show")], True, "Advanced", None),
    ("victoryscreen", "Victory screen", "choice", [("", "Default"), ("0", "Skip"), ("1", "Show")], True,
     "Advanced", None),
    ("rounds", "Rounds to win", "entry", None, True, "Advanced", None),
    ("time", "Round time", "entry", None, True, "Advanced", None),
    ("single", "Always fight alone (single)", "choice", [("", "No"), ("1", "Yes")], True, "Advanced", None),
    ("bonus", "Bonus game", "choice", [("", "No"), ("1", "Yes")], True, "Advanced", None),
    ("arcadepath", "Arcade path (lua)", "entry", None, True, "Advanced", None),
    ("ratiopath", "Ratio path (lua)", "entry", None, True, "Advanced", None),
    ("final.music", "Final round music", "entry", None, True, "Music", None),
    ("life.music", "Low-life music", "entry", None, True, "Music", None),
    ("victory.music", "Victory music", "entry", None, True, "Music", None),
    ("unlock", "Unlock condition (Lua)", "lua", None, True, "Unlock",
     "Lua expression. The character stays hidden/locked until it returns true, e.g.  "
     "stats.modes ~= nil and stats.modes.arcade ~= nil"),
]
STAGE_SPECS = [
    ("music", "Music", "entry", None, False, "Common", None),
    ("final.music", "Final round music", "entry", None, True, "Common", None),
    ("life.music", "Low-life music", "entry", None, True, "Common", None),
    ("victory.music", "Victory music", "entry", None, True, "Common", None),
    ("order", "Order", "entry", None, True, "Common", None),
    ("unlock", "Unlock condition (Lua)", "lua", None, True, "Unlock", None),
]
SLOT_SPECS = [("select", "Select command", "entry", None, True, "Slot",
               "Optional button/command that picks this character inside a shared slot, e.g.  /s+a")]
CLASSIC_SLOT_SPECS = [("next", "next= key (classic)", "entry", None, True, "Slot", None),
                      ("previous", "previous= key (classic)", "entry", None, True, "Slot", None)]


class PropsDialog(tk.Toplevel):
    """Property editor for one select.def line (a character or an [ExtraStages] stage)."""

    def __init__(self, app, entry, group=None, stage_mode=False):
        super().__init__(app)
        self.withdraw()
        self.app, self.entry, self.result = app, entry, None
        ik = bool(app.game and app.game.is_ikemen)
        self.stage_mode = stage_mode
        specs = list(STAGE_SPECS if stage_mode else CHAR_SPECS)
        if group is not None and not stage_mode:
            specs += SLOT_SPECS + (CLASSIC_SLOT_SPECS if group.style == "classic" else [])
        self.specs = [s for s in specs if ik or not s[4]]
        self.title("Stage properties" if stage_mode else "Character properties")
        self.configure(bg=C["bg"])
        self.transient(app)
        self.geometry("640x560")
        head = ttk.Frame(self, padding=(16, 12, 16, 4))
        head.pack(fill="x")
        name = entry.token if stage_mode else app.entry_name(entry)
        ttk.Label(head, text=name, style="Title.TLabel").pack(anchor="w")
        ttk.Label(head, text=("" if ik else "MUGEN shows only the parameters MUGEN understands.  ") +
                  "Leave a box empty to use the default.", style="Muted.TLabel").pack(anchor="w")
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=12, pady=6)
        tabs, self.vars, self._maps = {}, {}, {}
        used = {s[0] for s in self.specs}

        def tab(name):
            if name not in tabs:
                f = ttk.Frame(nb, padding=12)
                f.columnconfigure(1, weight=1)
                nb.add(f, text=f"  {name}  ")
                tabs[name] = [f, 0]
            return tabs[name]

        t = tab("Common")
        r = t[1]
        if stage_mode:
            ttk.Label(t[0], text="Stage file").grid(row=r, column=0, sticky="w", pady=3)
            self.v_token = tk.StringVar(value=entry.token)
            ttk.Combobox(t[0], textvariable=self.v_token, values=[s.relpath for s in app.stages], width=48).grid(
                row=r, column=1, sticky="ew", pady=3)
            r += 1
        else:
            ttk.Label(t[0], text="Character").grid(row=r, column=0, sticky="w", pady=3)
            self.v_token = tk.StringVar(value=entry.token)
            toks = sorted({ci.token_for(d) for ci in app.chars for d in ci.defs}, key=str.lower)
            ttk.Combobox(t[0], textvariable=self.v_token, values=toks, width=48).grid(row=r, column=1, sticky="ew",
                                                                                     pady=3)
            r += 1
            ttk.Label(t[0], text="Home stage").grid(row=r, column=0, sticky="w", pady=3)
            self.v_stage = tk.StringVar(value=entry.stage)
            ttk.Combobox(t[0], textvariable=self.v_stage, width=48,
                         values=["", "random"] + [s.relpath for s in app.stages]).grid(row=r, column=1, sticky="ew",
                                                                                       pady=3)
            r += 1
        t[1] = r
        self.lua = {}
        for key, label, kind, opts, _ik, tabname, hlp in self.specs:
            t = tab(tabname)
            f, r = t
            cur = entry.get_param(key) or ""
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="nw", padx=(0, 10), pady=3)
            if kind == "choice":
                pairs = list(opts)
                if cur and cur not in [v for v, _ in pairs]:
                    pairs.append((cur, cur))
                self._maps[key] = {lbl: v for v, lbl in pairs}
                v = tk.StringVar(value=next(lbl for val, lbl in pairs if val == cur))
                ttk.Combobox(f, textvariable=v, values=[lbl for _, lbl in pairs], state="readonly", width=46).grid(
                    row=r, column=1, sticky="ew", pady=3)
                self.vars[key] = v
            elif kind == "lua":
                txt = tk.Text(f, height=6, bg=C["entry"], fg=C["fg"], insertbackground=C["fg"], relief="flat",
                              font=(MONO_FONT, 10), wrap="word", highlightthickness=0)
                txt.insert("1.0", cur)
                txt.grid(row=r, column=1, sticky="nsew", pady=3)
                f.rowconfigure(r, weight=1)
                self.lua[key] = txt
            else:
                v = tk.StringVar(value=cur)
                ttk.Entry(f, textvariable=v, width=48).grid(row=r, column=1, sticky="ew", pady=3)
                self.vars[key] = v
            r += 1
            if hlp:
                ttk.Label(f, text=hlp, style="Muted.TLabel", wraplength=430, justify="left").grid(
                    row=r, column=1, sticky="w", pady=(0, 4))
                r += 1
            t[1] = r
        t = tab("Custom")
        f, r = t
        ttk.Label(f, text="Any other parameters, one per line as  key=value", style="Muted.TLabel").grid(
            row=r, column=0, columnspan=2, sticky="w")
        self.custom = tk.Text(f, height=8, bg=C["entry"], fg=C["fg"], insertbackground=C["fg"], relief="flat",
                              font=(MONO_FONT, 10), highlightthickness=0)
        self.custom.grid(row=r + 1, column=0, columnspan=2, sticky="nsew", pady=4)
        f.rowconfigure(r + 1, weight=1)
        self.custom.insert("1.0", "\n".join(f"{k}={v}" for k, v in entry.params if k.lower() not in used))
        ttk.Label(f, text="Comment").grid(row=r + 2, column=0, sticky="w", pady=(6, 0))
        self.v_comment = tk.StringVar(value=entry.comment.lstrip(";").strip())
        ttk.Entry(f, textvariable=self.v_comment).grid(row=r + 2, column=1, sticky="ew", pady=(6, 0))
        bar = ttk.Frame(self, padding=(16, 4, 16, 14))
        bar.pack(fill="x")
        ttk.Button(bar, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(bar, text="OK", style="Accent.TButton", command=self.ok).pack(side="right", padx=8)
        self.bind("<Escape>", lambda e: self.destroy())
        show_modal(self, app)

    def ok(self):
        e = self.entry
        params = []
        for key, *_ in self.specs:
            if key in self.lua:
                v = " ".join(self.lua[key].get("1.0", "end").split())
            else:
                v = self.vars[key].get()
                v = self._maps[key].get(v, v) if key in self._maps else v.strip()
            if v != "":
                params.append([key, v])
        for line in self.custom.get("1.0", "end").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                if k.strip() and "," not in k:
                    params.append([k.strip(), v.strip()])
        tok = self.v_token.get().strip()
        if tok:
            e.token = tok
        if not self.stage_mode:
            e.stage = self.v_stage.get().strip()
        e.params = params
        c = self.v_comment.get().strip()
        e.comment = ("; " + c) if c else ""
        e.touch()
        self.result = True
        self.destroy()


def render_markdown(txt_widget, text):
    """Very small Markdown renderer for changelog notes (headings, bullets, **bold**)."""
    txt_widget.tag_configure("h", font=(UI_FONT, 12, "bold"), foreground=C["accent"], spacing1=6, spacing3=4)
    txt_widget.tag_configure("b", font=(UI_FONT, 10, "bold"))
    txt_widget.tag_configure("li", lmargin1=10, lmargin2=24)
    txt_widget.tag_configure("li2", lmargin1=28, lmargin2=42)
    for line in text.replace("\r\n", "\n").split("\n"):
        if re.match(r"^#{1,6}\s", line):
            txt_widget.insert("end", re.sub(r"^#{1,6}\s*", "", line).replace("**", "") + "\n", "h")
            continue
        m = re.match(r"^(\s*)[-*]\s+(.*)$", line)
        tags = ()
        if m:
            tags = ("li2",) if len(m.group(1)) >= 2 else ("li",)
            line = ("◦ " if tags == ("li2",) else "• ") + m.group(2)
        line = line.replace("`", "")
        for k, part in enumerate(re.split(r"\*\*(.+?)\*\*", line)):
            part = re.sub(r"(?<![\w*])\*(?!\s)(.+?)\*(?![\w*])", r"\1", part)
            txt_widget.insert("end", part, tags + (("b",) if k % 2 else ()))
        txt_widget.insert("end", "\n", tags)


class UpdateDialog(tk.Toplevel):
    def __init__(self, app, remote, notes, can_install):
        super().__init__(app)
        self.withdraw()
        self.choice = None
        self.title("Update available")
        self.configure(bg=C["bg"])
        self.transient(app)
        self.geometry("680x520")
        self.minsize(520, 360)
        # buttons first, at the bottom, so they can never be pushed out of the window
        bar = ttk.Frame(self, padding=(16, 8, 16, 14))
        bar.pack(side="bottom", fill="x")
        ttk.Button(bar, text="Skip This Version", command=lambda: self._set("skip")).pack(side="left")
        ttk.Button(bar, text="Later", command=lambda: self._set("later")).pack(side="right")
        if can_install:
            ttk.Button(bar, text="Download && Install", style="Accent.TButton",
                       command=lambda: self._set("update")).pack(side="right", padx=8)
        ttk.Button(bar, text="Download ZIP Only…", style="TButton" if can_install else "Accent.TButton",
                   command=lambda: self._set("zip")).pack(side="right", padx=(0, 0 if can_install else 8))
        ttk.Button(bar, text="GitHub Page", command=lambda: self._set("open")).pack(side="right", padx=8)
        body = ttk.Frame(self, padding=(16, 16, 16, 0))
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=f"Version {remote} is available", style="Title.TLabel").pack(anchor="w")
        ttk.Label(body, text=f"You have {APP_VERSION}.  " + (
            "Download & Install grabs the update from GitHub, unzips it into this program's folder "
            "(your old version is kept as ikemen_manager.py.bak) and restarts." if can_install else
            "You're running the .exe, so download the zip, unzip it and rebuild the exe with Build EXE.bat."),
            style="Muted.TLabel", wraplength=640, justify="left").pack(anchor="w", pady=(2, 8))
        frame = ttk.Frame(body)
        frame.pack(fill="both", expand=True)
        txt = tk.Text(frame, bg=C["panel"], fg=C["fg"], relief="flat", wrap="word", font=(UI_FONT, 10),
                      highlightthickness=0, padx=12, pady=8, height=12)
        sb = ttk.Scrollbar(frame, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        render_markdown(txt, notes or "No changelog was found for this version.")
        txt.configure(state="disabled")
        self.bind("<Escape>", lambda e: self._set("later"))
        show_modal(self, app)

    def _set(self, c):
        self.choice = c
        self.destroy()


class VSelectFeatures:
    """Mixin with the 1.1.0 features. Relies on attributes created by App."""

    # ---------------------------------------------------------------- menus
    def _build_menu(self):
        mb = tk.Menu(self)
        fm = tk.Menu(mb, tearoff=0)
        fm.add_command(label="Open Game Folder…", command=self.choose_game)
        fm.add_command(label="Open Screenpack (system.def)…", command=self.open_screenpack)
        fm.add_separator()
        fm.add_command(label="Install Archive(s)…", accelerator="Ctrl+O", command=self.install_archives)
        fm.add_command(label="Install from Folder…", command=self.install_folder)
        fm.add_separator()
        fm.add_command(label="Save Changes", accelerator="Ctrl+S", command=self.save_all)
        fm.add_command(label="Reload select.def from Disk", command=self.revert_select)
        fm.add_command(label="Backups…", command=self.backups_dialog)
        fm.add_separator()
        fm.add_command(label="Exit", command=self.on_close)
        mb.add_cascade(label="File", menu=fm)
        em = tk.Menu(mb, tearoff=0)
        em.add_command(label="Undo", accelerator="Ctrl+Z", command=self.undo)
        em.add_command(label="Redo", accelerator="Ctrl+Y", command=self.redo)
        em.add_separator()
        em.add_command(label="Copy Slots", accelerator="Ctrl+C", command=self.roster_copy)
        em.add_command(label="Paste Slots", accelerator="Ctrl+V", command=self.roster_paste)
        em.add_separator()
        em.add_command(label="Properties…", accelerator="Enter", command=self.roster_edit)
        em.add_command(label="Lock / Unlock Cell", accelerator="Ctrl+L", command=self.roster_toggle_lock)
        em.add_command(label="Exclude / Restore (Ikemen)", command=self.roster_toggle_exclude)
        em.add_separator()
        em.add_command(label="Make Arcade Boss…", command=self.make_arcade_boss)
        em.add_command(label="Make Survival Boss… (Ikemen)", command=self.make_survival_boss)
        em.add_command(label="Remove Boss Status", command=self.remove_arcade_boss)
        mb.add_cascade(label="Edit", menu=em)
        gm = tk.Menu(mb, tearoff=0)
        gm.add_command(label="Launch Game", accelerator="Ctrl+M", command=self.launch_game)
        gm.add_command(label="Make This Screenpack the Default", command=self.make_default_motif)
        gm.add_separator()
        gm.add_command(label="Open Game Folder", command=lambda: self.game and self.safe_open(self.game.root))
        gm.add_command(label="Open Screenpack Folder",
                       command=lambda: self.game and self.safe_open(self.game.system_def.parent))
        gm.add_command(label="Edit system.def", command=lambda: self.game and open_in_editor(self.game.system_def))
        gm.add_command(label="Edit select.def", command=lambda: self.game and open_in_editor(self.game.select_def))
        gm.add_command(label="Edit Engine Config", command=self.edit_engine_config)
        gm.add_separator()
        gm.add_command(label="Paths…", command=self.open_paths)
        gm.add_command(label="Settings…", command=self.open_settings)
        mb.add_cascade(label="Game", menu=gm)
        vm = tk.Menu(mb, tearoff=0)
        for var, txt in ((self.v_art, "Screenpack Art"), (self.v_show_p, "Portraits"),
                         (self.v_fit_p, "Fit Portraits to Cells"), (self.v_names, "Names"),
                         (self.v_guides, "Guides"), (self.v_hidden, "Show Hidden Characters")):
            vm.add_checkbutton(label=txt, variable=var, command=self._preview_opts_changed)
        vm.add_separator()
        vm.add_command(label="Zoom In", accelerator="Ctrl++", command=lambda: self.pv_zoom_step(1))
        vm.add_command(label="Zoom Out", accelerator="Ctrl+-", command=lambda: self.pv_zoom_step(-1))
        vm.add_command(label="Fit Screen", accelerator="Ctrl+0", command=self.pv_zoom_fit)
        vm.add_command(label="Zoom to Grid", accelerator="Ctrl+G", command=self.pv_zoom_grid)
        mb.add_cascade(label="View", menu=vm)
        hm = tk.Menu(mb, tearoff=0)
        hm.add_command(label="Check for Updates…", command=lambda: self.check_updates(silent=False))
        hm.add_command(label="Open GitHub Page", command=self.open_github)
        hm.add_separator()
        hm.add_command(label="About…", command=self.show_about)
        mb.add_cascade(label="Help", menu=hm)
        self.config(menu=mb)

    # ---------------------------------------------------------------- updates
    def _auto_update_check(self):
        if self.settings.get("check_updates", True) and \
                time.time() - float(self.settings.get("last_update_check", 0) or 0) > 6 * 3600:
            self.check_updates(silent=True)

    def check_updates(self, silent=False):
        if getattr(self, "_update_running", False):
            return
        self._update_running = True
        if not silent:
            self.status_var.set("Checking GitHub for updates…")

        def work():
            try:
                res, err = fetch_latest(), None
            except Exception as e:  # noqa: BLE001
                res, err = None, e
            self._ui_queue.put(lambda: self._update_result(res, err, silent))
        threading.Thread(target=work, daemon=True).start()

    def _update_result(self, res, err, silent):
        self._update_running = False
        self.settings["last_update_check"] = time.time()
        self.settings.save()
        if err is not None:
            if silent:
                self.status_var.set("Couldn't check for updates (offline?)")
            else:
                messagebox.showerror("Check for updates", f"Couldn't reach GitHub:\n{err}", parent=self)
            return
        remote, src, notes = res
        if parse_version(remote) <= parse_version(APP_VERSION):
            if silent:
                self.status_var.set(f"Roster Manager {APP_VERSION} is up to date")
            else:
                messagebox.showinfo("Check for updates", f"You have the latest version ({APP_VERSION}).", parent=self)
            return
        if silent and self.settings.get("skip_version") == remote:
            return
        self.log(f"Version {remote} is available on GitHub", "ok")
        choice = UpdateDialog(self, remote, changelog_since(notes, APP_VERSION), running_script() is not None).choice
        if choice == "skip":
            self.settings["skip_version"] = remote
            self.settings.save()
        elif choice == "open":
            self.open_github()
        elif choice == "update":
            self._apply_update(src, remote)
        elif choice == "zip":
            self._download_zip_only(remote)

    def _download(self, then):
        """Download the update zip in the background, then call then(data, error) on the UI thread."""
        self.status_var.set("Downloading the update from GitHub…")
        self.busy(True)

        def work():
            try:
                data, err = download_update_zip(), None
            except Exception as e:  # noqa: BLE001
                data, err = None, e
            self._ui_queue.put(lambda: (self.busy(False), then(data, err)))
        threading.Thread(target=work, daemon=True).start()

    def _download_zip_only(self, remote):
        folder = filedialog.askdirectory(parent=self, title="Where should the update be unzipped?",
                                         initialdir=str(Path.home() / "Downloads"))
        if not folder:
            return

        def done(data, err):
            if err is not None:
                messagebox.showerror("Download", f"Couldn't download the update:\n{err}", parent=self)
                return
            try:
                dest = extract_update_zip(data, Path(folder), remote)
            except Exception as e:  # noqa: BLE001
                messagebox.showerror("Download", f"Couldn't unzip the update:\n{e}", parent=self)
                return
            self.log(f"Downloaded and unzipped version {remote} to {dest}", "ok")
            self.safe_open(dest)
        self._download(done)

    def _apply_update(self, src, remote):
        target = running_script()
        if target is None:
            self._download_zip_only(remote)
            return
        if not self.confirm_discard():
            return

        def done(data, err):
            if err is None:
                try:
                    updated, backup = install_zip_update(data, target.parent)
                except Exception as e:  # noqa: BLE001
                    err = e
            if err is not None:
                self.log(f"Zip update failed ({err}); installing ikemen_manager.py only", "warn")
                try:
                    backup = install_update(src, target)
                    updated = ["ikemen_manager.py"]
                except Exception as e:  # noqa: BLE001
                    messagebox.showerror("Update", f"The update couldn't be installed:\n{e}", parent=self)
                    return
            self.log(f"Updated to {remote}: {len(updated)} file(s) unzipped into {target.parent}. "
                     f"Old version kept as {backup.name if backup else 'nothing'}", "ok")
            if messagebox.askyesno("Updated", f"Roster Manager was updated to {remote}.\n\nRestart now to use it?",
                                   parent=self):
                self._restart(target)
        self._download(done)

    def _restart(self, target):
        self.settings.save()
        exe = sys.executable
        if IS_WIN and Path(exe).name.lower() == "python.exe" and Path(exe).with_name("pythonw.exe").is_file():
            exe = str(Path(exe).with_name("pythonw.exe"))
        try:
            subprocess.Popen([exe, str(target)], cwd=str(target.parent))
        except OSError as e:
            messagebox.showerror("Restart", f"Please start Roster Manager again yourself.\n{e}", parent=self)
            return
        self.destroy()

    def open_github(self):
        import webbrowser
        webbrowser.open(REPO_URL)

    def show_about(self):
        messagebox.showinfo(
            "About", f"{APP_NAME}\nVersion {APP_VERSION}\n\nBy OBAOLADE123\n"
                     f"{REPO_URL}\n\n"
                     "Visual select-screen editing ideas (properties panel, locked cells, excluded characters, "
                     "order/max matches editor, screenpack art preview) were inspired by VSelect by tunglashor "
                     "(vselect.neocities.org).", parent=self)

    def launch_game(self):
        if not self.require_game():
            return
        if (self.select_dirty or self.layout_dirty) and messagebox.askyesno(
                "Launch", "Save your changes first so the game sees them?", parent=self):
            self.save_all()
        try:
            exe = launch_engine(self.game)
            self.log(f"Launched {exe.name}", "ok")
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Launch", str(e), parent=self)

    def edit_engine_config(self):
        if not self.require_game():
            return
        p = engine_config_path(self.game)
        if p:
            open_in_editor(p)
        else:
            messagebox.showinfo("Config", "No engine config file was found yet. Run the game once.", parent=self)

    def make_default_motif(self):
        if not self.require_game():
            return
        g = self.game
        cur = current_default_motif(g)
        if cur and cur.replace("\\", "/").lower() == g.rel(g.system_def).lower():
            messagebox.showinfo("Default screenpack", "This screenpack is already the game's default.", parent=self)
            return
        if not messagebox.askyesno("Default screenpack", f"Make\n{g.rel(g.system_def)}\nthe screenpack the game "
                                   f"loads by default?\n\n(currently: {cur or 'unknown'})", parent=self):
            return
        try:
            cfg = set_default_motif(g, g.system_def, self.settings.get("max_backups", 30))
            self.log(f"Default screenpack set in {g.rel(cfg)} (backup made)", "ok")
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Default screenpack", str(e), parent=self)

    def open_screenpack(self):
        if not self.require_game():
            return
        p = filedialog.askopenfilename(parent=self, title="Choose a screenpack system.def",
                                       initialdir=str(self.game.root / "data"),
                                       filetypes=[("Screenpack", "*.def"), ("All files", "*.*")])
        if not p:
            return
        kind, ini = classify_def(read_text_best(p))
        if kind == "char":
            messagebox.showerror("Screenpack", "That looks like a character .def, not a screenpack.", parent=self)
            return
        if kind == "select":
            messagebox.showerror("Screenpack", "That's a select.def (roster). Pick the system.def in the same "
                                               "folder instead.", parent=self)
            return
        if not ini.get("files", "select") and not ini.keys("select info"):
            if not messagebox.askyesno("Screenpack", "This file has no [Files] select= entry, so it may not be a "
                                                     "screenpack. Open it anyway?", parent=self):
                return
        if not self.confirm_discard():
            return
        sysp = Path(p)
        selp = self.game.motif_file(unquote(ini.get("files", "select", "select.def")) or "select.def", sysp)
        ov = self.settings.game_overrides(self.game.root)
        ov.update(engine=self.game.engine, system=str(sysp), select=str(selp))
        self.settings.save()
        self.open_game(self.game.root, ask=False)

    # ---------------------------------------------------------------- grid helpers
    def is_excluded(self, slot):
        return (self.game is not None and self.game.is_ikemen and isinstance(slot, Entry)
                and (slot.get_param("exclude") or "").strip() == "1")

    def grid_slots(self):
        if not self.select:
            return []
        return [s for s in self.select.slots() if not self.is_excluded(s)]

    def _lock_key(self):
        return str(self.select.path).lower() if self.select else ""

    def locked_cells(self):
        return set(self.settings.setdefault("locks", {}).get(self._lock_key(), []))

    def _set_locks(self, cells):
        self.settings.setdefault("locks", {})[self._lock_key()] = sorted(cells)
        self.settings.save()

    def _pin_snapshot(self):
        locks = self.locked_cells()
        if not locks or not self.select:
            return None
        grid = self.grid_slots()
        return {i: grid[i] for i in sorted(locks) if i < len(grid)}

    def _repin(self, snap):
        """Keep the contents of locked cells where they were."""
        for idx in sorted(snap or {}):
            obj = snap[idx]
            if obj not in self.select.chars or self.is_excluded(obj):
                continue
            grid = self.grid_slots()
            if idx < len(grid) and grid[idx] is obj:
                continue
            self.select.chars.remove(obj)
            grid = self.grid_slots()
            if idx < len(grid):
                self.select.insert_before(grid[idx], obj)
            else:
                while len(self.grid_slots()) < idx:
                    self.select.append(Entry(token=self.blank_token()))
                self.select.append(obj)

    def grid_index_of(self, obj):
        for i, s in enumerate(self.grid_slots()):
            if s is obj:
                return i
        return None

    # ---------------------------------------------------------------- undo / commit
    def push_undo(self):
        if not self.select:
            return
        self.undo_stack.append((copy.deepcopy(self.select.chars), copy.deepcopy(self.select.stages),
                                copy.deepcopy(self.select.blocks)))
        del self.undo_stack[:-80]
        self.redo_stack.clear()
        self._pin = self._pin_snapshot()

    def _cancel_undo(self):
        if self.undo_stack:
            self.undo_stack.pop()
        self._pin = None

    def _state(self):
        return (self.select.chars, self.select.stages, self.select.blocks)

    def _restore(self, st):
        self.select.chars, self.select.stages, self.select.blocks = st

    def undo(self):
        if not self.select or not self.undo_stack:
            self.status_var.set("Nothing to undo")
            return
        self.redo_stack.append(self._state())
        self._restore(self.undo_stack.pop())
        self.commit_roster(repin=False)
        self.status_var.set("Undone")

    def redo(self):
        if not self.select or not self.redo_stack:
            self.status_var.set("Nothing to redo")
            return
        self.undo_stack.append(self._state())
        self._restore(self.redo_stack.pop())
        self.commit_roster(repin=False)
        self.status_var.set("Redone")

    def commit_roster(self, dirty=True, select_objs=None, repin=True):
        if repin and getattr(self, "_pin", None) and self.select:
            self._repin(self._pin)
        self._pin = None
        if dirty:
            self.select_dirty = True
        self.update_title()
        self.rebuild_roster(select_objs=select_objs)
        self.fill_char_tree()
        self.fill_stage_tree()
        self.fill_order_tree()
        self.schedule_preview()

    def place_new_entry(self, e, placement, after=None):
        if placement == "after" and after is not None:
            self.select.insert_after(after, e)
            return e
        if placement == "first_blank":
            locks = self.locked_cells()
            bw = self.blank_words()
            for gi, s in enumerate(self.grid_slots()):
                if gi not in locks and isinstance(s, Entry) and s.kind(bw) == "blank":
                    e.indent = s.indent
                    self.select.replace(s, e)
                    return e
        self.select.append(e)
        return e

    def fit_rows(self):
        if not self.select:
            return
        n = len(self.grid_slots())
        cols = max(1, int(_num(self.lv["cols"].get(), 1)))
        self.lv["rows"].set(str(max(1, math.ceil((n + len(self._fixed["skip"])) / cols))))

    # ---------------------------------------------------------------- roster tree
    def rebuild_roster(self, select_objs=None):
        t = self.roster_tree
        if select_objs is None:
            select_objs = [self._tree_objs[i][0] for i in t.selection() if i in self._tree_objs]
        want = {id(o) for o in select_objs}
        y = t.yview()[0]
        t.delete(*t.get_children())
        self._tree_objs, self._slot_iids, self._grid_iids = {}, [], []
        if not self.select:
            self.roster_info.configure(text="")
            return
        cells = compute_cells(self.current_layout())
        locks = self.locked_cells()
        bw = self.blank_words()
        reselect = []
        gi = 0
        for i, slot in enumerate(self.select.slots()):
            iid = f"r{i}"
            if self.is_excluded(slot):
                cell, tags, lock = "excluded", ("excluded",), ""
            else:
                cell = f"R{cells[gi][0] + 1} C{cells[gi][1] + 1}" if gi < len(cells) else "off-grid"
                tags = ("overflow",) if gi >= len(cells) else ()
                lock = " 🔒" if gi in locks else ""
                self._grid_iids.append(iid)
                gi += 1
            if isinstance(slot, Group):
                ents = slot.entries()
                t.insert("", "end", iid=iid, text=str(i + 1), open=True, tags=("group",) + tags, values=(
                    cell + lock, f"Shared ×{len(ents)}", " / ".join(self.entry_name(e) for e in ents), "", ""))
                self._tree_objs[iid] = (slot, None)
                for k, e in enumerate(ents):
                    ciid = f"r{i}m{k}"
                    miss = ("missing",) if e.kind(bw) == "char" and not self.entry_char(e) else ()
                    t.insert(iid, "end", iid=ciid, text="", tags=miss, values=(
                        "", "↳ in slot" + self._hidden_tag(e), self._entry_label(e), e.stage, e.params_text()))
                    self._tree_objs[ciid] = (e, slot)
                    if id(e) in want:
                        reselect.append(ciid)
            else:
                kind = slot.kind(bw)
                tag = {"blank": ("blank",), "random": ("random",)}.get(kind, ())
                if kind == "char" and not self.entry_char(slot):
                    tag = ("missing",)
                label = {"char": "Character", "blank": "Empty", "random": "Random"}.get(kind, kind)
                if self.is_excluded(slot):
                    label = "Excluded"
                t.insert("", "end", iid=iid, text=str(i + 1), tags=tag + tags, values=(
                    cell + lock, label + self._hidden_tag(slot), self._entry_label(slot), slot.stage,
                    slot.params_text()))
                self._tree_objs[iid] = (slot, None)
            self._slot_iids.append(iid)
            if id(slot) in want:
                reselect.append(iid)
        if reselect:
            t.selection_set(reselect)
            t.see(reselect[0])
        else:
            t.yview_moveto(y)
        nchars = sum(1 for e, _ in self.select.all_char_entries() if e.kind(bw) == "char")
        nexc = len(self.select.slots()) - len(self._grid_iids)
        self.roster_info.configure(text=f"{len(self._grid_iids)} slots  •  {nchars} characters" +
                                        (f"  •  {nexc} excluded" if nexc else "") +
                                        f"  •  {len(self.select.slots(stages=True))} stages")

    def _hidden_tag(self, e):
        h = (e.get_param("hidden") or "").strip() if isinstance(e, Entry) else ""
        return f" (hidden {h})" if h and h != "0" and self.game and self.game.is_ikemen else ""

    # ---------------------------------------------------------------- roster actions
    def roster_edit(self):
        sel = self.roster_selected()
        if len(sel) != 1:
            return
        e, g = sel[0]
        if isinstance(e, Group):
            ents = e.entries()
            if not ents:
                return
            self.roster_tree.selection_set(f"{self._tree_iid(e)}m0")
            e, g = ents[0], e
        kind = e.kind(self.blank_words())
        if kind != "char":
            r = FormDialog(self, "Slot", [{"key": "type", "label": "Slot type", "kind": "choice",
                                           "options": [("blank", "Empty slot"), ("random", "Random select"),
                                                       ("char", "Character…")], "value": kind}]).result
            if not r or r["type"] == kind:
                return
            self.push_undo()
            if r["type"] == "random":
                e.token, e.stage, e.params = "randomselect", "", []
                e.touch()
                self.commit_roster(select_objs=[e])
                return
            if r["type"] == "blank":
                e.token, e.stage, e.params = self.blank_token(), "", []
                e.touch()
                self.commit_roster(select_objs=[e])
                return
            ci = self.pick_character()
            if not ci:
                self._cancel_undo()
                return
            e.token, e.params = ci.token, []
            e.touch()
            self.commit_roster(select_objs=[e])
            return
        before = copy.deepcopy((e.token, e.stage, e.params, e.comment, e.raw))
        self.push_undo()
        if PropsDialog(self, e, g).result:
            self.commit_roster(select_objs=[e])
        else:
            self._cancel_undo()
            e.token, e.stage, e.params, e.comment, e.raw = before

    def _tree_iid(self, obj):
        for iid, (o, _g) in self._tree_objs.items():
            if o is obj:
                return iid
        return None

    def pick_character(self, title="Pick a character"):
        if not self.chars:
            return None
        labels = [f"{ci.name}   [{ci.token}]" for ci in self.chars]
        r = FormDialog(self, title, [{"key": "c", "label": "Character", "kind": "choice",
                                      "options": list(enumerate(labels)), "value": 0}]).result
        if not r:
            return None
        return self.chars[int(r["c"])]

    def roster_replace(self):
        sel = self.roster_selected()
        if len(sel) != 1 or isinstance(sel[0][0], Group):
            return
        e, _g = sel[0]
        ci = self.pick_character("Replace with…")
        if not ci:
            return
        self.push_undo()
        if e.kind(self.blank_words()) != "char":
            e.stage, e.params = "", []
        e.token = ci.token
        e.touch()
        self.commit_roster(select_objs=[e])
        self.log(f"Replaced with {ci.name} (parameters kept)")

    def roster_toggle_exclude(self):
        if not self.select or not self._need_ikemen():
            return
        ents = [o for o, g in self.roster_selected()
                if g is None and isinstance(o, Entry) and o.kind(self.blank_words()) == "char"]
        if not ents:
            messagebox.showinfo("Exclude", "Select one or more characters (not shared slots) first.", parent=self)
            return
        self.push_undo()
        for e in ents:
            if (e.get_param("exclude") or "") == "1":
                e.del_param("exclude")
            else:
                e.set_param("exclude", "1")
        self.commit_roster(select_objs=ents)
        self.log("Excluded characters don't take a cell but can still show up as AI opponents (not saved yet)")

    def roster_toggle_lock(self, grid_indices=None):
        if not self.select:
            return
        if grid_indices is None:
            grid_indices = [self.grid_index_of(o) for o in self.selected_top_slots()]
            grid_indices = [i for i in grid_indices if i is not None]
        if not grid_indices:
            return
        locks = self.locked_cells()
        if all(i in locks for i in grid_indices):
            locks -= set(grid_indices)
            msg = "Unlocked"
        else:
            locks |= set(grid_indices)
            msg = "Locked"
        self._set_locks(locks)
        self.rebuild_roster()
        self.schedule_preview(10)
        self.log(f"{msg} {len(grid_indices)} cell(s). Locked cells keep their character when others move.")

    def roster_copy(self):
        lines = []
        for o, g in self.roster_selected():
            if g is not None and any(o2 is g for o2, _ in self.roster_selected()):
                continue
            lines += list(o.lines()) if isinstance(o, Group) else [o.text().strip()]
        if lines:
            self.clipboard_clear()
            self.clipboard_append("\n".join(lines))
            self.status_var.set(f"Copied {len(lines)} line(s)")

    def roster_paste(self):
        if not self.select:
            return
        try:
            text = self.clipboard_get()
        except tk.TclError:
            return
        items = [it for it in parse_items(text.replace("\r\n", "\n").split("\n")) if isinstance(it, (Entry, Group))]
        if not items or len(items) > 2000:
            self.status_var.set("Clipboard has no select.def lines to paste")
            return
        self.push_undo()
        tops = self.selected_top_slots()
        ref = tops[-1] if tops else None
        for it in items:
            if ref is not None:
                self.select.insert_after(ref, it)
            else:
                self.select.append(it)
            ref = it
        self.commit_roster(select_objs=items)
        self.log(f"Pasted {len(items)} slot(s) (not saved yet)")

    def find_on_select(self, ci=None):
        ci = ci or (self.selected_chars() or [None])[0]
        if not ci or not self.select:
            return
        for iid, (o, g) in self._tree_objs.items():
            if isinstance(o, Entry) and self.entry_char(o) is ci:
                self.nb.select(self.tab_select)
                self.roster_tree.selection_set(iid)
                self.roster_tree.see(iid)
                self.schedule_preview(20)
                return
        messagebox.showinfo("Find", f"{ci.name} isn't on the select screen.", parent=self)

    def _char_menu(self, e):
        iid = self.char_tree.identify_row(e.y)
        if iid and iid not in self.char_tree.selection():
            self.char_tree.selection_set(iid)
        m = dark_menu(self)
        m.add_command(label="Find on Select Screen", command=self.find_on_select)
        m.add_command(label="Make Arcade Boss…", command=self.make_arcade_boss)
        m.add_command(label="Make Survival Boss… (Ikemen)", command=self.make_survival_boss)
        m.add_command(label="Remove Boss Status", command=self.remove_arcade_boss)
        m.add_command(label="Add to Select Screen", command=self.chars_add_to_roster)
        m.add_command(label="Remove from Select Screen", command=self.chars_remove_from_roster)
        m.add_separator()
        m.add_command(label="Open Folder", command=self.chars_open_folder)
        m.add_command(label="Open Def in Notepad",
                      command=lambda: [open_in_editor(c.def_path) for c in self.selected_chars()[:3]])
        m.add_separator()
        m.add_command(label="Delete Character…", command=self.chars_delete)
        m.tk_popup(e.x_root, e.y_root)

    def _slot_menu(self, ev):
        m = dark_menu(self)
        m.add_command(label="Properties…", command=self.roster_edit)
        m.add_command(label="Make Arcade Boss…", command=self.make_arcade_boss)
        m.add_command(label="Make Survival Boss… (Ikemen)", command=self.make_survival_boss)
        m.add_command(label="Remove Boss Status", command=self.remove_arcade_boss)
        m.add_command(label="Replace…", command=self.roster_replace)
        m.add_command(label="Make Empty", command=self.roster_make_blank)
        m.add_command(label="Remove", command=self.roster_remove)
        m.add_separator()
        m.add_command(label="Copy", command=self.roster_copy)
        m.add_command(label="Paste After", command=self.roster_paste)
        m.add_separator()
        m.add_command(label="Insert Empty Slot After", command=self.roster_add_blank)
        m.add_command(label="Insert Random After", command=self.roster_add_random)
        m.add_command(label="Add Character…", command=self.roster_add_dialog)
        m.add_separator()
        m.add_command(label="Lock / Unlock Cell", command=self.roster_toggle_lock)
        if self.game and self.game.is_ikemen:
            m.add_command(label="Share One Slot", command=self.roster_group)
            m.add_command(label="Split Slot (extract to grid)", command=self.roster_ungroup)
            m.add_command(label="Exclude from Grid / Restore", command=self.roster_toggle_exclude)
        sel = self.roster_selected()
        if len(sel) == 1:
            ci = self.entry_char(sel[0][0]) if isinstance(sel[0][0], Entry) else None
            if ci:
                m.add_separator()
                m.add_command(label="Open Character Folder", command=lambda: self.safe_open(ci.path))
        m.tk_popup(ev.x_root, ev.y_root)

    # ---------------------------------------------------------------- stage properties
    def stages_props(self):
        if not self.select:
            return
        ss = self.selected_stages()
        if len(ss) != 1:
            messagebox.showinfo("Stage properties", "Select one stage first.", parent=self)
            return
        s = ss[0]
        ent = next((e for e, _ in self.select.all_stage_entries() if stage_token_key(e.token) == s.key), None)
        if ent is None:
            if not messagebox.askyesno("Stage properties", f"{s.name} isn't in the stage select list. Add it?",
                                       parent=self):
                return
            self.push_undo()
            ent = Entry(token=s.relpath, stage_section=True)
            self.select.append(ent, stages=True)
        else:
            self.push_undo()
        before = copy.deepcopy((ent.token, ent.params, ent.comment, ent.raw))
        if PropsDialog(self, ent, stage_mode=True).result:
            self.commit_roster()
            self.on_stage_select()
        else:
            ent.token, ent.params, ent.comment, ent.raw = before
            self.commit_roster(dirty=self.select_dirty, repin=False)

    # ---------------------------------------------------------------- order tab
    MAXMATCH_KEYS = ["arcade.maxmatches", "team.maxmatches", "timeattack.maxmatches", "survival.maxmatches"]

    def _build_order_tab(self):
        f = self.tab_order
        top = ttk.Frame(f)
        top.pack(fill="x", pady=(0, 8))
        ttk.Label(top, text="Arcade order", style="H.TLabel").pack(side="left")
        self.order_mode = tk.StringVar(value="order")
        ttk.Radiobutton(top, text="Arcade (order=)", value="order", variable=self.order_mode,
                        command=self.fill_order_tree).pack(side="left", padx=(16, 4))
        ttk.Radiobutton(top, text="Survival (ordersurvival=, Ikemen)", value="ordersurvival",
                        variable=self.order_mode, command=self.fill_order_tree).pack(side="left", padx=4)
        ttk.Button(top, text="Make Boss…", style="Accent.TButton",
                   command=lambda: self.make_arcade_boss(
                       "survival" if self.order_mode.get() == "ordersurvival" else "arcade")).pack(
            side="right", padx=(8, 0))
        ttk.Button(top, text="Set Order of Selected", style="Accent.TButton",
                   command=self.set_order_selected).pack(side="right")
        self.order_pick = tk.StringVar(value="2")
        ttk.Combobox(top, textvariable=self.order_pick, values=[str(i) for i in range(1, 11)], width=4,
                     state="readonly").pack(side="right", padx=6)
        ttk.Label(top, text="Order").pack(side="right")
        pane = ttk.PanedWindow(f, orient="horizontal")
        pane.pack(fill="both", expand=True)
        left = ttk.Frame(pane)
        pane.add(left, weight=2)
        frame, self.order_tree = make_tree(left, ("name", "token"), ("Character", "select.def name"), (260, 260),
                                           show="tree headings")
        self.order_tree.heading("#0", text="Order")
        self.order_tree.column("#0", width=150, stretch=False)
        self.order_tree.tag_configure("grp", foreground=C["accent"])
        frame.pack(fill="both", expand=True)
        right = ttk.Frame(pane, padding=(12, 0, 0, 0))
        pane.add(right, weight=3)
        mm = ttk.LabelFrame(right, text="Max matches  —  select.def [Options]", padding=10)
        mm.pack(fill="x")
        ttk.Label(mm, text="How many opponents of each order you fight. Column 1 = order 1, column 2 = order 2 …",
                  style="Muted.TLabel", wraplength=560, justify="left").grid(row=0, column=0, columnspan=11,
                                                                          sticky="w", pady=(0, 8))
        for c in range(10):
            ttk.Label(mm, text=str(c + 1), style="Muted.TLabel").grid(row=1, column=c + 1)
        self.mm_vars = {}
        for r, key in enumerate(self.MAXMATCH_KEYS):
            ttk.Label(mm, text=key.split(".")[0].title()).grid(row=r + 2, column=0, sticky="w", padx=(0, 8), pady=2)
            row = []
            for c in range(10):
                v = tk.StringVar(value="0")
                ttk.Spinbox(mm, from_=0, to=99, textvariable=v, width=3).grid(row=r + 2, column=c + 1, padx=1, pady=2)
                row.append(v)
            self.mm_vars[key] = row
        ttk.Button(mm, text="Apply Max Matches", style="Accent.TButton", command=self.apply_maxmatches).grid(
            row=7, column=0, columnspan=11, sticky="e", pady=(8, 0))
        ttk.Label(right, text="Tip: select characters on the left (Ctrl/Shift-click), pick an order number and click "
                              "Set Order of Selected. Changes are saved with select.def.", style="Muted.TLabel",
                  wraplength=560, justify="left").pack(anchor="w", pady=10)

    def fill_order_tree(self):
        t = getattr(self, "order_tree", None)
        if t is None:
            return
        t.delete(*t.get_children())
        self._order_objs = {}
        if not self.select:
            return
        key = self.order_mode.get()
        groups = {}
        for e, _g in self.select.all_char_entries():
            if e.kind(self.blank_words()) != "char":
                continue
            try:
                o = int(float(e.get_param(key) or (e.get_param("order") if key == "ordersurvival" else None) or 1))
            except ValueError:
                o = 1
            groups.setdefault(o, []).append(e)
        n = 0
        for o in sorted(groups):
            pid = f"og{o}"
            label = {10: "Order 10 — Final boss", 9: "Order 9 — Sub-boss"}.get(o, f"Order {o}")
            t.insert("", "end", iid=pid, text=label, open=True, tags=("grp",),
                     values=(f"{len(groups[o])} character(s)", ""))
            for e in groups[o]:
                iid = f"oe{n}"
                n += 1
                t.insert(pid, "end", iid=iid, text="", values=(self.entry_name(e), e.token))
                self._order_objs[iid] = e
        for key2, row in getattr(self, "mm_vars", {}).items():
            vals = [p.strip() for p in (self.select.option_get(key2) or "").split(",")]
            for c, v in enumerate(row):
                v.set(vals[c] if c < len(vals) and vals[c] else "0")

    # ---------------------------------------------------------------- screenpacks, lifebars, modules
    def _build_addons_tab(self):
        f = self.tab_addons
        self.addon_nb = ttk.Notebook(f)
        self.addon_nb.pack(fill="both", expand=True)
        self.sp_list, self.lb_list, self.mod_list = [], [], []

        def section(title, buttons, columns, heads, widths):
            fr = ttk.Frame(self.addon_nb, padding=8)
            self.addon_nb.add(fr, text=f"  {title}  ")
            self._toolbar(fr, buttons)
            pane = ttk.PanedWindow(fr, orient="horizontal")
            pane.pack(fill="both", expand=True)
            left = ttk.Frame(pane)
            pane.add(left, weight=3)
            frame, tree = make_tree(left, columns, heads, widths, selectmode="browse")
            frame.pack(fill="both", expand=True)
            tree.tag_configure("dim", foreground=C["muted"])
            tree.tag_configure("star", foreground=C["accent"])
            right = ttk.Frame(pane, style="Card.TFrame", padding=12)
            pane.add(right, weight=1)
            txt = tk.Text(right, bg=C["panel"], fg=C["fg"], relief="flat", wrap="word", font=(UI_FONT, 10), bd=0,
                          highlightthickness=0, width=40)
            txt.pack(fill="both", expand=True)
            txt.tag_configure("k", foreground=C["muted"])
            txt.tag_configure("h", foreground=C["accent"], font=(UI_FONT, 12, "bold"))
            txt.configure(state="disabled")
            return tree, txt

        self.sp_tree, self.sp_text = section("Screenpacks", [
            ("Install…", self.install_archives, "Accent.TButton"), None,
            ("Edit Its Roster", self.sp_open_roster), ("Make Default", self.sp_make_default),
            ("Choose Lifebar…", self.sp_choose_lifebar), ("Test Launch", self.sp_test_launch), None,
            ("Open Folder", lambda: self._addon_open(self.sp_selected())),
            ("Uninstall…", self.sp_uninstall, "Danger.TButton"), ("Refresh", self.scan_addons_ui)],
            ("name", "path", "res", "lifebar", "status"),
            ("Screenpack", "system.def", "Resolution", "Lifebar used", "Status"), (200, 260, 90, 260, 170))
        self.lb_tree, self.lb_text = section("Lifebars", [
            ("Install…", self.install_archives, "Accent.TButton"), None,
            ("Use With Screenpack…", self.lb_use_with), ("Test Launch", self.lb_test_launch), None,
            ("Open Folder", lambda: self._addon_open(self.lb_selected())),
            ("Uninstall…", self.lb_uninstall, "Danger.TButton"), ("Refresh", self.scan_addons_ui)],
            ("name", "path", "res", "used"), ("Lifebar", "fight.def", "Resolution", "Used by"), (220, 300, 90, 300))
        self.mod_tree, self.mod_text = section("Modules (Ikemen GO)", [
            ("Install…", self.install_archives, "Accent.TButton"), None,
            ("Enable / Disable", self.mod_toggle), None,
            ("Open Folder", lambda: self._addon_open(self.mod_selected())),
            ("Uninstall…", self.mod_uninstall, "Danger.TButton"), ("Refresh", self.scan_addons_ui)],
            ("name", "kind", "status", "files"), ("Module", "Type", "Status", "Files"), (260, 160, 120, 80))
        self.sp_tree.bind("<<TreeviewSelect>>", lambda e: self._addon_details())
        self.lb_tree.bind("<<TreeviewSelect>>", lambda e: self._addon_details())
        self.mod_tree.bind("<<TreeviewSelect>>", lambda e: self._addon_details())
        self.sp_tree.bind("<Double-1>", lambda e: self.sp_choose_lifebar())
        self.lb_tree.bind("<Double-1>", lambda e: self.lb_use_with())
        self.mod_tree.bind("<Double-1>", lambda e: self.mod_toggle())
        ttk.Label(f, text="Screenpacks and lifebars live in data/, modules in external/mods/. Changing a lifebar "
                          "edits the screenpack's [Files] fight= line (backed up first). Test Launch tries a "
                          "combination without changing any files (Ikemen GO).", style="Muted.TLabel",
                  wraplength=1200, justify="left").pack(anchor="w", pady=(6, 0))

    def scan_addons_ui(self):
        if not getattr(self, "sp_tree", None):
            return
        keep = {}
        for t, lst in ((self.sp_tree, self.sp_list), (self.lb_tree, self.lb_list), (self.mod_tree, self.mod_list)):
            sel = t.selection()
            if sel:
                try:
                    keep[id(t)] = lst[int(sel[0][2:])].relpath.lower()
                except (IndexError, ValueError):
                    pass
            t.delete(*t.get_children())
        if not self.game:
            return
        self.sp_list, self.lb_list = scan_addons(self.game)
        self.mod_list = scan_modules(self.game) if self.game.is_ikemen else []
        default = (current_default_motif(self.game) or "data/system.def").replace("\\", "/").lower()
        open_now = self.game.rel(self.game.system_def).lower()
        users = {}
        for i, sp in enumerate(self.sp_list):
            lb = screenpack_lifebar(self.game, sp)
            sp.lifebar = lb
            if lb:
                users.setdefault(self.game.rel(lb).lower(), []).append(sp)
            lb_name = "— not found! —"
            if lb:
                info = next((x for x in self.lb_list if x.path.resolve() == lb.resolve()), None)
                lb_name = f"{info.name}  ({self.game.rel(lb)})" if info else self.game.rel(lb)
            status = []
            if sp.key == default:
                status.append("★ Default")
            if sp.key == open_now:
                status.append("open here")
            self.sp_tree.insert("", "end", iid=f"sp{i}", values=(sp.name, sp.relpath, sp.localcoord, lb_name,
                                                                 ", ".join(status)),
                                tags=("star",) if sp.key == default else ())
        for i, lb in enumerate(self.lb_list):
            u = users.get(lb.key, [])
            self.lb_tree.insert("", "end", iid=f"lb{i}", values=(
                lb.name, lb.relpath, lb.localcoord, ", ".join(x.name for x in u) if u else "—"),
                tags=() if u else ("dim",))
        for i, m in enumerate(self.mod_list):
            self.mod_tree.insert("", "end", iid=f"md{i}", values=(
                m.name, m.kind, "Enabled" if m.enabled else "Disabled", m.count), tags=() if m.enabled else ("dim",))
        for t, lst, pre in ((self.sp_tree, self.sp_list, "sp"), (self.lb_tree, self.lb_list, "lb"),
                            (self.mod_tree, self.mod_list, "md")):
            want = keep.get(id(t))
            if want is None:
                continue
            for i, x in enumerate(lst):
                rel = x.relpath.lower()
                if rel == want or (pre == "md" and rel.replace("/-", "/") == want.replace("/-", "/")):
                    t.selection_set(f"{pre}{i}")
                    t.see(f"{pre}{i}")
                    break

    def sp_selected(self):
        sel = self.sp_tree.selection()
        return self.sp_list[int(sel[0][2:])] if sel else None

    def lb_selected(self):
        sel = self.lb_tree.selection()
        return self.lb_list[int(sel[0][2:])] if sel else None

    def mod_selected(self):
        sel = self.mod_tree.selection()
        return self.mod_list[int(sel[0][2:])] if sel else None

    def _need(self, item, what):
        if item is None:
            messagebox.showinfo(what, f"Select a {what.lower()} in the list first.", parent=self)
        return item

    def _addon_open(self, item):
        if item is not None:
            self.safe_open(item.path.parent if item.path.is_file() and not isinstance(item, ModuleInfo)
                           else (item.path if item.path.is_dir() else item.path.parent))

    def _addon_details(self):
        tab = self.addon_nb.index(self.addon_nb.select())
        item = (self.sp_selected, self.lb_selected, self.mod_selected)[tab]()
        txt = (self.sp_text, self.lb_text, self.mod_text)[tab]
        txt.configure(state="normal")
        txt.delete("1.0", "end")
        if item is not None:
            txt.insert("end", item.name + "\n", "h")
            if isinstance(item, ModuleInfo):
                rows = [("Path", item.relpath), ("Type", item.kind), ("Status", "Enabled" if item.enabled else
                                                                      "Disabled (files start with '-')"),
                        ("Lua files", ", ".join(f.name for f in item.lua[:12]) or "—"),
                        ("Screenpack patches", ", ".join(f.name for f in item.patches) or "—")]
            else:
                rows = [("File", item.relpath), ("Author", item.author or "—"), ("Resolution", item.localcoord)]
                if item.kind == "screenpack":
                    roster = self.game.motif_file(unquote(IniDoc(read_text_best(item.path)).get(
                        "files", "select", "select.def")) or "select.def", item.path)
                    rows += [("Lifebar", self.game.rel(item.lifebar) if getattr(item, "lifebar", None) else
                              f"not found ({item.fight_value or 'fight.def'})"),
                             ("Roster", self.game.rel(roster))]
            for k, v in rows:
                txt.insert("end", f"\n{k}\n", "k")
                txt.insert("end", f"{v}\n")
        txt.configure(state="disabled")

    # screenpack actions
    def sp_open_roster(self):
        sp = self._need(self.sp_selected(), "Screenpack")
        if sp is None or not self.confirm_discard():
            return
        ini = IniDoc(read_text_best(sp.path))
        sel = self.game.motif_file(unquote(ini.get("files", "select", "select.def")) or "select.def", sp.path)
        ov = self.settings.game_overrides(self.game.root)
        ov.update(engine=self.game.engine, system=str(sp.path), select=str(sel))
        self.settings.save()
        self.open_game(self.game.root, ask=False)
        self.nb.select(self.tab_select)

    def sp_make_default(self):
        sp = self._need(self.sp_selected(), "Screenpack")
        if sp is None:
            return
        try:
            cfg = set_default_motif(self.game, sp.path, self.settings.get("max_backups", 30))
            self.log(f"'{sp.name}' is now the default screenpack ({self.game.rel(cfg)} updated, backup made)", "ok")
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Make default", str(e), parent=self)
        self.scan_addons_ui()

    def _pick_lifebar(self, title, note, current=None):
        if not self.lb_list:
            messagebox.showinfo(title, "No lifebars were found in data/. Install one first.", parent=self)
            return None
        opts = [(str(i), f"{lb.name}   ({lb.relpath}, {lb.localcoord})") for i, lb in enumerate(self.lb_list)]
        cur = next((str(i) for i, lb in enumerate(self.lb_list) if current and lb.path.resolve() == current.resolve()),
                   "0")
        r = FormDialog(self, title, [{"key": "lb", "label": "Lifebar", "kind": "choice", "options": opts,
                                      "value": cur}], note=note).result
        return self.lb_list[int(r["lb"])] if r else None

    def sp_choose_lifebar(self):
        sp = self._need(self.sp_selected(), "Screenpack")
        if sp is None:
            return
        lb = self._pick_lifebar("Choose lifebar", f"Which lifebar should '{sp.name}' use?\n\nThis changes "
                                                  f"[Files] fight= in {sp.relpath} (a backup is made first).",
                                getattr(sp, "lifebar", None))
        if lb is None:
            return
        if lb.localcoord != sp.localcoord:
            self.log(f"Note: the lifebar is {lb.localcoord} and the screenpack is {sp.localcoord}. Ikemen GO scales "
                     "them separately; in MUGEN 1.1 a mismatch can look off.", "warn")
        val = set_screenpack_lifebar(self.game, sp.path, lb.path, self.settings.get("max_backups", 30))
        self.log(f"'{sp.name}' now uses the '{lb.name}' lifebar (fight = {val})", "ok")
        if sp.path.resolve() == self.game.system_def.resolve():
            self.reload_layout()
        self.scan_addons_ui()

    def _test_launch(self, sp_path, lb_path):
        if not self.game.is_ikemen:
            messagebox.showinfo("Test Launch", "Test Launch uses Ikemen GO's -r and -fight options. In MUGEN, set "
                                               "the lifebar with Choose Lifebar and launch normally.", parent=self)
            return
        args = []
        if sp_path:
            args += ["-r", self.game.rel(sp_path)]
        if lb_path:
            args += ["-fight", self.game.rel(lb_path)]
        try:
            launch_engine(self.game, args)
            self.log("Test launch: " + " ".join(args) + "  (no files were changed)", "ok")
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Test Launch", str(e), parent=self)

    def sp_test_launch(self):
        sp = self._need(self.sp_selected(), "Screenpack")
        if sp is not None:
            self._test_launch(sp.path, None)

    def lb_test_launch(self):
        lb = self._need(self.lb_selected(), "Lifebar")
        if lb is not None:
            self._test_launch(self.game.system_def if self.game.system_def.is_file() else None, lb.path)

    def lb_use_with(self):
        lb = self._need(self.lb_selected(), "Lifebar")
        if lb is None or not self.sp_list:
            return
        opts = [(str(i), f"{sp.name}   ({sp.relpath})") for i, sp in enumerate(self.sp_list)]
        cur = next((str(i) for i, sp in enumerate(self.sp_list)
                    if sp.path.resolve() == self.game.system_def.resolve()), "0")
        r = FormDialog(self, "Use lifebar", [{"key": "sp", "label": "Screenpack", "kind": "choice", "options": opts,
                                              "value": cur}],
                       note=f"Use the '{lb.name}' lifebar with which screenpack?").result
        if not r:
            return
        sp = self.sp_list[int(r["sp"])]
        self.sp_tree.selection_set(f"sp{int(r['sp'])}")
        val = set_screenpack_lifebar(self.game, sp.path, lb.path, self.settings.get("max_backups", 30))
        self.log(f"'{sp.name}' now uses the '{lb.name}' lifebar (fight = {val})", "ok")
        self.scan_addons_ui()

    def sp_uninstall(self):
        sp = self._need(self.sp_selected(), "Screenpack")
        if sp is None:
            return
        folder = sp.path.parent
        data = self.game.root / "data"
        if folder.resolve() == data.resolve() or not is_within(folder, data):
            messagebox.showinfo("Uninstall", "This is the game's built-in screenpack (directly in data/), so it "
                                             "can't be uninstalled.", parent=self)
            return
        default = (current_default_motif(self.game) or "").replace("\\", "/").strip("/").lower()
        if default and default.startswith(self.game.rel(folder).lower().rstrip("/") + "/"):
            messagebox.showwarning("Uninstall", f"'{sp.name}' is the game's default screenpack. Make another "
                                                "screenpack the default first, or the game won't start.", parent=self)
            return
        others = [x for x in self.sp_list if x is not sp and is_within(x.path, folder)]
        borrowed = [x for x in self.sp_list if not is_within(x.path, folder) and getattr(x, "lifebar", None)
                    and is_within(x.lifebar, folder)]
        note = f"Uninstall '{sp.name}'?\n\nThe whole folder {self.game.rel(folder)}/ is removed"
        if others:
            note += f", including {len(others)} other screenpack file(s) inside it"
        note += "."
        if borrowed:
            note += ("\n\n⚠ " + ", ".join(x.name for x in borrowed) + " use the lifebar inside this folder. "
                     "Switch them to another lifebar first.")
        r = FormDialog(self, "Uninstall screenpack", [
            {"key": "mode", "label": "How", "kind": "choice",
             "options": [("trash", "Send to the Recycle Bin (can be restored)"), ("permanent", "Delete permanently")],
             "value": self.settings.get("delete_mode", "trash")}], note=note, ok_text="Uninstall", danger=True).result
        if not r:
            return
        was_open = is_within(self.game.system_def, folder)
        if was_open and not self.confirm_discard():
            return
        try:
            self.log(f"Uninstalled {self.game.rel(folder)}/ — {delete_path(folder, r['mode'], self.game.root)}", "ok")
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Uninstall", str(e), parent=self)
            return
        if was_open:
            self.settings.game_overrides(self.game.root).clear()
            self.settings.save()
            self.select_dirty = self.layout_dirty = False
            self.open_game(self.game.root, ask=False)
        self.scan_addons_ui()

    def lb_uninstall(self):
        lb = self._need(self.lb_selected(), "Lifebar")
        if lb is None:
            return
        folder = lb.path.parent
        data = self.game.root / "data"
        if folder.resolve() == data.resolve() or not is_within(folder, data):
            messagebox.showinfo("Uninstall", "This is the game's built-in lifebar (directly in data/), so it can't "
                                             "be uninstalled.", parent=self)
            return
        owner = next((sp for sp in self.sp_list if is_within(sp.path, folder)), None)
        if owner:
            messagebox.showinfo("Uninstall", f"This lifebar is part of the '{owner.name}' screenpack folder. "
                                             "Uninstall the screenpack instead.", parent=self)
            return
        users = [sp for sp in self.sp_list if getattr(sp, "lifebar", None) and is_within(sp.lifebar, folder)]
        others = [x for x in self.lb_list if not is_within(x.path, folder)]
        fields = [{"key": "mode", "label": "How", "kind": "choice",
                   "options": [("trash", "Send to the Recycle Bin (can be restored)"),
                               ("permanent", "Delete permanently")], "value": self.settings.get("delete_mode", "trash")}]
        note = f"Uninstall the '{lb.name}' lifebar? The folder {self.game.rel(folder)}/ is removed."
        if users:
            if not others:
                messagebox.showwarning("Uninstall", "Screenpacks still use this lifebar and there's no other lifebar "
                                                    "to switch them to.", parent=self)
                return
            note += ("\n\nThese screenpacks use it and will be switched to the lifebar you pick: " +
                     ", ".join(sp.name for sp in users))
            fields.insert(0, {"key": "rep", "label": "Switch them to", "kind": "choice",
                              "options": [(str(i), f"{x.name}  ({x.relpath})") for i, x in enumerate(others)],
                              "value": "0"})
        r = FormDialog(self, "Uninstall lifebar", fields, note=note, ok_text="Uninstall", danger=True).result
        if not r:
            return
        if users:
            rep = others[int(r["rep"])]
            for sp in users:
                set_screenpack_lifebar(self.game, sp.path, rep.path, self.settings.get("max_backups", 30))
                self.log(f"'{sp.name}' now uses the '{rep.name}' lifebar", "ok")
        try:
            self.log(f"Uninstalled {self.game.rel(folder)}/ — {delete_path(folder, r['mode'], self.game.root)}", "ok")
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Uninstall", str(e), parent=self)
        self.scan_addons_ui()

    def mod_toggle(self):
        m = self._need(self.mod_selected(), "Module")
        if m is None:
            return
        try:
            n = set_module_enabled(self.game, m, not m.enabled)
        except OSError as e:
            messagebox.showerror("Module", str(e), parent=self)
            return
        self.log(f"{'Disabled' if m.enabled else 'Enabled'} module '{m.name}' ({n} file(s) renamed). "
                 "Restart the game to apply.", "ok")
        self.scan_addons_ui()

    def mod_uninstall(self):
        m = self._need(self.mod_selected(), "Module")
        if m is None:
            return
        r = FormDialog(self, "Uninstall module", [
            {"key": "mode", "label": "How", "kind": "choice",
             "options": [("trash", "Send to the Recycle Bin (can be restored)"), ("permanent", "Delete permanently")],
             "value": self.settings.get("delete_mode", "trash")}],
            note=f"Uninstall the module '{m.name}' ({m.relpath})?", ok_text="Uninstall", danger=True).result
        if not r:
            return
        try:
            self.log(f"Uninstalled {m.relpath} — {delete_path(m.path, r['mode'], self.game.root)}", "ok")
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Uninstall", str(e), parent=self)
        self.scan_addons_ui()

    # ---------------------------------------------------------------- arcade boss
    BOSS_ORDERS = {"final": 10, "sub": 9}

    def _maxmatches(self, key):
        raw = self.select.option_get(key)
        if raw is None:
            return None
        vals = [p.strip() for p in raw.split(",")]
        out = []
        for i in range(10):
            try:
                out.append(int(float(vals[i])))
            except (IndexError, ValueError):
                out.append(0)
        return out

    def _group_of(self, entry):
        for x, g in self.select.all_char_entries():
            if x is entry:
                return g
        return None

    def _boss_target(self):
        """(entry, group, char_info) for the one character picked in the current tab."""
        tab = self.nb.index(self.nb.select())
        bw = self.blank_words()
        if tab == 3:
            ents = [self._order_objs[i] for i in self.order_tree.selection() if i in self._order_objs]
            if len(ents) == 1:
                return ents[0], self._group_of(ents[0]), self.entry_char(ents[0])
        elif tab == 0:
            cis = self.selected_chars()
            if len(cis) == 1:
                for e, g in self.select.all_char_entries():
                    if self.entry_char(e) is cis[0]:
                        return e, g, cis[0]
                return None, None, cis[0]
        else:
            sel = self.roster_selected()
            if len(sel) == 1 and isinstance(sel[0][0], Entry) and sel[0][0].kind(bw) == "char":
                return sel[0][0], sel[0][1], self.entry_char(sel[0][0])
        return None, None, None

    def make_arcade_boss(self, mode="arcade"):
        """Make the selected character a boss. mode = 'arcade' or 'survival' (just the default ticks)."""
        if not self.require_game() or not self.select:
            return
        ik = self.game.is_ikemen
        if mode == "survival" and not ik:
            messagebox.showinfo("Survival boss", "Survival bosses need Ikemen GO. MUGEN's survival mode picks "
                                                 "opponents at random and has no order setting.", parent=self)
            return
        e, g, ci = self._boss_target()
        if e is None and ci is None:
            messagebox.showinfo("Make Boss", "Select one character first: in the Characters tab, in the "
                                             "roster, or in the Arcade Order tab.", parent=self)
            return
        name = ci.name if ci else e.token
        bw = self.blank_words()
        cur_order = ((e.get_param("ordersurvival" if mode == "survival" else "order") if e else None) or "1").strip()
        stage_opts = [("", "Random stage")] + [(st.relpath, f"{st.name}   ({st.relpath})") for st in self.stages]
        cur_stage = e.stage.strip() if e and e.stage and e.stage.strip().lower() != "random" else ""
        if cur_stage and stage_token_key(cur_stage) not in {stage_token_key(v) for v, _ in stage_opts}:
            stage_opts.append((cur_stage, f"{cur_stage}   (not found in stages/)"))
        elif cur_stage:
            cur_stage = next(v for v, _ in stage_opts if stage_token_key(v) == stage_token_key(cur_stage))
        surv = self._maxmatches("survival.maxmatches") or [-1, 0, 0, 0, 0, 0, 0, 0, 0, 0]
        n_normal = sum(1 for x, _ in self.select.all_char_entries()
                       if x is not e and x.kind(bw) == "char" and (x.get_param("ordersurvival") or "1").strip() == "1"
                       and (x.get_param("exclude") or "") != "1")
        surv_default = surv[0] if surv[0] > 0 else max(1, min(n_normal, 20))
        fields = [
            {"key": "kind", "label": "Boss type", "kind": "choice",
             "options": [("final", "Final boss  (the last fight)"),
                         ("sub", "Sub-boss  (the fight right before the final boss)")],
             "value": "sub" if cur_order == "9" else "final"},
            {"key": "stage", "label": "Boss stage", "kind": "choice", "options": stage_opts, "value": cur_stage,
             "help": "Random stage picks a different stage each time you reach the boss."},
            {"key": "music", "label": "Boss music (optional)", "value": (e.get_param("music") if e else "") or "",
             "help": "e.g. sound/boss.mp3  (leave empty to use the stage's own music)"},
            {"kind": "info", "label": "Which modes?"},
            {"key": "arcade", "kind": "check", "label": "Arcade boss", "value": mode == "arcade"},
            {"key": "team", "kind": "check", "label": "Team arcade boss", "value": mode == "arcade"},
        ]
        if ik:
            fields += [
                {"key": "survival", "kind": "check", "label": "Survival boss (Ikemen GO)", "value": mode == "survival"},
                {"key": "surv_n", "label": "Survival fights before the boss", "value": surv_default,
                 "help": "Survival is normally endless and would never reach a boss, so it becomes this many "
                         f"fights, then the boss. ({n_normal} normal opponents are available.)"},
            ]
            if g is None:
                fields.append({"key": "hide", "kind": "check",
                               "label": "Hide from the select screen (can't be picked, only fights you)",
                               "value": bool(e and (e.get_param("exclude") or "") == "1")})
        note = (f"Make {name} a boss?\n\nThis sets its order and the Max Matches lines so it's fought at the end "
                "of the modes you tick, on the stage you pick. The other characters keep their normal fights.")
        if e is None:
            note += "\n\nIt isn't on the select screen yet, so it will be added."
        r = FormDialog(self, "Make Boss", fields, note=note, ok_text="Make Boss").result
        if not r:
            return
        modes = [m for m in ("arcade", "team", "survival") if r.get(m)]
        if not modes:
            messagebox.showinfo("Make Boss", "Tick at least one mode.", parent=self)
            return
        order = self.BOSS_ORDERS[r["kind"]]
        label = "final boss" if order == 10 else "sub-boss"
        keys = (["order"] if (r.get("arcade") or r.get("team")) else []) + (["ordersurvival"] if r.get("survival")
                                                                            else [])
        rivals = [x for x, _ in self.select.all_char_entries()
                  if x is not e and x.kind(bw) == "char" and any((x.get_param(k) or "").strip() == str(order)
                                                                  for k in keys)]
        replace = True
        if rivals:
            who = ", ".join(self.entry_name(x) for x in rivals[:5]) + ("…" if len(rivals) > 5 else "")
            ans = messagebox.askyesnocancel(
                "Boss spot taken", f"{who} {'is' if len(rivals) == 1 else 'are'} already the {label}.\n\n"
                f"Yes — make {name} the only {label} (the others go back to normal fights)\n"
                f"No — share the spot (the game picks one of them at random each run)", parent=self)
            if ans is None:
                return
            replace = ans
        surv_n = 0
        if r.get("survival"):
            try:
                surv_n = max(1, int(float(r.get("surv_n", 0))))
            except ValueError:
                messagebox.showerror("Make Boss", "Survival fights before the boss must be a number.", parent=self)
                return
        self.push_undo()
        if e is None:
            e = Entry(token=ci.token)
            self.select.append(e)
        for k in keys:
            e.set_param(k, str(order))
        e.stage = r["stage"].strip()
        if r["music"].strip():
            e.set_param("music", r["music"].strip())
        else:
            e.del_param("music")
        if "hide" in r:
            if r["hide"]:
                e.set_param("exclude", "1")
            else:
                e.del_param("exclude")
        e.touch()
        still_hidden = []
        if replace:
            for x in rivals:
                for k in keys:
                    if (x.get_param(k) or "").strip() == str(order):
                        x.del_param(k)
                if (x.get_param("exclude") or "") == "1":
                    still_hidden.append(self.entry_name(x))
        parts = []
        if r.get("arcade"):
            arcade = self._maxmatches("arcade.maxmatches") or [6, 1, 1, 0, 0, 0, 0, 0, 0, 0]
            if not any(v > 0 for v in arcade[:8]):
                arcade[0] = 6
            arcade[order - 1] = 1
            self.select.option_set("arcade.maxmatches", ",".join(map(str, arcade)))
            parts.append(f"Arcade: {sum(v for v in arcade if v > 0)} fights")
        if r.get("team"):
            team = self._maxmatches("team.maxmatches") or [4, 1, 1, 0, 0, 0, 0, 0, 0, 0]
            if not any(v > 0 for v in team[:8]):
                team[0] = 4
            team[order - 1] = 1
            self.select.option_set("team.maxmatches", ",".join(map(str, team)))
            parts.append(f"Team: {sum(v for v in team if v > 0)} fights")
        if r.get("survival"):
            surv = self._maxmatches("survival.maxmatches") or [-1, 0, 0, 0, 0, 0, 0, 0, 0, 0]
            surv = [v if v >= 0 else 0 for v in surv]
            surv[0] = surv_n
            surv[order - 1] = 1
            self.select.option_set("survival.maxmatches", ",".join(map(str, surv)))
            parts.append(f"Survival: {sum(surv)} fights")
        self.commit_roster(select_objs=[e])
        self.log(f"{name} is now the {label} (order {order}, stage: {e.stage or 'random'}). " + "; ".join(parts) +
                 ". Not saved yet — press Save Changes.", "ok")
        if still_hidden:
            self.log(f"Note: {', '.join(still_hidden)} is still hidden from the select screen. Use "
                     "Exclude / Restore if you want it selectable again.", "warn")

    def make_survival_boss(self):
        self.make_arcade_boss(mode="survival")

    def remove_arcade_boss(self):
        if not self.select:
            return
        e, _g, ci = self._boss_target()
        boss_keys = [k for k in ("order", "ordersurvival") if e is not None and (e.get_param(k) or "").strip() in
                     ("9", "10")]
        if not boss_keys:
            messagebox.showinfo("Remove Boss Status", "Select a boss character (arcade or survival order 9 or 10) "
                                                      "first.", parent=self)
            return
        back = (e.get_param("exclude") or "") == "1" and messagebox.askyesno(
            "Remove Boss Status", "This character is hidden from the select screen. Put it back on the grid?",
            parent=self)
        self.push_undo()
        for k in boss_keys:
            e.del_param(k)
        if back:
            e.del_param("exclude")
        self.commit_roster(select_objs=[e])
        self.log(f"{ci.name if ci else e.token} is a normal opponent again (not saved yet). If you no longer have "
                 "a survival boss, set Survival max matches back to -1 in the Arcade Order tab for endless survival.")

    def set_order_selected(self):
        if not self.select:
            return
        ents = [self._order_objs[i] for i in self.order_tree.selection() if i in self._order_objs]
        if not ents:
            messagebox.showinfo("Order", "Select characters in the list first.", parent=self)
            return
        key = self.order_mode.get()
        val = self.order_pick.get()
        self.push_undo()
        for e in ents:
            if key == "order" and val == "1":
                e.del_param("order")
            else:
                e.set_param(key, val)
        self.commit_roster()
        self.log(f"Set {key}={val} for {len(ents)} character(s) (not saved yet)")

    def apply_maxmatches(self):
        if not self.select:
            return
        self.push_undo()
        changed = 0
        for key, row in self.mm_vars.items():
            vals = [str(int(_num(v.get(), 0))) for v in row]
            old = self.select.option_get(key)
            keep = len([p for p in (old or "").split(",") if p.strip()])
            while len(vals) > max(1, keep) and vals[-1] == "0":
                vals.pop()
            new = ",".join(vals)
            if old is None and new == "0":
                continue
            if old is None or re.sub(r"\s", "", old) != new:
                self.select.option_set(key, new)
                changed += 1
        if changed:
            self.commit_roster()
            self.log(f"Updated {changed} max-matches line(s) in [Options] (not saved yet)")
        else:
            self._cancel_undo()
            self.status_var.set("Max matches unchanged")

    # ---------------------------------------------------------------- preview
    def _slot_visual(self, slot):
        bw = self.blank_words()
        if slot is None:
            return "none", "", None, 0, ""
        if isinstance(slot, Group):
            ents = slot.entries()
            ci = next((self.entry_char(e) for e in ents if self.entry_char(e)), None)
            h = (ents[0].get_param("hidden") or "") if ents else ""
            return "group", (self.entry_name(ents[0]) if ents else "slot"), ci, len(ents), h
        k = slot.kind(bw)
        h = (slot.get_param("hidden") or "") if self.game and self.game.is_ikemen else ""
        if k == "char":
            ci = self.entry_char(slot)
            return ("char" if ci else "missing"), (ci.name if ci else slot.token), ci, 1, h
        return k, "", None, 0, ""

    def _motif_photo(self, g, n, sx, sy):
        sff = self._fixed.get("motif_sff")
        if not sff:
            return None
        key = (str(sff), int(g), int(n))
        data = self.portraits.get(key)
        if data is None:
            self.portraits.request(key, str(sff), "", int(g), int(n))
            return None
        if data is False:
            return None
        w, h, rgba, ax, ay = data
        tw, th = max(1, min(6000, round(w * sx))), max(1, min(6000, round(h * sy)))
        pk = (key, tw, th)
        ph = self._photo_cache.get(pk)
        if ph is None:
            try:
                ph = rgba_photo(w, h, rgba, tw, th)
            except tk.TclError:
                return None
            self._photo_cache[pk] = ph
        return ph, ax * sx, ay * sy, tw, th

    def _motif_data(self, g, n):
        sff = self._fixed.get("motif_sff")
        if not sff:
            return None, None
        key = (str(sff), int(g), int(n))
        data = self.portraits.get(key)
        if data is None:
            self.portraits.request(key, str(sff), "", int(g), int(n))
        return key, (data or None)

    def _draw_bg_layer(self, cv, layer, X, Y, s, lw, lh):
        W, H = cv.winfo_width(), cv.winfo_height()
        for el in self._fixed.get("bg", []):
            if el["layer"] != layer:
                continue
            key, data = self._motif_data(*el["spr"])
            if not data:
                continue
            w, h, rgba, ax, ay = data
            tw, th = w * s, h * s
            if tw * th > 2.5 * W * H and not el["tile"][0] and not el["tile"][1]:
                x0, y0 = X(lw / 2 + el["start"][0]) - ax * s, Y(el["start"][1]) - ay * s
                vx0, vy0 = max(x0, 0), max(y0, 0)
                vx1, vy1 = min(x0 + tw, W), min(y0 + th, H)
                if vx1 - vx0 < 1 or vy1 - vy0 < 1:
                    continue
                crop = ((vx0 - x0) / s, (vy0 - y0) / s, (vx1 - x0) / s, (vy1 - y0) / s)
                vw, vh = int(vx1 - vx0), int(vy1 - vy0)
                pk = (key, "crop", vw, vh) + tuple(round(c, 1) for c in crop)
                ph = self._photo_cache.get(pk)
                if ph is None:
                    try:
                        ph = rgba_photo(w, h, rgba, vw, vh, crop=crop)
                    except tk.TclError:
                        continue
                    self._photo_cache[pk] = ph
                cv.create_image(vx0, vy0, image=ph, anchor="nw")
                continue
            res = self._motif_photo(el["spr"][0], el["spr"][1], s, s)
            if not res:
                continue
            ph, axo, ayo, tw, th = res
            x0 = X(lw / 2 + el["start"][0]) - axo
            y0 = Y(el["start"][1]) - ayo
            xs, ys = [x0], [y0]
            if el["tile"][0] and tw > 4:
                left, right = X(0), X(lw)
                xs = [x0 + k * tw for k in range(-int((x0 - left) // tw) - 1, int((right - x0) // tw) + 2)]
            if el["tile"][1] and th > 4:
                top, bot = Y(0), Y(lh)
                ys = [y0 + k * th for k in range(-int((y0 - top) // th) - 1, int((bot - y0) // th) + 2)]
            for xx in xs[:64]:
                for yy in ys[:64]:
                    cv.create_image(xx, yy, image=ph, anchor="nw")

    def _draw_lock(self, cv, x1, y0, size):
        sz = max(6, min(14, size))
        x, y = x1 - sz - 2, y0 + 2
        cv.create_arc(x + sz * .2, y, x + sz * .8, y + sz * .7, start=0, extent=180, style="arc",
                      outline=C["accent"], width=2)
        cv.create_rectangle(x, y + sz * .4, x + sz, y + sz, fill=C["accent"], outline="")

    def draw_preview(self, roster=False):
        self._preview_job = None
        cv = self.pcanvas
        if len(self._photo_cache) > 3000:
            self._photo_cache.clear()
        cv.delete("all")
        self._cell_hits = []
        W, H = cv.winfo_width(), cv.winfo_height()
        if W < 60 or H < 60:
            return
        if not self.select:
            cv.create_text(W / 2, H / 2, text="Open your game folder to see the select screen here",
                           fill=C["muted"], font=(UI_FONT, 12))
            self.cap_label.configure(text="")
            return
        if roster:
            self.rebuild_roster()
        L = self.current_layout()
        lw, lh = L["localcoord"]
        fit = min((W - 20) / lw, (H - 20) / lh)
        s = fit * self._pv_zoom
        ox = (W - lw * s) / 2 + self._pv_pan[0]
        oy = (H - lh * s) / 2 + self._pv_pan[1]
        self._pv_geom = (fit, ox, oy, s, W, H, lw, lh)

        def X(x):
            return ox + x * s

        def Y(y):
            return oy + y * s
        art = self.v_art.get() and bool(self._fixed.get("motif_sff"))
        cv.create_rectangle(X(0), Y(0), X(lw), Y(lh), fill=self._fixed.get("bgclear") if art else "#10141d",
                            outline="#3d4761")
        if art:
            self._draw_bg_layer(cv, 0, X, Y, s, lw, lh)
        else:
            for frac in (0.25, 0.5, 0.75):
                cv.create_line(X(lw * frac), Y(0), X(lw * frac), Y(lh), fill="#161c28")
                cv.create_line(X(0), Y(lh * frac), X(lw), Y(lh * frac), fill="#161c28")
        cells = compute_cells(L)
        slots = self.grid_slots()
        locks = self.locked_cells()
        cw, ch = L["cell"]
        cpx = cw * s
        sel_ids = {id(t) for t in self.selected_top_slots()}
        show_p, show_n, show_h = self.v_show_p.get(), self.v_names.get(), self.v_hidden.get()
        fsize = int(max(6, min(10, cpx / 6)))
        cell_bg = self._fixed.get("cell_bg")
        rnd_spr = self._fixed.get("cell_random")
        tr_bg0 = self._fixed.get("tr_bg") or {"scale": (1.0, 1.0), "facing": 1}
        tr_rnd0 = self._fixed.get("tr_random") or {"scale": (1.0, 1.0), "facing": 1}
        tr_p0 = dict(self._fixed.get("tr_portrait") or {"facing": 1})
        tr_p0["scale"] = tuple(L["pscale"])
        n_sprites = max(1, len(cells) * (2 if art else 1))
        self._warp_limit = max(900, min(12000, 300000 // n_sprites))
        for i, (r, c, x, y) in enumerate(cells):
            slot = slots[i] if i < len(slots) else None
            kind, label, ci, count, hidden = self._slot_visual(slot)
            hidden = hidden.strip() if hidden else ""
            if hidden == "0":
                hidden = ""
            ov = cell_override(L, c, r)
            tr_bg = cell_transform(tr_bg0, ov, L)
            tr_rnd = cell_transform(tr_rnd0, ov, L)
            tr_p = cell_transform(tr_p0, ov, L)
            # the cell box: cell.size, enlarged/shrunk like the cell background by any per-cell scale override
            bsx = tr_bg["scale"][0] / tr_bg0["scale"][0] if tr_bg0["scale"][0] else 1.0
            bsy = tr_bg["scale"][1] / tr_bg0["scale"][1] if tr_bg0["scale"][1] else 1.0
            box_t = dict(tr_bg, scale=(bsx, bsy))
            quad = self._quad(x, y, cw, ch, box_t, lw, lh, X, Y)
            xs_, ys_ = [q[0] for q in quad], [q[1] for q in quad]
            x0, y0, x1, y1 = min(xs_), min(ys_), max(xs_), max(ys_)
            bpx, bpy = x1 - x0, y1 - y0
            flat = [v for q in quad for v in q]
            if ov and ov.get("skip"):
                cv.create_polygon(*flat, fill="", outline="#3a2a2a", dash=(1, 2))
                self._cell_hits.append((x0, y0, x1, y1, i))
                continue
            drew_bg = False
            if art and cell_bg and (slot is not None or L["showempty"]) and hidden not in ("1", "2"):
                key, data = self._motif_data(*cell_bg)
                if data:
                    drew_bg = self._draw_sprite(cv, key, data, x, y, tr_bg, s, X, Y, lw, lh)
            fill, outline, dash = {
                "char": ("#273047", "#56627d", None), "group": ("#2b2747", C["purple"], None),
                "random": ("#3a2f18", C["accent"], None), "missing": ("#3b1d1d", C["danger"], None),
                "blank": ("#141925" if L["showempty"] else "", "#3a4257", (2, 2)),
                "none": ("#141925" if L["showempty"] else "", "#262c3b", (1, 3)),
            }[kind]
            if drew_bg:
                fill = ""
                outline = {"group": C["purple"], "missing": C["danger"]}.get(kind, "")
            if outline or fill:
                cv.create_polygon(*flat, fill=fill, outline=outline, dash=dash)
            img = None
            draw_portrait = show_p and ci and (hidden in ("", "3") or show_h)
            if hidden == "3" and not show_h:
                kind, draw_portrait = "random", False
            if draw_portrait:
                if self.v_fit_p.get():
                    img = self._portrait_image(ci, L, s, bpx, bpy)
                    if img:
                        cv.create_image((x0 + x1) / 2, (y0 + y1) / 2, image=img[0])
                else:
                    key, data = self._portrait_data(ci, L)
                    if data:
                        lcw = ci.localcoord_w() or 320.0
                        res_fix = (_num(ci.info.get("portraitscale"), 0) or 1.0) * lw / lcw
                        tp = dict(tr_p, scale=(tr_p["scale"][0] * res_fix, tr_p["scale"][1] * res_fix))
                        img = self._draw_sprite(cv, key, data, x + L["pofs"][0], y + L["pofs"][1], tp, s, X, Y,
                                                lw, lh)
            if kind == "random":
                drew = False
                if art and rnd_spr:
                    key, data = self._motif_data(*rnd_spr)
                    if data:
                        drew = self._draw_sprite(cv, key, data, x + L["pofs"][0], y + L["pofs"][1], tr_rnd, s,
                                                 X, Y, lw, lh)
                if not drew:
                    cv.create_text((x0 + x1) / 2, (y0 + y1) / 2, text="?", fill=C["accent"],
                                   font=(UI_FONT, int(max(7, min(28, bpy * 0.6))), "bold"))
            elif label and ((show_n and bpx >= 40) or not img) and bpx >= 14 and (hidden in ("", "3") or show_h):
                maxc = max(2, int(bpx / (fsize * 0.62)))
                txt = label if len(label) <= maxc else label[:maxc - 1] + "…"
                if img:
                    cv.create_rectangle(x0, y1 - fsize - 5, x1, y1, fill="#000000", outline="", stipple="gray50")
                    cv.create_text((x0 + x1) / 2, y1 - (fsize + 4) / 2, text=txt, fill="#ffffff",
                                   font=(UI_FONT, fsize))
                else:
                    cv.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=txt, width=max(10, bpx - 2),
                                   fill=C["danger"] if kind == "missing" else "#dfe4ee", font=(UI_FONT, fsize))
            if hidden and show_h:
                cv.create_polygon(*flat, fill="#000000", outline="#8a8f9c", stipple="gray50", dash=(2, 2))
                cv.create_text(x0 + 2, y0 + 1, text=f"H{hidden}", anchor="nw", fill="#d0d4dc",
                               font=(UI_FONT, max(7, fsize - 1), "bold"))
            if kind == "group":
                cv.create_text(x1 - 2, y1 - 1, text=f"×{count}", anchor="se", fill=C["purple"],
                               font=(UI_FONT, max(7, fsize), "bold"))
            if i in locks:
                self._draw_lock(cv, x1, y0, int(bpx / 3))
            if slot is not None and id(slot) in sel_ids:
                cv.create_polygon(*flat, fill="", outline=C["accent"], width=2)
            self._cell_hits.append((x0, y0, x1, y1, i))
        for (c, r) in L["skip"]:
            if r < L["rows"] and c < L["cols"]:
                ov = cell_override(L, c, r)
                sp = cell_spacing(L, ov)
                off = ov.get("offset", (0.0, 0.0)) if ov else (0.0, 0.0)
                x = L["pos"][0] + c * (cw + sp[0]) + off[0]
                y = L["pos"][1] + r * (ch + sp[1]) + off[1]
                tb = cell_transform(tr_bg0, ov, L)
                tb = dict(tb, scale=(tb["scale"][0] / (tr_bg0["scale"][0] or 1), tb["scale"][1] / (tr_bg0["scale"][1] or 1)))
                q = self._quad(x, y, cw, ch, tb, lw, lh, X, Y)
                cv.create_polygon(*[v for p_ in q for v in p_], fill="", outline="#3a2a2a", dash=(1, 2))
                cv.create_line(q[0][0], q[0][1], q[2][0], q[2][1], fill="#3a2a2a")
        if art:
            self._draw_bg_layer(cv, 1, X, Y, s, lw, lh)
        warn = []
        if cells:
            gb = grid_bounds(L, tr_bg0) or (0, 0, 0, 0)
            bx0, by0, bx1, by1 = gb
            if bx0 < -0.5 or by0 < -0.5 or bx1 > lw + 0.5 or by1 > lh + 0.5:
                cv.create_rectangle(X(bx0), Y(by0), X(bx1), Y(by1), outline=C["warn"], dash=(4, 3))
                warn.append("part of the grid is off-screen")
        if self.v_guides.get():
            for label, (gx, gy) in L["guides"].items():
                px, py = X(gx), Y(gy)
                col = "#6f8cff" if "portrait" in label else "#5cc9c9"
                cv.create_oval(px - 4, py - 4, px + 4, py + 4, outline=col, width=2)
                cv.create_line(px - 9, py, px + 9, py, fill=col)
                cv.create_line(px, py - 9, px, py + 9, fill=col)
                anchor = "nw" if gx < lw / 2 else "ne"
                cv.create_text(px + (6 if anchor == "nw" else -6), py + 6, text=label, anchor=anchor, fill=col,
                               font=(UI_FONT, 8))
        cv.create_text(X(lw) - 4, Y(lh) - 3, text=f"{int(lw)}×{int(lh)}", anchor="se", fill="#3d4761",
                       font=(UI_FONT, 8))
        self._rz_box = None
        if self.v_resize.get() and cells:
            gb = grid_bounds(L, tr_bg0)
            if gb:
                rx0, ry0, rx1, ry1 = X(gb[0]), Y(gb[1]), X(gb[2]), Y(gb[3])
                self._rz_box = (rx0, ry0, rx1, ry1)
                cv.create_rectangle(rx0, ry0, rx1, ry1, outline=C["accent"], width=2, dash=(6, 3))
                for hx, hy in self._rz_handles().values():
                    cv.create_rectangle(hx - 5, hy - 5, hx + 5, hy + 5, fill=C["accent"], outline="#000000")
                cv.create_text(rx0, ry0 - 4, anchor="sw", fill=C["accent"], font=(UI_FONT, 9, "bold"),
                               text=f"{fnum(gb[2] - gb[0], 1)} × {fnum(gb[3] - gb[1], 1)}   at {fnum(gb[0], 1)}, "
                                    f"{fnum(gb[1], 1)}")
        n_slots, n_cells = len(slots), len(cells)
        over = n_slots - n_cells
        nexc = len(self.select.slots()) - n_slots
        txt = f"Grid {L['rows']} × {L['cols']} = {n_cells} cells   •   {n_slots} slots on the grid" + (
            f" (+{nexc} excluded)" if nexc else "") + "   •   "
        if over > 0:
            txt += f"✖ {over} slot(s) won't appear on the select screen — add rows/columns or use Auto-Fit"
            col = C["danger"]
        else:
            txt += f"✔ everything fits ({-over} free cell{'s' if -over != 1 else ''})"
            col = C["ok"]
        n_ovr = len(L.get("overrides") or {})
        if n_ovr:
            txt += f"   •   {n_ovr} per-cell override group{'s' if n_ovr != 1 else ''} (cell.X-Y.*) applied"
        if warn:
            txt += "   •   ⚠ " + "; ".join(warn)
            col = C["warn"] if over <= 0 else col
        self.cap_label.configure(text=txt, fg=col)

    # preview mouse ------------------------------------------------------
    def _pv_hit(self, x, y):
        for x0, y0, x1, y1, i in self._cell_hits:
            if x0 <= x <= x1 and y0 <= y <= y1:
                return i
        return None

    def _select_slot_index(self, i):
        if i is not None and i < len(self._grid_iids):
            iid = self._grid_iids[i]
            self.roster_tree.selection_set(iid)
            self.roster_tree.see(iid)

    RZ_CURSORS = {"nw": "top_left_corner", "se": "bottom_right_corner", "ne": "top_right_corner",
                  "sw": "bottom_left_corner", "n": "sb_v_double_arrow", "s": "sb_v_double_arrow",
                  "e": "sb_h_double_arrow", "w": "sb_h_double_arrow", "move": "fleur"}

    def _toggle_resize(self):
        if self.v_resize.get():
            self.status_var.set("Move / Resize: drag the box to move the grid, a corner to resize it, an edge to "
                                "stretch it (Shift + corner stretches freely). Arrow keys nudge it.")
        self.schedule_preview(10)

    def _rz_handles(self):
        x0, y0, x1, y1 = self._rz_box
        xm, ym = (x0 + x1) / 2, (y0 + y1) / 2
        return {"nw": (x0, y0), "n": (xm, y0), "ne": (x1, y0), "e": (x1, ym), "se": (x1, y1), "s": (xm, y1),
                "sw": (x0, y1), "w": (x0, ym)}

    def _rz_hit(self, x, y):
        if not self.v_resize.get() or not getattr(self, "_rz_box", None):
            return None
        for k, (hx, hy) in self._rz_handles().items():
            if abs(x - hx) <= 8 and abs(y - hy) <= 8:
                return k
        x0, y0, x1, y1 = self._rz_box
        return "move" if x0 <= x <= x1 and y0 <= y <= y1 else None

    def _tr_bg0(self, st=None):
        tr = dict(self._fixed.get("tr_bg") or {"scale": (1.0, 1.0), "facing": 1})
        if st and "cell.bg" in st["scales"]:
            tr["scale"] = tuple(st["scales"]["cell.bg"])
        return tr

    def _layout_for_state(self, st):
        L = dict(self.current_layout())
        v = st["lv"]
        L.update(pos=(v["pos_x"], v["pos_y"]), cell=(max(1.0, v["cell_w"]), max(1.0, v["cell_h"])),
                 spacing=(v["sp_x"], v["sp_y"]), pofs=(v["po_x"], v["po_y"]), pscale=(v["ps_x"], v["ps_y"]),
                 overrides=st["ovr"])
        return L

    def _rz_apply(self, op, kx, ky, dx=0.0, dy=0.0):
        st, h = op["st"], op["h"]
        x0, y0, x1, y1 = op["box"]
        ax = x1 if "w" in h else x0
        ay = y1 if "n" in h else y0
        new = scale_grid_state(st, kx, ky, ax, ay)
        new["lv"]["pos_x"] += dx
        new["lv"]["pos_y"] += dy
        # the engines read cell.size as whole numbers (MUGEN reads every grid number that way)
        whole = ("cell_w", "cell_h") if self.game and self.game.is_ikemen else (
            "cell_w", "cell_h", "pos_x", "pos_y", "sp_x", "sp_y", "po_x", "po_y")
        for k in whole:
            new["lv"][k] = float(round(new["lv"][k]))
        new["lv"]["cell_w"], new["lv"]["cell_h"] = max(1.0, new["lv"]["cell_w"]), max(1.0, new["lv"]["cell_h"])
        if h != "move":
            # keep the side opposite the handle where it was (perspective makes plain scaling drift a little)
            def bounds():
                return grid_bounds(self._layout_for_state(new), self._tr_bg0(new)) or (0, 0, 0, 0)

            def mx():
                b = bounds()
                return b[2] if "w" in h else b[0] if "e" in h else (b[0] + b[2]) / 2

            def my():
                b = bounds()
                return b[3] if "n" in h else b[1]

            def sx(d):
                new["lv"]["pos_x"] += d

            def sy(d):
                new["lv"]["pos_y"] += d
            settle_1d(mx, sx, x1 if "w" in h else x0 if "e" in h else (x0 + x1) / 2)
            settle_1d(my, sy, y1 if "n" in h else y0)
        self._set_grid_state(new)
        self.schedule_preview(15, roster=True)

    def _rz_nudge(self, dx, dy, e=None):
        if not self.v_resize.get() or not self.select:
            return None
        self.push_grid_undo()
        st = self._grid_state()
        st["lv"]["pos_x"] += dx
        st["lv"]["pos_y"] += dy
        self._set_grid_state(st)
        self.schedule_preview(15, roster=True)
        return "break"

    def _pv_press(self, e):
        self.pcanvas.focus_set()
        self._rz_op = None
        h = self._rz_hit(e.x, e.y)
        if h:
            self.push_grid_undo()
            st = self._grid_state()
            box = grid_bounds(self._layout_for_state(st), self._tr_bg0(st))
            if box:
                self._rz_op = {"h": h, "st": st, "geom": self._pv_geom, "start": (e.x, e.y), "box": box}
                self._pv_drag, self._pv_panning, self._pv_moved = None, None, False
                self.pcanvas.configure(cursor=self.RZ_CURSORS[h])
                return
        self._pv_drag = self._pv_hit(e.x, e.y)
        self._pv_start = (e.x, e.y)
        self._pv_moved = False
        self._pv_panning = None
        if self._pv_drag is not None and self._pv_drag < len(self._grid_iids):
            self._select_slot_index(self._pv_drag)
        elif self._pv_drag is None:
            self._pv_panning = (e.x, e.y, list(self._pv_pan))
            self.pcanvas.configure(cursor="fleur")

    def _pv_motion(self, e):
        op = getattr(self, "_rz_op", None)
        if op:
            s = op["geom"][3]
            dx, dy = (e.x - op["start"][0]) / s, (e.y - op["start"][1]) / s
            shift = bool(getattr(e, "state", 0) & 0x0001)
            h = op["h"]
            if h == "move":
                if shift:
                    dx, dy = (dx, 0.0) if abs(dx) >= abs(dy) else (0.0, dy)
                self._rz_apply(op, 1.0, 1.0, dx, dy)
                return
            x0, y0, x1, y1 = op["box"]
            ax = x1 if "w" in h else x0
            ay = y1 if "n" in h else y0
            cx = x0 if "w" in h else x1
            cy = y0 if "n" in h else y1
            w0, h0 = (cx - ax) or 1.0, (cy - ay) or 1.0
            nx, ny = cx + dx, cy + dy
            if h in ("e", "w"):
                kx, ky = (nx - ax) / w0, 1.0
            elif h in ("n", "s"):
                kx, ky = 1.0, (ny - ay) / h0
            elif shift:
                kx, ky = (nx - ax) / w0, (ny - ay) / h0
            else:
                kx = ky = ((nx - ax) * w0 + (ny - ay) * h0) / (w0 * w0 + h0 * h0)
            kx, ky = max(0.05, min(20.0, kx)), max(0.05, min(20.0, ky))
            op["k"] = (kx, ky)
            self._rz_apply(op, kx, ky)
            return
        if self._pv_panning:
            x, y, pan = self._pv_panning
            self._pv_pan = [pan[0] + e.x - x, pan[1] + e.y - y]
            self.schedule_preview(10)
            return
        if self._pv_drag is None or self._pv_drag >= len(self._grid_iids):
            return
        if abs(e.x - self._pv_start[0]) + abs(e.y - self._pv_start[1]) > 6:
            self._pv_moved = True
            self.pcanvas.delete("ghost")
            self.pcanvas.create_rectangle(e.x - 14, e.y - 14, e.x + 14, e.y + 14, outline=C["accent"], width=2,
                                          dash=(3, 2), tags="ghost")
            self.pcanvas.configure(cursor="fleur")

    def _pv_pan_start(self, e):
        self._pv_panning = (e.x, e.y, list(self._pv_pan))
        self.pcanvas.configure(cursor="fleur")

    def _pv_pan_end(self, e=None):
        self._pv_panning = None
        self.pcanvas.configure(cursor="")

    def _pv_wheel(self, e, direction=None):
        if direction is None:
            direction = 1 if getattr(e, "delta", 0) > 0 else -1
        self.pv_zoom_step(direction, e.x, e.y)
        return "break"

    def pv_zoom_to(self, z, cx=None, cy=None):
        z = max(ZOOM_STEPS[0], min(ZOOM_STEPS[-1], z))
        g = getattr(self, "_pv_geom", None)
        if g:
            fit, ox, oy, s, W, H, lw, lh = g
            if cx is None:
                cx, cy = W / 2, H / 2
            wx, wy = (cx - ox) / s, (cy - oy) / s
            s2 = fit * z
            self._pv_pan = [cx - wx * s2 - (W - lw * s2) / 2, cy - wy * s2 - (H - lh * s2) / 2]
        self._pv_zoom = z
        self.zoom_var.set(f"{round(z * 100)}%")
        self.schedule_preview(10)

    def pv_zoom_step(self, direction, cx=None, cy=None):
        z = self._pv_zoom
        if direction > 0:
            nz = next((v for v in ZOOM_STEPS if v > z + 1e-6), ZOOM_STEPS[-1])
        else:
            nz = next((v for v in reversed(ZOOM_STEPS) if v < z - 1e-6), ZOOM_STEPS[0])
        self.pv_zoom_to(nz, cx, cy)

    def pv_zoom_fit(self):
        self._pv_pan = [0.0, 0.0]
        self._pv_zoom = 1.0
        self.zoom_var.set("100%")
        self.schedule_preview(10)

    def pv_zoom_grid(self):
        g = getattr(self, "_pv_geom", None)
        if not g or not self.select:
            return
        fit, ox, oy, s, W, H, lw, lh = g
        L = self.current_layout()
        cells = compute_cells(L)[:max(1, len(self.grid_slots()))] or compute_cells(L)
        if not cells:
            return
        bx0 = min(c[2] for c in cells)
        by0 = min(c[3] for c in cells)
        bx1 = max(c[2] for c in cells) + L["cell"][0]
        by1 = max(c[3] for c in cells) + L["cell"][1]
        hits = [h for h in getattr(self, "_cell_hits", []) if h[4] < len(cells)]
        if hits and L.get("overrides"):
            # cells can be scaled / tilted / projected per cell: frame what is actually drawn
            _f, gx, gy, gs = g[0], g[1], g[2], g[3]
            bx0 = min(bx0, min((h[0] - gx) / gs for h in hits))
            by0 = min(by0, min((h[1] - gy) / gs for h in hits))
            bx1 = max(bx1, max((h[2] - gx) / gs for h in hits))
            by1 = max(by1, max((h[3] - gy) / gs for h in hits))
        z = min((W - 60) / max(1.0, (bx1 - bx0) * fit), (H - 60) / max(1.0, (by1 - by0) * fit))
        z = max(ZOOM_STEPS[0], min(ZOOM_STEPS[-1], z))
        s2 = fit * z
        cxw, cyw = (bx0 + bx1) / 2, (by0 + by1) / 2
        self._pv_pan = [W / 2 - cxw * s2 - (W - lw * s2) / 2, H / 2 - cyw * s2 - (H - lh * s2) / 2]
        self._pv_zoom = z
        self.zoom_var.set(f"{round(z * 100)}%")
        self.schedule_preview(10)

    def _pv_hover(self, e):
        if self.v_resize.get() and not getattr(self, "_rz_op", None):
            h = self._rz_hit(e.x, e.y)
            self.pcanvas.configure(cursor=self.RZ_CURSORS.get(h, "") if h else "")
            if h:
                return
        i = self._pv_hit(e.x, e.y)
        if i == getattr(self, "_pv_last_hover", None):
            return
        self._pv_last_hover = i
        if i is None:
            return
        L = self.current_layout()
        cells = compute_cells(L)
        r, c = (cells[i][0], cells[i][1]) if i < len(cells) else (0, 0)
        slots = self.grid_slots()
        info = f"Cell {c},{r}  (#{i + 1})"
        if i in self.locked_cells():
            info += "  🔒 locked"
        if i < len(slots):
            sl = slots[i]
            if isinstance(sl, Group):
                info += "  —  shared: " + ", ".join(self.entry_name(x) for x in sl.entries())
            else:
                info += f"  —  {self.entry_name(sl)}"
                if sl.kind(self.blank_words()) == "char":
                    info += f"   [{sl.token}]" + (f"   stage: {sl.stage}" if sl.stage else "") + (
                        f"   {sl.params_text()}" if sl.params else "")
        else:
            info += "  —  unused cell"
        self.status_var.set(info)

    def _pv_release(self, e):
        self.pcanvas.delete("ghost")
        self.pcanvas.configure(cursor="")
        op = getattr(self, "_rz_op", None)
        if op:
            self._rz_op = None
            if op["h"] == "move":
                v = self._grid_state()["lv"]
                self.log(f"Moved the grid to {fnum(v['pos_x'], 2)}, {fnum(v['pos_y'], 2)} (not saved yet)")
            elif "k" in op:
                kx, ky = op["k"]
                size = f"{round(kx * 100)}%" if abs(kx - ky) < 1e-6 else f"{round(kx * 100)}% × {round(ky * 100)}%"
                self.log(f"Resized the grid to {size} (not saved yet) — Save to system.def when it looks right")
            self._refresh_rc_dialog()
            return
        if self._pv_panning:
            self._pv_panning = None
            self._pv_drag = None
            return
        src, self._pv_drag = self._pv_drag, None
        if not getattr(self, "_pv_moved", False) or src is None:
            return
        dst = self._pv_hit(e.x, e.y)
        slots = self.grid_slots()
        if dst is None or dst == src or src >= len(slots):
            return
        locks = self.locked_cells()
        if src in locks or dst in locks:
            self.status_var.set("Can't move into or out of a locked cell (right-click → Lock / Unlock Cell)")
            return
        a = slots[src]
        self.push_undo()
        if dst < len(slots):
            self.select.swap(a, slots[dst])
        else:
            blank = Entry(token=self.blank_token(), indent=a.indent if isinstance(a, Entry) else "")
            self.select.replace(a, blank)
            while len(self.grid_slots()) < dst:
                self.select.append(Entry(token=self.blank_token()))
            self.select.append(a)
        self.commit_roster(select_objs=[a])
        self.log("Moved a slot in the preview (not saved yet)")

    def _pv_menu(self, e):
        i = self._pv_hit(e.x, e.y)
        if i is None:
            return
        if i < len(self._grid_iids):
            self._select_slot_index(i)
            self._slot_menu(e)
        else:
            m = dark_menu(self)
            m.add_command(label="Fill up to here with empty slots", command=lambda: self._fill_blanks_to(i))
            m.add_command(label="Lock / Unlock this cell", command=lambda: self.roster_toggle_lock([i]))
            m.tk_popup(e.x_root, e.y_root)

    def _fill_blanks_to(self, i):
        if not self.select:
            return
        self.push_undo()
        while len(self.grid_slots()) <= i:
            self.select.append(Entry(token=self.blank_token()))
        self.commit_roster()
# ============================================================================
# Main window
# ============================================================================
LAYOUT_SPECS = [
    ("rows", "Rows", 1, 1, 400, 1), ("cols", "Columns", 1, 1, 400, 1),
    ("pos_x", "Grid X", 0, -9999, 9999, 1), ("pos_y", "Grid Y", 0, -9999, 9999, 1),
    ("cell_w", "Cell width", 27, 1, 2000, 1), ("cell_h", "Cell height", 27, 1, 2000, 1),
    ("sp_x", "Spacing X", 2, -500, 2000, 1), ("sp_y", "Spacing Y", 2, -500, 2000, 1),
    ("po_x", "Portrait X", 0, -2000, 2000, 1), ("po_y", "Portrait Y", 0, -2000, 2000, 1),
    ("ps_x", "Portrait scale X", 1, 0.01, 100, 0.05), ("ps_y", "Portrait scale Y", 1, 0.01, 100, 0.05),
]
GUIDE_KEYS = [("p1.face.offset", "P1 portrait"), ("p2.face.offset", "P2 portrait"),
              ("p1.name.offset", "P1 name"), ("p2.name.offset", "P2 name"), ("title.offset", "Title")]


class App(VSelectFeatures, tk.Tk):
    def __init__(self, files=None):
        super().__init__()
        self.title(APP_NAME)
        # fit the window to the screen (laptops at 1366x768 can't show 1500x940)
        try:
            sw, sh = int(self.winfo_screenwidth()), int(self.winfo_screenheight())
        except (TypeError, ValueError, tk.TclError):
            sw, sh = 1920, 1080
        w, h = min(1500, sw - 40), min(940, sh - 90)
        self.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h - 40) // 2)}")
        self.minsize(min(1150, w), min(720, h))
        self._small_screen = sh < 900
        self.configure(bg=C["bg"])
        self.settings = Settings.load()
        setup_style(self)
        self.game = None
        self.select = None
        self.sysdef = None
        self.chars, self.stages = [], []
        self.char_by_key, self.stage_by_key = {}, {}
        self.select_dirty = False
        self.layout_dirty = False
        self.undo_stack, self.redo_stack = [], []
        self.portraits = PortraitLoader()
        self._photo_cache = {}
        self._detail_photo = None
        self._detail_ci = None
        self._preview_job = None
        self._cell_hits = []
        self._slot_iids = []
        self._grid_iids = []
        self._pin = None
        self._order_objs = {}
        self._pv_zoom = 1.0
        self._rc_dialog = None
        self._rz_op = None
        self._rz_box = None
        self._grid_undo = []
        self._pv_pan = [0.0, 0.0]
        self._pv_panning = None
        self._ui_queue = queue.Queue()
        self._update_running = False
        self._pv_geom = None
        self._pv_last_hover = None
        self._pv_moved = False
        self._pv_start = (0, 0)
        self._tree_objs = {}
        self._fixed = {"localcoord": (320.0, 240.0), "skip": set(), "offsets": {}, "portrait_spr": (9000, 0),
                       "guides": {}}
        self._layout_loading = False
        self._pv_drag = None
        self._drag_iid = None
        self._dragging = False
        self.slot_style = "classic"
        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self._bind_keys()
        self.after(150, self._poll)
        last = self.settings.get("last_game")
        if last and Path(last).is_dir():
            self.after(60, lambda: self.open_game(last, ask=False))
        else:
            self.after(300, self._welcome)
        if files:
            self.after(700, lambda: self._run_install([Path(f) for f in files]))
        self.after(3000, self._auto_update_check)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        top = ttk.Frame(self, padding=(14, 10, 14, 2))
        top.pack(fill="x")
        ttk.Label(top, text="Roster Manager", style="Title.TLabel").pack(side="left")
        ttk.Label(top, text="  for Ikemen GO & MUGEN", style="Muted.TLabel").pack(side="left", pady=(6, 0))
        ttk.Button(top, text="Settings", command=self.open_settings).pack(side="right", padx=3)
        ttk.Button(top, text="Paths…", command=self.open_paths).pack(side="right", padx=3)
        ttk.Button(top, text="Open Game Folder…", command=self.choose_game).pack(side="right", padx=3)
        self.save_btn = ttk.Button(top, text="Save Changes", style="Accent.TButton", command=self.save_all,
                                   state="disabled")
        self.save_btn.pack(side="right", padx=(3, 12))
        info = ttk.Frame(self, padding=(14, 0, 14, 6))
        info.pack(fill="x")
        self.game_var = tk.StringVar(value="No game folder yet — click “Open Game Folder…” and choose the folder "
                                           "that has chars/, stages/ and data/ in it.")
        ttk.Label(info, textvariable=self.game_var, style="Muted.TLabel").pack(side="left")

        outer = ttk.PanedWindow(self, orient="vertical")
        outer.pack(fill="both", expand=True, padx=8)
        self.nb = ttk.Notebook(outer)
        self.tab_chars = ttk.Frame(self.nb, padding=10)
        self.tab_stages = ttk.Frame(self.nb, padding=10)
        self.tab_select = ttk.Frame(self.nb, padding=10)
        self.nb.add(self.tab_chars, text="  Characters  ")
        self.nb.add(self.tab_stages, text="  Stages  ")
        self.nb.add(self.tab_select, text="  Select Screen  ")
        self.tab_addons = ttk.Frame(self.nb, padding=10)
        self.tab_order = ttk.Frame(self.nb, padding=10)
        self.nb.add(self.tab_order, text="  Arcade Order  ")
        outer.add(self.nb, weight=5)
        self.nb.bind("<<NotebookTabChanged>>", lambda e: self.schedule_preview(30))
        logf = ttk.Frame(outer)
        outer.add(logf, weight=1)
        self.log_text = tk.Text(logf, height=3 if self._small_screen else 5, bg=C["panel"], fg=C["muted"], relief="flat", wrap="word",
                                font=(MONO_FONT, 9), state="disabled", bd=0, padx=8, pady=6,
                                highlightthickness=0)
        ls = ttk.Scrollbar(logf, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=ls.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        ls.pack(side="right", fill="y")
        for tag, col in (("err", C["danger"]), ("ok", C["ok"]), ("warn", C["warn"])):
            self.log_text.tag_configure(tag, foreground=col)
        status = ttk.Frame(self, padding=(14, 3))
        status.pack(fill="x")
        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(status, textvariable=self.status_var, style="Muted.TLabel").pack(side="left")
        self.dirty_var = tk.StringVar(value="")
        tk.Label(status, textvariable=self.dirty_var, bg=C["bg"], fg=C["warn"],
                 font=(UI_FONT, 9, "bold")).pack(side="right")
        self._build_chars_tab()
        self._build_stages_tab()
        self._build_select_tab()
        self._build_order_tab()
        self.nb.add(self.tab_addons, text="  Screenpacks & Lifebars  ")
        self._build_addons_tab()
        self._build_menu()

    def _toolbar(self, parent, buttons):
        bar = ttk.Frame(parent)
        bar.pack(fill="x", pady=(0, 8))
        for b in buttons:
            if b is None:
                ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=8)
                continue
            text, cmd = b[0], b[1]
            style = b[2] if len(b) > 2 else "TButton"
            ttk.Button(bar, text=text, command=cmd, style=style).pack(side="left", padx=(0, 5))
        return bar

    def _build_chars_tab(self):
        f = self.tab_chars
        bar = self._toolbar(f, [
            ("Install Archive(s)…", self.install_archives, "Accent.TButton"),
            ("Install from Folder…", self.install_folder), None,
            ("Add to Select Screen", self.chars_add_to_roster),
            ("Remove from Select Screen", self.chars_remove_from_roster), None,
            ("Delete Character…", self.chars_delete, "Danger.TButton"), None,
            ("Open Folder", self.chars_open_folder), ("Refresh", self.refresh_all)])
        self.char_filter = tk.StringVar()
        e = ttk.Entry(bar, textvariable=self.char_filter, width=24)
        e.pack(side="right")
        ttk.Label(bar, text="Search").pack(side="right", padx=6)
        self.char_filter.trace_add("write", lambda *a: self.fill_char_tree())
        pane = ttk.PanedWindow(f, orient="horizontal")
        pane.pack(fill="both", expand=True)
        left = ttk.Frame(pane)
        pane.add(left, weight=3)
        frame, self.char_tree = make_tree(left, ("name", "folder", "author", "slots"),
                                          ("Name", "Folder (chars/…)", "Author", "On select screen"),
                                          (220, 230, 150, 160))
        frame.pack(fill="both", expand=True)
        self.char_tree.tag_configure("unused", foreground=C["muted"])
        self.char_tree.bind("<<TreeviewSelect>>", lambda e: self.on_char_select())
        self.char_tree.bind("<Double-1>", lambda e: self.chars_open_folder())
        self.char_tree.bind("<Delete>", lambda e: self.chars_delete())
        for seq in ("<Control-a>", "<Control-A>"):
            self.char_tree.bind(seq, lambda e: self._tree_select_all(self.char_tree))
        self.char_tree.bind("<Button-3>", self._char_menu)
        self.char_count = ttk.Label(left, text="", style="Muted.TLabel")
        self.char_count.pack(anchor="w", pady=(6, 0))
        right = ttk.Frame(pane, style="Card.TFrame", padding=12)
        pane.add(right, weight=1)
        self.detail_canvas = tk.Canvas(right, width=250, height=250, bg=C["canvas"], highlightthickness=0)
        self.detail_canvas.pack(pady=(0, 10))
        self.detail_text = tk.Text(right, bg=C["panel"], fg=C["fg"], relief="flat", wrap="word", height=14,
                                   font=(UI_FONT, 10), bd=0, highlightthickness=0, width=34)
        self.detail_text.pack(fill="both", expand=True)
        self.detail_text.tag_configure("k", foreground=C["muted"])
        self.detail_text.tag_configure("h", foreground=C["accent"], font=(UI_FONT, 12, "bold"))
        self.detail_text.configure(state="disabled")

    def _build_stages_tab(self):
        f = self.tab_stages
        bar = self._toolbar(f, [
            ("Install Archive(s)…", self.install_archives, "Accent.TButton"),
            ("Install from Folder…", self.install_folder), None,
            ("Add to Stage Select", self.stages_add), ("Remove from Stage Select", self.stages_remove), None,
            ("Stage Properties…", self.stages_props),
            ("Delete Stage…", self.stages_delete, "Danger.TButton"), None,
            ("Fix File Paths", self.stages_fix), ("Fix All Paths…", self.stages_fix_all),
            ("Open Folder", self.stages_open_folder),
            ("Refresh", self.refresh_all)])
        self.stage_filter = tk.StringVar()
        e = ttk.Entry(bar, textvariable=self.stage_filter, width=24)
        e.pack(side="right")
        ttk.Label(bar, text="Search").pack(side="right", padx=6)
        self.stage_filter.trace_add("write", lambda *a: self.fill_stage_tree())
        pane = ttk.PanedWindow(f, orient="horizontal")
        pane.pack(fill="both", expand=True)
        left = ttk.Frame(pane)
        pane.add(left, weight=3)
        frame, self.stage_tree = make_tree(left, ("name", "path", "author", "select", "used"),
                                           ("Name", "Def file", "Author", "In stage select", "Home stage of"),
                                           (220, 300, 140, 120, 120))
        frame.pack(fill="both", expand=True)
        self.stage_tree.tag_configure("unused", foreground=C["muted"])
        self.stage_tree.bind("<<TreeviewSelect>>", lambda e: self.on_stage_select())
        self.stage_tree.bind("<Delete>", lambda e: self.stages_delete())
        for seq in ("<Control-a>", "<Control-A>"):
            self.stage_tree.bind(seq, lambda e: self._tree_select_all(self.stage_tree))
        self.stage_tree.bind("<Double-1>", lambda e: self.stages_props())
        self.stage_count = ttk.Label(left, text="", style="Muted.TLabel")
        self.stage_count.pack(anchor="w", pady=(6, 0))
        right = ttk.Frame(pane, style="Card.TFrame", padding=12)
        pane.add(right, weight=1)
        self.stage_text = tk.Text(right, bg=C["panel"], fg=C["fg"], relief="flat", wrap="word",
                                  font=(UI_FONT, 10), bd=0, highlightthickness=0, width=36)
        self.stage_text.pack(fill="both", expand=True)
        self.stage_text.tag_configure("k", foreground=C["muted"])
        self.stage_text.tag_configure("h", foreground=C["accent"], font=(UI_FONT, 12, "bold"))
        self.stage_text.tag_configure("bad", foreground=C["danger"])
        self.stage_text.tag_configure("good", foreground=C["ok"])
        self.stage_text.configure(state="disabled")

    def _build_select_tab(self):
        f = self.tab_select
        pane = ttk.PanedWindow(f, orient="horizontal")
        pane.pack(fill="both", expand=True)
        left = ttk.Frame(pane)
        right = ttk.Frame(pane)
        pane.add(left, weight=2)
        pane.add(right, weight=3)
        hdr = ttk.Frame(left)
        hdr.pack(fill="x")
        ttk.Label(hdr, text="Roster  (select.def)", style="H.TLabel").pack(side="left")
        self.roster_info = ttk.Label(hdr, text="", style="Muted.TLabel")
        self.roster_info.pack(side="right")
        for row in (
            [("▲", lambda: self.roster_move(-1)), ("▼", lambda: self.roster_move(1)),
             ("Add Character…", self.roster_add_dialog, "Accent.TButton"), ("Add Empty Slot", self.roster_add_blank),
             ("Add Random", self.roster_add_random)],
            [("Properties…", self.roster_edit), ("Replace…", self.roster_replace),
             ("Make Empty", self.roster_make_blank), ("Remove", self.roster_remove), None,
             ("Share One Slot", self.roster_group), ("Split Slot", self.roster_ungroup)],
            [("Lock Cell", self.roster_toggle_lock), ("Exclude / Restore", self.roster_toggle_exclude), None,
             ("Copy", self.roster_copy), ("Paste", self.roster_paste), None,
             ("Launch Game", self.launch_game)],
            [("Undo", self.undo), ("Redo", self.redo), ("Reload from Disk", self.revert_select),
             ("Open in Notepad", lambda: self.game and open_in_editor(self.game.select_def)),
             ("Backups…", self.backups_dialog)],
        ):
            bar = ttk.Frame(left)
            bar.pack(fill="x", pady=(6, 0))
            for b in row:
                if b is None:
                    ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=6)
                    continue
                ttk.Button(bar, text=b[0], command=b[1], style=b[2] if len(b) > 2 else "TButton").pack(
                    side="left", padx=(0, 4))
        frame, self.roster_tree = make_tree(left, ("cell", "type", "entry", "stage", "params"),
                                            ("Cell", "Type", "Character / entry", "Stage", "Parameters"),
                                            (78, 86, 240, 150, 150), show="tree headings")
        self.roster_tree.heading("#0", text="#")
        self.roster_tree.column("#0", width=70, minwidth=50, stretch=False)
        for c in ("cell", "type", "entry", "stage", "params"):
            self.roster_tree.heading(c, command=lambda: None)
        frame.pack(fill="both", expand=True, pady=(8, 0))
        rt = self.roster_tree
        rt.tag_configure("missing", foreground=C["danger"])
        rt.tag_configure("blank", foreground="#6c7282")
        rt.tag_configure("random", foreground=C["accent"])
        rt.tag_configure("group", foreground=C["purple"])
        rt.tag_configure("overflow", background="#3a1c1c")
        rt.bind("<<TreeviewSelect>>", lambda e: self.schedule_preview(30))
        rt.bind("<Double-1>", lambda e: self.roster_edit())
        rt.bind("<Delete>", lambda e: self.roster_remove())
        rt.bind("<ButtonPress-1>", self._rt_press, add="+")
        rt.bind("<B1-Motion>", self._rt_motion, add="+")
        rt.bind("<ButtonRelease-1>", self._rt_release, add="+")
        rt.bind("<Button-3>", self._roster_menu)
        rt.bind("<Return>", lambda e: self.roster_edit())
        rt.bind("<Control-c>", lambda e: self.roster_copy())
        rt.bind("<Control-v>", lambda e: self.roster_paste())
        ttk.Label(left, text="Drag rows to reorder • drag a character onto a shared slot to add it there",
                  style="Muted.TLabel").pack(anchor="w", pady=(4, 0))

        # preview on top, grid settings below; drag the divider, and the settings scroll when there's no room
        rpane = ttk.PanedWindow(right, orient="vertical")
        rpane.pack(fill="both", expand=True)
        top = ttk.Frame(rpane)
        rpane.add(top, weight=3)
        bottom = ttk.Frame(rpane)
        rpane.add(bottom, weight=1)
        self._sel_pane = rpane
        gsc = tk.Canvas(bottom, bg=C["bg"], highlightthickness=0, height=150)
        gsb = ttk.Scrollbar(bottom, orient="vertical", command=gsc.yview)
        gsc.configure(yscrollcommand=gsb.set)
        gsb.pack(side="right", fill="y")
        gsc.pack(side="left", fill="both", expand=True)
        ginner = ttk.Frame(gsc)
        gwin = gsc.create_window(0, 0, window=ginner, anchor="nw")
        ginner.bind("<Configure>", lambda e: gsc.configure(scrollregion=gsc.bbox("all")))
        gsc.bind("<Configure>", lambda e: gsc.itemconfigure(gwin, width=e.width))

        def _gwheel(e):
            try:
                w = self.winfo_containing(e.x_root, e.y_root)
            except (tk.TclError, KeyError, AttributeError):
                return None
            while w is not None and w is not gsc:
                w = getattr(w, "master", None)
            if w is gsc and gsc.yview() != (0.0, 1.0):
                gsc.yview_scroll(-1 if (getattr(e, "delta", 0) > 0 or getattr(e, "num", 0) == 4) else 1, "units")
            return None
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.bind_all(seq, _gwheel, add="+")
        self._grid_scroll = (gsc, ginner)
        self.after(400, self._place_select_sash)
        opts = ttk.Frame(top)
        opts.pack(fill="x")
        ttk.Label(opts, text="Select screen preview", style="H.TLabel").pack(side="left")
        self.v_show_p = tk.BooleanVar(value=self.settings.get("show_portraits", True))
        if not self.settings.get("fit_reset_141"):
            self.settings["fit_portraits"] = False
            self.settings["fit_reset_141"] = True
        self.v_fit_p = tk.BooleanVar(value=self.settings.get("fit_portraits", False))
        self.v_names = tk.BooleanVar(value=self.settings.get("show_names", True))
        self.v_guides = tk.BooleanVar(value=self.settings.get("show_guides", True))
        self.v_art = tk.BooleanVar(value=self.settings.get("show_art", True))
        self.v_hidden = tk.BooleanVar(value=self.settings.get("show_hidden", True))
        for var, txt in ((self.v_hidden, "Hidden"), (self.v_guides, "Guides"), (self.v_names, "Names"), (self.v_fit_p, "Fit portraits to cells"),
                         (self.v_show_p, "Portraits"), (self.v_art, "Screenpack art")):
            ttk.Checkbutton(opts, text=txt, variable=var, command=self._preview_opts_changed).pack(side="right", padx=6)
        self.pcanvas = tk.Canvas(top, bg=C["canvas"], highlightthickness=0,
                                 height=240 if self._small_screen else 420)
        self.pcanvas.pack(fill="both", expand=True, pady=(6, 4))
        self.pcanvas.bind("<Configure>", lambda e: self.schedule_preview(80))
        self.pcanvas.bind("<ButtonPress-1>", self._pv_press)
        self.pcanvas.bind("<B1-Motion>", self._pv_motion)
        self.pcanvas.bind("<ButtonRelease-1>", self._pv_release)
        self.pcanvas.bind("<Double-1>", lambda e: self.roster_edit())
        self.pcanvas.bind("<Button-3>", self._pv_menu)
        self.pcanvas.bind("<Motion>", self._pv_hover)
        self.pcanvas.bind("<MouseWheel>", self._pv_wheel)
        self.pcanvas.bind("<Button-4>", lambda e: self._pv_wheel(e, 1))
        self.pcanvas.bind("<Button-5>", lambda e: self._pv_wheel(e, -1))
        self.pcanvas.bind("<ButtonPress-2>", self._pv_pan_start)
        self.pcanvas.bind("<B2-Motion>", self._pv_motion)
        self.pcanvas.bind("<ButtonRelease-2>", self._pv_pan_end)
        for key, (ddx, ddy) in (("Left", (-1, 0)), ("Right", (1, 0)), ("Up", (0, -1)), ("Down", (0, 1))):
            self.pcanvas.bind(f"<{key}>", lambda e, a=ddx, b=ddy: self._rz_nudge(a, b, e))
            self.pcanvas.bind(f"<Shift-{key}>", lambda e, a=ddx, b=ddy: self._rz_nudge(a * 10, b * 10, e))
        self.pcanvas.bind("<Control-c>", lambda e: self.roster_copy())
        self.pcanvas.bind("<Control-v>", lambda e: self.roster_paste())
        self.pcanvas.bind("<Return>", lambda e: self.roster_edit())
        zbar = ttk.Frame(top)
        zbar.pack(fill="x", pady=(0, 2))
        self.zoom_var = tk.StringVar(value="100%")
        ttk.Button(zbar, text="−", width=3, command=lambda: self.pv_zoom_step(-1)).pack(side="left")
        ttk.Label(zbar, textvariable=self.zoom_var, width=6, anchor="center").pack(side="left", padx=4)
        ttk.Button(zbar, text="+", width=3, command=lambda: self.pv_zoom_step(1)).pack(side="left")
        ttk.Button(zbar, text="Fit Screen", command=self.pv_zoom_fit).pack(side="left", padx=(8, 4))
        ttk.Button(zbar, text="Zoom to Grid", command=self.pv_zoom_grid).pack(side="left")
        self.v_resize = tk.BooleanVar(value=False)
        ttk.Checkbutton(zbar, text="Move / Resize Grid", variable=self.v_resize,
                        command=self._toggle_resize).pack(side="left", padx=(10, 0))
        ttk.Label(zbar, text="Mouse wheel zooms  •  drag empty space (or middle-drag) to pan",
                  style="Muted.TLabel").pack(side="right")
        self.cap_label = tk.Label(top, text="", bg=C["bg"], fg=C["muted"], font=(UI_FONT, 10, "bold"),
                                  anchor="w", justify="left")
        self.cap_label.pack(fill="x")
        erow = ttk.Frame(top)
        erow.pack(fill="x", pady=(2, 0))
        ttk.Label(erow, text="Draw tilt / perspective like:").pack(side="left")
        self.v_focal = tk.StringVar(value=FOCAL_RULE_LABELS.get(self.settings.get("focal_rules", "auto"),
                                                                 FOCAL_RULE_LABELS["auto"]))
        cb = ttk.Combobox(erow, textvariable=self.v_focal, values=list(FOCAL_RULE_LABELS.values()), width=28,
                          state="readonly")
        cb.pack(side="left", padx=(6, 6))
        cb.bind("<<ComboboxSelected>>", lambda e: self._focal_rules_changed())
        self.focal_info = ttk.Label(erow, text="", style="Muted.TLabel")
        self.focal_info.pack(side="left")
        ttk.Button(erow, text="Convert Focal Lengths…", command=self.convert_focal_dialog).pack(side="right")
        form = ttk.LabelFrame(ginner, text="Select grid  —  system.def [Select Info]", padding=(10, 6))
        form.pack(fill="x", pady=(6, 0))
        self.lv = {}
        for i, (key, label, default, lo, hi, inc) in enumerate(LAYOUT_SPECS):
            r, c = i // 4, (i % 4) * 2
            ttk.Label(form, text=label).grid(row=r, column=c, sticky="e", padx=(6, 4), pady=2)
            v = tk.StringVar(value=fmtnum(default))
            ttk.Spinbox(form, from_=lo, to=hi, increment=inc, textvariable=v, width=7).grid(
                row=r, column=c + 1, sticky="w", pady=2)
            v.trace_add("write", self._on_layout_change)
            self.lv[key] = v
        self.lv_showempty = tk.BooleanVar(value=False)
        self.lv_moveempty = tk.BooleanVar(value=False)
        self.lv_wrap = tk.BooleanVar(value=False)
        chk = ttk.Frame(form)
        chk.grid(row=3, column=0, columnspan=8, sticky="w", pady=(4, 0))
        for var, txt in ((self.lv_showempty, "Show empty boxes"), (self.lv_moveempty, "Cursor can move onto empty boxes"),
                         (self.lv_wrap, "Cursor wraps around")):
            ttk.Checkbutton(chk, text=txt, variable=var, command=self._on_layout_change).pack(side="left", padx=(6, 12))
        btns = ttk.Frame(form)
        btns.grid(row=4, column=0, columnspan=8, sticky="we", pady=(8, 2))
        for txt, cmd, sty in (("Auto-Fit…", self.autofit_dialog, "TButton"),
                              ("Rows & Columns…", self.rows_cols_dialog, "TButton"),
                              ("Undo Grid", self.undo_grid, "TButton"), ("+ Row", self.add_row, "TButton"),
                              ("+ Column", self.add_col, "TButton"),
                              ("Rows to Fit Roster", self.fit_rows, "TButton"),
                              ("Reload", self.reload_layout, "TButton"),
                              ("Save to system.def", self.save_layout, "Accent.TButton")):
            ttk.Button(btns, text=txt, command=cmd, style=sty).pack(side="left", padx=(0, 5))
        self.style_label = ttk.Label(btns, text="", style="Muted.TLabel")
        self.style_label.pack(side="right")

    def _bind_keys(self):
        def guarded(fn):
            def h(e):
                w = self.focus_get()
                if isinstance(w, (ttk.Entry, tk.Entry, ttk.Spinbox, ttk.Combobox, tk.Text)):
                    return None
                fn()
                return "break"
            return h
        self.bind_all("<Control-s>", lambda e: self.save_all())
        self.bind_all("<Control-z>", guarded(self.undo))
        self.bind_all("<Control-y>", guarded(self.redo))
        self.bind_all("<Control-o>", lambda e: self.install_archives())
        self.bind_all("<Control-m>", guarded(self.launch_game))
        self.bind_all("<Control-l>", guarded(self.roster_toggle_lock))
        on_sel = lambda fn: guarded(lambda: self.nb.index(self.nb.select()) == 2 and fn())  # noqa: E731
        for seq in ("<Control-plus>", "<Control-equal>", "<Control-KP_Add>"):
            self.bind_all(seq, on_sel(lambda: self.pv_zoom_step(1)))
        for seq in ("<Control-minus>", "<Control-KP_Subtract>"):
            self.bind_all(seq, on_sel(lambda: self.pv_zoom_step(-1)))
        self.bind_all("<Control-Key-0>", on_sel(self.pv_zoom_fit))
        self.bind_all("<Control-g>", on_sel(self.pv_zoom_grid))

    # ------------------------------------------------------------- helpers
    def log(self, msg, level="info"):
        stamp = datetime.datetime.now().strftime("%H:%M:%S")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{stamp}] {msg}\n", (level,) if level != "info" else ())
        self.log_text.see("end")
        self.log_text.configure(state="disabled")
        self.status_var.set(msg)

    def busy(self, on):
        try:
            self.configure(cursor="watch" if on else "")
            self.update_idletasks()
        except tk.TclError:
            pass

    def safe_open(self, p):
        try:
            Path(p).mkdir(parents=True, exist_ok=True) if not Path(p).exists() and not Path(p).suffix else None
            open_path(p)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Open", f"Couldn't open {p}\n{e}", parent=self)

    def require_game(self):
        if self.game:
            return True
        messagebox.showinfo("No game folder", "First choose your Ikemen GO or MUGEN folder "
                                              "(the one with chars/, stages/ and data/ inside).", parent=self)
        self.choose_game()
        return self.game is not None

    def blank_words(self):
        return BLANK_WORDS | {self.settings.get("blank_keyword", "blank").strip().lower()}

    def blank_token(self):
        return self.settings.get("blank_keyword", "blank").strip() or "blank"

    def token_in_folder(self, token, folder):
        prefix = self.game.rel(folder).lower().rstrip("/") + "/"
        return stage_token_key(token).startswith(prefix)

    def entry_char(self, e):
        if not isinstance(e, Entry) or e.kind(self.blank_words()) != "char":
            return None
        return self.char_by_key.get(char_token_key(e.token))

    def entry_name(self, e):
        k = e.kind(self.blank_words())
        if k == "blank":
            return "(empty)"
        if k == "random":
            return "Random select"
        ci = self.entry_char(e)
        return ci.name if ci else e.token

    def update_title(self):
        dirty = []
        if self.select_dirty:
            dirty.append("select.def")
        if self.layout_dirty:
            dirty.append("system.def grid")
        self.title(("* " if dirty else "") + APP_NAME)
        self.dirty_var.set(("Unsaved: " + ", ".join(dirty) + "  —  press Save Changes (Ctrl+S)") if dirty else "")
        self.save_btn.configure(state="normal" if dirty else "disabled")

    def _welcome(self):
        self.log("Welcome! Click “Open Game Folder…” and choose your Ikemen GO / MUGEN folder to get started.")

    # ------------------------------------------------------------- game
    def choose_game(self):
        p = filedialog.askdirectory(parent=self, title="Choose your Ikemen GO / MUGEN folder",
                                    initialdir=str(self.game.root) if self.game else None)
        if not p:
            return
        root = Path(p)
        if not (root / "chars").is_dir() and not (root / "data").is_dir():
            if not messagebox.askyesno("Hmm…", "This folder has no chars/ or data/ folder, so it doesn't look like an "
                                               "Ikemen GO or MUGEN folder.\n\nUse it anyway?", parent=self):
                return
        self.open_game(root)

    def open_game(self, path, ask=True):
        if ask and not self.confirm_discard():
            return
        try:
            self.game = Game(path, self.settings)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Open", f"Couldn't open {path}\n{e}", parent=self)
            return
        self.settings["last_game"] = str(self.game.root)
        self.settings.save()
        self.load_game_files(ask=False)

    def load_game_files(self, ask=True):
        if ask and not self.confirm_discard():
            return
        g = self.game
        try:
            self.select = SelectDef(g.select_def)
        except Exception as e:  # noqa: BLE001
            self.select = None
            self.log(f"Couldn't read select.def: {e}", "err")
        self.sysdef = SystemDef(g.system_def)
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.select_dirty = False
        self.portraits.clear()
        self._photo_cache.clear()
        self.detect_slot_style()
        self.rescan()
        self.scan_addons_ui()
        self.load_layout()
        self.update_header()
        self.rebuild_roster()
        self.fill_order_tree()
        self.update_title()
        self.schedule_preview()
        self.log(f"Opened {g.root}  ({g.engine_label}) — {len(self.chars)} characters, {len(self.stages)} stages", "ok")
        if not g.select_def.is_file():
            self.log(f"select.def not found at {g.select_def}; it will be created when you save.", "warn")
        if not self.sysdef.exists:
            self.log(f"system.def not found at {g.system_def}; grid editing is off. Use Paths… to point to it.", "warn")

    def update_header(self):
        g = self.game
        if not g:
            return
        self.game_var.set(f"{g.engine_label}   •   {g.root}   •   roster: {g.rel(g.select_def)}   •   "
                          f"screenpack: {g.rel(g.system_def)}")

    def detect_slot_style(self):
        pref = self.settings.get("slot_syntax", "auto")
        style = None
        if pref in ("classic", "new"):
            style = pref
        if style is None and self.select:
            style = self.select.detected_style()
        if style is None and self.game:
            for p in {self.game.system_def, self.game.root / "data" / "system.def"}:
                if p.is_file() and "cell.slot.next" in read_text_best(p).lower():
                    style = "new"
                    break
        self.slot_style = style or "classic"
        if self.game and not self.game.is_ikemen:
            self.style_label.configure(text="Shared slots: Ikemen GO only")
        else:
            self.style_label.configure(text="Shared-slot syntax: " + (
                "slot = { … }  (classic)" if self.slot_style == "classic" else "slot { … }  (new)"))

    def rescan(self):
        if not self.game:
            return
        self.busy(True)
        try:
            self.chars = scan_chars(self.game)
            self.stages = scan_stages(self.game)
        finally:
            self.busy(False)
        self.char_by_key = {}
        for ci in self.chars:
            for d in ci.defs:
                self.char_by_key[ci.def_key(d)] = ci
        self.stage_by_key = {s.key: s for s in self.stages}
        self.fill_char_tree()
        self.fill_stage_tree()

    def refresh_all(self):
        self.rescan()
        self.scan_addons_ui()
        self.rebuild_roster()
        self.fill_order_tree()
        self.schedule_preview()

    def confirm_discard(self):
        if not (self.select_dirty or self.layout_dirty):
            return True
        r = messagebox.askyesnocancel("Unsaved changes", "You have unsaved changes. Save them first?", parent=self)
        if r is None:
            return False
        if r:
            return self.save_all()
        return True

    def on_close(self):
        if not self.confirm_discard():
            return
        self.settings.update(show_portraits=self.v_show_p.get(), fit_portraits=self.v_fit_p.get(),
                             show_names=self.v_names.get(), show_guides=self.v_guides.get(),
                             show_art=self.v_art.get(), show_hidden=self.v_hidden.get())
        self.settings.save()
        self.destroy()

    def save_all(self):
        ok = True
        if self.select_dirty:
            ok = self.save_select() and ok
        if self.layout_dirty:
            ok = self.save_layout(confirm=False) and ok
        return ok

    def save_select(self):
        if not self.select or not self.game:
            return False
        missing = [e.token for e, _ in self.select.all_char_entries() if
                   e.kind(self.blank_words()) == "char" and self.entry_char(e) is None]
        try:
            self.select.save(self.game.root, self.settings.get("max_backups", 30))
        except OSError as e:
            messagebox.showerror("Save", f"Couldn't save select.def:\n{e}", parent=self)
            return False
        self.select_dirty = False
        self.update_title()
        self.log(f"Saved {self.game.rel(self.select.path)} (previous version backed up)", "ok")
        if missing:
            self.log(f"Note: {len(missing)} roster entr{'y points' if len(missing) == 1 else 'ies point'} to characters "
                     f"that aren't installed: {', '.join(missing[:6])}{'…' if len(missing) > 6 else ''}", "warn")
        return True

    def revert_select(self):
        if not self.game:
            return
        if self.select_dirty and not messagebox.askyesno("Reload", "Throw away your unsaved roster changes and "
                                                                   "reload select.def from disk?", parent=self):
            return
        self.select = SelectDef(self.game.select_def)
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.select_dirty = False
        self.detect_slot_style()
        self.commit_roster(dirty=False)
        self.log("Reloaded select.def from disk")

    def open_settings(self):
        s = self.settings
        r = FormDialog(self, "Settings", [
            {"key": "blank_keyword", "label": "Word for an empty slot", "kind": "combo",
             "options": ["blank", "empty", "emptyslot"], "value": s.get("blank_keyword", "blank"),
             "help": "Written into select.def for empty boxes. Any name that isn't a character folder simply "
                     "leaves the box empty."},
            {"key": "slot_syntax", "label": "Shared-slot syntax (Ikemen GO)", "kind": "choice",
             "options": [("auto", "Detect from my files"), ("classic", "slot = { … }  (older Ikemen GO releases)"),
                         ("new", "slot { … }  (newer Ikemen GO builds)")], "value": s.get("slot_syntax", "auto"),
             "help": "Newer Ikemen GO builds only read 'slot { … }' and switch characters with the screenpack's "
                     "cell.slot.next / previous buttons. Older releases read 'slot = { … }' with next= / previous=."},
            {"key": "classic_prev", "label": "previous= key (classic)", "value": s.get("classic_prev", "d")},
            {"key": "classic_next", "label": "next= key (classic)", "value": s.get("classic_next", "w")},
            {"key": "add_position", "label": "“Add to Select Screen” puts characters", "kind": "choice",
             "options": [("end", "At the end"), ("first_blank", "Into empty slots first")],
             "value": s.get("add_position", "end")},
            {"key": "keep_blank_on_remove", "label": "When removing a character, leave an empty slot so others don't move",
             "kind": "check", "value": s.get("keep_blank_on_remove", False)},
            {"key": "delete_mode", "label": "Deleting files", "kind": "choice",
             "options": [("trash", "Send to the Recycle Bin (recommended)"), ("permanent", "Delete permanently")],
             "value": s.get("delete_mode", "trash")},
            {"key": "max_backups", "label": "Backups to keep per file", "value": s.get("max_backups", 30)},
            {"key": "check_updates", "label": "Check GitHub for a new version when the app starts", "kind": "check",
             "value": s.get("check_updates", True)},
        ]).result
        if not r:
            return
        r["max_backups"] = max(1, int(_num(r["max_backups"], 30)))
        s.update(r)
        s.save()
        self.detect_slot_style()
        if self.select and r["slot_syntax"] in ("classic", "new"):
            others = [g for g in self.select.chars + self.select.stages
                      if isinstance(g, Group) and g.style != r["slot_syntax"]]
            if others and messagebox.askyesno(
                    "Convert shared slots?", f"{len(others)} shared slot(s) in select.def use the other syntax. "
                    "Ikemen GO reads only one of them, so mixing them breaks those slots.\n\n"
                    "Convert them now?", parent=self):
                self.push_undo()
                for g in others:
                    g.set_style(r["slot_syntax"])
                    for e in g.entries():
                        if g in self.select.chars:
                            self._prep_member(e, r["slot_syntax"])
                        else:
                            e.indent = "    "
                            e.touch()
                self.commit_roster()
                self.log(f"Converted {len(others)} shared slot(s) — save to keep it")
        self.rebuild_roster()
        self.schedule_preview()
        self.log("Settings saved")

    def open_paths(self):
        if not self.require_game():
            return
        g = self.game
        r = FormDialog(self, "Game paths", [
            {"key": "engine", "label": "Engine", "kind": "choice",
             "options": [("ikemen", "Ikemen GO"), ("mugen", "MUGEN")], "value": g.engine},
            {"key": "system", "label": "Screenpack system.def", "value": str(g.system_def), "browse": "file"},
            {"key": "select", "label": "select.def (roster)", "value": str(g.select_def), "browse": "file"},
            {"key": "reset", "label": "Forget these and auto-detect again", "kind": "check", "value": False},
        ], note="These are found automatically from your config and screenpack. Change them only if your "
                "screenpack keeps its own select.def somewhere else.").result
        if not r or not self.confirm_discard():
            return
        ov = self.settings.game_overrides(g.root)
        ov.clear()
        if not r["reset"]:
            ov.update(engine=r["engine"], system=r["system"], select=r["select"])
        self.settings.save()
        self.open_game(g.root, ask=False)

    # ------------------------------------------------------------- characters tab
    def char_usage(self):
        out = {}
        if not self.select:
            return out
        for i, s in enumerate(self.select.slots()):
            ents = s.entries() if isinstance(s, Group) else [s]
            for e in ents:
                ci = self.entry_char(e)
                if ci:
                    out.setdefault(id(ci), []).append(f"#{i + 1}" + (" (shared)" if isinstance(s, Group) else ""))
        return out

    def fill_char_tree(self):
        t = self.char_tree
        sel = set(t.selection())
        t.delete(*t.get_children())
        usage = self.char_usage()
        flt = self.char_filter.get().strip().lower()
        shown = 0
        for idx, ci in enumerate(self.chars):
            if flt and flt not in f"{ci.name} {ci.folder} {ci.info.get('author', '')}".lower():
                continue
            slots = usage.get(id(ci), [])
            t.insert("", "end", iid=f"c{idx}", values=(ci.name, ci.folder, ci.info.get("author", ""),
                                                       ", ".join(slots) if slots else "—"),
                     tags=() if slots else ("unused",))
            shown += 1
        for i in sel:
            if t.exists(i):
                t.selection_add(i)
        on = sum(1 for c in self.chars if usage.get(id(c)))
        self.char_count.configure(text=f"{len(self.chars)} characters installed   •   {on} on the select screen   •   "
                                       f"{len(self.chars) - on} not used" + (f"   •   showing {shown}" if flt else ""))

    def selected_chars(self):
        return [self.chars[int(i[1:])] for i in self.char_tree.selection() if i.startswith("c")]

    def on_char_select(self):
        cis = self.selected_chars()
        if len(cis) != 1:
            return
        self.show_char_details(cis[0])

    def show_char_details(self, ci):
        self._detail_ci = ci
        sff = ci.sprite_path()
        if sff:
            for gn in ((9000, 1), (9000, 0)):
                self.portraits.request((str(sff),) + gn, str(sff), str(ci.act_path() or ""), *gn)
        self._refresh_detail_portrait()
        usage = self.char_usage().get(id(ci), [])
        t = self.detail_text
        t.configure(state="normal")
        t.delete("1.0", "end")
        t.insert("end", ci.name + "\n", "h")
        rows = [("Folder", f"chars/{ci.folder}"), ("select.def name", ci.token), ("Def files", ", ".join(ci.defs)),
                ("Author", ci.info.get("author") or "—"), ("Version", ci.info.get("versiondate") or "—"),
                ("Made for", ci.info.get("mugenversion") or "—"), ("Localcoord", ci.info.get("localcoord") or "320,240"),
                ("Sprites", ci.info.get("sprite") or "—"),
                ("On select screen", ", ".join(usage) if usage else "no")]
        for k, v in rows:
            t.insert("end", f"\n{k}\n", "k")
            t.insert("end", v + "\n")
        t.configure(state="disabled")

    def _refresh_detail_portrait(self):
        ci = self._detail_ci
        cv = self.detail_canvas
        cv.delete("all")
        if not ci:
            return
        sff = ci.sprite_path()
        res = None
        waiting = False
        if sff:
            for gn in ((9000, 1), (9000, 0)):
                r = self.portraits.get((str(sff),) + gn)
                if r is None:
                    waiting = True
                    break
                if r:
                    res = r
                    break
        if res:
            w, h, rgba, _, _ = res
            box = 236
            k = min(box / w, box / h)
            if k > 1:
                k = max(1, math.floor(k))
            tw, th = max(1, int(w * k)), max(1, int(h * k))
            try:
                self._detail_photo = tk.PhotoImage(
                    data=base64.b64encode(png_encode_rgba(tw, th, scale_rgba(w, h, rgba, tw, th))).decode("ascii"),
                    format="png")
                cv.create_image(125, 125, image=self._detail_photo)
                return
            except tk.TclError:
                pass
        cv.create_text(125, 125, text="loading…" if waiting else "No portrait found\n(sprite 9000,0 / 9000,1)",
                       fill=C["muted"], justify="center", font=(UI_FONT, 10))

    def chars_open_folder(self):
        for ci in self.selected_chars()[:5]:
            self.safe_open(ci.path)

    def chars_add_to_roster(self):
        if not self.require_game() or not self.select:
            return
        cis = self.selected_chars()
        if not cis:
            messagebox.showinfo("Add", "Select one or more characters in the list first.", parent=self)
            return
        usage = self.char_usage()
        todo = [c for c in cis if not usage.get(id(c))]
        if not todo:
            if not messagebox.askyesno("Already there", "The selected characters are already on the select screen. "
                                                        "Add them again?", parent=self):
                return
            todo = cis
        self.push_undo()
        for ci in todo:
            self.place_new_entry(Entry(token=ci.token), self.settings.get("add_position", "end"))
        self.commit_roster()
        self.log(f"Added {len(todo)} character(s) to the select screen (not saved yet)")

    def remove_entries(self, refs, stages=False, blank=None):
        by_group = {}
        for e, g in refs:
            if g is None:
                self.select.remove_member(e, None, stages, blank)
            else:
                by_group.setdefault(id(g), (g, []))[1].append(e)
        for g, ents in by_group.values():
            for e in ents[:-1]:
                if e in g.members:
                    g.members.remove(e)
            self.select.remove_member(ents[-1], g, stages, blank)

    def chars_remove_from_roster(self):
        if not self.select:
            return
        cis = self.selected_chars()
        ids = {id(c) for c in cis}
        refs = [(e, g) for e, g in self.select.all_char_entries() if id(self.entry_char(e)) in ids]
        if not refs:
            messagebox.showinfo("Remove", "None of the selected characters are on the select screen.", parent=self)
            return
        self.push_undo()
        self.remove_entries(refs, blank=self.blank_token() if self.settings.get("keep_blank_on_remove") else None)
        self.commit_roster()
        self.log(f"Removed {len(refs)} roster entr{'y' if len(refs) == 1 else 'ies'} (not saved yet)")

    def chars_delete(self):
        if not self.game:
            return
        cis = self.selected_chars()
        if not cis:
            messagebox.showinfo("Delete", "Select the character(s) to delete first.", parent=self)
            return
        ids = {id(c) for c in cis}
        refs = [(e, g) for e, g in self.select.all_char_entries() if id(self.entry_char(e)) in ids] if self.select else []
        folders = [c.path for c in cis]
        stage_refs = []
        if self.select:
            for e, g in self.select.all_stage_entries():
                if any(self.token_in_folder(e.token, f) for f in folders):
                    stage_refs.append((e, g))
        names = "\n".join(f"  • {c.name}  (chars/{c.folder})" for c in cis[:12]) + ("\n  • …" if len(cis) > 12 else "")
        note = (f"Delete {len(cis)} character(s)?\n\n{names}\n\nThis also removes {len(refs)} select.def entr"
                f"{'y' if len(refs) == 1 else 'ies'}" + (f" and {len(stage_refs)} stage-select entr"
                                                          f"{'y' if len(stage_refs) == 1 else 'ies'}" if stage_refs else "")
                + ", then saves select.def (a backup is made first).")
        r = FormDialog(self, "Delete character", [
            {"key": "blank", "label": "Leave an empty slot where it was (other characters don't move)", "kind": "check",
             "value": self.settings.get("keep_blank_on_remove", False)},
            {"key": "mode", "label": "How", "kind": "choice",
             "options": [("trash", "Send to the Recycle Bin (can be restored)"), ("permanent", "Delete permanently")],
             "value": self.settings.get("delete_mode", "trash")}],
            note=note, ok_text="Delete", danger=True).result
        if not r:
            return
        if self.select:
            self.push_undo()
            self.remove_entries(refs, blank=self.blank_token() if r["blank"] else None)
            self.remove_entries(stage_refs, stages=True)
            for e, _ in self.select.all_char_entries():
                if e.stage and any(self.token_in_folder(e.stage, f) for f in folders):
                    e.stage = ""
                    e.touch()
            self.save_select()
        self.busy(True)
        try:
            for c in cis:
                try:
                    how = delete_path(c.path, r["mode"], self.game.root)
                    self.log(f"Deleted chars/{c.folder} — {how}", "ok")
                except Exception as ex:  # noqa: BLE001
                    self.log(f"Couldn't delete chars/{c.folder}: {ex}", "err")
        finally:
            self.busy(False)
        self._detail_ci = None
        self.refresh_all()

    # ------------------------------------------------------------- stages tab
    def stage_usage(self):
        sel, home = {}, {}
        if not self.select:
            return sel, home
        for i, s in enumerate(self.select.slots(stages=True)):
            ents = s.entries() if isinstance(s, Group) else [s]
            for e in ents:
                sel.setdefault(stage_token_key(e.token), []).append(f"#{i + 1}")
        for e, _ in self.select.all_char_entries():
            if e.stage and e.stage.lower() != "random":
                k = stage_token_key(e.stage)
                home[k] = home.get(k, 0) + 1
        return sel, home

    def fill_stage_tree(self):
        t = self.stage_tree
        sel = set(t.selection())
        t.delete(*t.get_children())
        su, home = self.stage_usage()
        flt = self.stage_filter.get().strip().lower()
        for idx, s in enumerate(self.stages):
            if flt and flt not in f"{s.name} {s.relpath} {s.author}".lower():
                continue
            used = su.get(s.key, [])
            t.insert("", "end", iid=f"s{idx}", values=(
                s.name, s.relpath, s.author, ", ".join(used) if used else "—",
                f"{home[s.key]} character(s)" if home.get(s.key) else "—"), tags=() if used else ("unused",))
        for i in sel:
            if t.exists(i):
                t.selection_add(i)
        on = sum(1 for s in self.stages if su.get(s.key))
        self.stage_count.configure(text=f"{len(self.stages)} stages in stages/   •   {on} in the stage select list")

    def selected_stages(self):
        return [self.stages[int(i[1:])] for i in self.stage_tree.selection() if i.startswith("s")]

    def on_stage_select(self):
        ss = self.selected_stages()
        if len(ss) != 1:
            return
        s = ss[0]
        su, home = self.stage_usage()
        t = self.stage_text
        t.configure(state="normal")
        t.delete("1.0", "end")
        t.insert("end", s.name + "\n", "h")
        for k, v in (("Def file", s.relpath), ("Author", s.author or "—"),
                     ("In stage select", ", ".join(su.get(s.key, [])) or "no"),
                     ("Home stage of", f"{home.get(s.key, 0)} character(s)")):
            t.insert("end", f"\n{k}\n", "k")
            t.insert("end", v + "\n")
        t.insert("end", "\nFiles it uses\n", "k")
        for _, key, v in stage_refs(read_text_best(s.path)):
            norm = v.replace("\\", "/")
            ok = (s.path.parent / norm).is_file() or (self.game.root / norm).is_file()
            t.insert("end", "✔ " if ok else "✖ ", "good" if ok else "bad")
            t.insert("end", f"{key} = {v}\n")
        t.configure(state="disabled")

    def stages_add(self):
        if not self.select:
            return
        ss = self.selected_stages()
        su, _ = self.stage_usage()
        todo = [s for s in ss if s.key not in su]
        if not todo:
            messagebox.showinfo("Stage select", "Select stages that aren't in the stage select list yet.", parent=self)
            return
        self.push_undo()
        for s in todo:
            self.select.append(Entry(token=s.relpath, stage_section=True), stages=True)
        self.commit_roster()
        self.log(f"Added {len(todo)} stage(s) to the stage select list (not saved yet)")

    def stages_remove(self):
        if not self.select:
            return
        keys = {s.key for s in self.selected_stages()}
        refs = [(e, g) for e, g in self.select.all_stage_entries() if stage_token_key(e.token) in keys]
        if not refs:
            return
        self.push_undo()
        self.remove_entries(refs, stages=True)
        self.commit_roster()
        self.log(f"Removed {len(refs)} stage(s) from the stage select list (not saved yet)")

    def stages_delete(self):
        ss = self.selected_stages()
        if not ss or not self.game:
            return
        targets = []
        for s in ss:
            for p in stage_delete_targets(self.game, s, self.stages):
                if p not in targets:
                    targets.append(p)
        keys = {s.key for s in ss}
        refs = [(e, g) for e, g in self.select.all_stage_entries() if stage_token_key(e.token) in keys] if self.select else []
        homes = [e for e, _ in self.select.all_char_entries() if e.stage and stage_token_key(e.stage) in keys] \
            if self.select else []
        lst = "\n".join(f"  • {self.game.rel(p)}{'/' if p.is_dir() else ''}" for p in targets[:14])
        r = FormDialog(self, "Delete stage", [
            {"key": "mode", "label": "How", "kind": "choice",
             "options": [("trash", "Send to the Recycle Bin (can be restored)"), ("permanent", "Delete permanently")],
             "value": self.settings.get("delete_mode", "trash")}],
            note=f"These will be deleted:\n{lst}\n\nAlso removes {len(refs)} stage-select entr"
                 f"{'y' if len(refs) == 1 else 'ies'} and clears it as home stage for {len(homes)} character(s). "
                 f"Files shared with other stages are kept. select.def is saved (backup first).",
            ok_text="Delete", danger=True).result
        if not r:
            return
        if self.select:
            self.push_undo()
            self.remove_entries(refs, stages=True)
            for e in homes:
                e.stage = ""
                e.touch()
            self.save_select()
        for p in targets:
            try:
                self.log(f"Deleted {self.game.rel(p)} — {delete_path(p, r['mode'], self.game.root)}", "ok")
            except Exception as ex:  # noqa: BLE001
                self.log(f"Couldn't delete {p}: {ex}", "err")
        self.refresh_all()

    def _tree_select_all(self, tree):
        items = tree.get_children("")
        if items:
            tree.selection_set(items)
        return "break"

    def stages_fix(self):
        ss = self.selected_stages() or []
        if not ss:
            if self.stages and messagebox.askyesno(
                    "Fix paths", "No stage is selected.\n\nCheck and fix the file paths of ALL stages instead?",
                    parent=self):
                self.stages_fix_all()
            elif not self.stages:
                messagebox.showinfo("Fix paths", "There are no stages to check.", parent=self)
            return
        self._fix_stages(ss)

    def stages_fix_all(self):
        """Check every stage (not just the selected ones), show what's broken, then fix them all at once."""
        if not self.require_game() or not self.stages:
            if self.game and not self.stages:
                messagebox.showinfo("Fix All Paths", "There are no stages to check.", parent=self)
            return
        self.busy(True)
        try:
            broken, unfixable, cache = [], [], {}
            for st in self.stages:
                root = st.path.parent
                try:
                    if root not in cache:
                        cache[root] = list(iter_files(root))
                    n, missing = fix_stage_paths(self.game, st.path, root, dry_run=True, files=cache[root])
                except OSError as e:
                    self.log(f"{st.relpath}: {e}", "err")
                    continue
                if n:
                    broken.append((st, n, missing))
                elif missing:
                    unfixable.append((st, missing))
        finally:
            self.busy(False)
        if not broken:
            msg = f"Checked {len(self.stages)} stage(s): no broken file paths that can be fixed."
            if unfixable:
                msg += (f"\n\n{len(unfixable)} stage(s) point to files that aren't anywhere in their folder, so "
                        "they can't be fixed automatically (see the log).")
                for st, missing in unfixable:
                    self.log(f"{st.relpath}: missing {', '.join(missing)}", "warn")
            messagebox.showinfo("Fix All Paths", msg, parent=self)
            return
        refs = sum(n for _s, n, _m in broken)
        names = [f"  • {st.relpath} ({n})" for st, n, _m in broken]
        if len(names) > 15:
            names = names[:14] + [f"  …and {len(names) - 14} more"]
        if not messagebox.askyesno(
                "Fix All Paths",
                f"Checked {len(self.stages)} stage(s). {len(broken)} of them have {refs} broken file path(s) that "
                "can be fixed:\n\n" + "\n".join(names) +
                "\n\nFix them all now? Each stage's .def is backed up first.", parent=self):
            return
        self._fix_stages([st for st, _n, _m in broken], cache)
        for st, missing in unfixable:
            self.log(f"{st.relpath}: still missing {', '.join(missing)} (not found in its folder)", "warn")

    def _fix_stages(self, stages, cache=None):
        cache = {} if cache is None else cache
        total, fixed_stages, still = 0, 0, 0
        self.busy(True)
        try:
            for st in stages:
                root = st.path.parent
                try:
                    if root not in cache:
                        cache[root] = list(iter_files(root))
                    n, missing = fix_stage_paths(self.game, st.path, root, backup=True,
                                                 keep=self.settings.get("max_backups", 30), files=cache[root])
                except OSError as e:
                    self.log(f"{st.relpath}: {e}", "err")
                    continue
                total += n
                fixed_stages += 1 if n else 0
                still += 1 if missing else 0
                self.log(f"{st.relpath}: fixed {n} path(s)" + (
                    f"; still missing: {', '.join(missing)}" if missing else ""), "warn" if missing else "ok")
        finally:
            self.busy(False)
        if len(stages) > 1:
            self.log(f"Fixed {total} path(s) in {fixed_stages} of {len(stages)} stage(s)" +
                     (f"; {still} stage(s) still point to missing files" if still else ""),
                     "warn" if still else "ok")
            self.status_var.set(f"Fixed {total} file path(s) in {fixed_stages} stage(s)")
        self.on_stage_select()

    def stages_open_folder(self):
        for s in self.selected_stages()[:5]:
            self.safe_open(s.path.parent)

    # ------------------------------------------------------------- install
    def install_archives(self):
        if not self.require_game():
            return
        files = filedialog.askopenfilenames(
            parent=self, title="Choose character / stage archives",
            filetypes=[("Archives", "*.zip *.7z *.rar *.tar *.gz *.tgz"), ("All files", "*.*")])
        if files:
            self._run_install([Path(f) for f in files])

    def install_folder(self):
        if not self.require_game():
            return
        d = filedialog.askdirectory(parent=self, title="Choose an extracted character / stage folder")
        if d:
            self._run_install([Path(d)])

    def _run_install(self, paths):
        if not self.require_game():
            return
        temps, sources = [], []
        self.busy(True)
        try:
            for p in paths:
                if p.is_dir():
                    sources.append((p.name, p, p.name))
                    continue
                if not p.is_file():
                    continue
                tmp = Path(tempfile.mkdtemp(prefix="ikm_"))
                temps.append(tmp)
                try:
                    self.log(f"Opening {p.name}…")
                    self.update_idletasks()
                    extract_archive(p, tmp, self.log)
                    extract_nested(tmp, self.log)
                    sources.append((p.name, tmp, archive_stem(p)))
                except Exception as e:  # noqa: BLE001
                    self.log(f"{p.name}: {e}", "err")
                    messagebox.showerror("Couldn't open archive", f"{p.name}\n\n{e}", parent=self)
        finally:
            self.busy(False)
        try:
            if sources:
                res = InstallReviewDialog(self, sources).result
                if res:
                    self._do_install(res)
        finally:
            for t in temps:
                shutil.rmtree(t, ignore_errors=True)

    def _do_install(self, res):
        g = self.game
        self.busy(True)
        try:
            done = install_items(g, res["items"], res["conflict"], self.log,
                                 trash=lambda p: delete_path(p, "trash", g.root))
        except Exception as e:  # noqa: BLE001
            self.busy(False)
            self.log(f"Install failed: {e}", "err")
            messagebox.showerror("Install failed", str(e), parent=self)
            return
        self.busy(False)
        self.rescan()
        added_c = added_s = 0
        if self.select and done:
            self.push_undo()
            home = {}
            for it in done:
                if it.kind == "stage" and it.parent is not None and it.registered:
                    home.setdefault(id(it.parent), it.registered[0])
            by_src = {}
            for it in done:
                by_src.setdefault(it.source_label, []).append(it)
            for its in by_src.values():
                cs = [i for i in its if i.kind == "char"]
                ss = [i for i in its if i.kind == "stage" and i.parent is None and i.registered]
                if len(cs) == 1 and len(ss) == 1:
                    home.setdefault(id(cs[0]), ss[0].registered[0])
            if res["add_stages"]:
                have = {stage_token_key(e.token) for e, _ in self.select.all_stage_entries()}
                for it in done:
                    if it.kind == "stage":
                        for r in it.registered:
                            if r.lower() not in have:
                                self.select.append(Entry(token=r, stage_section=True), stages=True)
                                have.add(r.lower())
                                added_s += 1
            if res["placement"] != "none":
                for it in done:
                    if it.kind == "char" and it.registered:
                        st = home.get(id(it), "") if res["home_stage"] else ""
                        self.place_new_entry(Entry(token=it.registered[0], stage=st), res["placement"])
                        added_c += 1
            if added_c or added_s:
                self.save_select()
        self.commit_roster(dirty=self.select_dirty)
        nc = sum(1 for i in done if i.kind == "char")
        ns = sum(1 for i in done if i.kind == "stage")
        addons = [i for i in done if i.kind in ("screenpack", "lifebar", "module")]
        self.scan_addons_ui()
        sps = [i for i in addons if i.kind == "screenpack"]
        lbs = [i for i in addons if i.kind == "lifebar"]
        if sps and res.get("sp_default"):
            try:
                set_default_motif(self.game, self.game.root / sps[0].registered[0], self.settings.get("max_backups", 30))
                self.log(f"'{sps[0].name}' is now the game's default screenpack", "ok")
            except Exception as e:  # noqa: BLE001
                self.log(f"Couldn't make it the default screenpack: {e}", "err")
        if lbs and res.get("lb_use") and self.game.system_def.is_file():
            try:
                set_screenpack_lifebar(self.game, self.game.system_def, self.game.root / lbs[0].registered[0],
                                       self.settings.get("max_backups", 30))
                self.log(f"The open screenpack now uses the '{lbs[0].name}' lifebar", "ok")
            except Exception as e:  # noqa: BLE001
                self.log(f"Couldn't switch lifebar: {e}", "err")
        if addons and not (nc or ns):
            self.log(f"Install finished: {', '.join(f'{i.label_kind} {i.name}' for i in addons)}", "ok")
            self.nb.select(self.tab_addons)
            messagebox.showinfo("Installed", "Installed:\n" + "\n".join(
                f"  • {i.label_kind}: {i.name}  →  {i.registered[0] if i.registered else ''}" for i in addons) +
                "\n\nManage them in the Screenpacks & Lifebars tab.", parent=self)
            return
        self.log(f"Install finished: {nc} character(s), {ns} stage(s). Added {added_c} to the select screen and "
                 f"{added_s} to the stage list.", "ok")
        if done:
            self.nb.select(self.tab_select if added_c else (self.tab_chars if nc else self.tab_stages))
            messagebox.showinfo("Installed", f"Installed {nc} character(s) and {ns} stage(s).\n\n"
                                             f"{added_c} added to the select screen, {added_s} to the stage select list."
                                             "\n\nCheck the Select Screen tab to see where they landed.", parent=self)

    # ------------------------------------------------------------- roster model ops
    def _entry_label(self, e):
        k = e.kind(self.blank_words())
        if k == "blank":
            return f"(empty slot)   {e.token}"
        if k == "random":
            return "Random select"
        ci = self.entry_char(e)
        return f"{ci.name}   [{e.token}]" if ci else f"{e.token}   — not installed!"

    def roster_selected(self):
        return [self._tree_objs[i] for i in self.roster_tree.selection() if i in self._tree_objs]

    def selected_top_slots(self):
        if not self.select:
            return []
        out = []
        for o, g in self.roster_selected():
            top = g if g is not None else o
            if top not in out:
                out.append(top)
        slots = self.select.slots()
        return sorted([o for o in out if o in slots], key=slots.index)

    def roster_move(self, delta):
        if not self.select:
            return
        sel = self.roster_selected()
        if not sel:
            return
        if len(sel) == 1 and sel[0][1] is not None:
            e, g = sel[0]
            ents = g.entries()
            i = ents.index(e)
            j = i + delta
            if 0 <= j < len(ents):
                self.push_undo()
                a, b = g.members.index(ents[i]), g.members.index(ents[j])
                g.members[a], g.members[b] = g.members[b], g.members[a]
                self.commit_roster(select_objs=[e])
            return
        objs = self.selected_top_slots()
        if not objs:
            return
        self.push_undo()
        order = objs if delta < 0 else list(reversed(objs))
        for o in order:
            slots = self.select.slots()
            i = slots.index(o)
            j = i + delta
            if 0 <= j < len(slots) and slots[j] not in objs:
                self.select.swap(o, slots[j])
        self.commit_roster(select_objs=objs)

    def _prep_member(self, e, style):
        e.indent = "    "
        e.touch()
        if style == "classic":
            p, n = self.settings.get("classic_prev", "d"), self.settings.get("classic_next", "w")
            if p and e.get_param("previous") is None:
                e.set_param("previous", p)
            if n and e.get_param("next") is None:
                e.set_param("next", n)
        else:
            e.del_param("previous")
            e.del_param("next")

    def _new_group(self, entries, indent=""):
        for e in entries:
            if isinstance(e, Entry):
                self._prep_member(e, self.slot_style)
        return Group(members=list(entries), style=self.slot_style, indent=indent)

    def _need_ikemen(self):
        if self.game and not self.game.is_ikemen:
            messagebox.showinfo("Ikemen GO only", "Putting several characters into one slot is an Ikemen GO "
                                                  "feature. MUGEN can't read it.\n\nIf this folder really is Ikemen "
                                                  "GO, change the engine under Paths…", parent=self)
            return False
        return True

    def roster_add_dialog(self):
        if not self.require_game() or not self.select:
            return
        r = AddCharDialog(self).result
        if not r:
            return
        entries = [Entry(token=ci.token, stage=r["stage"]) for ci in r["chars"]]
        tops = self.selected_top_slots()
        self.push_undo()
        if r["share"] == "into" and tops:
            target = tops[-1]
            if isinstance(target, Group):
                for e in entries:
                    self._prep_member(e, target.style)
                    target.members.append(e)
            elif isinstance(target, Entry) and target.kind(self.blank_words()) == "char":
                self.select.replace(target, self._new_group([target] + entries, target.indent))
            else:
                for e in entries:
                    e.indent = target.indent
                self.select.replace(target, entries[0] if len(entries) == 1 else self._new_group(entries))
            new_sel = entries
        elif r["share"] == "one" and len(entries) > 1:
            g = self._new_group(entries)
            self.place_new_entry(g, r["placement"], tops[-1] if tops else None)
            new_sel = [g]
        else:
            ref = tops[-1] if tops else None
            for e in entries:
                self.place_new_entry(e, r["placement"], ref)
                ref = e
            new_sel = entries
        self.commit_roster(select_objs=new_sel)
        self.log(f"Added {len(entries)} character(s) (not saved yet)")

    def _add_simple(self, token):
        if not self.require_game() or not self.select:
            return
        tops = self.selected_top_slots()
        self.push_undo()
        e = Entry(token=token)
        if tops:
            e.indent = tops[-1].indent
            self.select.insert_after(tops[-1], e)
        else:
            self.select.append(e)
        self.commit_roster(select_objs=[e])

    def roster_add_blank(self):
        self._add_simple(self.blank_token())

    def roster_add_random(self):
        self._add_simple("randomselect")

    def roster_make_blank(self):
        sel = self.roster_selected()
        if not sel:
            return
        self.push_undo()
        members = [(o, g) for o, g in sel if g is not None and o in g.members]
        new = []
        for o, g in sel:
            if g is None and o in self.select.chars:
                b = Entry(token=self.blank_token(), indent=o.indent)
                self.select.replace(o, b)
                new.append(b)
        members = [(o, g) for o, g in members if g in self.select.chars]
        if members:
            self.remove_entries(members)
        self.commit_roster(select_objs=new)

    def roster_remove(self):
        sel = self.roster_selected()
        if not sel:
            return
        self.push_undo()
        tops = [o for o, g in sel if g is None]
        for o in tops:
            if o in self.select.chars:
                self.select.remove(o)
        members = [(o, g) for o, g in sel if g is not None and g not in tops and g in self.select.chars]
        if members:
            self.remove_entries(members)
        self.commit_roster(select_objs=[])

    def roster_group(self):
        if not self.select or not self._need_ikemen():
            return
        bw = self.blank_words()
        objs = [o for o in self.selected_top_slots()
                if isinstance(o, Group) or (isinstance(o, Entry) and o.kind(bw) == "char")]
        if len(objs) < 2:
            messagebox.showinfo("Share one slot", "Select two or more characters (or shared slots) in the roster, "
                                                  "then click Share One Slot. They'll all live in the first "
                                                  "one's cell and you switch between them on the select screen.",
                                parent=self)
            return
        self.push_undo()
        members = []
        for o in objs:
            members += o.members if isinstance(o, Group) else [o]
        g = self._new_group(members, objs[0].indent)
        self.select.replace(objs[0], g)
        for o in objs[1:]:
            self.select.remove(o)
        self.commit_roster(select_objs=[g])
        self.log(f"{len(g.entries())} characters now share one slot (not saved yet)")

    def roster_ungroup(self):
        if not self.select:
            return
        groups = [o for o in self.selected_top_slots() if isinstance(o, Group)]
        if not groups:
            messagebox.showinfo("Split slot", "Select a shared slot (purple row) first.", parent=self)
            return
        self.push_undo()
        new = []
        for g in groups:
            ents = g.entries()
            for e in ents:
                e.indent = g.indent
                e.del_param("next")
                e.del_param("previous")
                e.touch()
            i = self.select.chars.index(g)
            self.select.chars[i:i + 1] = ents
            new += ents
        self.commit_roster(select_objs=new)

    def _roster_menu(self, ev):
        iid = self.roster_tree.identify_row(ev.y)
        if iid and iid not in self.roster_tree.selection():
            self.roster_tree.selection_set(iid)
        self._slot_menu(ev)

    # tree drag & drop
    def _rt_press(self, e):
        self._drag_iid = self.roster_tree.identify_row(e.y)
        self._drag_y = e.y
        self._dragging = False

    def _rt_motion(self, e):
        if self._drag_iid and abs(e.y - self._drag_y) > 8:
            self._dragging = True
            self.roster_tree.configure(cursor="sb_v_double_arrow")

    def _rt_release(self, e):
        self.roster_tree.configure(cursor="")
        if not self._dragging:
            return
        self._dragging = False
        target = self.roster_tree.identify_row(e.y)
        if not target or target == self._drag_iid:
            return
        src, sg = self._tree_objs.get(self._drag_iid, (None, None))
        dst, dg = self._tree_objs.get(target, (None, None))
        if src is None or dst is None:
            return
        items = self.select.chars
        if sg is None and dg is None:
            self.push_undo()
            si, di = items.index(src), items.index(dst)
            items.remove(src)
            di2 = items.index(dst)
            items.insert(di2 + 1 if si < di else di2, src)
            self.commit_roster(select_objs=[src])
        elif sg is not None and sg is dg:
            self.push_undo()
            a, b = sg.members.index(src), sg.members.index(dst)
            sg.members.insert(b, sg.members.pop(a))
            self.commit_roster(select_objs=[src])
        elif sg is None and (dg is not None or isinstance(dst, Group)) and isinstance(src, Entry) \
                and src.kind(self.blank_words()) == "char":
            if not self._need_ikemen():
                return
            grp = dg if dg is not None else dst
            self.push_undo()
            items.remove(src)
            self._prep_member(src, grp.style)
            grp.members.append(src)
            self.commit_roster(select_objs=[src])
            self.log(f"{self.entry_name(src)} now shares a slot (not saved yet)")

    # ------------------------------------------------------------- layout / preview
    def load_layout(self):
        sd = self.sysdef
        self._layout_loading = True
        try:
            if sd and sd.exists:
                rows = sd.nums("rows", 1, [2])[0]
                cols = sd.nums("columns", 1, [5])[0]
                pos = sd.nums("pos", 2, [90, 170])
                cell = sd.nums("cell.size", 2, [27, 27], repeat=True)
                sp = sd.nums("cell.spacing", 2, [2, 2], repeat=True)
                po = sd.nums("portrait.offset", 2, [0, 0])
                ps = sd.nums("portrait.scale", 2, [1, 1], repeat=True)
                vals = dict(rows=rows, cols=cols, pos_x=pos[0], pos_y=pos[1], cell_w=cell[0], cell_h=cell[1],
                            sp_x=sp[0], sp_y=sp[1], po_x=po[0], po_y=po[1], ps_x=ps[0], ps_y=ps[1])
                for k, v in vals.items():
                    self.lv[k].set(fmtnum(v))
                self.lv_showempty.set(sd.nums("showemptyboxes", 1, [0])[0] != 0)
                self.lv_moveempty.set(sd.nums("moveoveremptyboxes", 1, [0])[0] != 0)
                self.lv_wrap.set(sd.nums("wrapping", 1, [0])[0] != 0)
                overrides = sd.cell_overrides()
                skip = {tuple(int(x) for x in k.split("-")) for k in overrides
                        if "*" not in k and overrides[k].get("skip")}
                offsets = {}
                spr = sd.nums("portrait.spr", 2, [9000, 0])
                guides = {}
                for key, label in GUIDE_KEYS:
                    if key in sd.values:
                        guides[label] = tuple(sd.nums(key, 2, [0, 0]))
                self._fixed = {"localcoord": sd.localcoord, "skip": skip, "offsets": offsets,
                               "portrait_spr": (int(spr[0]), int(spr[1])), "guides": guides,
                               "overrides": overrides,
                               "tr_bg": sd.base_transform("cell.bg"), "tr_random": sd.base_transform("cell.random"),
                               "tr_portrait": sd.base_transform("portrait")}
                scales = {}
                for k in sd.values:
                    m = re.match(r"^(cell\.(?:bg|random|slot)|p[12]\.cursor\.[\w.]+?)\.(?:spr|anim)$", k)
                    if m and m.group(1) not in scales:
                        scales[m.group(1)] = tuple(sd.nums(m.group(1) + ".scale", 2, [1, 1], repeat=True))
                for pre in ("cell.bg", "cell.random"):
                    scales.setdefault(pre, tuple(self._fixed["tr_" + pre[5:]]["scale"]))
                self._fixed["scales"] = scales
                self._fixed["motif_sff"] = motif_sprite_path(self.game, sd)
                self._fixed["bg"] = select_bg_elements(sd)
                rgb = numlist(sd.ini.get("selectbgdef", "bgclearcolor", "0,0,0"), 3, [0, 0, 0])
                self._fixed["bgclear"] = "#%02x%02x%02x" % tuple(max(0, min(255, int(v))) for v in rgb)
                for key, name in (("cell.bg.spr", "cell_bg"), ("cell.random.spr", "cell_random")):
                    self._fixed[name] = tuple(int(v) for v in sd.nums(key, 2, [0, 0])) if key in sd.values else None
            else:
                self._fixed = {"localcoord": (320.0, 240.0), "skip": set(), "offsets": {},
                               "portrait_spr": (9000, 0), "guides": {}, "overrides": {}, "scales": {}}
            self._grid_undo = []
            self._focal_cache = None
            self._update_focal_info()
            self._loaded_layout = self._layout_strings()
        finally:
            self._layout_loading = False
        self.layout_dirty = False
        self.update_title()

    def _layout_strings(self):
        d = {k: v.get().strip() for k, v in self.lv.items()}
        d.update(showempty=self.lv_showempty.get(), moveempty=self.lv_moveempty.get(), wrap=self.lv_wrap.get())
        fx = getattr(self, "_fixed", None) or {}
        d["ovr"] = json.dumps({k: {p: format_override(p, v) for p, v in sorted(o.items())}
                               for k, o in sorted((fx.get("overrides") or {}).items())})
        d["scales"] = json.dumps({k: [fnum(v[0]), fnum(v[1])] for k, v in sorted((fx.get("scales") or {}).items())})
        return d

    # grid state: everything Move/Resize, Rows & Columns and Undo Grid touch
    GRID_NUM_KEYS = ("pos_x", "pos_y", "cell_w", "cell_h", "sp_x", "sp_y", "po_x", "po_y", "ps_x", "ps_y")

    def _grid_state(self):
        return {"lv": {k: _num(self.lv[k].get(), 0) for k in self.GRID_NUM_KEYS},
                "ovr": {k: dict(v) for k, v in (self._fixed.get("overrides") or {}).items()},
                "scales": dict(self._fixed.get("scales") or {})}

    def _set_grid_state(self, st):
        self._layout_loading = True
        try:
            for k, v in st["lv"].items():
                self.lv[k].set(fnum(v, 3))
        finally:
            self._layout_loading = False
        self._fixed["overrides"] = {k: dict(v) for k, v in st["ovr"].items() if v}
        self._fixed["scales"] = dict(st["scales"])
        for pre in ("cell.bg", "cell.random"):
            tr = self._fixed.get("tr_" + pre[5:])
            if tr is not None and pre in st["scales"]:
                tr["scale"] = tuple(st["scales"][pre])
        self._overrides_changed()

    def _overrides_changed(self):
        ov = self._fixed.get("overrides") or {}
        self._fixed["skip"] = {tuple(int(x) for x in k.split("-")) for k in ov if "*" not in k and ov[k].get("skip")}
        self._on_layout_change()

    def push_grid_undo(self):
        st = self._grid_state()
        stack = self.__dict__.setdefault("_grid_undo", [])
        if not stack or json.dumps(stack[-1], sort_keys=True, default=str) != json.dumps(st, sort_keys=True,
                                                                                        default=str):
            stack.append(st)
            del stack[:-60]

    def undo_grid(self):
        stack = getattr(self, "_grid_undo", [])
        if not stack:
            self.status_var.set("Nothing to undo in the grid (Reload goes back to the saved system.def)")
            return
        self._set_grid_state(stack.pop())
        self._refresh_rc_dialog()
        self.log("Undid the last grid change (not saved yet)")

    def reload_layout(self):
        if not self.game:
            return
        self.sysdef = SystemDef(self.game.system_def)
        self.load_layout()
        self.rebuild_roster()
        self.schedule_preview()
        self._refresh_rc_dialog()

    def _refresh_rc_dialog(self):
        d = getattr(self, "_rc_dialog", None)
        if d is not None:
            try:
                d.refresh()
            except tk.TclError:
                self._rc_dialog = None

    def _on_layout_change(self, *a):
        if self._layout_loading:
            return
        self.layout_dirty = self._layout_strings() != getattr(self, "_loaded_layout", None)
        self.update_title()
        self.schedule_preview(120, roster=True)
        d = getattr(self, "_rc_dialog", None)
        if d is not None:
            try:
                d.sync_counts()
            except tk.TclError:
                self._rc_dialog = None

    def current_layout(self):
        g = lambda k, d: _num(self.lv[k].get(), d)  # noqa: E731
        return {
            "rows": int(min(400, max(1, g("rows", 1)))), "cols": int(min(400, max(1, g("cols", 1)))),
            "pos": (g("pos_x", 0), g("pos_y", 0)), "cell": (max(1.0, g("cell_w", 27)), max(1.0, g("cell_h", 27))),
            "spacing": (g("sp_x", 0), g("sp_y", 0)), "pofs": (g("po_x", 0), g("po_y", 0)),
            "pscale": (g("ps_x", 1), g("ps_y", 1)), "showempty": self.lv_showempty.get(),
            "skip": self._fixed["skip"], "offsets": self._fixed["offsets"],
            "overrides": self._fixed.get("overrides", {}),
            "focal_rules": self.focal_rules()[0],
            "localcoord": self._fixed["localcoord"], "portrait_spr": self._fixed["portrait_spr"],
            "guides": self._fixed["guides"],
        }

    def apply_layout(self, res, scale_portraits=True):
        old = self.current_layout()
        self.lv["rows"].set(str(res["rows"]))
        self.lv["cols"].set(str(res["cols"]))
        self.lv["pos_x"].set(fmtnum(res["pos"][0]))
        self.lv["pos_y"].set(fmtnum(res["pos"][1]))
        self.lv["cell_w"].set(fmtnum(res["cell"][0]))
        self.lv["cell_h"].set(fmtnum(res["cell"][1]))
        self.lv["sp_x"].set(fmtnum(res["spacing"][0]))
        self.lv["sp_y"].set(fmtnum(res["spacing"][1]))
        if scale_portraits:
            fx = res["cell"][0] / old["cell"][0]
            fy = res["cell"][1] / old["cell"][1]
            self.lv["ps_x"].set(f"{old['pscale'][0] * fx:.3g}")
            self.lv["ps_y"].set(f"{old['pscale'][1] * fy:.3g}")
            self.lv["po_x"].set(fmtnum(round(old["pofs"][0] * fx)))
            self.lv["po_y"].set(fmtnum(round(old["pofs"][1] * fy)))
        self.log(f"Grid set to {res['rows']}×{res['cols']} — check the preview, then Save to system.def")

    def add_row(self):
        self.lv["rows"].set(str(int(_num(self.lv["rows"].get(), 1)) + 1))

    def add_col(self):
        self.lv["cols"].set(str(int(_num(self.lv["cols"].get(), 1)) + 1))

    def focal_rules(self):
        """("old" | "new", explanation) used for drawing tilt / perspective in the preview."""
        choice = self.settings.get("focal_rules", "auto")
        if choice in ("old", "new"):
            return choice, "chosen by you"
        ck = (str(self.game.root) if self.game else None,)
        cache = self.__dict__.get("_focal_cache")
        if not cache or cache[0] != ck:
            rules, why = detect_focal_rules(self.game) if self.game else (None, "no game")
            cache = (ck, rules, why)
            self._focal_cache = cache
        rules, why = cache[1], cache[2]
        if rules is None:
            return "old", why + " — assuming 1.0 (the latest release)"
        return rules, why

    def _update_focal_info(self):
        rules, why = self.focal_rules()
        name = "Ikemen GO 1.0 rules" if rules == "old" else "nightly rules"
        try:
            self.focal_info.configure(text=f"→ {name}  ({why})")
        except (tk.TclError, AttributeError):
            pass

    def _focal_rules_changed(self):
        inv = {v: k for k, v in FOCAL_RULE_LABELS.items()}
        self.settings["focal_rules"] = inv.get(self.v_focal.get(), "auto")
        self.settings.save()
        self._focal_cache = None
        self._update_focal_info()
        self.schedule_preview(10, roster=True)

    def convert_focal_dialog(self):
        if not self.require_game() or not self.sysdef or not self.sysdef.exists:
            return
        ls = engine_local_scale(self.sysdef.localcoord)
        win = tk.Toplevel(self)
        win.withdraw()
        win.title("Convert focal lengths")
        win.configure(bg=C["bg"])
        win.transient(self)
        body = ttk.Frame(win, padding=14)
        body.pack(fill="both", expand=True)
        ttk.Label(body, wraplength=520, justify="left", text=(
            "Ikemen GO changed what \"focallength\" means on Dec 6 2026. Ikemen GO 1.0 counts it in 320×240 game "
            f"units; newer nightly builds count it in this screenpack's own units ({int(self.sysdef.localcoord[0])}×"
            f"{int(self.sysdef.localcoord[1])}), so the same number gives a {fnum(ls, 3)}× stronger perspective "
            "on nightly.\n\nConvert every focallength in this system.def so the screenpack looks the way it was "
            "made, on the engine you use now. Backgrounds ([...BG] sections) aren't touched. A backup is made first.")
                  ).pack(anchor="w")
        choice = tk.StringVar(value="to_old" if self.focal_rules()[0] == "old" else "to_new")
        ttk.Radiobutton(body, variable=choice, value="to_old",
                        text=f"It was made for nightly → make it look the same on Ikemen GO 1.0 (÷ {fnum(ls, 3)})"
                        ).pack(anchor="w", pady=(10, 2))
        ttk.Radiobutton(body, variable=choice, value="to_new",
                        text=f"It was made for 1.0 → make it look the same on nightly (× {fnum(ls, 3)})"
                        ).pack(anchor="w")
        bar = ttk.Frame(body)
        bar.pack(fill="x", pady=(12, 0))

        def go():
            win.destroy()
            self.convert_focal_lengths(choice.get())
        ttk.Button(bar, text="Cancel", command=win.destroy).pack(side="right")
        ttk.Button(bar, text="Convert", style="Accent.TButton", command=go).pack(side="right", padx=(0, 6))
        center_on(win, self)
        win.deiconify()

    def convert_focal_lengths(self, direction):
        """Multiply (to_new) or divide (to_old) every non-zero focallength in system.def by the localcoord scale."""
        sd = self.sysdef
        if not sd or not sd.exists:
            return 0
        if self.layout_dirty:
            if not messagebox.askyesno("Convert focal lengths", "The grid has unsaved changes. Save them to "
                                       "system.def first? (Needed before converting.)", parent=self):
                return 0
            if not self.save_layout(confirm=False):
                return 0
        ls = engine_local_scale(sd.localcoord)
        k = ls if direction == "to_new" else 1.0 / ls
        tf = sd.tf
        section, n = "", 0
        for i, line in enumerate(tf.lines):
            body, comment = split_comment(line)
            m = re.match(r"^\s*\[(.+?)\]", body)
            if m:
                section = m.group(1).strip().lower()
                continue
            if "=" not in body or "bg" in section:
                continue
            key, val = body.split("=", 1)
            if not re.fullmatch(r"(?:.*\.)?focallength", key.strip().lower()):
                continue
            try:
                f = float(val.strip().split(",")[0])
            except ValueError:
                continue
            if f == 0:
                continue
            prefix = body[:body.index("=") + 1]
            v = f * k
            v = round(v, 2) if abs(v - round(v, 2)) < 0.0015 else round(v, 4)
            tf.lines[i] = prefix + " " + fnum(v, 4) + comment
            n += 1
        if not n:
            messagebox.showinfo("Convert focal lengths", "This system.def has no focal lengths to convert.", parent=self)
            return 0
        try:
            make_backup(sd.path, self.game.root, self.settings.get("max_backups", 30))
            tf.save()
        except OSError as e:
            messagebox.showerror("Convert focal lengths", f"Couldn't save system.def:\n{e}", parent=self)
            return 0
        self.sysdef = SystemDef(self.game.system_def)
        self.load_layout()
        self.rebuild_roster()
        self.schedule_preview()
        self._refresh_rc_dialog()
        word = "Ikemen GO 1.0" if direction == "to_old" else "nightly"
        self.log(f"Converted {n} focal length(s) in {self.game.rel(sd.path)} for {word} "
                 f"({'÷' if direction == 'to_old' else '×'} {fnum(ls, 3)})", "ok")
        return n

    def _place_select_sash(self):
        """Give the grid settings their full height when the window has room; otherwise split it, and the
        settings scroll."""
        try:
            pane, (_gsc, ginner) = self._sel_pane, self._grid_scroll
            total = int(pane.winfo_height())
            need = int(ginner.winfo_reqheight()) + 4
            if total < 50 or need < 20:
                return
            pane.sashpos(0, max(int(total * 0.45), total - need))
        except (tk.TclError, TypeError, ValueError, AttributeError):
            pass

    def rows_cols_dialog(self):
        if not self.select:
            return
        d = getattr(self, "_rc_dialog", None)
        if d is not None:
            try:
                d.lift()
                d.focus_set()
                return
            except tk.TclError:
                pass
        self._rc_dialog = RowsColsDialog(self)

    def autofit_dialog(self):
        if not self.select:
            return
        AutoFitDialog(self, self.current_layout(), len(self.select.slots()))

    def save_layout(self, confirm=True):
        if not self.game:
            return False
        if not self.sysdef or not self.sysdef.exists:
            messagebox.showerror("system.def", "No system.def was found, so the grid can't be saved.\n"
                                               "Use Paths… to point to your screenpack's system.def.", parent=self)
            return False
        L = self.current_layout()
        sx, sy = L["spacing"]
        spacing = fmtnum(sx) if sx == sy else f"{fmtnum(sx)},{fmtnum(sy)}"
        if sx != sy and not self.game.is_ikemen:
            spacing = fmtnum(sx)
            self.log("MUGEN only supports one cell.spacing value; using Spacing X.", "warn")
        new = {
            "rows": str(L["rows"]), "columns": str(L["cols"]),
            "pos": f"{fmtnum(L['pos'][0])},{fmtnum(L['pos'][1])}",
            "cell.size": f"{max(1, round(L['cell'][0]))},{max(1, round(L['cell'][1]))}", "cell.spacing": spacing,
            "portrait.offset": f"{fmtnum(L['pofs'][0])},{fmtnum(L['pofs'][1])}",
            "portrait.scale": f"{fmtnum(L['pscale'][0])},{fmtnum(L['pscale'][1])}",
            "showemptyboxes": "1" if self.lv_showempty.get() else "0",
            "moveoveremptyboxes": "1" if self.lv_moveempty.get() else "0",
            "wrapping": "1" if self.lv_wrap.get() else "0",
        }
        defaults = {"portrait.offset": "0,0", "portrait.scale": "1,1", "showemptyboxes": "0",
                    "moveoveremptyboxes": "0", "wrapping": "0"}
        sd = self.sysdef

        def numlist(t):
            out = []
            for x in re.split(r"[,\s]+", split_comment(t or "")[0].strip()):
                if x:
                    try:
                        out.append(float(x))
                    except ValueError:
                        return None
            return out

        def same(a, b):
            na, nb = numlist(a), numlist(b)
            if na is None or nb is None or not na or not nb:
                return re.sub(r"\s+", "", a or "") == re.sub(r"\s+", "", b or "")
            if len(na) == 1 and len(nb) > 1:
                na = na * len(nb)
            if len(nb) == 1 and len(na) > 1:
                nb = nb * len(na)
            return na[:len(nb)] == nb[:len(na)]

        changes = {}
        for k, v in new.items():
            old = sd.values.get(k)
            if old is None:
                if not same(v, defaults.get(k, "")):
                    changes[k] = v
            elif not same(old, v):
                changes[k] = v
        for pre, v in (self._fixed.get("scales") or {}).items():
            key = pre + ".scale"
            cur = sd.nums(key, 2, [1, 1], repeat=True)
            if abs(cur[0] - v[0]) > 1e-6 or abs(cur[1] - v[1]) > 1e-6:
                changes[key] = f"{fnum(v[0])}, {fnum(v[1])}"
        ovr_sets, ovr_dels = override_changes(sd.cell_overrides(), self._fixed.get("overrides") or {})
        changes.update(ovr_sets)
        for side in ("p1", "p2"):
            key = f"{side}.cursor.startcell"
            if key in sd.values:
                rc = sd.nums(key, 2, [0, 0])
                if rc[0] >= L["rows"] or rc[1] >= L["cols"]:
                    changes[key] = f"{min(int(rc[0]), L['rows'] - 1)},{min(int(rc[1]), L['cols'] - 1)}"
        if not changes and not ovr_dels:
            self.layout_dirty = False
            self.update_title()
            self.status_var.set("The grid in system.def is already up to date")
            return True
        lines = [f"  {k} = {v}" for k, v in changes.items()] + [f"  remove {k}" for k in ovr_dels]
        if len(lines) > 24:
            lines = lines[:22] + [f"  …and {len(lines) - 22} more"]
        if confirm and not messagebox.askyesno(
                "Save grid", "Write these values to\n" + str(sd.path) + "\n\n" +
                "\n".join(lines) + "\n\nA backup is made first.", parent=self):
            return False
        try:
            for k in ovr_dels:
                sd.remove(k)
            for k, v in changes.items():
                sd.set(k, v)
            sd.save(self.game.root, self.settings.get("max_backups", 30))
        except OSError as e:
            messagebox.showerror("Save", f"Couldn't save system.def:\n{e}", parent=self)
            return False
        summary = ", ".join(f"{k}={v}" for k, v in list(changes.items())[:12])
        extra = len(changes) - 12 + len(ovr_dels)
        self.log(f"Saved the select grid to {self.game.rel(sd.path)}: " + summary +
                 (f" (+{extra} more)" if extra > 0 else ""), "ok")
        self._loaded_layout = self._layout_strings()
        self.layout_dirty = False
        self.update_title()
        return True

    def _preview_opts_changed(self):
        self.schedule_preview(10)

    def schedule_preview(self, delay=60, roster=False):
        if self._preview_job:
            self.after_cancel(self._preview_job)
        self._preview_job = self.after(delay, lambda: self.draw_preview(roster))

    def _poll(self):
        while True:
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                self.log(f"Error: {e}", "err")
        try:
            if self.portraits.poll():
                if self.nb.index(self.nb.select()) == 2:
                    self.schedule_preview(150)
                self._refresh_detail_portrait()
        finally:
            self.after(150, self._poll)

    def _quad(self, x, y, w, h, t, lw, lh, X, Y):
        """Canvas corners of a w x h box drawn at (x, y) with transform t (rotation / projection / facing)."""
        if not needs_warp(t):
            return [(X(x), Y(y)), (X(x + w * t["scale"][0]), Y(y)),
                    (X(x + w * t["scale"][0]), Y(y + h * t["scale"][1])), (X(x), Y(y + h * t["scale"][1]))]
        hm = sprite_homography(x, y, 0, 0, t, lw, lh)
        pts = []
        for u, v in ((0, 0), (w, 0), (w, h), (0, h)):
            p = apply_h(hm, u, v)
            if p is None or p[2] <= 0:
                return [(X(x), Y(y)), (X(x + w), Y(y)), (X(x + w), Y(y + h)), (X(x), Y(y + h))]
            pts.append((X(p[0]), Y(p[1])))
        return pts

    def _draw_sprite(self, cv, key, data, px, py, t, s, X, Y, lw, lh):
        """Draw a sprite like Ikemen does: axis at (px, py), scaled, and when needed rotated / flipped /
        perspective-projected (warped onto its real shape). Returns True when something was drawn."""
        w, h, rgba, ax, ay = data
        sx, sy = t["scale"]
        if sx == 0 or sy == 0:
            return False
        if not needs_warp(t) and sx > 0 and sy > 0:
            tw, th = max(1, min(6000, round(w * sx * s))), max(1, min(6000, round(h * sy * s)))
            pk = (key, tw, th)
            ph = self._photo_cache.get(pk)
            if ph is None:
                try:
                    ph = rgba_photo(w, h, rgba, tw, th)
                except tk.TclError:
                    return False
                self._photo_cache[pk] = ph
            cv.create_image(X(px - ax * sx), Y(py - ay * sy), image=ph, anchor="nw")
            return True
        hm = sprite_homography(px, py, ax, ay, t, lw, lh)
        corners = [apply_h(hm, u, v) for u, v in ((0, 0), (w, 0), (w, h), (0, h))]
        if any(cn is None or cn[2] <= 0 for cn in corners):
            return False
        hinv = inv3(hm)
        if hinv is None:
            return False
        mx, my = min(cn[0] for cn in corners), min(cn[1] for cn in corners)
        bw = max(1, math.ceil((max(cn[0] for cn in corners) - mx) * s))
        bh = max(1, math.ceil((max(cn[1] for cn in corners) - my) * s))
        if bw * bh > 16_000_000:
            return False
        limit = getattr(self, "_warp_limit", 4000)
        m = math.ceil(math.sqrt(bw * bh / limit)) if bw * bh > limit else 1
        rw, rh = max(1, math.ceil(bw / m)), max(1, math.ceil(bh / m))
        pk = (key, "warp", tuple(round(v, 5) for row in hm for v in row), round(s, 5), rw, rh, m)
        ph = self._photo_cache.get(pk)
        if ph is None:
            px_ = warp_rgba(w, h, rgba, hinv, mx, my, rw, rh, m / s)
            try:
                ph = tk.PhotoImage(data=base64.b64encode(png_encode_rgba(rw, rh, px_)).decode("ascii"),
                                   format="png")
            except tk.TclError:
                return False
            if m > 1:
                ph = ph.zoom(m)
            self._photo_cache[pk] = ph
        cv.create_image(X(mx), Y(my), image=ph, anchor="nw")
        return True

    def _portrait_data(self, ci, L):
        sff = ci.sprite_path()
        if not sff:
            return None, None
        g, n = L["portrait_spr"]
        key = (str(sff), g, n)
        data = self.portraits.get(key)
        if data is None:
            self.portraits.request(key, str(sff), str(ci.act_path() or ""), g, n)
        return key, (data or None)

    def _portrait_image(self, ci, L, s, cw, ch):
        sff = ci.sprite_path()
        if not sff:
            return None
        g, n = L["portrait_spr"]
        key = (str(sff), g, n)
        data = self.portraits.get(key)
        if data is None:
            self.portraits.request(key, str(sff), str(ci.act_path() or ""), g, n)
            return None
        if data is False:
            return None
        w, h, rgba, ax, ay = data
        if self.v_fit_p.get():
            k = min(cw / w, ch / h)
            kx = ky = k
            ax = ay = 0
        else:
            cs = (_num(ci.info.get("portraitscale"), 0) or 1.0) * L["localcoord"][0] / (ci.localcoord_w() or 320.0)
            kx, ky = L["pscale"][0] * cs * s, L["pscale"][1] * cs * s
        tw, th = max(1, min(1024, round(w * kx))), max(1, min(1024, round(h * ky)))
        pk = (key, tw, th)
        ph = self._photo_cache.get(pk)
        if ph is None:
            try:
                ph = rgba_photo(w, h, rgba, tw, th)
            except tk.TclError:
                return None
            self._photo_cache[pk] = ph
        return ph, ax * kx, ay * ky

    # preview mouse
    def backups_dialog(self):
        if self.require_game():
            BackupsDialog(self)


def main():
    if IS_WIN:
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001
            pass
    files = [a for a in sys.argv[1:] if Path(a).exists()]
    app = App(files)
    app.mainloop()


if __name__ == "__main__":
    main()
