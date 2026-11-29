# Airgraft firmware template for ESP32-S3 (ESP-IDF v5.5).
# `airgraft build` copies this directory, renders generated/ from a spec and
# builds it in the espressif/idf container.
cmake_minimum_required(VERSION 3.16)

set(AIRGRAFT_GENERATED ${CMAKE_CURRENT_LIST_DIR}/generated)
if(NOT EXISTS ${AIRGRAFT_GENERATED}/airgraft.cmake)
  message(FATAL_ERROR
    "${AIRGRAFT_GENERATED} is missing. Run `airgraft build <spec>`, or "
    "`airgraft render <spec> --out ${AIRGRAFT_GENERATED} --pubkey <key>` first.")
endif()
include(${AIRGRAFT_GENERATED}/airgraft.cmake)  # sets PROJECT_VER from the spec

include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(airgraft_esp32s3)
