// Camera read test for the Seeed XIAO ESP32S3 Sense (OV2640 on the expansion
// board). Initialises the camera, prints the sensor id, and on SNAP (or once at
// boot) sends one JPEG over serial as base64 between "IMG <bytes>" and "END".
// `pio run -e camtest -t upload`, serial monitor at 115200.
#include <Arduino.h>
#include "esp_camera.h"

// Seeed's CAMERA_MODEL_XIAO_ESP32S3 pin map.
#define PWDN_GPIO_NUM  -1
#define RESET_GPIO_NUM -1
#define XCLK_GPIO_NUM  10
#define SIOD_GPIO_NUM  40
#define SIOC_GPIO_NUM  39
#define Y9_GPIO_NUM    48
#define Y8_GPIO_NUM    11
#define Y7_GPIO_NUM    12
#define Y6_GPIO_NUM    14
#define Y5_GPIO_NUM    16
#define Y4_GPIO_NUM    18
#define Y3_GPIO_NUM    17
#define Y2_GPIO_NUM    15
#define VSYNC_GPIO_NUM 38
#define HREF_GPIO_NUM  47
#define PCLK_GPIO_NUM  13

static bool camOk = false;

static const char *B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
static void sendBase64(const uint8_t *d, size_t n) {
  char line[77]; size_t col = 0;
  for (size_t i = 0; i < n; i += 3) {
    uint32_t v = (uint32_t)d[i] << 16 | (i + 1 < n ? (uint32_t)d[i + 1] << 8 : 0) | (i + 2 < n ? d[i + 2] : 0);
    line[col++] = B64[(v >> 18) & 63]; line[col++] = B64[(v >> 12) & 63];
    line[col++] = i + 1 < n ? B64[(v >> 6) & 63] : '='; line[col++] = i + 2 < n ? B64[v & 63] : '=';
    if (col >= 76) { line[col] = 0; Serial.println(line); col = 0; }
  }
  if (col) { line[col] = 0; Serial.println(line); }
}

static void snap() {
  if (!camOk) { Serial.println("ERR camera not initialised"); return; }
  uint32_t t0 = millis();
  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) { Serial.println("ERR capture failed"); return; }
  Serial.printf("IMG %u %ux%u fmt=%d ms=%lu\n", (unsigned)fb->len, fb->width, fb->height, (int)fb->format, (unsigned long)(millis() - t0));
  sendBase64(fb->buf, fb->len);
  Serial.println("END");
  esp_camera_fb_return(fb);
}

void setup() {
  Serial.begin(115200);
  uint32_t t0 = millis();
  while (!Serial && millis() - t0 < 3000) delay(10);
  delay(200);
  Serial.println("\n=== XIAO ESP32S3 Sense camera test ===");
  Serial.printf("chip: %s rev %d, flash %lu MB, psram %lu KB\n", ESP.getChipModel(), ESP.getChipRevision(),
                (unsigned long)(ESP.getFlashChipSize() >> 20), (unsigned long)(ESP.getPsramSize() >> 10));
  Serial.printf("efuse_mac: %012llx\n", (unsigned long long)ESP.getEfuseMac());

  camera_config_t c = {};
  c.ledc_channel = LEDC_CHANNEL_0; c.ledc_timer = LEDC_TIMER_0;
  c.pin_d0 = Y2_GPIO_NUM; c.pin_d1 = Y3_GPIO_NUM; c.pin_d2 = Y4_GPIO_NUM; c.pin_d3 = Y5_GPIO_NUM;
  c.pin_d4 = Y6_GPIO_NUM; c.pin_d5 = Y7_GPIO_NUM; c.pin_d6 = Y8_GPIO_NUM; c.pin_d7 = Y9_GPIO_NUM;
  c.pin_xclk = XCLK_GPIO_NUM; c.pin_pclk = PCLK_GPIO_NUM; c.pin_vsync = VSYNC_GPIO_NUM; c.pin_href = HREF_GPIO_NUM;
  c.pin_sscb_sda = SIOD_GPIO_NUM; c.pin_sscb_scl = SIOC_GPIO_NUM;
  c.pin_pwdn = PWDN_GPIO_NUM; c.pin_reset = RESET_GPIO_NUM;
  c.xclk_freq_hz = 20000000;
  c.pixel_format = PIXFORMAT_JPEG;
  c.frame_size = FRAMESIZE_VGA;      // 640x480
  c.jpeg_quality = 12;
  c.fb_count = psramFound() ? 2 : 1;
  c.fb_location = psramFound() ? CAMERA_FB_IN_PSRAM : CAMERA_FB_IN_DRAM;
  c.grab_mode = CAMERA_GRAB_LATEST;

  esp_err_t err = esp_camera_init(&c);
  if (err != ESP_OK) {
    Serial.printf("camera init FAILED: 0x%x (expansion board seated? ribbon cable?)\n", err);
    return;
  }
  sensor_t *s = esp_camera_sensor_get();
  Serial.printf("camera ok: sensor PID 0x%04x (0x2642 = OV2640), VGA JPEG, fb in %s\n", s ? s->id.PID : 0,
                psramFound() ? "PSRAM" : "DRAM");
  if (s && s->id.PID == 0x2642) s->set_vflip(s, 1);   // the Sense mounts the module upside down
  camOk = true;
  snap();
  Serial.println("type SNAP for another frame");
}

void loop() {
  static String line;
  while (Serial.available()) {
    char ch = Serial.read();
    if (ch == '\n') { line.trim(); if (line == "SNAP") snap(); line = ""; }
    else line += ch;
  }
}
