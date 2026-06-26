#!/usr/bin/env python3
"""AI Status Light - CLI 工具"""
import argparse
import http.client
import json
import sys

STATUSES = ["working", "idle", "done", "permission", "error", "thinking", "busy", "off"]

SERVER = "localhost:8000"


def main():
    parser = argparse.ArgumentParser(description="AI Status Light CLI")
    sub = parser.add_subparsers(dest="cmd")

    p_set = sub.add_parser("set", help="Set status")
    p_set.add_argument("status", choices=STATUSES)
    p_set.add_argument("--server", default=SERVER)

    p_get = sub.add_parser("get", help="Get current status")
    p_get.add_argument("--server", default=SERVER)

    p_esp32 = sub.add_parser("esp32", help="Send directly to ESP32")
    p_esp32.add_argument("ip", help="ESP32 IP address")
    p_esp32.add_argument("status", choices=STATUSES)

    args = parser.parse_args()

    if not args.cmd:
        parser.print_help()
        return

    if args.cmd == "set":
        conn = http.client.HTTPConnection(args.server)
        conn.request("POST", f"/api/set/{args.status}")
        resp = conn.getresponse()
        print(json.dumps(json.loads(resp.read()), indent=2))

    elif args.cmd == "get":
        conn = http.client.HTTPConnection(args.server)
        conn.request("GET", "/api/status")
        resp = conn.getresponse()
        print(json.dumps(json.loads(resp.read()), indent=2))

    elif args.cmd == "esp32":
        import asyncio
        async def send():
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(args.ip, 80), timeout=3.0)
            req = f"GET /set/{args.status} HTTP/1.1\r\nHost: {args.ip}\r\n\r\n"
            writer.write(req.encode())
            await writer.drain()
            r = (await asyncio.wait_for(reader.read(1024), timeout=3.0)).decode()
            print(r[:200])
            writer.close()
        asyncio.run(send())


if __name__ == "__main__":
    main()
