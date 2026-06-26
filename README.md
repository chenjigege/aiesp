# AI Status Light · 桌面 AI 状态灯

一盏放在桌面的 AI 状态灯。当 AI 助手（如 **Claude Code**）在干活时，ESP32-S3 驱动的 **OLED 屏幕**和 **WS2812 RGB 灯**会实时反映它的状态：思考、工作、等你确认、完成……

- 🖥️ OLED 屏：左边一个会**阴晴圆缺**的月亮动画，右边高亮显示**当前状态**
- 💡 板载 8 颗 WS2812：按状态显示颜色 + 呼吸/闪烁
- 🔌 两条同步通道：**WiFi (HTTP)** 和 **蓝牙 (BLE)**，同时可用
- 🪝 通过 Claude Code **hooks** 自动同步——你发消息变绿、它答完变青、要你确认变黄

> 项目最初为 Codex 设计，现已改用 Claude Code hooks 自动同步（`server.py` 里仍保留了未启用的 `.codex_status` 轮询旧逻辑）。

## 硬件

| 组件 | 型号 | 接口 |
|------|------|------|
| 主控 | ESP32-S3（MicroPython 1.24） | CH343 USB 串口 |
| 屏幕 | HW-236 SSD1306 OLED 128×64 | 7 针 SPI |
| LED | 板载 WS2812 RGB ×8 | GPIO48（板载，无需接线） |
| WiFi | 在 `esp32/config.py` 配置 | STA 模式 |
| 蓝牙 | BLE Nordic UART (NUS) | 广播名 `AI-LED-<DEVICE_ID>` |

### 接线（OLED）

```
OLED (HW-236)      ESP32-S3
----------------------------
SCLK (D0)          GPIO 13
MOSI (D1)          GPIO 11
CS   (D2)          GPIO 10
DC   (D3)          GPIO 9
RST  (D4)          GPIO 8
VCC                3.3V（不亮就试 5V）
GND                GND
```

WS2812 是**板载的 8 颗**，数据脚在 **GPIO48**，无需自己接线。

## 项目结构

```
ai_status/
├── start.bat                   一键启动（先杀旧服务器，再启动 + 开面板）
├── upload.py                   上传固件到 ESP32
├── desktop/
│   ├── server.py               FastAPI 桌面服务器（端口 8000，转发 WiFi + BLE）
│   ├── cli.py                  命令行控制工具
│   └── static/
│       └── index.html          Web 控制面板（实时状态 + WiFi/BLE 指示）
└── esp32/
    ├── config.example.py       配置模板（复制为 config.py 填入 WiFi）
    ├── config.py               你的本地配置（含 WiFi 密码，已 .gitignore）
    ├── main.py                 ESP32 固件主程序
    └── lib/
        ├── neopixel.py         WS2812 驱动（基于 RMT 硬件）
        └── ssd1306.py          OLED 驱动
```

## 依赖

```bash
pip install fastapi uvicorn bleak mpremote
# 或固件上传用 ampy： pip install adafruit-ampy
```

## 快速开始

### 1. 配置并烧录固件

```bash
cd ai_status/esp32
cp config.example.py config.py      # Windows: copy config.example.py config.py
# 编辑 config.py，填入你的 WiFi 名和密码
cd ..
python upload.py COM14               # 换成你的串口号
```

### 2. 启动桌面服务器

```bash
cd ai_status/desktop
python server.py
```

或直接双击 `start.bat`（会自动结束占用 8000 端口的旧进程、启动服务器、打开面板）。

### 3. 打开控制面板

浏览器访问 [http://localhost:8000/](http://localhost:8000/)，可手动切换状态，并查看 WiFi / BLE 连接指示灯。

> 服务器默认把状态发往 `10.10.165.149`。设备 IP 不同就用环境变量覆盖：
> `set AI_LED_ESP32_IP=192.168.x.x`（或网页面板里 **Set IP**），蓝牙则自动按广播名连接。

## 状态说明

| 状态 | LED 效果 | OLED | 适用场景 |
|------|----------|------|----------|
| working | 绿色呼吸 | WORKING | AI 正在处理任务 |
| done | 青色常亮 | DONE! | 任务完成 |
| error | 红色闪烁 | ERROR | 出错了 |
| permission | 黄色闪烁 | WAITING | 等待用户确认 / 输入 |
| thinking | 紫色常亮 | THINK.. | AI 在思考 |
| idle | 关闭 | IDLE | 空闲等待 |

OLED 始终显示：左侧月亮（约 15 秒一轮阴晴圆缺）+ 星星，右侧 STATUS 高亮条显示当前状态。

## 同步 Claude Code 状态（自动）

通过 Claude Code 的 hooks，这盏灯会自动反映 Claude 在做什么。在全局 `~/.claude/settings.json` 配置：

| Claude Code 事件 | 状态 | 灯效 | 含义 |
|------------------|------|------|------|
| SessionStart     | idle | 熄灭 | 会话开始 / 空闲 |
| UserPromptSubmit | working | 绿色呼吸 | 你提交了消息，Claude 开始干活 |
| Notification     | permission | 黄色闪烁 | Claude 在等你确认（权限 / 输入） |
| Stop             | done | 青色常亮 | Claude 完成了本轮回答 |
| SessionEnd       | off | 熄灭 | 关闭 Claude Code |

每个钩子用 `curl` 把状态 POST 到 `http://localhost:8000/api/set/<状态>`，服务器再转发给设备。钩子是**异步、1 秒超时、失败不影响 Claude** 的，所以即使灯没开也不会拖慢 Claude。

钩子示例（exec 形式，不依赖 shell，Windows 可用）：

```json
{
  "hooks": {
    "UserPromptSubmit": [
      { "hooks": [ { "type": "command", "command": "curl.exe",
        "args": ["-s", "-m", "1", "-X", "POST", "http://localhost:8000/api/set/working"],
        "async": true, "timeout": 3 } ] }
    ]
  }
}
```

**前提：桌面服务器要一直运行。** 双击 `start.bat` 即可（可放进 Windows「启动」文件夹实现开机自启）。

## 蓝牙（BLE）通道

ESP32-S3 同时跑 **BLE + WiFi**，桌面服务器**两条通道一起发**（命令幂等不冲突，哪条通用哪条）。蓝牙的好处：不依赖 WiFi、不用管 IP / 网段，带着走也能连。

- 固件用 **Nordic UART Service (NUS)** 做 BLE 外设，广播名 `AI-LED-<DEVICE_ID>`。
- 向写特征 `6e400002-b5a3-f393-e0a9-e50e24dcca9e` 写状态字符串（如 `working`）即触发对应灯效，等价于 HTTP `/set/<状态>`。
- 桌面服务器用 `bleak` 自动扫描并保持连接、掉线自动重连；改设备名用环境变量 `AI_LED_BLE_NAME`。
- 任意 BLE 调试 App（nRF Connect 等）也能直接连上手动发状态。
- 注意：BLE 同一时刻只能一个中心端连设备——服务器连着时手机就连不上（反之亦然）。

## API 接口

### 直接控制 ESP32（端口 80）

```bash
curl http://<设备IP>/status          # 获取状态
curl http://<设备IP>/set/working      # 设置状态：working/done/error/permission/thinking/idle/off
curl http://<设备IP>/scan             # 设备发现
```

### 桌面服务器 API（端口 8000）

```bash
curl http://localhost:8000/api/status                 # 状态 + esp32 IP + ble 连接情况
curl -X POST http://localhost:8000/api/set/working    # 设置状态（转发到设备）
# 设置 ESP32 IP（JSON body）
curl -X POST http://localhost:8000/api/esp32/set-ip -H "Content-Type: application/json" -d "{\"ip\":\"10.10.165.149\"}"
curl http://localhost:8000/api/esp32/scan             # 扫描同网段 ESP32
```

### WebSocket

控制面板通过 `ws://localhost:8000/ws` 接收实时状态推送。

## 固件行为

1. 上电 → 初始化 LED、OLED（显示启动画面）
2. 启动 **BLE** 广播（不依赖 WiFi）
3. 连接 WiFi → 显示 IP
4. 启动 HTTP 服务器（端口 80）
5. 主循环：刷新月亮动画 + LED 灯效，处理 HTTP / BLE 收到的状态命令

## 注意

- ESP32-S3 的 PSRAM 型号在这块板子上不匹配，固件会报 PSRAM 错误但能正常运行（可用内存略小）。
- OLED 不亮：检查排线，试着把 VCC 接 5V 而非 3.3V。
- 板载 8 颗 WS2812 在 **GPIO48**。全亮较耗电，用 `config.py` 的 `LED_BRIGHTNESS`（默认 0.3）限亮度；若灯不稳或掉电，请换 5V 充电头供电。
- `config.py` 含 WiFi 密码，已被 `.gitignore` 忽略；克隆后请从 `config.example.py` 复制再填。
