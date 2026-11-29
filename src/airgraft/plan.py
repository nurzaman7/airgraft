"""Delivery planning: will this image fit, which path does it take, how long will it take.

Everything here is deterministic arithmetic on board profiles and link models.
LoRaWAN estimates are a what-if: Airgraft does not deliver over LoRa yet, but the
numbers show why delta updates matter on slow links.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

from airgraft.registry import Board, Registry
from airgraft.spec import IntentSpec

# EU868 maximum FRMPayload per spreading factor at 125 kHz (LoRaWAN Regional Parameters RP002).
EU868_MAX_FRMPAYLOAD = {7: 222, 8: 222, 9: 115, 10: 51, 11: 51, 12: 51}
LORAWAN_MAC_OVERHEAD = 13  # MHDR 1 + FHDR 7 + FPort 1 + MIC 4
FRAGMENT_HEADER = 3  # TS004 DataFragment: command id 1 + index/session 2


@dataclass
class TransferEstimate:
    link: str
    chunk_size: int
    chunks: int
    seconds: float
    notes: list[str] = field(default_factory=list)


@dataclass
class DeliveryPlan:
    name: str
    version: str
    board: str
    image_size: int
    max_image_size: int
    fits: bool
    headroom_bytes: int
    scheme: str
    delivery: str
    path: list[str]
    transfer: TransferEstimate | None
    what_if: list[TransferEstimate]
    notes: list[str]

    def as_dict(self) -> dict:
        return asdict(self)


def lora_time_on_air(
    payload_bytes: int,
    sf: int,
    bw_hz: int = 125_000,
    coding_rate: int = 1,
    preamble_symbols: int = 8,
    explicit_header: bool = True,
    crc: bool = False,
    low_data_rate_optimize: bool | None = None,
) -> float:
    """LoRa time on air in seconds for one frame (Semtech SX127x datasheet formula).

    ``coding_rate`` is 1..4 for 4/5..4/8. Downlinks carry no payload CRC, hence the default.
    """
    if not 6 <= sf <= 12:
        raise ValueError("spreading factor must be 6..12")
    if low_data_rate_optimize is None:
        low_data_rate_optimize = sf >= 11 and bw_hz == 125_000
    t_sym = (2**sf) / bw_hz
    t_preamble = (preamble_symbols + 4.25) * t_sym
    de = 1 if low_data_rate_optimize else 0
    ih = 0 if explicit_header else 1
    numerator = 8 * payload_bytes - 4 * sf + 28 + 16 * int(crc) - 20 * ih
    symbols = 8 + max(math.ceil(numerator / (4 * (sf - 2 * de))) * (coding_rate + 4), 0)
    return t_preamble + symbols * t_sym


def lora_fuota_estimate(
    image_size: int, sf: int, duty_cycle: float = 0.10, redundancy: float = 0.10
) -> TransferEstimate:
    """Multicast fragmented transfer (TS004-style) over EU868 downlinks.

    ``duty_cycle`` 0.10 is the 869.525 MHz sub-band commonly used for class C
    multicast; most other EU868 sub-bands allow 0.01.
    """
    frm_payload = EU868_MAX_FRMPAYLOAD[sf]
    fragment = frm_payload - FRAGMENT_HEADER
    fragments = math.ceil(image_size / fragment)
    frames = math.ceil(fragments * (1 + redundancy))
    toa = lora_time_on_air(frm_payload + LORAWAN_MAC_OVERHEAD, sf)
    seconds = frames * toa / duty_cycle
    return TransferEstimate(
        link=f"lora-eu868-sf{sf}",
        chunk_size=fragment,
        chunks=frames,
        seconds=seconds,
        notes=[
            f"{toa * 1000:.1f} ms on air per frame, {duty_cycle:.0%} duty cycle, "
            f"{redundancy:.0%} forward error correction"
        ],
    )


def _transfer(registry: Registry, link: str, image_size: int) -> TransferEstimate:
    model = registry.links[link]
    chunks = math.ceil(image_size / model.chunk_size)
    return TransferEstimate(
        link=link,
        chunk_size=model.chunk_size,
        chunks=chunks,
        seconds=image_size / model.throughput_bytes_per_s,
        notes=[model.description],
    )


def plan_delivery(
    spec: IntentSpec, board: Board, registry: Registry, image_size: int, lora: bool = False
) -> DeliveryPlan:
    delivery = spec.spec.update.delivery
    max_size = board.update.max_image_size
    fits = image_size <= max_size
    notes: list[str] = []

    if board.update.scheme == "esp-ota-ab":
        swap = (
            "written to the idle OTA slot; the bootloader rolls back unless the new app "
            "passes its self-test and confirms"
        )
    else:
        swap = (
            "uploaded to slot 1 and marked for test; MCUboot swaps it in and reverts on the "
            "next reset unless the app confirms it"
        )
    link = board.delivery.get(delivery)
    if link is None:
        path: list[str] = []
        transfer = None
        notes.append(f"{board.id} does not support '{delivery}' delivery")
    elif delivery == "direct":
        path = ["channel (HTTPS)", f"device pulls over {link}", swap]
        transfer = _transfer(registry, link, image_size)
    else:
        path = [
            "channel (HTTPS)",
            "gateway verifies manifest signature and image digest",
            f"gateway pushes over {link} (MCUmgr SMP)",
            swap,
        ]
        transfer = _transfer(registry, link, image_size)

    if not fits:
        notes.append(f"image is {image_size - max_size} bytes larger than the update slot")
    elif image_size > 0.85 * max_size:
        notes.append("image uses more than 85% of the update slot; little room to grow")

    what_if = [lora_fuota_estimate(image_size, sf) for sf in (7, 9, 12)] if lora else []
    if lora:
        notes.append(
            "LoRaWAN figures are estimates for a full image; Airgraft does not deliver over "
            "LoRa yet. Delta updates are planned to cut these times."
        )

    return DeliveryPlan(
        name=spec.metadata.name,
        version=spec.metadata.version,
        board=board.id,
        image_size=image_size,
        max_image_size=max_size,
        fits=fits,
        headroom_bytes=max_size - image_size,
        scheme=board.update.scheme,
        delivery=delivery,
        path=path,
        transfer=transfer,
        what_if=what_if,
        notes=notes,
    )


def human_duration(seconds: float) -> str:
    if seconds < 90:
        return f"{seconds:.0f} s"
    if seconds < 5400:
        return f"{seconds / 60:.1f} min"
    if seconds < 172_800:
        return f"{seconds / 3600:.1f} h"
    return f"{seconds / 86400:.1f} days"
