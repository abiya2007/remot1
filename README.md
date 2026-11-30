# BlueZap — Bluetooth TV Remote Web App

A web-based TV remote control that connects over Bluetooth (BLE GATT & Bluetooth Serial SPP) from your Windows PC and displays an interactive, hardware-styled TV remote in your browser.

## Features
- **Interactive TV Remote UI**: OLED readout, Power, Source, Mute, 0–9 direct channel entry, `CH+` / `CH-` rocker, `VOL+` / `VOL-` rocker, `PREV` channel, D-Pad (`OK`, `BACK`, `HOME`, `MENU`, `EXIT`), media playback keys, and keyboard shortcuts.
- **Bluetooth Scanning & Connection**:
  - **BLE Nearby (`bleak`)**: Scans Bluetooth Low Energy advertisements, highlights detected Smart TVs / IR bridges, connects via GATT, enumerates all writable characteristics, and subscribes to GATT notifications.
  - **Paired / Classic BT & Serial COM Ports (`winrt` + `pyserial`)**: Lists paired Windows Bluetooth devices and Bluetooth SPP serial COM ports (e.g., ESP32 / HC-05 / HC-06 Bluetooth-to-IR bridges).
  - **Bluetooth Adapter Diagnostics & Radio Toggle**: Displays Windows adapter capabilities and lets you toggle Bluetooth radio state.
  - **Virtual TV Simulator**: Test channel zapping, digit tuning, favorites, and remote keys even before pairing a physical TV.
- **Quick Channel Favorites & Custom Keycodes**: Save favorite channels and customize `Text`, `JSON`, or `Hex` command payloads persisted to `profiles_config.json`.

## Important Hardware Note (Windows Bluetooth)
Many Smart TVs expect a remote to pair as a **Bluetooth HID Peripheral** (keyboard/consumer-control device). Windows desktop Bluetooth stacks and adapters such as the **Realtek Bluetooth 4.2 Adapter** (`is_peripheral_role_supported = False`) cannot advertise as a BLE HID Peripheral. BlueZap operates in **Bluetooth Central / Client** mode (BLE GATT characteristic writes + Bluetooth Serial SPP) and includes a **Virtual TV Simulator** for local testing.

## Quick Start (PC + Mobile Phone)
1. Install dependencies (if not already installed):
   ```powershell
   python -m pip install -r requirements.txt
   ```
2. Start the server (opens `http://127.0.0.1:8765` on your PC and prints your Mobile Wi-Fi URL):
   ```powershell
   python run.py
   ```
   Or double-click `start_remote.bat`.
3. **Open on your Mobile Phone**:
   - Connect your phone to the **same Wi-Fi network** (or mobile hotspot) as your PC.
   - Scan the **QR code** shown in the **Use on Mobile Phone** card (or open `http://<YOUR-PC-LAN-IP>:8765`).
   - If Windows Firewall asks for network access for Python, allow **Private networks** so your phone can reach port `8765`.
   - Tap **Add to Home Screen** on Android/iOS to install BlueZap as a full-screen mobile remote app.

## Run Tests
```powershell
python -m pytest -v
```
