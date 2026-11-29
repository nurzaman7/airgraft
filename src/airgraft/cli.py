"""Command line interface: `airgraft <command>`."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

from airgraft import __version__, keys
from airgraft.errors import AirgraftError, SpecError
from airgraft.plan import human_duration, plan_delivery
from airgraft.registry import load_registry
from airgraft.release import Channel, create_release, verify_channel
from airgraft.render import render
from airgraft.spec import check_spec, json_schema, load_spec, validated


def _read_pubkey(path: str | None) -> bytes | None:
    if path is None:
        return None
    data = Path(path).read_bytes()
    keys.load_public(data)  # fail early on a bad key
    return data


def cmd_validate(args: argparse.Namespace) -> int:
    registry = load_registry()
    failed = False
    for path in args.specs:
        try:
            loaded = load_spec(path)
            issues = check_spec(loaded.spec, registry)
        except SpecError as err:
            issues = err.issues
        if issues:
            failed = True
            print(f"{path}: {len(issues)} problem(s)")
            for issue in issues:
                print(f"  - {issue}")
        else:
            print(f"{path}: ok")
    return 1 if failed else 0


def cmd_schema(args: argparse.Namespace) -> int:
    print(json.dumps(json_schema(), indent=2))
    return 0


def cmd_boards(args: argparse.Namespace) -> int:
    registry = load_registry()
    for board in registry.boards.values():
        delivery = ", ".join(f"{mode} over {link}" for mode, link in board.delivery.items())
        print(f"{board.id}")
        print(f"  {board.name}")
        print(f"  framework {board.framework}, links {', '.join(board.links)}")
        print(f"  delivery: {delivery}")
        print(f"  update: {board.update.scheme}, images up to {board.update.max_image_size} bytes")
    return 0


def cmd_components(args: argparse.Namespace) -> int:
    for name, component in load_registry().components.items():
        address = f" at 0x{component.i2c_address:02x}" if component.i2c_address else ""
        print(f"{name:<22} {component.interface}{address:<9} {component.description}")
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    registry = load_registry()
    loaded = validated(args.spec, registry)
    board = registry.board(loaded.spec.spec.board)
    for path in render(loaded, board, registry, Path(args.out), _read_pubkey(args.pubkey)):
        print(path)
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    registry = load_registry()
    loaded = validated(args.spec, registry)
    board = registry.board(loaded.spec.spec.board)
    size = Path(args.image).stat().st_size if args.image else args.size
    plan = plan_delivery(loaded.spec, board, registry, size, lora=args.lora)
    if args.json:
        print(json.dumps(plan.as_dict(), indent=2))
        return 0 if plan.fits else 1
    print(f"{plan.name} {plan.version} for {plan.board}")
    pct = 100 * plan.image_size / plan.max_image_size
    print(f"  image      {plan.image_size} bytes of {plan.max_image_size} ({pct:.0f}% of the slot)")
    print(f"  scheme     {plan.scheme}, {plan.delivery} delivery")
    for step, hop in enumerate(plan.path, 1):
        print(f"  {step}. {hop}")
    if plan.transfer:
        t = plan.transfer
        print(f"  transfer   ~{human_duration(t.seconds)} over {t.link} "
              f"({t.chunks} chunks of {t.chunk_size} bytes)")  # fmt: skip
    for estimate in plan.what_if:
        print(f"  what-if    {estimate.link}: ~{human_duration(estimate.seconds)}, "
              f"{estimate.chunks} frames; {estimate.notes[0]}")  # fmt: skip
    for note in plan.notes:
        print(f"  note       {note}")
    return 0 if plan.fits else 1


def cmd_keygen(args: argparse.Namespace) -> int:
    private_path, public_path = keys.generate(Path(args.out_dir), args.name)
    print(f"private key  {private_path}   (keep secret; never commit)")
    print(f"public key   {public_path}")
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    from airgraft.build import build

    registry = load_registry()
    loaded = validated(args.spec, registry)
    result = build(
        loaded,
        registry,
        Path(args.out),
        _read_pubkey(args.pubkey),
        mcuboot_key=Path(args.mcuboot_key) if args.mcuboot_key else None,
        cache_dir=Path(args.cache_dir) if args.cache_dir else None,
        docker=args.docker,
        dry_run=args.dry_run,
    )
    if isinstance(result, list):
        print(" ".join(result))
        return 0
    print(f"\nimage       {result.image}")
    print(f"build info  {result.build_info}")
    for extra in result.extra_artifacts:
        print(f"also        {extra}")
    return 0


def cmd_release(args: argparse.Namespace) -> int:
    registry = load_registry()
    loaded = validated(args.spec, registry)
    if args.build_dir:
        build_dir = Path(args.build_dir)
        image = (build_dir / "firmware.bin").read_bytes()
        info_path = build_dir / "build-info.json"
        build_info = json.loads(info_path.read_text()) if info_path.exists() else None
    else:
        image, build_info = Path(args.image).read_bytes(), None
    result = create_release(
        loaded, registry, image, Path(args.key), Path(args.channel),
        build_info=build_info, sequence=args.sequence, force=args.force,
    )  # fmt: skip
    m = result.manifest
    print(f"released {m.name} {m.version} for {m.board} as sequence {m.sequence}")
    print(f"channel  {result.channel}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    release = verify_channel(Channel(args.channel), keys.load_public(Path(args.pubkey)))
    m = release.manifest
    print(f"ok: {m.name} {m.version} for {m.board}, sequence {m.sequence}")
    print(f"    image {m.image.path}, {m.image.size} bytes, sha256 {m.image.sha256[:16]}…")
    build = release.provenance.get("predicate", {}).get("build", {})
    if "toolchain_image" in build:
        commit = build["source"]["commit"] or "an uncommitted checkout"
        print(f"    built with {build['toolchain_image']} from {commit}")
    if (build.get("mcuboot_key") or "").startswith("MCUboot development key"):
        print("    warning: image signed with MCUboot's development key")
    return 0


def cmd_gateway(args: argparse.Namespace) -> int:
    from airgraft.gateway.relay import GatewayConfig, run_once
    from airgraft.gateway.smp_ble import SmpBleTransport

    config = GatewayConfig.load(Path(args.config))

    async def loop() -> int:
        while True:
            results = await run_once(config, lambda device: SmpBleTransport(device.address))
            for r in results:
                print(f"{r.device}: {r.outcome} - {r.detail}")
            if args.once:
                return 0 if all(r.outcome != "failed" for r in results) else 1
            await asyncio.sleep(config.poll_interval_s)

    return asyncio.run(loop())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="airgraft",
        description="Software-defined OTA: spec -> build -> signed release -> device.",
    )
    parser.add_argument("--version", action="version", version=f"airgraft {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("validate", help="check specs against the schema, boards and catalog")
    p.add_argument("specs", nargs="+")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("schema", help="print the spec JSON Schema")
    p.set_defaults(func=cmd_schema)

    p = sub.add_parser("boards", help="list supported boards")
    p.set_defaults(func=cmd_boards)

    p = sub.add_parser("components", help="list sensors a spec can use")
    p.set_defaults(func=cmd_components)

    p = sub.add_parser("render", help="write the generated firmware config for a spec")
    p.add_argument("spec")
    p.add_argument("--out", required=True, help="directory for the generated files")
    p.add_argument("--pubkey", help="release public key (required for direct delivery)")
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("plan", help="check fit and estimate delivery for an image")
    p.add_argument("spec")
    size = p.add_mutually_exclusive_group(required=True)
    size.add_argument("--image", help="firmware image file")
    size.add_argument("--size", type=int, help="image size in bytes")
    p.add_argument("--lora", action="store_true", help="add LoRaWAN FUOTA what-if estimates")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("keygen", help="create an ECDSA P-256 release signing key pair")
    p.add_argument("--out-dir", default="keys")
    p.add_argument("--name", default=keys.DEFAULT_NAME)
    p.set_defaults(func=cmd_keygen)

    p = sub.add_parser("build", help="build firmware for a spec in a pinned container")
    p.add_argument("spec")
    p.add_argument("--out", default="out")
    p.add_argument("--pubkey", help="release public key (required for direct delivery)")
    p.add_argument("--mcuboot-key", help="MCUboot signing key (Zephyr boards; default: dev key)")
    p.add_argument("--cache-dir", help="where the Zephyr workspace is cached")
    p.add_argument("--docker", default="docker", help="container CLI (docker or podman)")
    p.add_argument("--dry-run", action="store_true", help="print the build command only")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("release", help="sign an image and publish it to a channel directory")
    p.add_argument("spec")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--build-dir", help="output of `airgraft build` (firmware.bin + build-info)")
    src.add_argument("--image", help="a firmware image built elsewhere")
    p.add_argument("--key", required=True, help="release private key")
    p.add_argument("--channel", required=True, help="channel directory to write")
    p.add_argument("--sequence", type=int, help="override the sequence number")
    p.add_argument("--force", action="store_true", help="allow a version that is not newer")
    p.set_defaults(func=cmd_release)

    p = sub.add_parser("verify", help="verify a channel the way a device or gateway does")
    p.add_argument("channel", help="channel directory or https URL")
    p.add_argument("--pubkey", required=True)
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("gateway", help="relay releases to Bluetooth devices (MCUmgr SMP)")
    p.add_argument("config", help="gateway YAML config")
    p.add_argument("--once", action="store_true", help="run one pass and exit")
    p.set_defaults(func=cmd_gateway)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO, format="%(levelname)s %(message)s"
    )
    try:
        return args.func(args)
    except SpecError as err:
        print(f"error: the spec is not valid:\n{err}", file=sys.stderr)
        return 1
    except (AirgraftError, KeyError, OSError) as err:
        message = err.args[0] if isinstance(err, KeyError) and err.args else err
        print(f"error: {message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
