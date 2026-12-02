"""A throwaway copy of the Wnesny app for recording: its own database in a temporary folder, a spare port, debug and
the reloader off, a random SECRET_KEY, and the existing seed commands. The project's database and instance folder
are never touched.

    with ScratchApp(port=5098) as app:
        ...  # record against app.base_url
"""

import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
INSTANCE_DIR = PROJECT_ROOT / "instance"
DEFAULT_PORT = 5098
DEMO_DOMAIN = "@demo.wnesny.test"
# Routing (OSRM) and place search (Nominatim) point at an address that never answers unless a caller asks for the
# real services: the recording uses map clicks and stored points, and only the map tiles come from the network.
OFFLINE_SERVICE_URL = "http://127.0.0.1:9"

# The scratch copy serves run.py's app object with debug and the reloader off (as share.ps1 does).
SERVE_CODE = ("import os; from run import app; "
              "app.run(host='127.0.0.1', port=int(os.environ['WNESNY_VIDEO_PORT']), debug=False, use_reloader=False)")


class ProductionRefused(RuntimeError):
    """Raised when FLASK_CONFIG says production: the video tooling only ever runs a demo copy."""


def refuse_production(environ: dict | None = None) -> None:
    """Stop at once if the environment asks for the production configuration."""
    environ = os.environ if environ is None else environ
    if environ.get("FLASK_CONFIG", "").strip().lower() == "production":
        raise ProductionRefused("FLASK_CONFIG is 'production': the video tooling runs a throwaway demo copy only.")


def scratch_database_url(folder: Path) -> str:
    """The SQLite URL of the scratch database. Refuses any folder inside the project's instance folder."""
    folder = folder.resolve()
    if folder == INSTANCE_DIR.resolve() or INSTANCE_DIR.resolve() in folder.parents:
        raise ValueError("The scratch database must not live in the project's instance folder.")
    return "sqlite:///" + (folder / "wnesny_video.db").as_posix()


def app_python() -> Path:
    """The app's own virtual environment (venv), which has Flask and the app's requirements."""
    candidate = PROJECT_ROOT / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return candidate if candidate.exists() else Path(sys.executable)


class ScratchApp:
    """Start, seed and stop the throwaway copy. Use it as a context manager."""

    def __init__(self, port: int = DEFAULT_PORT, extra_env: dict | None = None, use_routing: bool = False):
        """use_routing=True lets the copy call the public routing server (route lines, prices, measured detours);
        place search always stays offline (the scenes click the map instead)."""
        refuse_production()
        self.port = port
        self.use_routing = use_routing
        self.base_url = f"http://127.0.0.1:{port}"
        self.folder = Path(tempfile.mkdtemp(prefix="wnesny_video_"))
        self.env = self._environment(extra_env or {})
        self.process: subprocess.Popen | None = None
        self._log = None

    def _environment(self, extra: dict) -> dict:
        env = {key: value for key, value in os.environ.items() if not key.startswith(("FLASK_", "WNESNY_"))}
        env.update({
            "FLASK_CONFIG": "development",
            "FLASK_DEBUG": "0",
            "SECRET_KEY": secrets.token_urlsafe(32),          # random for every recording, never written to disk
            "DATABASE_URL": scratch_database_url(self.folder),
            "WNESNY_VIDEO_PORT": str(self.port),
            "PYTHONIOENCODING": "utf-8",
            "GEOCODER_URL": OFFLINE_SERVICE_URL,
        })
        if not self.use_routing:
            env["ROUTING_URL"] = OFFLINE_SERVICE_URL
        env.update({key: str(value) for key, value in extra.items()})
        refuse_production(env)
        return env

    def flask(self, *args: str) -> str:
        """Run one `flask --app run ...` command against the scratch database and return its output."""
        result = subprocess.run([str(app_python()), "-m", "flask", "--app", "run", *args], cwd=PROJECT_ROOT,
                                env=self.env, capture_output=True, text=True, encoding="utf-8", check=True)
        return result.stdout

    def seed(self) -> None:
        """A fresh database with the interests, the zones and the demo data (demo accounts only)."""
        self.flask("db", "upgrade")
        self.flask("seed-interests")
        self.flask("load-zones")
        self.flask("seed-demo")

    def refresh_demo(self) -> None:
        """Mark the two demo "Drive now" drivers as freshly online (their positions go stale after a minute)."""
        self.flask("refresh-demo")

    def start(self) -> "ScratchApp":
        self.seed()
        self._log = open(self.folder / "server.log", "w", encoding="utf-8")
        self.process = subprocess.Popen([str(app_python()), "-c", SERVE_CODE], cwd=PROJECT_ROOT, env=self.env,
                                        stdout=self._log, stderr=subprocess.STDOUT)
        self._wait_until_ready()
        return self

    def _wait_until_ready(self, timeout_s: float = 30.0) -> None:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(self.base_url + "/", timeout=2):
                    return
            except (urllib.error.URLError, ConnectionError, TimeoutError):
                time.sleep(0.3)
        self.stop()
        raise RuntimeError(f"The scratch app did not answer on {self.base_url} within {timeout_s:.0f} s.")

    def stop(self) -> None:
        if self.process is not None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
            self.process = None
        if self._log is not None:
            self._log.close()
            self._log = None
        shutil.rmtree(self.folder, ignore_errors=True)

    def __enter__(self) -> "ScratchApp":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()
