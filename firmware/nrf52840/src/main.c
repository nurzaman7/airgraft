/*
 * Airgraft firmware template for the nRF52840 DK.
 *
 * Releases arrive from a gateway over MCUmgr SMP (Bluetooth LE). MCUboot boots
 * a new image in test mode; this application confirms it only after its
 * self-test passes. If it does not, the app reboots and MCUboot swaps the
 * previous image back.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include <zephyr/dfu/mcuboot.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/sys/reboot.h>

#include "airgraft_config.h"

LOG_MODULE_REGISTER(airgraft, LOG_LEVEL_INF);

void start_smp_bluetooth_adverts(void);

/* v0.1: every sensor in the spec is simulated. Real drivers replace
 * sample_sensor() per component type. */
static const airgraft_sensor_t sensors[] = AIRGRAFT_SENSORS_INIT;

static bool self_test(void)
{
	/* Placeholder for a real check (probe each sensor, read once). */
	return ARRAY_SIZE(sensors) == AIRGRAFT_SENSOR_COUNT;
}

static int sample_sensor(unsigned int index, uint32_t tick)
{
	/* A slow triangle wave per sensor, so logs show changing values. */
	int phase = (int)((tick + index * 7U) % 40U);

	return 500 + (phase < 20 ? phase : 40 - phase) * 10;
}

static void confirm_or_revert(void)
{
	if (boot_is_img_confirmed()) {
		return;
	}
	if (self_test()) {
		int rc = boot_write_img_confirmed();

		LOG_INF("self-test passed, image %s confirmed (rc %d)", AIRGRAFT_APP_VERSION, rc);
		return;
	}
	LOG_ERR("self-test failed; rebooting so MCUboot restores the previous image");
	k_sleep(K_SECONDS(1));
	sys_reboot(SYS_REBOOT_COLD);
}

int main(void)
{
	LOG_INF("%s %s on %s (spec %.12s)", AIRGRAFT_APP_NAME, AIRGRAFT_APP_VERSION,
		AIRGRAFT_BOARD, AIRGRAFT_SPEC_SHA256);
	for (unsigned int i = 0; i < ARRAY_SIZE(sensors); i++) {
		LOG_INF("%s: %s on %s %s (simulated driver)", sensors[i].id, sensors[i].type,
			sensors[i].interface, sensors[i].where);
	}

	confirm_or_revert();
	start_smp_bluetooth_adverts();

	for (uint32_t tick = 0;; tick++) {
		for (unsigned int i = 0; i < ARRAY_SIZE(sensors); i++) {
			LOG_INF("%s = %d", sensors[i].id, sample_sensor(i, tick));
		}
		k_sleep(K_SECONDS(AIRGRAFT_SAMPLE_INTERVAL_S));
	}
	return 0;
}
