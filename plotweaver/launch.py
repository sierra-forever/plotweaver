"""Starting other programs (FocusWriter, the default app for a file, the file manager).

A packaged Plotweaver (PyInstaller, and the AppImage built from it) points LD_LIBRARY_PATH and
Qt's plugin paths at its own bundled Qt. Anything started with that environment inherits it, and
another Qt program such as FocusWriter then loads Plotweaver's Qt instead of the system's and
dies at once ("symbol lookup error"). So outside programs get the environment as it was before
the bundle changed it."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

# variables the PyInstaller bootloader or its Qt runtime hooks may set or extend
_PATH_VARS = ("LD_LIBRARY_PATH", "LD_PRELOAD", "QT_PLUGIN_PATH", "QML2_IMPORT_PATH",
              "QML_IMPORT_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH", "QTWEBENGINEPROCESS_PATH",
              "GIO_MODULE_DIR", "GDK_PIXBUF_MODULE_FILE", "GTK_PATH", "FONTCONFIG_FILE",
              "FONTCONFIG_PATH", "SSL_CERT_FILE", "SSL_CERT_DIR", "PYTHONHOME", "PYTHONPATH",
              "TCL_LIBRARY", "TK_LIBRARY")


def _bundle_dirs() -> list[str]:
    dirs = []
    for d in (getattr(sys, "_MEIPASS", None), os.environ.get("APPDIR")):
        if d:
            dirs.append(os.path.realpath(d))
    if getattr(sys, "frozen", False):
        dirs.append(os.path.realpath(os.path.dirname(sys.executable)))
    return dirs


def external_env() -> dict[str, str]:
    """The environment to start other programs with."""
    env = dict(os.environ)
    if not getattr(sys, "frozen", False):
        return env
    bundles = _bundle_dirs()

    def inside(p: str) -> bool:
        rp = os.path.realpath(p) if p else p
        return any(rp == b or rp.startswith(b + os.sep) for b in bundles)

    for var in _PATH_VARS:
        orig = env.pop(var + "_ORIG", None)   # PyInstaller keeps the pre-launch value here
        if orig is not None:
            env[var] = orig
            continue
        if var not in env:
            continue
        kept = [p for p in env[var].split(os.pathsep) if p and not inside(p)]
        if kept:
            env[var] = os.pathsep.join(kept)
        else:
            del env[var]
    # PATH: only drop entries inside the bundle (Windows' PySide6 hook prepends one)
    if "PATH" in env:
        env["PATH"] = os.pathsep.join(p for p in env["PATH"].split(os.pathsep)
                                      if p and not inside(p))
    return env


def start(args: list[str]) -> tuple[subprocess.Popen, Path]:
    """Start a program detached from Plotweaver's bundle. Returns the process and a file that
    collects its error output, for checking whether it died straight away."""
    fd, log = tempfile.mkstemp(prefix="plotweaver-launch-", suffix=".log")
    kw = {}
    if sys.platform.startswith("win"):
        kw["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0) | \
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kw["start_new_session"] = True
    with os.fdopen(fd, "wb") as err:
        p = subprocess.Popen(args, env=external_env(), stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=err, **kw)
    return p, Path(log)


def open_with_default_app(path: Path) -> bool:
    """Open a file or folder in its default app with a clean environment. Returns False when
    the caller should fall back to QDesktopServices (Windows, macOS, or no xdg-open)."""
    if sys.platform.startswith(("win", "darwin")) or not getattr(sys, "frozen", False):
        return False
    try:
        start(["xdg-open", str(path)])
        return True
    except OSError:
        return False


def failure_text(p: subprocess.Popen, log: Path) -> str | None:
    """If the program has already exited with an error, what it said; otherwise None."""
    code = p.poll()
    text = None
    if code not in (None, 0):
        try:
            tail = log.read_text(errors="replace").strip().splitlines()[-3:]
        except OSError:
            tail = []
        text = f"exited with code {code}" + (": " + " ".join(tail) if tail else "")
    try:
        log.unlink()   # fine on Linux even while it's still open; Windows may refuse, harmlessly
    except OSError:
        pass
    return text
