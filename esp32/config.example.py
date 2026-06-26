# 复制本文件为 config.py 再填入你自己的值：
#   cp config.example.py config.py   （Windows: copy config.example.py config.py）
# config.py 已被 .gitignore 忽略，不会上传，避免泄露 WiFi 密码。

# WiFi 配置 - 改为你自己的 WiFi
WIFI_SSID = "YourWiFi"
WIFI_PASSWORD = "YourPassword"

# 设备名称（同时是 BLE 广播名 AI-LED-<DEVICE_ID>）
DEVICE_ID = "desk1"

# WS2812 RGB LED 配置（HW-678 板载灯：数据脚 GPIO48，共 8 颗）
WS2812_PIN = 48
NUM_LEDS = 8
LED_BRIGHTNESS = 0.3  # 0.0-1.0 全局亮度；8 颗全亮会刺眼且耗电易掉电

# HW-236 SSD1306 OLED 配置（7 针 SPI）
OLED_WIDTH = 128
OLED_HEIGHT = 64
OLED_SCLK = 13
OLED_MOSI = 11
OLED_CS = 10
OLED_DC = 9
OLED_RST = 8

# HTTP 服务器端口
HTTP_PORT = 80
