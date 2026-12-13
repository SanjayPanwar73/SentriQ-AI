"""Run the built console, API and synthetic storefront on loopback."""
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


def await_services(processes):
    deadline = time.monotonic() + 120
    for address in ("http://127.0.0.1:8000/api/v1/health", "http://127.0.0.1:8010/health"):
        while time.monotonic() < deadline and all(process.poll() is None for process in processes):
            try:
                with urlopen(address, timeout=3) as response:
                    if response.status == 200:
                        break
            except (URLError, TimeoutError):
                pass
            time.sleep(.2)
        else:
            raise RuntimeError(f"Service unavailable at {address}. Check the startup logs.")


def main():
    if not (ROOT / "frontend/dist/index.html").is_file():
        sys.exit("Build the console with npm --prefix frontend run build.")
    env = {**os.environ, "SENTRIQ_DEMO_ORIGIN": "http://127.0.0.1:8010"}
    commands = [
        ["-m", "uvicorn", "demo:app", "--app-dir", "demo-api", "--host", "127.0.0.1", "--port", "8010"],
        ["-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", "8000"],
    ]
    processes = []
    try:
        for command in commands:
            processes.append(subprocess.Popen([sys.executable, *command], env=env, cwd=ROOT))
        await_services(processes)
        processes.append(subprocess.Popen([sys.executable, "-m", "backend.app.scheduler"], env=env, cwd=ROOT))
        print("SentriQ console at http://127.0.0.1:8000", flush=True)
        while all(process.poll() is None for process in processes):
            time.sleep(.5)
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
