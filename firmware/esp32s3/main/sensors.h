#pragma once

#include <stdbool.h>
#include <stdint.h>

/* v0.1: every sensor in the spec is simulated. The table comes from the spec
 * (AIRGRAFT_SENSORS_INIT in generated/airgraft_config.h); real drivers replace
 * sensors_read() per component type. */
void sensors_init(void);
bool sensors_self_test(void);
void sensors_sample_all(uint32_t tick);
