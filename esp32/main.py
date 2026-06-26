# AI Status Light - ESP32 固件
# ESP32 + SSD1306 OLED (HW-236) + WS2812 RGB LED (HW-678)
# HTTP API 接收状态命令，控制屏幕 + LED

import network, socket, time, gc, json, machine, math
from machine import Pin, SoftSPI
from micropython import const
import ssd1306

try:
    from config import *
except ImportError:
    WIFI_SSID = "YourWiFi"
    WIFI_PASSWORD = "YourPassword"
    DEVICE_ID = "desk1"
    WS2812_PIN = 48; NUM_LEDS = 8; LED_BRIGHTNESS = 0.3
    OLED_WIDTH = 128; OLED_HEIGHT = 64
    OLED_SCLK = 13; OLED_MOSI = 11; OLED_CS = 10; OLED_DC = 9; OLED_RST = 8
    HTTP_PORT = 80

# Default for configs that predate the brightness setting
LED_BRIGHTNESS = globals().get("LED_BRIGHTNESS", 0.3)

current_status = "idle"; oled = None; ws2812 = None
_breath_start = 0; _blink_start = 0; _blink_on = True
_moon_phase = 0.0; _oled_last = 0
BLACK = 0; WHITE = 1
# 夜空小星星（右侧/上下区域，避开中间的状态高亮条）
STARS = ((64, 4), (82, 8), (100, 3), (118, 9), (70, 46), (120, 46), (98, 54), (112, 54))

# BLE 外设：IRQ 事件 + 特征值权限标志 + 运行时句柄
_IRQ_CONNECT = const(1); _IRQ_DISCONNECT = const(2); _IRQ_WRITE = const(3)
_F_READ = const(0x02); _F_WRITE_NR = const(0x04); _F_WRITE = const(0x08); _F_NOTIFY = const(0x10)
_ble = None; _rx_handle = 0; _tx_handle = 0; _ble_conns = set(); _ble_cmd = None

# ====== OLED 初始化 ======
def init_oled():
    global oled
    try:
        spi = SoftSPI(baudrate=4000000, polarity=0, phase=0,
                      sck=Pin(OLED_SCLK), mosi=Pin(OLED_MOSI), miso=Pin(12))
        cs = Pin(OLED_CS, Pin.OUT); dc = Pin(OLED_DC, Pin.OUT); rst = Pin(OLED_RST, Pin.OUT)
        oled = ssd1306.SSD1306_SPI(OLED_WIDTH, OLED_HEIGHT, spi, dc, cs, rst)
        oled.contrast(128)
        print("[OLED] OK")
        return True
    except Exception as e:
        print("[OLED] FAIL:", e)
        return False

# ====== WS2812 ======
def led_init():
    global ws2812
    try:
        # Try built-in neopixel first, fall back to lib/neopixel.py
        try:
            import neopixel
        except ImportError:
            from lib import neopixel
        ws2812 = neopixel.NeoPixel(Pin(WS2812_PIN), NUM_LEDS)
        ws2812.fill((0, 0, 0)); ws2812.write()
        print("[LED] OK on GPIO", WS2812_PIN)
        return True
    except Exception as e:
        print("[LED] FAIL:", e)
        return False

def led_set(r, g, b):
    if ws2812:
        s = LED_BRIGHTNESS
        ws2812.fill((int(r * s), int(g * s), int(b * s)))
        ws2812.write()

# ====== OLED 显示 ======
def show_splash():
    oled.fill(BLACK)
    oled.text("AI Status", max(0, (128 - 9 * 8) // 2), 8, WHITE)
    oled.text("Light", max(0, (128 - 5 * 8) // 2), 18, WHITE)
    oled.hline(0, 30, 128, WHITE)
    oled.text("AI-LED-" + DEVICE_ID, max(0, (128 - len(DEVICE_ID) * 8 - 56) // 2), 36, WHITE)
    oled.show()

STATUS_LABELS = {
    "working": "WORKING", "idle": "IDLE", "done": "DONE!",
    "permission": "WAITING", "error": "ERROR",
    "thinking": "THINK..", "busy": "BUSY", "off": "OFF"
}

# ---- 月相绘制 ----
def _circle(cx, cy, r):
    # 中点画圆，描出月亮轮廓（新月时也能看到圆环）
    x = r; y = 0; e = 0
    while x >= y:
        for px, py in ((cx + x, cy + y), (cx + y, cy + x), (cx - y, cy + x), (cx - x, cy + y),
                       (cx - x, cy - y), (cx - y, cy - x), (cx + y, cy - x), (cx + x, cy - y)):
            if 0 <= px < 128 and 0 <= py < 64:
                oled.pixel(px, py, WHITE)
        y += 1
        if e <= 0: e += 2 * y + 1
        if e > 0: x -= 1; e -= 2 * x + 1

def _moon(cx, cy, r, phase):
    # phase 0..1: 0=新月 -> 0.5=满月 -> 1=回到新月；逐行填亮被照亮的部分
    cosv = math.cos(phase * 6.2831853)
    waxing = phase < 0.5
    for dy in range(-r, r + 1):
        yy = cy + dy
        if yy < 0 or yy >= 64:
            continue
        ww = r * r - dy * dy
        if ww < 0:
            continue
        w = int(math.sqrt(ww))
        xt = int(cx + cosv * w)
        x0, x1 = (xt, cx + w) if waxing else (cx - w, xt)
        if x1 >= x0:
            oled.hline(x0, yy, x1 - x0 + 1, WHITE)
    _circle(cx, cy, r)

def render_screen():
    # 左：月相动画；右：当前状态（反白高亮，一眼可见）
    if oled is None:
        return
    oled.fill(BLACK)
    for sx, sy in STARS:
        oled.pixel(sx, sy, WHITE)
    _moon(28, 32, 22, _moon_phase)
    label = STATUS_LABELS.get(current_status, current_status.upper())
    rx = 58; rw = 128 - rx
    oled.text("STATUS", rx + max(0, (rw - 6 * 8) // 2), 4, WHITE)
    by, bh = 24, 13
    oled.fill_rect(rx, by, rw, bh, WHITE)
    oled.text(label, rx + max(0, (rw - len(label) * 8) // 2), by + 3, BLACK)
    tag = "Moon"
    oled.text(tag, rx + max(0, (rw - len(tag) * 8) // 2), 50, WHITE)
    oled.show()

def update_oled():
    # 由主循环高频调用，按帧率推进月相
    global _moon_phase, _oled_last
    if oled is None:
        return
    now = time.ticks_ms()
    if time.ticks_diff(now, _oled_last) < 90:
        return
    _oled_last = now
    _moon_phase += 0.006          # ~15s 走完一轮阴晴圆缺
    if _moon_phase >= 1.0:
        _moon_phase -= 1.0
    render_screen()

def show_status(state):
    global current_status
    current_status = state
    render_screen()

def show_ip(ip):
    oled.fill(BLACK)
    oled.text("Connected!", max(0, (128 - 10 * 8) // 2), 4, WHITE)
    oled.text(ip, max(0, (128 - len(ip) * 8) // 2), 20, WHITE)
    oled.text("HTTP ready", max(0, (128 - 10 * 8) // 2), 40, WHITE)
    oled.show()

def show_off():
    oled.fill(BLACK)
    oled.text("AI LED", max(0, (128 - 6 * 8) // 2), 12, WHITE)
    oled.text("Idle", max(0, (128 - 4 * 8) // 2), 28, WHITE)
    oled.show()

# ====== LED 动画 ======
def update_anim():
    global _blink_start, _blink_on
    s = current_status
    if s == "working":
        e = (time.ticks_ms() - _breath_start) % 2000
        if e < 1000:
            lv = int(e / 1000 * 255)
        else:
            lv = int((2000 - e) / 1000 * 255)
        led_set(0, lv, 0)
    elif s == "permission":
        if time.ticks_diff(time.ticks_ms(), _blink_start) >= 180:
            _blink_on = not _blink_on
            _blink_start = time.ticks_ms()
            led_set(255 if _blink_on else 0, 255 if _blink_on else 0, 0)
    elif s == "error":
        if time.ticks_diff(time.ticks_ms(), _blink_start) >= 350:
            _blink_on = not _blink_on
            _blink_start = time.ticks_ms()
            led_set(255 if _blink_on else 0, 0, 0)
    update_oled()   # 每个 tick 推进屏幕月相动画
    poll_ble()      # 处理蓝牙写入的状态命令

# ====== 命令映射 ======
CMD_MAP = {
    "working_breathe": "working", "green_breath": "working", "running": "working",
    "start": "working", "working": "working",
    "done": "done", "stop": "done", "complete": "done", "success_chase": "done",
    "attention": "permission", "input": "permission", "need_input": "permission",
    "permission": "permission", "blink_yellow": "permission", "busy": "busy",
    "blink_red": "error", "error": "error", "stop_failure": "error",
    "red": "error", "green": "working", "yellow": "permission",
    "thinking": "thinking", "idle": "idle", "off": "off",
}

LED_COLORS = {
    "working": (0, 255, 0), "idle": (0, 0, 0), "done": (0, 200, 255),
    "permission": (255, 255, 0), "error": (255, 0, 0),
    "thinking": (128, 0, 255), "busy": (255, 165, 0), "off": (0, 0, 0)
}

def handle_status(cmd):
    global _breath_start, _blink_start, _blink_on
    c = cmd.lower().replace("-", "_")
    s = CMD_MAP.get(c, "idle")
    rgb = LED_COLORS.get(s, (0, 0, 0))
    if s == "working":
        _breath_start = time.ticks_ms()
        led_set(0, 255, 0)
    elif s in ("permission", "error"):
        _blink_start = time.ticks_ms()
        _blink_on = True
        led_set(rgb[0], rgb[1], rgb[2])
    else:
        led_set(rgb[0], rgb[1], rgb[2])
    show_status(s)

# ====== BLE 外设（与 WiFi 并行；中心端写状态字符串即触发 handle_status）======
# 采用 Nordic UART Service (NUS)，bleak / 多数 BLE App 都能直接用
def _adv_payload(name=None):
    import struct
    p = bytearray()
    def _ap(t, v):
        p.extend(bytes((len(v) + 1, t)) + v)
    _ap(0x01, struct.pack("B", 0x06))   # flags: LE General Discoverable + 不支持经典蓝牙
    if name:
        _ap(0x09, name.encode())
    return p

def _ble_adv():
    if _ble:
        _ble.gap_advertise(100000, adv_data=_adv_payload(name="AI-LED-" + DEVICE_ID))

def _ble_irq(event, data):
    global _ble_cmd
    if event == _IRQ_CONNECT:
        _ble_conns.add(data[0]); print("[BLE] central connected")
    elif event == _IRQ_DISCONNECT:
        _ble_conns.discard(data[0]); print("[BLE] disconnected, re-advertising"); _ble_adv()
    elif event == _IRQ_WRITE:
        conn_handle, attr_handle = data
        if attr_handle == _rx_handle:
            _ble_cmd = _ble.gatts_read(_rx_handle)   # 仅暂存，主循环里再处理

def ble_init():
    global _ble, _rx_handle, _tx_handle
    try:
        import bluetooth
        _ble = bluetooth.BLE()
        _ble.active(True)
        _ble.irq(_ble_irq)
        svc_uuid = bluetooth.UUID("6e400001-b5a3-f393-e0a9-e50e24dcca9e")
        rx_uuid = bluetooth.UUID("6e400002-b5a3-f393-e0a9-e50e24dcca9e")  # write 状态
        tx_uuid = bluetooth.UUID("6e400003-b5a3-f393-e0a9-e50e24dcca9e")  # notify (备用)
        svc = (svc_uuid, ((rx_uuid, _F_WRITE | _F_WRITE_NR), (tx_uuid, _F_READ | _F_NOTIFY)))
        ((_rx_handle, _tx_handle),) = _ble.gatts_register_services((svc,))
        _ble_adv()
        print("[BLE] OK, advertising as AI-LED-" + DEVICE_ID)
        return True
    except Exception as e:
        print("[BLE] FAIL:", e)
        return False

def poll_ble():
    # 主循环每个 tick 调用：取出 IRQ 暂存的命令并处理（避免在 IRQ 里做重活）
    global _ble_cmd
    if _ble_cmd is not None:
        v = _ble_cmd; _ble_cmd = None
        try:
            c = v.decode().strip()
        except Exception:
            c = ""
        if c:
            print("[BLE] cmd:", c); handle_status(c)

# ====== HTTP 服务器 ======
def http_server():
    addr = socket.getaddrinfo("0.0.0.0", HTTP_PORT)[0][-1]
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(addr); srv.listen(2); srv.settimeout(0.05)
    print("[HTTP] on", HTTP_PORT)

    while True:
        try:
            cl, addr = srv.accept()
        except OSError:
            update_anim(); continue

        try:
            cl.settimeout(3.0)
            req = b""
            while True:
                c = cl.recv(256)
                if not c:
                    break
                req += c
                if b"\r\n\r\n" in req:
                    break
            if not req:
                cl.close(); update_anim(); continue

            ln = req.split(b"\r\n")[0].decode().split(" ", 2)
            method, path = ln[0], ln[1]
            print("[HTTP]", method, path)

            def jr(code, data):
                b = json.dumps(data)
                cl.send(("HTTP/1.1 %d OK\r\nContent-Type: application/json\r\nAccess-Control-Allow-Origin: *\r\nConnection: close\r\n\r\n" % code).encode() + b.encode())

            if path in ("/", "/status"):
                jr(200, {"device": "AI-LED-" + DEVICE_ID, "status": current_status, "statuses": list(LED_COLORS.keys())})
            elif path.startswith("/set/"):
                s = path.split("/")[2]
                if s in CMD_MAP or s in LED_COLORS:
                    handle_status(s)
                    jr(200, {"status": s, "result": "OK"})
                else:
                    jr(400, {"error": "unknown", "valid": list(LED_COLORS.keys())})
            elif path == "/scan":
                jr(200, {"device": "AI-LED-" + DEVICE_ID, "type": "ai-status-light", "version": "1.0"})
            else:
                cl.send(b"HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\n")
        except Exception as e:
            print("[HTTP]", e)
        finally:
            cl.close(); update_anim()

# ====== WiFi ======
def connect_wifi():
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if wlan.isconnected():
        print("[NET]", wlan.ifconfig()[0]); return wlan
    print("[NET] connecting to", WIFI_SSID)
    wlan.connect(WIFI_SSID, WIFI_PASSWORD)
    for i in range(30):
        if wlan.isconnected():
            print("[NET]", wlan.ifconfig()[0]); return wlan
        time.sleep(1)
    print("[NET] FAILED"); return wlan

# ====== 主函数 ======
def main():
    print("=" * 40)
    print("AI Status Light v1.0")
    print("Device: AI-LED-" + DEVICE_ID)
    print("=" * 40)
    led_init(); init_oled(); show_splash()
    ble_init()   # 蓝牙先起来（不依赖 WiFi），随后再连 WiFi
    wlan = connect_wifi()
    if wlan and wlan.isconnected():
        ip = wlan.ifconfig()[0]
        print("[NET] IP:", ip)
        time.sleep(2); show_ip(ip); time.sleep(4)
    else:
        oled.fill(BLACK)
        oled.text("WiFi FAILED", max(0, (128 - 11 * 8) // 2), 20, WHITE)
        oled.text("Check config", max(0, (128 - 12 * 8) // 2), 36, WHITE)
        oled.show(); time.sleep(4)
    handle_status("working")
    time.sleep(0.5)
    handle_status("idle")
    print("[MAIN] HTTP server...")
    http_server()

if __name__ == "__main__":
    main()
