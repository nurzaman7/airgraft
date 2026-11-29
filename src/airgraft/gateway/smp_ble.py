"""DeviceTransport over MCUmgr SMP on Bluetooth LE, using smpclient.

Install with ``pip install 'airgraft[ble]'``. Not yet exercised against
hardware in CI; the relay logic it plugs into is tested with
:mod:`airgraft.gateway.sim`.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable

from airgraft.errors import GatewayError
from airgraft.gateway.relay import SlotImage

try:
    from smpclient import SMPClient
    from smpclient.generics import error
    from smpclient.requests.image_management import ImageStatesRead, ImageStatesWrite
    from smpclient.requests.os_management import ResetWrite
    from smpclient.transport.ble import SMPBLETransport
except ImportError:  # pragma: no cover - depends on the optional extra
    SMPClient = None


class SmpBleTransport:
    def __init__(self, address: str, timeout_s: float = 10.0, connect_timeout_s: float = 20.0):
        if SMPClient is None:
            raise GatewayError("Bluetooth support needs: pip install 'airgraft[ble]'")
        self._address = address
        self._timeout_s = timeout_s
        self._connect_timeout_s = connect_timeout_s
        self._client: SMPClient | None = None

    async def connect(self) -> None:
        self._client = SMPClient(SMPBLETransport(), self._address, timeout_s=self._timeout_s)
        await self._client.connect(self._connect_timeout_s)

    async def disconnect(self) -> None:
        if self._client is not None:
            client, self._client = self._client, None
            await client.disconnect()

    def _require(self) -> SMPClient:
        if self._client is None:
            raise GatewayError("not connected")
        return self._client

    async def read_images(self) -> list[SlotImage]:
        response = await self._require().request(ImageStatesRead())
        if error(response):
            raise GatewayError(f"image state read failed: {response}")
        return [
            SlotImage(
                slot=image.slot,
                version=image.version,
                hash=bytes(image.hash or b""),
                active=bool(image.active),
                confirmed=bool(image.confirmed),
                pending=bool(image.pending),
            )
            for image in response.images
        ]

    async def upload(
        self, image: bytes, progress: Callable[[int, int], None] | None = None
    ) -> None:
        async for offset in self._require().upload(image):
            if progress:
                progress(offset, len(image))

    async def mark_test(self, image_hash: bytes) -> None:
        response = await self._require().request(ImageStatesWrite(hash=image_hash, confirm=False))
        if error(response):
            raise GatewayError(f"marking the image for test failed: {response}")

    async def reset(self) -> None:
        # The device may reset before it answers.
        with contextlib.suppress(TimeoutError):
            await self._require().request(ResetWrite(), timeout_s=3.0)
