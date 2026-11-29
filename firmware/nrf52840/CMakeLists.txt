# Airgraft firmware template for the nRF52840 DK (Zephyr v4.4.2, sysbuild + MCUboot).
# `airgraft build` copies this directory, renders generated/ from a spec and
# builds it in the Zephyr CI container.
cmake_minimum_required(VERSION 3.20.0)

set(AIRGRAFT_GENERATED ${CMAKE_CURRENT_LIST_DIR}/generated)
if(NOT EXISTS ${AIRGRAFT_GENERATED}/airgraft.conf)
  message(FATAL_ERROR
    "${AIRGRAFT_GENERATED} is missing. Run `airgraft build <spec>`, or "
    "`airgraft render <spec> --out ${AIRGRAFT_GENERATED}` first.")
endif()
# Image version and Bluetooth name from the spec.
list(APPEND EXTRA_CONF_FILE ${AIRGRAFT_GENERATED}/airgraft.conf)

find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})
project(airgraft_nrf52840)

target_include_directories(app PRIVATE ${AIRGRAFT_GENERATED})
target_sources(app PRIVATE src/main.c src/bluetooth.c)
