import csv
from pathlib import Path

import pytest

from airgraft.plan import lora_fuota_estimate, lora_time_on_air, plan_delivery
from airgraft.spec import load_spec

ROOT = Path(__file__).resolve().parents[1]


def test_lora_time_on_air_matches_reference():
    # SF7, 125 kHz, CR 4/5, 8-symbol preamble, explicit header, CRC on, 20-byte payload:
    # 56.576 ms in Semtech's LoRa calculator.
    assert lora_time_on_air(20, sf=7, crc=True) == pytest.approx(0.056576, abs=1e-6)


def test_lora_low_data_rate_optimize_applies_at_sf12():
    # SF12/125 kHz uses low data rate optimisation, so symbols carry fewer bits.
    with_ldro = lora_time_on_air(64, sf=12)
    without = lora_time_on_air(64, sf=12, low_data_rate_optimize=False)
    assert with_ldro > without


def test_lora_estimate_is_slower_at_higher_sf():
    fast, slow = lora_fuota_estimate(300_000, sf=7), lora_fuota_estimate(300_000, sf=12)
    assert slow.seconds > 10 * fast.seconds
    assert fast.chunks == pytest.approx(300_000 / 219 * 1.1, rel=0.01)


def test_plan_fits_and_path(registry, nrf_spec_path):
    loaded = load_spec(nrf_spec_path)
    board = registry.board("nrf52840dk")
    plan = plan_delivery(loaded.spec, board, registry, 200_000)
    assert plan.fits and plan.headroom_bytes == board.update.max_image_size - 200_000
    assert plan.transfer.link == "ble"
    assert any("gateway verifies" in hop for hop in plan.path)


def test_plan_rejects_oversized_image(registry, nrf_spec_path):
    loaded = load_spec(nrf_spec_path)
    board = registry.board("nrf52840dk")
    plan = plan_delivery(loaded.spec, board, registry, board.update.max_image_size + 1)
    assert not plan.fits


def test_board_slot_matches_esp_partition_table(registry):
    rows = [
        [cell.strip() for cell in row]
        for row in csv.reader((ROOT / "firmware/esp32s3/partitions.csv").read_text().splitlines())
        if row and not row[0].startswith("#")
    ]
    sizes = {row[0]: int(row[4], 0) for row in rows}
    slot = registry.board("esp32s3-devkitc-1").update.slot_size
    assert sizes["ota_0"] == sizes["ota_1"] == slot
