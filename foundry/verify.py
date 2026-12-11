"""Execute committed Python services and independent tests in Docker."""
import hashlib
import json
import os
import re
import subprocess
import tempfile
import uuid
import zipfile
from pathlib import Path

from .source import snapshot
from .store import reject

IMAGE_ID = re.compile(r"sha256:[a-f0-9]{64}\Z")
PROFILES = {
    "python": {"image": "python:3.13-slim", "command": "python", "entry": "main.py"},
    "node": {"image": "node:24-slim", "command": "node", "entry": "main.js"},
}
DOCKERFILE = """ARG BASE_IMAGE={image}
FROM ${{BASE_IMAGE}}
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp PORT=8080
COPY app/ /app/
USER 65534:65534
EXPOSE 8080
CMD ["{command}", "{entry}"]
"""


def docker(*args, timeout=30):
    try:
        return subprocess.run(["docker", *args], capture_output=True, text=True,
                              errors="replace", timeout=timeout, check=False)
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        reject(f"Docker unavailable or timed out: {exc}")


def must(*args, timeout=30):
    result = docker(*args, timeout=timeout)
    if result.returncode:
        reject((result.stderr or result.stdout or "Docker command failed").strip()[-4000:])
    return result.stdout.strip()


def image_id(ref):
    result = must("image", "inspect", "--format={{.Id}}", "--", ref)
    if not IMAGE_ID.fullmatch(result):
        reject("A trusted, locally cached Python image is required")
    return result


def options(name, network, path, target, workdir, uid="65534:65534"):
    if "," in str(path):
        reject("Docker workspaces cannot contain commas")
    return [
        "--name", name, "--pull=never", "--network", network, "--read-only",
        "--cap-drop=ALL", "--security-opt=no-new-privileges", "--pids-limit=64",
        "--memory=160m", "--memory-swap=160m", "--cpus=1", "--user", uid,
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=16m", "--workdir", workdir,
        "--log-driver", "local", "--log-opt", "max-size=1m", "--log-opt", "max-file=2",
        "-e", "HOME=/tmp", "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "PORT=8080",
        "--mount", f"type=bind,src={path},dst={target},readonly",
    ]


def coverage_map(document, required):
    try:
        coverage = json.loads(document)
    except (TypeError, ValueError):
        reject("Acceptance needs a valid acceptance/coverage.json")
    if (not isinstance(coverage, dict) or set(coverage) != set(required)
            or any(not isinstance(value, list) or not value
                   or any(not isinstance(item, str) or not item for item in value)
                   for value in coverage.values())):
        reject("Coverage must map each requirement ID to a nonempty list of unittest IDs")
    return coverage


def run(root, commit, pin, required, timeout, *, profile="python", test_image=None):
    """Return measured outcomes. Infrastructure errors raise and can be retried."""
    if image_id(pin) != pin:
        reject("The run's pinned image is unavailable")
    test_pin = test_image or pin
    if test_pin != pin and image_id(test_pin) != test_pin:
        reject("The independent test image is unavailable")
    runtime = PROFILES[profile]
    app_name = "foundry-app-" + uuid.uuid4().hex
    test_name = "foundry-test-" + uuid.uuid4().hex
    cleanup = []
    with tempfile.TemporaryDirectory(prefix="verify-", dir=root) as temporary:
        project = Path(temporary) / "source"
        project.mkdir()
        snapshot(root, commit, project)
        if not (project / "app" / runtime["entry"]).is_file():
            reject(f"The candidate is missing app/{runtime['entry']}")
        suite = project / "acceptance"
        coverage = coverage_map((suite / "coverage.json").read_bytes(), required)
        harness = Path(__file__).with_name("harness.py")
        (suite / "_foundry_harness.py").write_bytes(harness.read_bytes())
        try:
            cleanup.append(app_name)
            must("run", "-d", *options(app_name, "none", project / "app", "/app", "/app"),
                 pin, runtime["command"], runtime["entry"])
            network = must("container", "inspect", "--format={{.HostConfig.NetworkMode}}", app_name)
            if network != "none":
                reject("Verification container does not have networking disabled")
            cleanup.append(test_name)
            result = docker("run", *options(test_name, f"container:{app_name}", suite,
                                           "/suite", "/suite"),
                            test_pin, "python", "-I", "_foundry_harness.py", timeout=timeout)
            if result.returncode not in {0, 1}:
                reject((result.stderr or "Acceptance runner failed").strip()[-4000:])
            try:
                measured = json.loads(result.stdout)
                passed = set(measured["passed"])
                failures = measured["failures"]
                healthy = measured["health"] is True
            except (TypeError, ValueError, KeyError):
                reject("Acceptance runner did not produce a valid report")
            verified = {req: names for req, names in coverage.items() if set(names) <= passed}
            return {
                "commit": commit, "image": pin, "test_image": test_pin, "profile": profile, "network": network, "health": healthy,
                "passed": sorted(passed), "failures": failures, "coverage": verified,
                "ok": result.returncode == 0 and healthy and not failures
                      and set(verified) == set(required),
            }
        finally:
            for container in reversed(cleanup):
                try:
                    docker("rm", "-f", container, timeout=10)
                except Exception:
                    pass


def package(root, commit, *, profile="python"):
    output = root / "release.zip"
    temporary_output = root / ".release.zip.tmp"
    with tempfile.TemporaryDirectory(prefix="release-", dir=root) as temporary:
        directory = Path(temporary)
        snapshot(root, commit, directory)
        with zipfile.ZipFile(temporary_output, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(directory.rglob("*")):
                if path.is_file():
                    archive.writestr(zipfile.ZipInfo(path.relative_to(directory).as_posix()),
                                     path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
            archive.writestr(zipfile.ZipInfo("Dockerfile"), DOCKERFILE.format(**PROFILES[profile]),
                             compress_type=zipfile.ZIP_DEFLATED)
            archive.writestr(zipfile.ZipInfo("SOURCE_COMMIT"), commit + "\n")
    os.replace(temporary_output, output)
    with output.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()
