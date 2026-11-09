"""Start the local MySQL and Redis containers and verify both connections."""

from pathlib import Path
import os
import shutil
import subprocess
import sys


def docker_executable() -> str | None:
    found = shutil.which("docker")
    if found:
        return found
    candidates = [
        Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Docker/Docker/resources/bin/docker.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/DockerDesktop/resources/bin/docker.exe",
    ]
    return next((str(path) for path in candidates if path.is_file()), None)


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    docker = docker_executable()
    if docker is None:
        print("Docker Desktop is not installed or its command cannot be found.")
        return 1
    if not (root / ".env").is_file():
        print("Run scripts/bootstrap_env.py first to create local credentials.")
        return 1
    try:
        ready = subprocess.run(
            [docker, "info", "--format", "{{.ServerVersion}}"],
            cwd=root, capture_output=True, text=True, timeout=20,
        )
        if ready.returncode:
            print("Docker Engine is not ready. Open Docker Desktop; complete any required restart first.")
            return 1
        print("Docker Engine:", ready.stdout.strip())
        subprocess.run([docker, "compose", "config", "--quiet"], cwd=root, check=True)
        subprocess.run(
            [docker, "compose", "up", "-d", "--wait", "--wait-timeout", "180", "mysql", "redis"],
            cwd=root, check=True,
        )
        return subprocess.run([sys.executable, str(root / "scripts/check_env.py"), "--services"], cwd=root).returncode
    except (subprocess.SubprocessError, OSError) as error:
        print("Local service startup failed:", type(error).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
