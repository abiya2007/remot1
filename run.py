"""Launcher for the BlueZap Bluetooth TV Remote web application (PC + Mobile LAN)."""

from __future__ import annotations

import threading
import time
import webbrowser

import uvicorn

from backend.network import get_mobile_access_info

BIND_HOST = "0.0.0.0"
LOCAL_HOST = "127.0.0.1"
PORT = 8765


def _open_browser() -> None:
    time.sleep(1.0)
    webbrowser.open(f"http://{LOCAL_HOST}:{PORT}")


def main() -> None:
    net = get_mobile_access_info(port=PORT)
    print("=" * 58)
    print("  BlueZap Bluetooth TV Remote")
    print(f"  PC Browser : http://{LOCAL_HOST}:{PORT}")
    if net["has_lan_ip"]:
        for url in net["urls"]:
            print(f"  Mobile URL : {url}  (same Wi-Fi)")
    else:
        print("  Mobile URL : Connect PC to Wi-Fi/LAN to access from phone")
    print("=" * 58)
    threading.Thread(target=_open_browser, daemon=True).start()
    uvicorn.run("backend.app:app", host=BIND_HOST, port=PORT, reload=False)


if __name__ == "__main__":
    main()
