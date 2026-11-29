"""A simulated MCUboot + MCUmgr device, for testing gateways without hardware.

It reads the version from the MCUboot image header, keeps two slots, and on
reset behaves like MCUboot in swap mode: a test image is swapped in, and it is
kept only if the application confirms it.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from airgraft.errors import GatewayError
from airgraft.gateway.relay import SlotImage
from airgraft.image import inspect_image

Behaviour = Literal["confirm", "self-test-fails", "never-returns"]


@dataclass
class _Slot:
    image: bytes
    version: str
    confirmed: bool

    @property
    def hash(self) -> bytes:
        return hashlib.sha256(self.image).digest()


class SimulatedDevice:
    def __init__(self, running_image: bytes, behaviour: Behaviour = "confirm"):
        info = inspect_image(running_image)
        if info is None or info.format != "mcuboot":
            raise ValueError("running image must be an MCUboot image")
        self.behaviour = behaviour
        self.slots: list[_Slot | None] = [_Slot(running_image, info.version, True), None]
        self.pending = False
        self.connected = False
        self.reachable = True
        self.resets = 0

    def transport(self) -> SimulatedTransport:
        return SimulatedTransport(self)

    def reset(self) -> None:
        self.resets += 1
        primary, secondary = self.slots
        if self.pending and secondary is not None:
            # MCUboot swaps the test image in; the app decides whether to keep it.
            self.slots = [_Slot(secondary.image, secondary.version, False), primary]
            self.pending = False
            if self.behaviour == "confirm":
                self.slots[0].confirmed = True
            elif self.behaviour == "self-test-fails":
                # The app does not confirm and reboots; MCUboot swaps back.
                self.slots = [primary, _Slot(secondary.image, secondary.version, False)]
            elif self.behaviour == "never-returns":
                self.reachable = False


class SimulatedTransport:
    def __init__(self, device: SimulatedDevice):
        self.device = device

    async def connect(self) -> None:
        if not self.device.reachable:
            raise GatewayError("device not advertising")
        self.device.connected = True

    async def disconnect(self) -> None:
        self.device.connected = False

    def _check(self) -> SimulatedDevice:
        if not self.device.connected:
            raise GatewayError("not connected")
        return self.device

    async def read_images(self) -> list[SlotImage]:
        device = self._check()
        images = []
        for index, slot in enumerate(device.slots):
            if slot is not None:
                images.append(
                    SlotImage(
                        slot=index,
                        version=slot.version,
                        hash=slot.hash,
                        active=index == 0,
                        confirmed=slot.confirmed,
                        pending=index == 1 and device.pending,
                    )
                )
        return images

    async def upload(
        self, image: bytes, progress: Callable[[int, int], None] | None = None
    ) -> None:
        device = self._check()
        info = inspect_image(image)
        if info is None or info.format != "mcuboot":
            raise GatewayError("device rejected the upload: not an MCUboot image")
        device.slots[1] = _Slot(image, info.version, False)
        device.pending = False
        if progress:
            progress(len(image), len(image))

    async def mark_test(self, image_hash: bytes) -> None:
        device = self._check()
        if device.slots[1] is None or device.slots[1].hash != image_hash:
            raise GatewayError("no image with that hash in slot 1")
        device.pending = True

    async def reset(self) -> None:
        device = self._check()
        device.connected = False
        device.reset()


def fake_mcuboot_image(version: str, body: bytes = b"\x00" * 256) -> bytes:
    """A minimal byte string with a valid MCUboot header, for tests and demos."""
    import struct

    major, minor, revision = (int(part) for part in version.split("."))
    header = struct.pack(
        "<IIHHIIBBHII", 0x96F3B83D, 0, 32, 0, len(body), 0, major, minor, revision, 0, 0
    )
    return header + body
