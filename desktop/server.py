#!/usr/bin/env python3
"""AI Status Light - Desktop status server"""
from __future__ import annotations

import asyncio, json, logging, os, socket, subprocess, sys, time
from pathlib import Path
from contextlib import asynccontextmanager
from typing import Optional, Set

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

try:
    from bleak import BleakClient, BleakScanner
    HAVE_BLE = True
except ImportError:
    HAVE_BLE = False

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ai-status-server")
STATIC_DIR = Path(__file__).parent / "static"

STATUS_COLORS = {
    "working": {"hex": "#00FF00", "label": "Working", "desc": "Codex is working"},
    "idle": {"hex": "#FFFFFF", "label": "Idle", "desc": "Waiting..."},
    "done": {"hex": "#00CCFF", "label": "Done", "desc": "Task complete!"},
    "permission": {"hex": "#FFFF00", "label": "Permission", "desc": "Waiting for you"},
    "error": {"hex": "#FF0000", "label": "Error", "desc": "Something went wrong"},
    "thinking": {"hex": "#8000FF", "label": "Thinking", "desc": "AI is thinking"},
    "busy": {"hex": "#FFA500", "label": "Busy", "desc": "Busy"},
    "off": {"hex": "#000000", "label": "Off", "desc": "LED Off"},
}

current_status = "idle"
esp32_ip: Optional[str] = None

# BLE transport (Nordic UART Service) — runs alongside WiFi/HTTP
ble_client = None
ble_connected = False
BLE_NAME = os.environ.get("AI_LED_BLE_NAME", "AI-LED-desk1")
BLE_RX_UUID = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"


class ConnectionManager:
    def __init__(self):
        self.active: Set[WebSocket] = set()

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.active.add(ws)

    def disconnect(self, ws: WebSocket):
        self.active.discard(ws)

    async def broadcast(self, msg: dict):
        m = json.dumps(msg)
        dead = set()
        for ws in self.active:
            try:
                await ws.send_text(m)
            except Exception:
                dead.add(ws)
        for ws in dead:
            self.active.discard(ws)


manager = ConnectionManager()


def scan_esp32():
    global esp32_ip
    logger.info("Scanning for ESP32...")
    try:
        if sys.platform == "win32":
            r = subprocess.run(["ipconfig"], capture_output=True, text=True)
            subnet = None
            for line in r.stdout.split("\n"):
                if "IPv4" in line:
                    ip = line.split(":")[-1].strip()
                    if ip.startswith("192.168.") or ip.startswith("10."):
                        p = ip.split(".")
                        subnet = f"{p[0]}.{p[1]}.{p[2]}."
                        break
            if not subnet:
                return None
        else:
            r = subprocess.run(["ifconfig"], capture_output=True, text=True)
            subnet = None
            for line in r.stdout.split("\n"):
                if "inet " in line and "192.168." in line:
                    p = line.strip().split()[1].split(".")
                    subnet = f"{p[0]}.{p[1]}.{p[2]}."
                    break
            if not subnet:
                return None

        import concurrent.futures

        def try_ip(ip):
            try:
                s = socket.socket()
                s.settimeout(0.3)
                s.connect((ip, 80))
                s.send(b"GET /scan HTTP/1.1\r\nHost: localhost\r\n\r\n")
                resp = s.recv(1024)
                s.close()
                if b"ai-status-light" in resp.lower():
                    return ip
            except Exception:
                pass
            return None

        # Full-subnet sweep so the light is found wherever DHCP placed it (e.g. .149).
        candidates = [f"{subnet}{i}" for i in range(1, 255)] + ["192.168.4.1"]

        with concurrent.futures.ThreadPoolExecutor(max_workers=20) as pool:
            for ip in pool.map(try_ip, candidates):
                if ip:
                    esp32_ip = ip
                    return ip
    except Exception as e:
        logger.warning(f"Scan failed: {e}")
    return None


def _do_send(ip: str, status: str):
    import socket
    try:
        s = socket.socket()
        s.settimeout(3)
        s.connect((ip, 80))
        s.send(f"GET /set/{status} HTTP/1.1\r\nHost: {ip}\r\nConnection: close\r\n\r\n".encode())
        s.recv(1024)
        s.close()
        return True
    except Exception:
        return False

async def send_to_esp32(status: str):
    ip = esp32_ip
    if not ip:
        return False, "ESP32 not found"
    try:
        loop = asyncio.get_event_loop()
        ok = await loop.run_in_executor(None, _do_send, ip, status)
        return ok, "OK"
    except Exception as e:
        return False, str(e)


# The PC and the light can sit on different /24 subnets (PC 10.10.167.x, light
# 10.10.165.x) yet still route to each other, so a same-subnet sweep won't find
# it. The light's IP is stable, so default to it directly (override via env or
# the /api/esp32/set-ip endpoint). Auto-scan stays available at /api/esp32/scan.
DEFAULT_ESP32_IP = os.environ.get("AI_LED_ESP32_IP", "10.10.165.149")


@asynccontextmanager
async def lifespan(app):
    global esp32_ip
    esp32_ip = DEFAULT_ESP32_IP or None
    if esp32_ip:
        logger.info(f"ESP32: {esp32_ip} (set AI_LED_ESP32_IP to override)")
    ble_task = None
    if HAVE_BLE:
        ble_task = asyncio.create_task(ble_manager())
        logger.info(f"[BLE] manager started (looking for {BLE_NAME})")
    else:
        logger.info("[BLE] bleak not installed; BLE forwarding disabled")
    yield
    if ble_task:
        ble_task.cancel()


app = FastAPI(title="AI Status Light Server", lifespan=lifespan)


@app.get("/api/status")
async def api_get():
    return {
        "status": current_status,
        "detail": STATUS_COLORS.get(current_status, {}),
        "esp32": esp32_ip,
        "ble": ble_connected,
    }


@app.post("/api/set/{status}")
async def api_set(status: str):
    global current_status
    if status not in STATUS_COLORS:
        return JSONResponse({"error": f"Unknown: {status}"}, 400)
    current_status = status
    await manager.broadcast({
        "type": "status_update",
        "status": status,
        "color": STATUS_COLORS[status]["hex"],
        "label": STATUS_COLORS[status]["label"],
        "desc": STATUS_COLORS[status]["desc"],
        "timestamp": time.time(),
    })
    # Forward to the ESP32 in the background so the response (and any hook caller)
    # returns instantly even if the light is slow/unreachable.
    asyncio.create_task(_forward_bg(status))
    return {"status": status, "esp32": "queued"}


async def _forward_bg(status: str):
    # Send over BOTH transports (idempotent on the device); whichever is up wins.
    ok, msg = await send_to_esp32(status)
    if not ok:
        logger.warning(f"ESP32(wifi): {msg}")
    await ble_write(status)


async def ble_write(status: str) -> bool:
    c = ble_client
    if HAVE_BLE and c is not None and ble_connected:
        try:
            await c.write_gatt_char(BLE_RX_UUID, status.encode(), response=False)
            return True
        except Exception as e:
            logger.warning(f"[BLE] write failed: {e}")
    return False


async def ble_manager():
    """Keep a BLE link to the light open; reconnect on drop. WiFi keeps working regardless."""
    global ble_client, ble_connected
    while True:
        try:
            dev = await BleakScanner.find_device_by_filter(
                lambda d, ad: (ad.local_name == BLE_NAME) or (d.name == BLE_NAME), timeout=10)
            if not dev:
                await asyncio.sleep(5)
                continue
            async with BleakClient(dev) as client:
                ble_client = client
                ble_connected = True
                logger.info(f"[BLE] connected {dev.address} ({BLE_NAME})")
                try:  # push current status on (re)connect
                    await client.write_gatt_char(BLE_RX_UUID, current_status.encode(), response=False)
                except Exception:
                    pass
                while client.is_connected:
                    await asyncio.sleep(1)
        except Exception as e:
            logger.warning(f"[BLE] {e}")
        finally:
            ble_connected = False
            ble_client = None
        await asyncio.sleep(3)


@app.websocket("/ws")
async def ws_ep(ws: WebSocket):
    await manager.connect(ws)
    try:
        info = STATUS_COLORS[current_status]
        await ws.send_text(json.dumps({
            "type": "status_update",
            "status": current_status,
            "color": info["hex"],
            "label": info["label"],
            "desc": info["desc"],
        }))
        while True:
            data = await ws.receive_text()
            msg = json.loads(data)
            if msg.get("action") == "set_status":
                await api_set(msg["status"])
    except Exception:
        manager.disconnect(ws)


@app.get("/api/esp32/scan")
async def api_scan():
    global esp32_ip
    ip = await asyncio.get_event_loop().run_in_executor(None, scan_esp32)
    return {"found": ip is not None, "ip": ip}


class IpBody(BaseModel):
    ip: str


@app.post("/api/esp32/set-ip")
async def api_set_ip(body: IpBody):
    global esp32_ip
    ip = body.ip
    if not ip:
        return JSONResponse({"error": "ip required"}, 400)
    esp32_ip = ip
    return {"ip": ip, "result": "OK"}


if STATIC_DIR.exists():
    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)


# ====== Codex Auto-Sync ======
import os

CODEX_WATCH_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".codex_status")
_last_codex_status = None

async def codex_monitor():
    global current_status, _last_codex_status
    while True:
        try:
            stat = await asyncio.get_event_loop().run_in_executor(None, _read_codex_file)
            if stat and stat != _last_codex_status and stat in STATUS_COLORS:
                _last_codex_status = stat
                ok, msg = await send_to_esp32(stat)
                if ok:
                    logger.info(f"[Codex] {stat} -> ESP32 OK")
        except:
            pass
        await asyncio.sleep(2)

def _read_codex_file():
    try:
        with open(CODEX_WATCH_FILE, "r") as f:
            return f.read().strip()
    except:
        return None
