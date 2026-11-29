import asyncio

import pytest

from airgraft import keys
from airgraft.gateway.relay import DeviceConfig, GatewayState, Outcome, update_device
from airgraft.gateway.sim import SimulatedDevice, fake_mcuboot_image
from airgraft.release import Channel, create_release, verify_channel
from airgraft.spec import load_spec


async def no_wait(_seconds):
    return None


@pytest.fixture
def release(tmp_path, registry, nrf_spec_path, keypair):
    private_key, public_key = keypair
    channel = tmp_path / "channel"
    create_release(
        load_spec(nrf_spec_path), registry, fake_mcuboot_image("0.1.0"), private_key, channel
    )
    return verify_channel(Channel(channel), keys.load_public(public_key))


@pytest.fixture
def device_config():
    return DeviceConfig(id="node-1", board="nrf52840dk", firmware="soil-node-ble", address="sim")


def run(device_config, release, device, state, **kwargs):
    return asyncio.run(
        update_device(device_config, release, device.transport(), state, sleep=no_wait, **kwargs)
    )


def test_update_is_confirmed(tmp_path, release, device_config):
    device = SimulatedDevice(fake_mcuboot_image("0.0.9"))
    state = GatewayState(tmp_path / "state")
    result = run(device_config, release, device, state)
    assert result.outcome == Outcome.UPDATED, result.detail
    assert device.slots[0].version == "0.1.0" and device.slots[0].confirmed
    assert state.load("node-1")["sequence"] == 1
    # A second pass does nothing.
    assert run(device_config, release, device, state).outcome == Outcome.UP_TO_DATE


def test_failed_self_test_rolls_back_and_is_not_retried(tmp_path, release, device_config):
    device = SimulatedDevice(fake_mcuboot_image("0.0.9"), behaviour="self-test-fails")
    state = GatewayState(tmp_path / "state")
    result = run(device_config, release, device, state)
    assert result.outcome == Outcome.ROLLED_BACK
    assert device.slots[0].version == "0.0.9"
    assert run(device_config, release, device, state).outcome == Outcome.UP_TO_DATE


def test_device_that_never_returns_is_retried_then_abandoned(tmp_path, release, device_config):
    device = SimulatedDevice(fake_mcuboot_image("0.0.9"), behaviour="never-returns")
    state = GatewayState(tmp_path / "state")
    assert run(device_config, release, device, state, max_attempts=2).outcome == Outcome.FAILED
    device.reachable = True  # it comes back, still unconfirmed; next pass tries again
    run(device_config, release, device, state, max_attempts=2)
    result = run(device_config, release, device, state, max_attempts=2)
    assert result.outcome == Outcome.SKIPPED and "gave up" in result.detail


def test_device_already_running_release(tmp_path, release, device_config):
    device = SimulatedDevice(fake_mcuboot_image("0.1.0"))
    result = run(device_config, release, device, GatewayState(tmp_path / "state"))
    assert result.outcome == Outcome.ALREADY_RUNNING
    assert device.resets == 0


def test_release_for_other_firmware_is_skipped(tmp_path, release):
    other = DeviceConfig(id="pump", board="nrf52840dk", firmware="pump-controller", address="sim")
    device = SimulatedDevice(fake_mcuboot_image("0.0.9"))
    result = run(other, release, device, GatewayState(tmp_path / "state"))
    assert result.outcome == Outcome.SKIPPED and device.resets == 0
