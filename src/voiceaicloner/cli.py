"""Command line entry: `python -m voiceaicloner serve | doctor`."""

from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from . import __version__
from .config import DEFAULT_PORT, Paths, default_data_dir

log = logging.getLogger("voiceaicloner")

QUIET_LOGGERS = ("httpx", "httpcore", "huggingface_hub", "urllib3", "filelock", "transformers", "torio", "numba", "qwen_tts")
# Harmless third-party warnings (missing SoX binary, sample-rate fallback, HF hub notices)
# that would only confuse users. Filtered on the handlers because `sox` resets its own
# logger level when imported.
MUTED_WARNINGS = ("sox", "faster_qwen3_tts", "huggingface_hub")


def _drop_muted(record: logging.LogRecord) -> bool:
    if record.levelno >= logging.ERROR:
        return True
    return not any(record.name == m or record.name.startswith(m + ".") for m in MUTED_WARNINGS)


def setup_logging(paths: Paths, verbose: bool = False) -> None:
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    console.addFilter(_drop_muted)
    root.addHandler(console)
    try:
        fh = logging.handlers.RotatingFileHandler(paths.logs / "app.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        fh.addFilter(_drop_muted)
        root.addHandler(fh)
    except OSError:
        pass
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)


def patch_windows_connection_reset() -> None:
    """Work around a CPython quirk on Windows.

    When the browser drops a connection (e.g. an audio preload it no longer needs),
    `_call_connection_lost` raises ConnectionResetError from `sock.shutdown()` before it
    closes the socket and detaches it from the server. That prints a scary traceback and
    makes Quit wait for uvicorn's graceful-shutdown timeout. Finish the cleanup instead.
    """
    if sys.platform != "win32":
        return
    from asyncio import proactor_events

    transport = proactor_events._ProactorBasePipeTransport
    original = transport._call_connection_lost
    if getattr(original, "_vac_patched", False):
        return

    def call_connection_lost(self, exc):  # type: ignore[no-untyped-def]
        try:
            original(self, exc)
        except ConnectionResetError:
            if self._sock is not None:
                self._sock.close()
                self._sock = None
            server, self._server = self._server, None
            if server is not None:
                server._detach()
            self._called_connection_lost = True

    call_connection_lost._vac_patched = True  # type: ignore[attr-defined]
    transport._call_connection_lost = call_connection_lost


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _is_our_server(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1.5) as r:
            return json.loads(r.read().decode()).get("app") == "voiceaicloner"
    except Exception:  # noqa: BLE001
        return False


def _find_browser_app() -> list[str] | None:
    """A Chromium browser that supports --app windows (looks like a real desktop app)."""
    if sys.platform == "win32":
        bases = [os.environ.get(k) for k in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA")]
        rels = [r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe", r"BraveSoftware\Brave-Browser\Application\brave.exe"]
        for rel in rels:
            for base in bases:
                if base and (Path(base) / rel).is_file():
                    return [str(Path(base) / rel)]
        return None
    if sys.platform == "darwin":
        for app in ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium"):
            exe = Path(f"/Applications/{app}.app/Contents/MacOS/{app}")
            if exe.is_file():
                return [str(exe)]
        return None
    for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
        found = shutil.which(name)
        if found:
            return [found]
    return None


def open_window(url: str) -> None:
    if os.environ.get("VOICEAICLONER_NO_BROWSER") == "1":
        return
    browser = _find_browser_app()
    if browser:
        try:
            kwargs = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
            if sys.platform == "win32":
                kwargs["creationflags"] = 0x00000008  # DETACHED_PROCESS
            else:
                kwargs["start_new_session"] = True
            subprocess.Popen([*browser, f"--app={url}", "--window-size=1280,880"], **kwargs)
            return
        except OSError as exc:
            log.warning("Couldn't open app window (%s); using the default browser", exc)
    webbrowser.open(url)


def cmd_serve(args: argparse.Namespace) -> int:
    if args.fake:
        os.environ["VOICEAICLONER_FAKE_ENGINE"] = "1"
    paths = Paths(Path(args.data_dir).resolve() if args.data_dir else default_data_dir()).ensure()
    setup_logging(paths, args.verbose)

    port = None
    for candidate in range(args.port, args.port + 20):
        if _port_free(candidate):
            port = candidate
            break
        if _is_our_server(candidate):
            url = f"http://127.0.0.1:{candidate}"
            log.info("VoiceAICloner is already running at %s; opening it.", url)
            if not args.no_browser:
                open_window(url)
            return 0
    if port is None:
        log.error("No free port found near %s.", args.port)
        return 1

    import uvicorn

    from .app import create_app
    from .state import AppState

    state = AppState(paths.root)
    state.port = port
    app = create_app(state)
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False, timeout_graceful_shutdown=3)
    server = uvicorn.Server(config)
    state.server = server
    url = f"http://127.0.0.1:{port}"

    def when_ready() -> None:
        for _ in range(200):
            if server.started:
                log.info("VoiceAICloner %s is running at %s  (close this window to quit)", __version__, url)
                if not args.no_browser:
                    open_window(url)
                return
            time.sleep(0.05)

    threading.Thread(target=when_ready, daemon=True).start()
    patch_windows_connection_reset()
    server.run()
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    paths = Paths(Path(args.data_dir).resolve() if args.data_dir else default_data_dir()).ensure()
    from .config import WEB_DIR, configure_environment

    configure_environment(paths)
    ok = True
    print(f"VoiceAICloner {__version__}")
    print(f"Python        {sys.version.split()[0]} ({sys.executable})")
    print(f"Data folder   {paths.root}")
    free = shutil.disk_usage(paths.root).free / 1024**3
    print(f"Free disk     {free:.1f} GB" + ("  <- low, models need ~5-10 GB" if free < 12 else ""))
    print(f"Interface     {'built' if (WEB_DIR / 'index.html').is_file() else 'NOT BUILT (cd frontend; npm run build)'}")
    try:
        import torch

        print(f"PyTorch       {torch.__version__}")
        if torch.cuda.is_available():
            free_b, total_b = torch.cuda.mem_get_info()
            print(f"GPU           {torch.cuda.get_device_name(0)}  CUDA {torch.version.cuda}  {free_b / 1024**3:.1f}/{total_b / 1024**3:.1f} GB free")
        elif getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            print("GPU           Apple Silicon (MPS)")
        else:
            print("GPU           none detected - generation will be slow")
    except Exception as exc:  # noqa: BLE001
        ok = False
        print(f"PyTorch       FAILED: {exc}")
    for mod in ("faster_qwen3_tts", "qwen_tts", "transformers", "soundfile", "lameenc"):
        try:
            m = __import__(mod)
            print(f"{mod:<14}{getattr(m, '__version__', 'ok')}")
        except Exception as exc:  # noqa: BLE001
            if mod in ("faster_qwen3_tts", "qwen_tts", "soundfile"):
                ok = False
            print(f"{mod:<14}FAILED: {exc}")
    if sys.platform == "darwin":
        try:
            import qwentts_cpp  # noqa: F401

            print("Metal engine  available")
        except Exception as exc:  # noqa: BLE001
            print(f"Metal engine  unavailable ({exc})")

    from .downloads import DownloadManager
    from .engine.manager import EngineManager
    from .jobs import EventLog

    events = EventLog()
    dm = DownloadManager(paths, events)
    em = EngineManager(events, dm)
    backend = em.files_backend
    print(f"Engine        {em.device()['label']}  (weights: {backend})")
    for st in dm.all_status(backend):
        print(f"  {st['label']:<34}{'installed' if st['installed'] else 'not downloaded'}")
    print("All good!" if ok else "Problems found - see above.")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="voiceaicloner", description="Local voice cloning text-to-speech")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="cmd")
    serve = sub.add_parser("serve", help="start the app (default)")
    serve.add_argument("--port", type=int, default=int(os.environ.get("VOICEAICLONER_PORT", DEFAULT_PORT)))
    serve.add_argument("--no-browser", action="store_true", help="don't open the app window")
    serve.add_argument("--fake", action="store_true", help="demo mode without AI models (for testing the interface)")
    serve.add_argument("--data-dir", default=None)
    serve.add_argument("--verbose", action="store_true")
    doctor = sub.add_parser("doctor", help="check the installation")
    doctor.add_argument("--data-dir", default=None)
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("serve", "doctor", "-h", "--help", "--version"):
        argv = ["serve", *argv]
    args = parser.parse_args(argv)
    if args.cmd == "doctor":
        return cmd_doctor(args)
    return cmd_serve(args)


if __name__ == "__main__":
    sys.exit(main())
