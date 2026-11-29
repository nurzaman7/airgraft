idf_component_register(
    SRCS "main.c" "manifest.c" "net.c" "ota_client.c" "sensors.c"
    INCLUDE_DIRS "." "../generated"
    PRIV_REQUIRES app_update esp_event esp_http_client esp_netif esp_partition esp_wifi
                  json mbedtls nvs_flash
)
