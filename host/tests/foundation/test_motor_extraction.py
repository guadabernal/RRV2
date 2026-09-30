"""Compile the production motor module with fake hardware; never touch a robot."""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[3]

ARDUINO = r"""
#pragma once
#include <stdint.h>
#include <stdlib.h>
#include <math.h>
#include <assert.h>
#define IRAM_ATTR
#define OUTPUT 1
#define INPUT 0
#define LOW 0
#define CHANGE 3
#define portMAX_DELAY 0xffffffffu
#define configASSERT(x) assert(x)
using SemaphoreHandle_t = void *;
SemaphoreHandle_t xSemaphoreCreateMutex();
void xSemaphoreTake(SemaphoreHandle_t, uint32_t);
void xSemaphoreGive(SemaphoreHandle_t);
uint32_t millis();
void pinMode(int, int);
void digitalWrite(int, int);
int digitalRead(int);
int digitalPinToInterrupt(int);
void attachInterrupt(int, void (*)(), int);
void noInterrupts();
void interrupts();
void ledcSetup(int, int, int);
void ledcAttachPin(int, int);
void ledcWrite(int, uint32_t);
"""
TIMER = r"""
#pragma once
#include <stdint.h>
#include <assert.h>
#define ESP_ERROR_CHECK(x) assert((x) == 0)
using esp_timer_handle_t = void *;
struct esp_timer_create_args_t {
    void (*callback)(void *) = nullptr;
    const char *name = nullptr;
};
int esp_timer_create(const esp_timer_create_args_t *, esp_timer_handle_t *);
int esp_timer_start_periodic(esp_timer_handle_t, uint64_t);
"""
BOARD = r"""
#pragma once
#define RRV2_HAS_MOTORS 1
#define RRV2_HAS_ENCODERS 1
#define PIN_R_PWM 5
#define PIN_R_DIR 6
#define PIN_L_PWM 3
#define PIN_L_DIR 4
#define PIN_R_ENC_A 1
#define PIN_R_ENC_B 43
#define PIN_L_ENC_A 2
#define PIN_L_ENC_B 44
"""


@pytest.fixture(scope="module")
def motor_binary(tmp_path_factory):
    compiler = shutil.which("clang++") or shutil.which("g++")
    assert compiler, "Native C++ compiler required for motor characterization"
    build = tmp_path_factory.mktemp("motor-native")
    for name, content in {"Arduino.h": ARDUINO, "esp_timer.h": TIMER,
                          "board_config.h": BOARD}.items():
        (build / name).write_text(content)
    binary = build / "motor_harness"
    subprocess.run([
        compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror",
        "-I", str(build), "-I", str(ROOT / "include"),
        str(ROOT / "src/control/motors.cpp"),
        str(ROOT / "host/tests/foundation/motor_harness.cpp"),
        "-o", str(binary),
    ], check=True, capture_output=True, text=True)
    return binary


@pytest.mark.parametrize("scenario", [
    "setup", "raw_pwm", "encoder", "leases", "speed_signs", "fault",
    "mode_transitions", "controller_limits",
])
def test_motor_characterization(motor_binary, scenario):
    result = subprocess.run([str(motor_binary), scenario], check=True,
                            capture_output=True, text=True)
    assert result.stdout.strip() == scenario + " passed"
