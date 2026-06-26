#!/usr/bin/env python3
"""一键上传 AI Status Light 固件到 ESP32"""
import sys
import subprocess
import glob
import os

ESP32_DIR = os.path.join(os.path.dirname(__file__), "esp32")

FILES = [
    "main.py",
    "config.py",
    "lib/ssd1306.py",
    "lib/neopixel.py",
]


def find_serial_ports():
    """查找可用的串口"""
    if sys.platform == "win32":
        ports = []
        for i in range(256):
            try:
                import serial
                s = serial.Serial("COM" + str(i))
                s.close()
                ports.append("COM" + str(i))
            except (OSError, serial.SerialException):
                pass
        return ports
    else:
        return glob.glob("/dev/tty.*") + glob.glob("/dev/cu.*")


def upload(port, local_path, remote_path):
    try:
        result = subprocess.run(
            ["ampy", "--port", port, "put", local_path, remote_path],
            check=True, capture_output=True, text=True,
        )
        print("  [OK] " + remote_path)
        return True
    except subprocess.CalledProcessError as e:
        print("  [FAIL] " + remote_path + ": " + (e.stderr.strip() or str(e)))
        return False


def main():
    port = sys.argv[1] if len(sys.argv) > 1 else None

    print("=" * 50)
    print("AI Status Light - 上传工具")
    print("=" * 50)

    if not port:
        print()
        print("扫描串口...")
        ports = find_serial_ports()
        if ports:
            print("发现串口: " + ", ".join(ports))
            print("使用: " + ports[0])
            port = ports[0]
        else:
            print("未发现串口，请指定端口: python upload.py COMx")
            sys.exit(1)

    print("端口: " + port)
    print()

    # 创建远程目录
    for d in ["/lib"]:
        subprocess.run(["ampy", "--port", port, "mkdir", d], capture_output=True)

    # 上传文件
    success = True
    for f in FILES:
        local = os.path.join(ESP32_DIR, f)
        if not os.path.exists(local):
            print("  [SKIP] /" + f + " (not found)")
            continue
        ok = upload(port, local, "/" + f)
        success = success and ok

    print()
    if success:
        print("全部上传成功！重启 ESP32 即可运行。")
        print()
        print("用法:")
        print("  1. 断开 USB 重新连接，或按 ESP32 的 EN/RST 键")
        print("  2. 观察屏幕显示 IP 地址")
        print("  3. 在浏览器访问 http://<ESP32_IP>/ 查看状态")
        print("  4. 发送状态: curl http://<ESP32_IP>/set/working")
    else:
        print("部分文件上传失败，请重试。")


if __name__ == "__main__":
    main()
