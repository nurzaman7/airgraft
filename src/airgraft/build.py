"""Reproducible firmware builds in pinned toolchain containers.

`airgraft build` copies the firmware template for the spec's board into the
output directory, renders the generated config into it, and runs the build in
a container image pinned below. The image reference and digest are recorded in
build-info.json, which `airgraft release` copies into provenance.json.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from airgraft import __version__
from airgraft.errors import BuildError
from airgraft.registry import Board, Registry
from airgraft.render import render
from airgraft.spec import LoadedSpec

TOOLCHAIN_IMAGES = {
    "esp-idf": "espressif/idf:v5.5.6",
    "zephyr": "ghcr.io/zephyrproject-rtos/ci:v0.29.1",  # Zephyr SDK 1.0.1
}


@dataclass
class BuildResult:
    work_dir: Path
    image: Path
    build_info: Path
    extra_artifacts: list[Path]


def firmware_root() -> Path:
    """Locate the firmware templates: $AIRGRAFT_FIRMWARE_DIR, or the source checkout."""
    candidates = []
    if os.environ.get("AIRGRAFT_FIRMWARE_DIR"):
        candidates.append(Path(os.environ["AIRGRAFT_FIRMWARE_DIR"]))
    candidates.append(Path(__file__).resolve().parents[2] / "firmware")
    for candidate in candidates:
        if (candidate / "esp32s3").is_dir() and (candidate / "nrf52840").is_dir():
            return candidate
    raise BuildError(
        "firmware templates not found: run airgraft from a source checkout "
        "(pip install -e .) or set AIRGRAFT_FIRMWARE_DIR"
    )


def default_cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "airgraft"


def _container_user() -> list[str]:
    """Run as the host user (Linux). Used for simple tools such as the host test."""
    if sys.platform.startswith("linux"):
        return ["--user", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/tmp"]
    return []


def _hand_back(script: str, dirs: list[str]) -> tuple[list[str], str]:
    """Toolchain images expect root (SDK registration, tool caches under /opt).

    On Linux, run as root and give the output back to the host user when the
    script exits, whether it succeeded or not. Docker Desktop on macOS maps
    ownership itself.
    """
    if not sys.platform.startswith("linux"):
        return [], script
    env = ["-e", f"AIRGRAFT_HOST_UID={os.getuid()}", "-e", f"AIRGRAFT_HOST_GID={os.getgid()}"]
    trap = (
        'trap \'chown -R "$AIRGRAFT_HOST_UID:$AIRGRAFT_HOST_GID" '
        + " ".join(dirs)
        + " 2>/dev/null || true' EXIT"
    )
    return env, f"{trap}\n{script}"


def esp_idf_script() -> str:
    return "set -eu\nidf.py -B build build"


def zephyr_script(board: Board) -> str:
    return "\n".join(
        [
            "set -eu",
            "git config --global --add safe.directory '*'",
            "mkdir -p /ws/manifest",
            "cp /app/west.yml /ws/manifest/west.yml",
            "[ -d /ws/.west ] || west init -l /ws/manifest",
            "west update --narrow -o=--depth=1",
            "extra=''",
            'if [ -n "${AIRGRAFT_MCUBOOT_KEY:-}" ]; then',
            '  extra="-DSB_CONFIG_BOOT_SIGNATURE_KEY_FILE=\\"$AIRGRAFT_MCUBOOT_KEY\\""',
            "fi",
            f"west build --sysbuild -p auto -b {board.build_target} -d /app/build -s /app "
            '-- ${extra:+"$extra"}',
        ]
    )


def container_command(
    board: Board,
    app_dir: Path,
    cache_dir: Path,
    docker: str = "docker",
    mcuboot_key: Path | None = None,
) -> list[str]:
    image = TOOLCHAIN_IMAGES[board.framework]
    if board.framework == "esp-idf":
        env, script = _hand_back(esp_idf_script(), ["/project"])
        return [docker, "run", "--rm", *env, "-v", f"{app_dir}:/project", "-w", "/project",
                image, "bash", "-c", script]  # fmt: skip
    workspace = cache_dir / "zephyr-workspace"
    env, script = _hand_back(zephyr_script(board), ["/app", "/ws"])
    args = [docker, "run", "--rm", *env, "-v", f"{workspace}:/ws", "-v", f"{app_dir}:/app",
            "-w", "/ws"]  # fmt: skip
    if mcuboot_key is not None:
        args += ["-v", f"{mcuboot_key.resolve().parent}:/keys:ro",
                 "-e", f"AIRGRAFT_MCUBOOT_KEY=/keys/{mcuboot_key.name}"]  # fmt: skip
    return [*args, image, "bash", "-c", script]


def _image_digest(docker: str, image: str) -> str | None:
    try:
        out = subprocess.run(
            [docker, "image", "inspect", "--format", "{{json .RepoDigests}}", image],
            capture_output=True, text=True, check=True,
        ).stdout  # fmt: skip
        digests = json.loads(out)
        return digests[0] if digests else None
    except (OSError, subprocess.CalledProcessError, json.JSONDecodeError):
        return None


def _git(*args: str) -> str | None:
    try:
        root = Path(__file__).resolve().parents[2]
        return subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _artifacts(board: Board, app_dir: Path) -> tuple[Path, list[Path]]:
    build = app_dir / "build"
    if board.framework == "esp-idf":
        image = build / "airgraft_esp32s3.bin"
        extras = [build / "bootloader" / "bootloader.bin",
                  build / "partition_table" / "partition-table.bin",
                  build / "ota_data_initial.bin", build / "flasher_args.json"]  # fmt: skip
    else:
        image = build / app_dir.name / "zephyr" / "zephyr.signed.bin"
        extras = [build / "merged.hex"]
    if not image.is_file():
        raise BuildError(f"build finished but {image} is missing")
    return image, [path for path in extras if path.exists()]


def build(
    loaded: LoadedSpec,
    registry: Registry,
    out_root: Path,
    pubkey_pem: bytes | None,
    *,
    mcuboot_key: Path | None = None,
    cache_dir: Path | None = None,
    docker: str = "docker",
    dry_run: bool = False,
) -> BuildResult | list[str]:
    """Build the firmware for ``loaded``. With ``dry_run``, return the command instead."""
    board = registry.board(loaded.spec.spec.board)
    work = (out_root / f"{loaded.spec.metadata.name}-{board.id}").resolve()
    app_dir = work / "app"
    cache_dir = (cache_dir or default_cache_dir()).resolve()
    command = container_command(board, app_dir, cache_dir, docker, mcuboot_key)
    if dry_run:
        return command
    if shutil.which(docker) is None:
        raise BuildError(f"'{docker}' not found; builds run in containers")

    source = firmware_root() / board.firmware
    if app_dir.exists():
        shutil.rmtree(app_dir)
    shutil.copytree(source, app_dir, ignore=shutil.ignore_patterns("build", "generated"))
    render(loaded, board, registry, app_dir / "generated", pubkey_pem)
    (cache_dir / "zephyr-workspace").mkdir(parents=True, exist_ok=True)

    started = datetime.now(tz=UTC).replace(microsecond=0)
    log_path = work / "build.log"
    with log_path.open("w", encoding="utf-8") as log_file:
        proc = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            sys.stdout.write(line)
            log_file.write(line)
        returncode = proc.wait()
    if returncode != 0:
        raise BuildError(f"build failed (exit {returncode}); full log in {log_path}")

    built_image, extras = _artifacts(board, app_dir)
    image_path = work / "firmware.bin"
    shutil.copyfile(built_image, image_path)
    toolchain = TOOLCHAIN_IMAGES[board.framework]
    info = {
        "builder": f"airgraft {__version__}",
        "board": board.id,
        "framework": board.framework,
        "toolchain_image": toolchain,
        "toolchain_digest": _image_digest(docker, toolchain),
        "host": f"{platform.system()} {platform.machine()}",
        "source": {
            "commit": _git("rev-parse", "HEAD"),
            "dirty": bool(_git("status", "--porcelain")),
        },
        "spec_sha256": loaded.sha256,
        "mcuboot_key": (
            None
            if board.framework != "zephyr"
            else "custom"
            if mcuboot_key
            else "MCUboot development key (not for deployment)"
        ),
        "started": started.isoformat().replace("+00:00", "Z"),
        "finished": datetime.now(tz=UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "image": {"file": image_path.name, "built_as": str(built_image.relative_to(work))},
    }
    if board.framework == "zephyr" and mcuboot_key is None:
        print(
            "warning: signed with MCUboot's public development key; "
            "pass --mcuboot-key for devices you deploy",
            file=sys.stderr,
        )
    info_path = work / "build-info.json"
    info_path.write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    return BuildResult(work, image_path, info_path, extras)
