"""Tests for BlueZap Bluetooth TV Remote backend, profiles, and API."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.profiles import RemoteConfig, TVState, detect_tv_brand


def test_tv_state_channel_navigation_and_digits() -> None:
    tv = TVState(channel=3, previous_channel=1)

    tv.apply_command("CH_UP")
    assert tv.channel == 4
    assert tv.previous_channel == 3

    tv.apply_command("CH_DOWN")
    assert tv.channel == 3
    assert tv.previous_channel == 4

    tv.apply_command("PREV_CH")
    assert tv.channel == 4
    assert tv.previous_channel == 3

    tv.apply_command("DIGIT_1")
    tv.apply_command("DIGIT_0")
    tv.apply_command("DIGIT_5")
    assert tv.digit_buffer == "105"

    tv.apply_command("OK")
    assert tv.channel == 105
    assert tv.digit_buffer == ""
    assert tv.previous_channel == 4

    # Standby blocks channel changes
    tv.apply_command("POWER")
    assert tv.power is False
    blocked = tv.apply_command("CH_UP")
    assert blocked["applied"] is False
    assert tv.channel == 105


def test_tv_state_wrap_and_volume() -> None:
    tv = TVState(channel=1, volume=99)
    tv.apply_command("CH_DOWN")
    assert tv.channel == 999
    tv.apply_command("CH_UP")
    assert tv.channel == 1

    tv.apply_command("VOL_UP")
    assert tv.volume == 100
    tv.apply_command("MUTE")
    assert tv.muted is True
    tv.apply_command("VOL_DOWN")
    assert tv.muted is False
    assert tv.volume == 98


def test_remote_config_encoding_and_persistence(tmp_path: Path) -> None:
    cfg_file = tmp_path / "cfg.json"
    cfg = RemoteConfig(payload_format="text", append_newline=True)
    raw, preview = cfg.encode_payload("CH_UP")
    assert raw == b"KEY_CHUP\n"
    assert preview == "KEY_CHUP"

    cfg.payload_format = "json"
    raw_json, _ = cfg.encode_payload("CH_SET", value=42)
    assert b'"command":"CH_SET"' in raw_json
    assert b'"channel":42' in raw_json

    cfg.payload_format = "hex"
    cfg.key_map["CH_UP"] = "E0 E0 48 B7"
    raw_hex, hex_preview = cfg.encode_payload("CH_UP")
    assert raw_hex == bytes.fromhex("E0 E0 48 B7")
    assert hex_preview == "E0 E0 48 B7"

    cfg.save(cfg_file)
    reloaded = RemoteConfig.load(cfg_file)
    assert reloaded.payload_format == "hex"
    assert reloaded.key_map["CH_UP"] == "E0 E0 48 B7"


def test_brand_detection() -> None:
    assert detect_tv_brand("[TV] Samsung QLED 55") == "Samsung TV"
    assert detect_tv_brand("LG webOS TV") == "LG webOS TV"
    assert detect_tv_brand("ESP32-IR-Remote") == "ESP32 IR Bridge"
    assert detect_tv_brand("Unknown", [0x012D]) == "Sony TV"


def test_api_simulator_and_websocket(tmp_path: Path) -> None:
    app = create_app(config_path=tmp_path / "test_cfg.json")
    with TestClient(app) as client:
        home = client.get("/")
        assert home.status_code == 200
        assert "BlueZap TV Remote" in home.text

        status = client.get("/api/status").json()
        assert "diagnostics" in status
        assert status["connection"]["connected"] is False

        conn = client.post("/api/bluetooth/connect", json={"kind": "simulator"}).json()
        assert conn["connected"] is True
        assert conn["mode"] == "simulator"

        with client.websocket_connect("/ws") as ws:
            snap = ws.receive_json()
            assert snap["type"] == "snapshot"
            assert snap["mode"] == "simulator"

            res = client.post("/api/remote/command", json={"command": "CH_SET", "value": 10}).json()
            assert res["ok"] is True
            assert res["tv_state"]["channel"] == 10

            evt = ws.receive_json()
            assert evt["type"] == "remote_event"
            assert evt["tv_state"]["channel"] == 10

        upd = client.post(
            "/api/config",
            json={"payload_format": "text", "favorites": [{"channel": 42, "name": "Docu"}]},
        ).json()
        assert upd["ok"] is True
        assert upd["favorites"] == [{"channel": 42, "name": "Docu"}]

        dis = client.post("/api/bluetooth/disconnect").json()
        assert dis["connected"] is False


def test_ble_transport_writes_gatt_characteristic(tmp_path: Path) -> None:
    async def _run() -> None:
        app = create_app(config_path=tmp_path / "ble_cfg.json")
        manager = app.state.manager

        fake_char = MagicMock()
        fake_char.uuid = "12345678-1234-5678-1234-56789abcdef1"
        fake_char.description = "TV Remote Control"
        fake_char.properties = ["write", "notify"]

        fake_service = MagicMock()
        fake_service.uuid = "12345678-1234-5678-1234-56789abcdef0"
        fake_service.description = "TV Service"
        fake_service.characteristics = [fake_char]

        fake_client = MagicMock()
        fake_client.is_connected = True
        fake_client.services = [fake_service]
        fake_client.connect = AsyncMock(return_value=True)
        fake_client.disconnect = AsyncMock(return_value=True)
        fake_client.start_notify = AsyncMock(return_value=None)
        fake_client.write_gatt_char = AsyncMock(return_value=None)

        with patch("backend.bluetooth_manager.BleakClient", return_value=fake_client):
            res = await manager.connect_ble("AA:BB:CC:DD:EE:FF", name="Test Smart TV")
            assert res["connected"] is True
            assert res["selected_characteristic"] == fake_char.uuid

            cmd_res = await manager.send_remote_command("CH_UP")
            assert cmd_res["transmitted"] is True
            fake_client.write_gatt_char.assert_awaited_once_with(
                fake_char.uuid, b"KEY_CHUP\n", response=True
            )
            await manager.disconnect()

    asyncio.run(_run())


def test_scan_endpoint_returns_diagnostics_and_lists(tmp_path: Path) -> None:
    app = create_app(config_path=tmp_path / "scan_cfg.json")
    with TestClient(app) as client:
        res = client.post("/api/bluetooth/scan", json={"timeout": 1.0})
        assert res.status_code == 200
        data = res.json()
        assert "diagnostics" in data
        assert isinstance(data["ble"], list)
        assert isinstance(data["classic"], list)
        assert isinstance(data["serial"], list)


def test_mobile_network_and_pwa_endpoints(tmp_path: Path) -> None:
    app = create_app(config_path=tmp_path / "mobile_cfg.json")
    with TestClient(app) as client:
        manifest = client.get("/manifest.webmanifest")
        assert manifest.status_code == 200
        assert manifest.json()["short_name"] == "BlueZap"

        net = client.get("/api/network")
        assert net.status_code == 200
        data = net.json()
        assert "primary_url" in data
        assert "<svg" in data["qr_svg"]
