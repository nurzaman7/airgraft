"""Gateway relay: fetch and verify releases, push them to devices that cannot pull."""

from airgraft.gateway.relay import (
    DeviceConfig,
    DeviceResult,
    DeviceTransport,
    GatewayConfig,
    GatewayState,
    Outcome,
    SlotImage,
    run_once,
    update_device,
)

__all__ = [
    "DeviceConfig",
    "DeviceResult",
    "DeviceTransport",
    "GatewayConfig",
    "GatewayState",
    "Outcome",
    "SlotImage",
    "run_once",
    "update_device",
]
