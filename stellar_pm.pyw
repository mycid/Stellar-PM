"""Stellar PM - desktop launcher.

Double-click the "Stellar PM" shortcut (it runs this file with pythonw, so no black window):
  1. starts the board's local server in the background (unless it is already running),
  2. opens Stellar PM in its own app window (Microsoft Edge or Chrome in app mode, with its own profile), and
  3. stops the server again when you close that window.
It also makes sure the reminders (stellar_reminders.pyw) are running; they keep running after you close it.
An argument like #task/<id> opens Stellar PM at that card (used by the reminder windows).
Nothing is sent anywhere: the server only listens on this computer (127.0.0.1). Log: data/stellar_pm.log
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
APP_ID = "StellarPM.Board"
PROFILE = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "StellarPM", "browser")
DATA = os.path.abspath(os.environ.get("STELLAR_DATA_DIR") or os.path.join(HERE, "data"))
os.makedirs(DATA, exist_ok=True)
if sys.executable.lower().endswith("pythonw.exe") or not sys.stdout:
    _log = open(os.path.join(DATA, "stellar_pm.log"), "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = _log  # pythonw has no console


def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


def port() -> int:
    try:
        return int(os.environ.get("PORT") or 8765)
    except ValueError:
        return 8765


def server_up(p: int) -> bool:
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{p}/health", timeout=1.5)
        return True
    except urllib.error.HTTPError:
        return True
    except OSError:
        return False


def find_browser() -> str | None:
    env = os.environ
    cands = []
    for base in (env.get("ProgramFiles(x86)"), env.get("ProgramFiles"), env.get("LOCALAPPDATA")):
        if base:
            cands += [os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"),
                      os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")]
    if sys.platform == "darwin":
        cands += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                  "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
    for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
        for d in os.environ.get("PATH", "").split(os.pathsep):
            cands.append(os.path.join(d, name))
    return next((c for c in cands if os.path.isfile(c)), None)


def window_open() -> bool:
    """The app window's browser profile is locked while any Stellar PM window is open."""
    lock = os.path.join(PROFILE, "lockfile")
    if not os.path.exists(lock):
        return False
    try:
        with open(lock, "a"):
            return False
    except OSError:
        return True


def message(text: str):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "Stellar PM", 0x40)
    except Exception:  # not on Windows
        log(text)


def start_reminders():
    """The reminders run in their own background process, so they keep working after this window is closed.
    Usually already started at sign-in; a second copy exits at once."""
    script = os.path.join(HERE, "stellar_reminders.pyw")
    if not os.path.isfile(script):
        return
    exe = sys.executable
    if exe.lower().endswith("python.exe") and os.path.isfile(exe[:-10] + "pythonw.exe"):
        exe = exe[:-10] + "pythonw.exe"
    try:
        subprocess.Popen([exe, script], cwd=HERE, creationflags=0x08000000 if os.name == "nt" else 0)
    except OSError as ex:
        log(f"reminders not started: {ex}")


def main():
    start_reminders()
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass
    p = port()
    started = False
    if not server_up(p):
        import stellar_server as ss
        try:
            url = ss.start_in_thread(p)
        except (OSError, ValueError) as ex:
            message(f"Stellar PM could not start its local server on port {p}:\n{ex}")
            return
        started = True
        log(f"server started {url}")
        for _ in range(40):
            if server_up(p):
                break
            time.sleep(0.25)
    url = f"http://127.0.0.1:{p}/"
    arg = next((a for a in sys.argv[1:] if a.startswith("#")), "")
    if arg and all(ch.isalnum() or ch in "#/-_" for ch in arg):
        url += arg
    exe = find_browser()
    if exe:
        os.makedirs(PROFILE, exist_ok=True)
        args = [exe, f"--app={url}", f"--user-data-dir={PROFILE}", "--window-size=1500,960", "--no-first-run",
                "--no-default-browser-check", "--disable-features=Translate"]
        log("window: " + " ".join(args[:2]))
        proc = subprocess.Popen(args)
        proc.wait()
        # a second Stellar PM window hands over to the first browser process and exits at once: keep serving
        # until every Stellar PM window is closed
        time.sleep(2)
        while window_open():
            time.sleep(2)
    else:
        import webbrowser
        webbrowser.open(url)
        if started:
            try:
                import tkinter as tk
                root = tk.Tk()
                root.title("Stellar PM")
                tk.Label(root, text="Stellar PM is running in your browser.\nClose this window to stop it.",
                         padx=24, pady=18).pack()
                root.mainloop()
            except Exception:
                while True:
                    time.sleep(3600)
    if started:
        log("window closed: server stopped")
    os._exit(0)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log(traceback.format_exc())
        message("Stellar PM stopped with an error. Details are in data\\stellar_pm.log.")
