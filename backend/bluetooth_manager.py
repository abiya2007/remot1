"""Real Windows Bluetooth (BLE GATT + Classic/Serial SPP) & Virtual TV transport manager."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field, asdict
from typing import Any, Awaitable, Callable, Literal

import serial
import serial.tools.list_ports
from bleak import BleakClient, BleakScanner

from .profiles import TVState, RemoteConfig, detect_tv_brand

logger = logging.getLogger(__name__)

TransportMode = Literal["none", "ble", "serial", "simulator"]


@dataclass
class AdapterDiagnostics:
    available: bool = False
    device_id: str | None = None
    radio_name: str = "Unknown"
    radio_state: str = "UNKNOWN"
    central_role_supported: bool = False
    peripheral_role_supported: bool = False
    classic_supported: bool = False
    low_energy_supported: bool = False
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DiscoveredDevice:
    id: str
    name: str
    address: str
    kind: Literal["ble", "classic", "serial", "simulator"]
    rssi: int | None = None
    paired: bool = False
    tv_brand: str | None = None
    service_uuids: list[str] = field(default_factory=list)
    port: str | None = None
    details: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class GattCharacteristicInfo:
    uuid: str
    service_uuid: str
    service_description: str
    description: str
    properties: list[str]
    writable: bool
    notifiable: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class BluetoothTVManager:
    """Manages Bluetooth adapter diagnostics, device discovery, and TV command transport."""

    def __init__(
        self,
        config: RemoteConfig,
        tv_state: TVState,
        on_event: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> None:
        self.config = config
        self.tv_state = tv_state
        self.on_event = on_event

        self.mode: TransportMode = "none"
        self.connected_device: dict[str, Any] | None = None
        self._ble_client: BleakClient | None = None
        self._serial_port: serial.Serial | None = None
        self._gatt_characteristics: list[GattCharacteristicInfo] = []
        self._lock = asyncio.Lock()

    async def _emit(self, event_type: str, payload: dict[str, Any]) -> None:
        if self.on_event is not None:
            try:
                await self.on_event({"type": event_type, **payload})
            except Exception as exc:
                logger.debug("Event callback error: %s", exc)

    async def get_diagnostics(self) -> AdapterDiagnostics:
        """Inspect Windows Bluetooth adapter & radio state via WinRT."""
        diag = AdapterDiagnostics()
        try:
            from winrt.windows.devices.bluetooth import BluetoothAdapter
            from winrt.windows.devices.radios import Radio, RadioKind, RadioState

            adapter = await BluetoothAdapter.get_default_async()
            if adapter is not None:
                diag.available = True
                diag.device_id = adapter.device_id
                diag.central_role_supported = bool(adapter.is_central_role_supported)
                diag.peripheral_role_supported = bool(adapter.is_peripheral_role_supported)
                diag.classic_supported = bool(adapter.is_classic_supported)
                diag.low_energy_supported = bool(adapter.is_low_energy_supported)

            radios = await Radio.get_radios_async()
            for radio in radios:
                if radio.kind == RadioKind.BLUETOOTH:
                    diag.radio_name = radio.name
                    diag.radio_state = RadioState(radio.state).name
                    break

            if not diag.available:
                diag.note = "No Bluetooth adapter detected on this PC."
            elif diag.radio_state != "ON":
                diag.note = f"Bluetooth radio is currently {diag.radio_state}. Turn Bluetooth ON to scan for TVs."
            elif not diag.peripheral_role_supported:
                diag.note = (
                    "Adapter supports Central/Client mode (BLE GATT & Classic SPP). "
                    "Windows/adapter does not support BLE Peripheral HID remote emulation."
                )
            else:
                diag.note = "Bluetooth adapter ready (Central & Peripheral roles supported)."
        except Exception as exc:
            diag.note = f"Bluetooth diagnostics unavailable: {exc}"
        return diag

    async def set_radio_state(self, turn_on: bool) -> dict[str, Any]:
        """Attempt to toggle the Windows Bluetooth radio ON or OFF."""
        try:
            from winrt.windows.devices.radios import Radio, RadioKind, RadioState, RadioAccessStatus

            access = await Radio.request_access_async()
            if access != RadioAccessStatus.ALLOWED:
                return {
                    "ok": False,
                    "message": f"Windows denied programmatic radio toggle ({RadioAccessStatus(access).name}). Please toggle Bluetooth in Windows Settings.",
                }

            radios = await Radio.get_radios_async()
            for radio in radios:
                if radio.kind == RadioKind.BLUETOOTH:
                    target = RadioState.ON if turn_on else RadioState.OFF
                    result = await radio.set_state_async(target)
                    ok = result == RadioAccessStatus.ALLOWED
                    diag = await self.get_diagnostics()
                    return {
                        "ok": ok,
                        "radio_state": diag.radio_state,
                        "message": f"Bluetooth radio set to {diag.radio_state}" if ok else f"Failed ({RadioAccessStatus(result).name})",
                    }
            return {"ok": False, "message": "No Bluetooth radio found."}
        except Exception as exc:
            return {"ok": False, "message": f"Could not change Bluetooth radio state: {exc}"}

    async def scan_devices(self, timeout: float = 5.0) -> dict[str, Any]:
        """Scan BLE advertisements, WinRT paired Bluetooth devices, and Bluetooth COM ports."""
        diag = await self.get_diagnostics()
        ble_devices: list[DiscoveredDevice] = []
        classic_devices: list[DiscoveredDevice] = []
        serial_devices: list[DiscoveredDevice] = []
        warnings: list[str] = []

        # 1. BLE Advertisement Scan (requires radio ON)
        if diag.radio_state == "ON":
            try:
                found = await BleakScanner.discover(timeout=timeout, return_adv=True)
                for address, (dev, adv) in found.items():
                    name = dev.name or adv.local_name or "Unknown BLE Device"
                    m_ids = list(adv.manufacturer_data.keys()) if adv.manufacturer_data else []
                    brand = detect_tv_brand(name, m_ids)
                    ble_devices.append(
                        DiscoveredDevice(
                            id=f"ble:{address}",
                            name=name,
                            address=address,
                            kind="ble",
                            rssi=adv.rssi,
                            paired=False,
                            tv_brand=brand,
                            service_uuids=list(adv.service_uuids or []),
                            details=f"RSSI {adv.rssi} dBm" + (f" • {brand}" if brand else ""),
                        )
                    )
                ble_devices.sort(key=lambda d: (d.tv_brand is None, -(d.rssi or -999)))
            except Exception as exc:
                warnings.append(f"BLE scan error: {exc}")
        else:
            warnings.append(f"BLE scan skipped because Bluetooth radio is {diag.radio_state}.")

        # 2. WinRT Paired / Known Classic & LE devices
        try:
            from winrt.windows.devices.enumeration import DeviceInformation
            from winrt.windows.devices.bluetooth import BluetoothDevice, BluetoothLEDevice

            seen_ids: set[str] = set()
            for selector, label in (
                (BluetoothDevice.get_device_selector(), "Classic BT"),
                (BluetoothLEDevice.get_device_selector(), "Paired BLE"),
            ):
                infos = await DeviceInformation.find_all_async_aqs_filter(selector)
                for info in infos:
                    if info.id in seen_ids:
                        continue
                    seen_ids.add(info.id)
                    brand = detect_tv_brand(info.name)
                    is_paired = bool(info.pairing.is_paired) if info.pairing else False
                    classic_devices.append(
                        DiscoveredDevice(
                            id=f"winrt:{info.id}",
                            name=info.name or "Unnamed Bluetooth Device",
                            address=info.id.split("-")[-1] if "-" in info.id else info.id,
                            kind="classic",
                            paired=is_paired,
                            tv_brand=brand,
                            details=f"{label} • {'Paired' if is_paired else 'Unpaired'}",
                        )
                    )
        except Exception as exc:
            warnings.append(f"WinRT device enumeration warning: {exc}")

        # 3. Serial COM ports (Bluetooth SPP / IR Bridges)
        try:
            ports = await asyncio.to_thread(serial.tools.list_ports.comports)
            for p in ports:
                desc = p.description or p.device
                is_bt = "bluetooth" in desc.lower() or "bt" in desc.lower() or "rfcomm" in (p.hwid or "").lower()
                serial_devices.append(
                    DiscoveredDevice(
                        id=f"serial:{p.device}",
                        name=f"{p.device} — {desc}",
                        address=p.device,
                        kind="serial",
                        port=p.device,
                        paired=is_bt,
                        tv_brand=detect_tv_brand(desc) or ("Bluetooth SPP Port" if is_bt else "Serial Port"),
                        details=p.hwid or desc,
                    )
                )
        except Exception as exc:
            warnings.append(f"Serial port scan warning: {exc}")

        return {
            "diagnostics": diag.to_dict(),
            "ble": [d.to_dict() for d in ble_devices],
            "classic": [d.to_dict() for d in classic_devices],
            "serial": [d.to_dict() for d in serial_devices],
            "warnings": warnings,
        }

    async def disconnect(self) -> dict[str, Any]:
        """Disconnect any active Bluetooth or simulator transport."""
        async with self._lock:
            prev_mode = self.mode
            if self._ble_client is not None:
                try:
                    await self._ble_client.disconnect()
                except Exception as exc:
                    logger.debug("BLE disconnect cleanup: %s", exc)
                self._ble_client = None

            if self._serial_port is not None:
                try:
                    await asyncio.to_thread(self._serial_port.close)
                except Exception as exc:
                    logger.debug("Serial close cleanup: %s", exc)
                self._serial_port = None

            self._gatt_characteristics = []
            self.mode = "none"
            self.connected_device = None

        await self._emit(
            "connection",
            {"mode": "none", "connected": False, "device": None, "message": f"Disconnected ({prev_mode})"},
        )
        return {"connected": False, "mode": "none"}

    async def connect_simulator(self, name: str = "Living Room Smart TV (Simulator)") -> dict[str, Any]:
        """Connect to the built-in Virtual Smart TV Simulator."""
        await self.disconnect()
        async with self._lock:
            self.mode = "simulator"
            self.connected_device = {
                "name": name,
                "address": "VIRTUAL-TV-01",
                "kind": "simulator",
                "brand": "Virtual Smart TV",
            }
        await self._emit(
            "connection",
            {
                "mode": "simulator",
                "connected": True,
                "device": self.connected_device,
                "message": f"Connected to {name}",
            },
        )
        return {"connected": True, "mode": "simulator", "device": self.connected_device}

    async def connect_serial(self, port: str, baudrate: int = 9600, name: str | None = None) -> dict[str, Any]:
        """Connect to a Bluetooth SPP / Serial COM port."""
        await self.disconnect()
        async with self._lock:
            try:
                ser = await asyncio.to_thread(serial.Serial, port, baudrate, timeout=1)
                self._serial_port = ser
                self.mode = "serial"
                self.connected_device = {
                    "name": name or f"Bluetooth Serial ({port})",
                    "address": port,
                    "kind": "serial",
                    "baudrate": baudrate,
                }
            except Exception as exc:
                return {"connected": False, "mode": "none", "error": f"Failed to open {port}: {exc}"}

        await self._emit(
            "connection",
            {
                "mode": "serial",
                "connected": True,
                "device": self.connected_device,
                "message": f"Connected to {port} at {baudrate} baud",
            },
        )
        return {"connected": True, "mode": "serial", "device": self.connected_device}

    async def connect_ble(self, address: str, name: str | None = None, timeout: float = 12.0) -> dict[str, Any]:
        """Connect to a BLE device via BleakClient and enumerate its GATT services."""
        await self.disconnect()
        async with self._lock:
            def _on_disconnected(_client: BleakClient) -> None:
                asyncio.create_task(self._handle_ble_disconnect())

            client = BleakClient(address, timeout=timeout, disconnected_callback=_on_disconnected)
            try:
                await client.connect()
            except Exception as exc:
                return {"connected": False, "mode": "none", "error": f"BLE connection failed: {exc}"}

            characteristics: list[GattCharacteristicInfo] = []
            for service in client.services:
                for char in service.characteristics:
                    props = list(char.properties)
                    writable = ("write" in props) or ("write-without-response" in props)
                    notifiable = ("notify" in props) or ("indicate" in props)
                    characteristics.append(
                        GattCharacteristicInfo(
                            uuid=str(char.uuid),
                            service_uuid=str(service.uuid),
                            service_description=service.description or "GATT Service",
                            description=char.description or "Characteristic",
                            properties=props,
                            writable=writable,
                            notifiable=notifiable,
                        )
                    )

            # Subscribe to notifiable characteristics so TV responses show in log
            for ch_info in characteristics:
                if ch_info.notifiable:
                    try:
                        await client.start_notify(ch_info.uuid, self._make_notify_handler(ch_info.uuid))
                    except Exception:
                        pass

            self._ble_client = client
            self._gatt_characteristics = characteristics
            self.mode = "ble"
            self.connected_device = {
                "name": name or address,
                "address": address,
                "kind": "ble",
                "brand": detect_tv_brand(name),
            }

            # Auto-select saved characteristic if present, else first writable one
            writable_uuids = [c.uuid for c in characteristics if c.writable]
            if self.config.selected_characteristic_uuid not in writable_uuids:
                self.config.selected_characteristic_uuid = writable_uuids[0] if writable_uuids else None

        await self._emit(
            "connection",
            {
                "mode": "ble",
                "connected": True,
                "device": self.connected_device,
                "gatt_count": len(self._gatt_characteristics),
                "selected_characteristic": self.config.selected_characteristic_uuid,
                "message": f"BLE Connected to {name or address} ({len(writable_uuids)} writable characteristics)",
            },
        )
        return {
            "connected": True,
            "mode": "ble",
            "device": self.connected_device,
            "characteristics": [c.to_dict() for c in self._gatt_characteristics],
            "selected_characteristic": self.config.selected_characteristic_uuid,
        }

    def _make_notify_handler(self, char_uuid: str) -> Callable[[Any, bytearray], None]:
        def _handler(_sender: Any, data: bytearray) -> None:
            raw = bytes(data)
            text = raw.decode("utf-8", errors="replace")
            asyncio.create_task(
                self._emit(
                    "gatt_notify",
                    {
                        "uuid": char_uuid,
                        "hex": raw.hex(" ").upper(),
                        "text": text,
                    },
                )
            )
        return _handler

    async def _handle_ble_disconnect(self) -> None:
        if self.mode == "ble":
            self._ble_client = None
            self._gatt_characteristics = []
            self.mode = "none"
            self.connected_device = None
            await self._emit(
                "connection",
                {"mode": "none", "connected": False, "device": None, "message": "BLE device disconnected"},
            )

    def get_gatt_characteristics(self) -> list[dict[str, Any]]:
        return [c.to_dict() for c in self._gatt_characteristics]

    def select_characteristic(self, uuid: str) -> bool:
        for ch in self._gatt_characteristics:
            if ch.uuid.lower() == uuid.lower() and ch.writable:
                self.config.selected_characteristic_uuid = ch.uuid
                self.config.save()
                return True
        return False

    async def send_remote_command(self, command: str, value: int | None = None) -> dict[str, Any]:
        """Update TV UI state and transmit encoded command over the active transport."""
        state_info = self.tv_state.apply_command(command, value=value)
        payload_bytes, payload_preview = self.config.encode_payload(command, value=value)

        transmitted = False
        transport_note = ""

        if self.mode == "none":
            transport_note = "No device connected — connect via Bluetooth or start Simulator."
        elif self.mode == "simulator":
            transmitted = True
            transport_note = f"Simulator executed {payload_preview}"
        elif self.mode == "serial":
            if self._serial_port and self._serial_port.is_open:
                try:
                    await asyncio.to_thread(self._serial_port.write, payload_bytes)
                    await asyncio.to_thread(self._serial_port.flush)
                    transmitted = True
                    transport_note = f"SPP sent [{payload_preview}]"
                except Exception as exc:
                    transport_note = f"Serial write error: {exc}"
            else:
                transport_note = "Serial port is closed."
        elif self.mode == "ble":
            if self._ble_client and self._ble_client.is_connected:
                target_uuid = self.config.selected_characteristic_uuid
                if not target_uuid:
                    transport_note = "Connected via BLE, but this TV/device exposed no writable GATT characteristic."
                else:
                    char_info = next((c for c in self._gatt_characteristics if c.uuid == target_uuid), None)
                    response = bool(char_info and "write" in char_info.properties)
                    try:
                        await self._ble_client.write_gatt_char(target_uuid, payload_bytes, response=response)
                        transmitted = True
                        transport_note = f"BLE GATT wrote [{payload_preview}] to {target_uuid[:8]}..."
                    except Exception as exc:
                        transport_note = f"BLE write failed: {exc}"
            else:
                transport_note = "BLE client disconnected."

        result = {
            "ok": transmitted or self.mode == "simulator",
            "mode": self.mode,
            "transmitted": transmitted,
            "command": command.upper().strip(),
            "payload": payload_preview,
            "note": state_info.get("note", ""),
            "transport_note": transport_note,
            "tv_state": self.tv_state.to_dict(),
        }
        await self._emit("remote_event", result)
        return result

    def status_snapshot(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "connected": self.mode != "none",
            "device": self.connected_device,
            "selected_characteristic": self.config.selected_characteristic_uuid,
            "tv_state": self.tv_state.to_dict(),
        }
