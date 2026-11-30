"""定位 Antigravity 客户端。

只认"旁边确实躺着 resources/bin/language_server"的可执行文件，
避免把同名的其他程序（比如某个叫 Antigravity 的小工具）当成目标。
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import struct
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

_WRAPPER_RE = re.compile(r"(launcher|proxy)", re.IGNORECASE)


@dataclass(frozen=True)
class Client:
    exe: Path
    language_server: Path
    root: Path
    source: str

    @property
    def display_root(self) -> str:
        return str(self.root)


@dataclass(frozen=True)
class CliTool:
    exe: Path
    source: str


_LS_PREFIX = "language_server"
_NON_LS_SUFFIXES = frozenset({
    ".log", ".txt", ".json", ".md", ".yml", ".yaml", ".conf", ".cfg",
    ".map", ".pdb", ".dll", ".so", ".dylib", ".sh", ".bat", ".cmd",
})


def _ls_filename() -> str:
    return "language_server.exe" if os.name == "nt" else "language_server"


def _is_ls_binary(path: Path, is_win: bool | None = None) -> bool:
    """判断文件名是否为 language_server 可执行文件（兼容带架构后缀的命名）。"""
    win = (os.name == "nt") if is_win is None else is_win
    low = path.name.lower()
    if not low.startswith(_LS_PREFIX):
        return False
    rest = low[len(_LS_PREFIX):]
    if rest and rest[0] not in (".", "_", "-"):
        return False
    if win:
        return path.suffix.lower() == ".exe"
    return path.suffix.lower() not in _NON_LS_SUFFIXES


def language_server_for(exe: Path) -> Path | None:
    """客户端根目录下必须存在 resources/bin/language_server* 可执行文件，才算认对了。"""
    ls_name = _ls_filename()
    bin_dirs = (
        exe.parent / "resources" / "bin",
        # macOS .app: Contents/MacOS/<exec> -> Contents/Resources/bin/language_server*
        exe.parent.parent / "Resources" / "bin",
    )
    for bin_dir in bin_dirs:
        exact = bin_dir / ls_name
        if exact.is_file():
            return exact
        if not bin_dir.is_dir():
            continue
        try:
            matches = [p for p in sorted(bin_dir.iterdir()) if p.is_file() and _is_ls_binary(p)]
        except OSError:
            continue
        if not matches:
            continue
        if os.name != "nt":
            # POSIX 下优先挑带可执行权限的二进制
            exec_matches = [p for p in matches if os.access(p, os.X_OK)]
            if exec_matches:
                return exec_matches[0]
        return matches[0]
    return None


def _win_candidates() -> list[Path]:
    out: list[Path] = []
    local = os.environ.get("LOCALAPPDATA")
    if local:
        programs = Path(local) / "Programs"
        if programs.is_dir():
            try:
                for child in sorted(programs.iterdir()):
                    if child.is_dir() and "antigravity" in child.name.lower():
                        out.append(child / "Antigravity.exe")
            except OSError:
                pass
        # 兜底：目录名被改过也能命中
        out.append(programs / "antigravity" / "Antigravity.exe")
    for env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432"):
        base = os.environ.get(env)
        if not base:
            continue
        for name in ("Antigravity", "antigravity"):
            out.append(Path(base) / name / "Antigravity.exe")
    return out


def _mac_bundle_exec(app: Path) -> Path | None:
    exe_name = "Antigravity"
    plist = app / "Contents" / "Info.plist"
    try:
        import plistlib

        with plist.open("rb") as fh:
            meta = plistlib.load(fh)
        exe_name = meta.get("CFBundleExecutable") or exe_name
    except Exception:
        pass
    cand = app / "Contents" / "MacOS" / exe_name
    return cand if cand.is_file() else None


def _mac_candidates() -> list[Path]:
    roots = [Path("/Applications"), Path.home() / "Applications"]
    out: list[Path] = []
    for r in roots:
        if not r.is_dir():
            continue
        try:
            entries = sorted(r.iterdir())
        except OSError:
            continue
        for app in entries:
            if not app.is_dir() or app.suffix.lower() != ".app":
                continue
            if "antigrav" not in app.name.lower() or _WRAPPER_RE.search(app.name):
                continue
            exec_path = _mac_bundle_exec(app)
            if exec_path:
                out.append(exec_path)
    try:
        res = subprocess.run(
            ["mdfind", 'kMDItemFSName == "Antigravity.app"'],
            capture_output=True, text=True, timeout=4,
        )
        for line in res.stdout.splitlines():
            app = Path(line.strip())
            if app.is_dir() and not _WRAPPER_RE.search(app.name):
                exec_path = _mac_bundle_exec(app)
                if exec_path:
                    out.append(exec_path)
    except Exception:  # noqa: BLE001
        pass
    return out


def _linux_candidates() -> list[Path]:
    out = [
        Path("/opt/antigravity/antigravity"),
        Path("/opt/Antigravity/antigravity"),
        Path("/usr/share/antigravity/antigravity"),
        Path("/usr/bin/antigravity"),
        Path("/usr/local/bin/antigravity"),
        Path.home() / ".local" / "share" / "antigravity" / "antigravity",
        Path.home() / ".local" / "bin" / "antigravity",
    ]
    for d in (Path.home() / ".local" / "share" / "applications", Path("/usr/share/applications")):
        if not d.is_dir():
            continue
        try:
            files = sorted(d.iterdir())
        except OSError:
            continue
        for f in files:
            if "antigrav" not in f.name.lower() or f.suffix != ".desktop" or _WRAPPER_RE.search(f.name):
                continue
            try:
                for line in f.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.startswith("Exec="):
                        tokens = shlex.split(line[5:].strip())
                        if tokens:
                            out.append(Path(tokens[0]))
                        break
            except OSError:
                pass
    return out


def candidates() -> list[Path]:
    if sys.platform.startswith("win"):
        raw = _win_candidates()
    elif sys.platform == "darwin":
        raw = _mac_candidates()
    else:
        raw = _linux_candidates()

    seen: set[str] = set()
    uniq: list[Path] = []
    for p in raw:
        key = str(p).lower()
        if key in seen:
            continue
        seen.add(key)
        uniq.append(p)
    return uniq


def locate(saved: str | None = None) -> tuple[Client | None, list[str]]:
    """返回 (客户端, 探测记录)。探测记录用于在界面上解释"为什么没找到"。"""
    notes: list[str] = []

    if saved:
        exe = Path(saved)
        if exe.is_file():
            ls = language_server_for(exe)
            if ls:
                return Client(exe=exe, language_server=ls, root=exe.parent, source="记忆路径"), notes
            notes.append(f"记忆路径缺少 language_server：{exe}")
        else:
            notes.append(f"记忆路径已失效：{exe}")

    for exe in candidates():
        if not exe.is_file():
            continue
        ls = language_server_for(exe)
        if ls:
            return Client(exe=exe, language_server=ls, root=exe.parent, source="自动扫描"), notes
        notes.append(f"命中同名程序但非目标（无 language_server）：{exe}")

    return None, notes


def _cli_filename() -> str:
    return "agy.exe" if sys.platform.startswith("win") else "agy"


def _cli_candidates() -> list[Path]:
    name = _cli_filename()
    out: list[Path] = []
    local = os.environ.get("LOCALAPPDATA")
    if local:
        out.append(Path(local) / "agy" / "bin" / name)
    home = Path.home()
    out.append(home / ".agy" / "bin" / name)
    out.append(home / ".local" / "bin" / name)
    if not sys.platform.startswith("win"):
        out.append(Path("/usr/local/bin") / name)
    return out


def locate_cli(saved: str | None = None) -> tuple[CliTool | None, list[str]]:
    """定位 Antigravity CLI（agy / agy.exe）。"""
    notes: list[str] = []
    if saved:
        exe = Path(saved)
        if exe.is_file():
            return CliTool(exe=exe, source="记忆路径"), notes
        notes.append(f"记忆的 CLI 路径已失效：{exe}")

    for cand in _cli_candidates():
        if cand.is_file():
            return CliTool(exe=cand, source="自动扫描"), notes

    which_hit = shutil.which(_cli_filename())
    if which_hit:
        exe = Path(which_hit)
        if exe.is_file():
            return CliTool(exe=exe, source="PATH"), notes

    return None, notes


# --------------------------------------------------------------------------- #
# Windows .lnk 快捷方式参数读取（纯 Python MS-SHLLINK 解析）
# --------------------------------------------------------------------------- #

_LNK_CLSID = bytes.fromhex("0114020000000000c000000000000046")


def _decode_utf16_z(buf: bytes) -> str:
    chars: list[bytes] = []
    for i in range(0, len(buf) - 1, 2):
        pair = buf[i:i + 2]
        if pair == b"\x00\x00":
            break
        chars.append(pair)
    return b"".join(chars).decode("utf-16-le", "replace")


def _decode_ansi_z(buf: bytes) -> str:
    end = buf.find(b"\x00")
    chunk = buf if end == -1 else buf[:end]
    encoding = "mbcs" if os.name == "nt" else "latin-1"
    return chunk.decode(encoding, "replace")


def parse_windows_lnk(path: Path) -> tuple[str, str] | None:
    """解析 Windows .lnk 二进制快捷方式，返回 (目标路径, 启动参数) 或 None。"""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if len(data) < 76:
        return None
    hdr_size, = struct.unpack_from("<I", data, 0)
    if hdr_size != 0x4C or data[4:20] != _LNK_CLSID:
        return None

    flags, = struct.unpack_from("<I", data, 20)
    pos = 76

    if flags & 0x01:  # HasLinkTargetIDList
        if pos + 2 > len(data):
            return None
        id_size, = struct.unpack_from("<H", data, pos)
        pos += 2 + id_size
        if pos > len(data):
            return None

    target = ""
    if flags & 0x02:  # HasLinkInfo
        if pos + 12 > len(data):
            return None
        li_size, li_hdr_size, li_flags = struct.unpack_from("<III", data, pos)
        if li_size < 12 or pos + li_size > len(data):
            return None
        if li_flags & 0x01:  # VolumeIDAndLocalBasePath
            if li_hdr_size >= 0x24 and pos + 32 <= pos + li_size:
                off, = struct.unpack_from("<I", data, pos + 28)
                if 0 < off < li_size:
                    target = _decode_utf16_z(data[pos + off:pos + li_size])
            if not target and li_hdr_size >= 0x1C and pos + 20 <= pos + li_size:
                off, = struct.unpack_from("<I", data, pos + 16)
                if 0 < off < li_size:
                    target = _decode_ansi_z(data[pos + off:pos + li_size])
        pos += li_size

    is_unicode = bool(flags & 0x80)

    def read_str() -> str:
        nonlocal pos
        if pos + 2 > len(data):
            return ""
        cnt, = struct.unpack_from("<H", data, pos)
        pos += 2
        nbytes = cnt * 2 if is_unicode else cnt
        if pos + nbytes > len(data):
            pos = len(data)
            return ""
        raw = data[pos:pos + nbytes]
        pos += nbytes
        encoding = "utf-16-le" if is_unicode else ("mbcs" if os.name == "nt" else "latin-1")
        return raw.decode(encoding, "replace")

    if flags & 0x04:  # HasName
        read_str()
    rel = read_str() if (flags & 0x08) else ""
    if flags & 0x10:  # HasWorkingDir
        read_str()
    args = read_str() if (flags & 0x20) else ""
    if flags & 0x40:  # HasIconLocation
        read_str()

    if not target:
        while pos + 4 <= len(data):
            block_size, = struct.unpack_from("<I", data, pos)
            if block_size < 4 or pos + block_size > len(data):
                break
            if block_size >= 788:
                sig, = struct.unpack_from("<I", data, pos + 4)
                if sig == 0xA0000001:  # EnvironmentVariableDataBlock
                    cand = _decode_utf16_z(data[pos + 268:pos + 788])
                    if not cand:
                        cand = _decode_ansi_z(data[pos + 8:pos + 268])
                    if cand:
                        target = os.path.expandvars(cand)
                        break
            pos += block_size

    if not target and rel:
        target = str(path.parent / rel)

    return target.strip(), args.strip()


def _windows_shortcut_dirs() -> list[Path]:
    raw: list[Path] = []
    try:
        import winreg

        shell_folders = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, shell_folders) as key:
            desktop_raw, _ = winreg.QueryValueEx(key, "Desktop")
            if desktop_raw:
                raw.append(Path(os.path.expandvars(str(desktop_raw))))
    except OSError:
        pass

    raw.append(Path.home() / "Desktop")
    appdata = os.environ.get("APPDATA")
    if appdata:
        raw.append(Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
        raw.append(
            Path(appdata)
            / "Microsoft"
            / "Internet Explorer"
            / "Quick Launch"
            / "User Pinned"
            / "TaskBar"
        )
    public_dir = os.environ.get("PUBLIC")
    if public_dir:
        raw.append(Path(public_dir) / "Desktop")
    program_data = os.environ.get("PROGRAMDATA")
    if program_data:
        raw.append(Path(program_data) / "Microsoft" / "Windows" / "Start Menu" / "Programs")

    uniq: list[Path] = []
    seen: set[str] = set()
    for d in raw:
        key = os.path.normcase(os.path.normpath(str(d)))
        if key in seen or not d.is_dir():
            continue
        seen.add(key)
        uniq.append(d)
    return uniq


def _norm_path_variants(p: Path) -> set[str]:
    variants = {os.path.normcase(os.path.normpath(os.path.abspath(str(p))))}
    try:
        variants.add(os.path.normcase(os.path.normpath(str(p.resolve()))))
    except OSError:
        pass
    return variants


def _iter_antigravity_lnks(search_dirs: list[Path]) -> list[Path]:
    found: list[Path] = []
    seen: set[str] = set()

    def push(lnk: Path) -> None:
        if lnk.suffix.lower() != ".lnk" or not lnk.is_file():
            return
        stem = lnk.stem.lower()
        if "antigrav" not in stem or _WRAPPER_RE.search(stem):
            return
        key = os.path.normcase(os.path.normpath(str(lnk)))
        if key not in seen:
            seen.add(key)
            found.append(lnk)

    for root in search_dirs:
        if not root.is_dir():
            continue
        try:
            entries = sorted(root.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.is_file():
                push(entry)
            elif entry.is_dir():
                try:
                    for sub in sorted(entry.iterdir()):
                        if sub.is_file():
                            push(sub)
                except OSError:
                    continue
    return found


def discover_shortcut_args(
    exe: Path,
    search_dirs: list[Path] | None = None,
) -> tuple[list[str], Path | None]:
    """扫描桌面/开始菜单快捷方式，自动沿用目标指向同一客户端的启动参数。"""
    from . import store

    if search_dirs is None:
        if not sys.platform.startswith("win"):
            return [], None
        dirs = _windows_shortcut_dirs()
    else:
        dirs = search_dirs

    exe_variants = _norm_path_variants(exe)
    for lnk in _iter_antigravity_lnks(dirs):
        parsed = parse_windows_lnk(lnk)
        if not parsed:
            continue
        target_raw, raw_args = parsed
        if not target_raw or not raw_args:
            continue
        if not (_norm_path_variants(Path(target_raw)) & exe_variants):
            continue
        args = store.merge_extra_args(store.normalize_extra_args(raw_args), [])
        if args:
            return args, lnk
    return [], None
