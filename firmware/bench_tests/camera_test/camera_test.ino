// camera_test.ino — camera check for the Seeed XIAO ESP32S3 Sense (camera on the expansion board).
//
// Starts the camera, then every 2 s grabs a 640x480 JPEG and prints the sensor PID, the frame size
// in bytes and its width x height. Good: PID 0x2642 (OV2640) or 0x3660 (OV3660) and a frame of some
// tens of KB each time. "init FAILED" usually means the expansion board or its cable is not seated.
// Uses Seeed's camera pin map below; enable PSRAM (Arduino IDE: Tools > PSRAM > OPI PSRAM).
// Serial Monitor at 115200.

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

esp_err_t initResult;

void setup() {
  Serial.begin(115200);
  camera_config_t c = {};
  c.ledc_channel = LEDC_CHANNEL_0; c.ledc_timer = LEDC_TIMER_0;
  c.pin_d0 = Y2_GPIO_NUM; c.pin_d1 = Y3_GPIO_NUM; c.pin_d2 = Y4_GPIO_NUM; c.pin_d3 = Y5_GPIO_NUM;
  c.pin_d4 = Y6_GPIO_NUM; c.pin_d5 = Y7_GPIO_NUM; c.pin_d6 = Y8_GPIO_NUM; c.pin_d7 = Y9_GPIO_NUM;
  c.pin_xclk = XCLK_GPIO_NUM; c.pin_pclk = PCLK_GPIO_NUM; c.pin_vsync = VSYNC_GPIO_NUM; c.pin_href = HREF_GPIO_NUM;
  c.pin_sccb_sda = SIOD_GPIO_NUM; c.pin_sccb_scl = SIOC_GPIO_NUM;
  c.pin_pwdn = PWDN_GPIO_NUM; c.pin_reset = RESET_GPIO_NUM;
  c.xclk_freq_hz = 20000000;
  c.pixel_format = PIXFORMAT_JPEG;
  c.frame_size = FRAMESIZE_VGA;
  c.jpeg_quality = 12;
  c.fb_count = psramFound() ? 2 : 1;
  c.fb_location = psramFound() ? CAMERA_FB_IN_PSRAM : CAMERA_FB_IN_DRAM;
  c.grab_mode = CAMERA_GRAB_LATEST;
  initResult = esp_camera_init(&c);
}

void loop() {
  delay(2000);
  if (initResult != ESP_OK) { Serial.printf("camera init FAILED: 0x%x\n", initResult); return; }
  sensor_t *s = esp_camera_sensor_get();
  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) { Serial.printf("sensor PID 0x%04x, capture FAILED\n", s ? s->id.PID : 0); return; }
  Serial.printf("sensor PID 0x%04x, frame %u bytes, %ux%u\n", s ? s->id.PID : 0, (unsigned)fb->len, fb->width, fb->height);
  esp_camera_fb_return(fb);
}
