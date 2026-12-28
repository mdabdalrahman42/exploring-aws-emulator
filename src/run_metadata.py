"""Metadata stored with every result file: software versions, machine and date."""
from __future__ import annotations

import platform
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone

import boto3

_DOCKER_FALLBACK = r"C:\Program Files\Docker\Docker\resources\bin\docker.exe"


def _docker(*args: str) -> str:
    try:
        exe = shutil.which("docker") or _DOCKER_FALLBACK
        result = subprocess.run([exe, *args], capture_output=True, text=True, timeout=20)
        return (result.stdout + result.stderr).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _os_name() -> str:
    # platform.release() reports "10" on Windows 11; build 22000 or higher is Windows 11.
    if platform.system() == "Windows":
        build = int(platform.version().split(".")[-1])
        return f"Windows {'11' if build >= 22000 else '10'} (build {build})"
    return f"{platform.system()} {platform.release()}"


def emulator_versions() -> dict:
    """Versions of the emulators currently running in Docker (missing ones are omitted)."""
    versions = {}
    match = re.search(r"floci (\d+\.\d+\.\d+)", _docker("logs", "floci"))
    if match:
        versions["floci"] = match.group(1)
    output = _docker("exec", "aws-emulator", "aws-emulator", "-v")
    if output:
        versions["aws-emulator"] = output.splitlines()[0][:80]
    return versions


def collect() -> dict:
    return {
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "python": sys.version.split()[0],
        "boto3": boto3.__version__,
        "os": _os_name(),
        "emulator_versions": emulator_versions(),
        "note": "Single machine, Docker Desktop, single runs; indicative, not a rigorous benchmark.",
    }
