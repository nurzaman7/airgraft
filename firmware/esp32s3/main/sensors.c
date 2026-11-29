#include "sensors.h"

#include "airgraft_config.h"
#include "esp_log.h"

static const char *TAG = "sensors";
static const airgraft_sensor_t s_sensors[] = AIRGRAFT_SENSORS_INIT;

void sensors_init(void)
{
    for (unsigned i = 0; i < AIRGRAFT_SENSOR_COUNT; i++) {
        const airgraft_sensor_t *s = &s_sensors[i];
        ESP_LOGI(TAG, "%s: %s on %s %s (simulated driver)", s->id, s->type, s->interface,
                 s->where);
    }
}

bool sensors_self_test(void)
{
    /* Placeholder for a real check (probe each sensor, read once). The table
     * must at least match what the spec declared. */
    return sizeof(s_sensors) / sizeof(s_sensors[0]) == AIRGRAFT_SENSOR_COUNT;
}

void sensors_sample_all(uint32_t tick)
{
    for (unsigned i = 0; i < AIRGRAFT_SENSOR_COUNT; i++) {
        /* A slow triangle wave per sensor, so logs show changing values. */
        int phase = (int)((tick + i * 7) % 40);
        int value = 500 + (phase < 20 ? phase : 40 - phase) * 10;
        ESP_LOGI(TAG, "%s = %d", s_sensors[i].id, value);
    }
}
