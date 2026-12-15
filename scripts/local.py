"""Run the built console, API and synthetic storefront on loopback."""
from argparse import ArgumentParser, SUPPRESS
import os
from pathlib import Path
import subprocess
import sys
from threading import Event, Thread
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]


def await_services(processes, stopping):
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + 120
    for address in ("http://127.0.0.1:8000/api/v1/health", "http://127.0.0.1:8010/health"):
        while time.monotonic() < deadline and all(process.poll() is None for process in processes):
            if stopping.is_set():
                return False
            try:
                with opener.open(address, timeout=3) as response:
                    if response.status == 200:
                        break
            except (URLError, TimeoutError):
                pass
            stopping.wait(.2)
        else:
            raise RuntimeError(f"Service unavailable at {address}. Check the startup logs.")
    return not stopping.is_set()


def stop_on_parent_exit(stopping):
    try:
        while os.read(sys.stdin.fileno(), 1):
            pass
    finally:
        stopping.set()


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--backend-only", action="store_true", help="Start API services for Vite without a frontend build.")
    parser.add_argument("--stop-on-stdin-close", action="store_true", help=SUPPRESS)
    options = parser.parse_args()
    if not options.backend_only and not (ROOT / "frontend/dist/index.html").is_file():
        sys.exit("Build the console with npm --prefix frontend run build.")
    stopping = Event()
    if options.stop_on_stdin_close:
        Thread(target=stop_on_parent_exit, args=(stopping,), daemon=True).start()
    env = {**os.environ, "SENTRIQ_DEMO_ORIGIN": "http://127.0.0.1:8010"}
    commands = [
        ["-m", "uvicorn", "demo:app", "--app-dir", "demo-api", "--host", "127.0.0.1", "--port", "8010"],
        ["-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", "8000"],
    ]
    processes = []
    try:
        for command in commands:
            processes.append(subprocess.Popen([sys.executable, *command], env=env, cwd=ROOT, stdin=subprocess.DEVNULL))
        if not await_services(processes, stopping):
            return 0
        processes.append(subprocess.Popen([sys.executable, "-m", "backend.app.scheduler"], env=env, cwd=ROOT, stdin=subprocess.DEVNULL))
        service = "API" if options.backend_only else "console"
        print(f"SentriQ {service} at http://127.0.0.1:8000", flush=True)
        while all(process.poll() is None for process in processes):
            if stopping.wait(.5):
                return 0
        return next((p.returncode for p in processes if p.returncode), 0)
    except KeyboardInterrupt:
        return 0
    except RuntimeError as error:
        print(error, file=sys.stderr)
        return 1
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__ == "__main__":
    sys.exit(main())
