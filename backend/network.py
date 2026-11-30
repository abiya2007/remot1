"""LAN IP discovery and QR code generation for mobile phone access."""

from __future__ import annotations

import ipaddress
import socket
from io import BytesIO
from typing import Any


def get_lan_ips() -> list[str]:
    """Return likely LAN IPv4 addresses of this PC, ordered by best reachability."""
    ips: list[str] = []

    # Primary outbound interface heuristic (doesn't transmit packets)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            primary = sock.getsockname()[0]
            if primary and not primary.startswith("127."):
                ips.append(primary)
    except OSError:
        pass

    # Add other non-loopback IPv4 addresses assigned to hostname
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            addr = info[4][0]
            if not addr or addr in ips:
                continue
            try:
                ip_obj = ipaddress.ip_address(addr)
                if not ip_obj.is_loopback and not ip_obj.is_link_local:
                    ips.append(addr)
            except ValueError:
                continue
    except OSError:
        pass

    return ips


def build_qr_svg(url: str) -> str:
    """Generate a clean inline SVG QR code for the mobile remote URL."""
    import qrcode
    import qrcode.image.svg

    qr = qrcode.QRCode(version=1, box_size=8, border=2)
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buf = BytesIO()
    img.save(buf)
    return buf.getvalue().decode("utf-8")


def get_mobile_access_info(port: int = 8765) -> dict[str, Any]:
    """Return LAN URLs and QR SVG so a mobile phone on the same Wi-Fi can open the remote."""
    ips = get_lan_ips()
    urls = [f"http://{ip}:{port}" for ip in ips]
    primary_url = urls[0] if urls else f"http://127.0.0.1:{port}"
    qr_svg = build_qr_svg(primary_url)
    return {
        "port": port,
        "primary_url": primary_url,
        "urls": urls,
        "has_lan_ip": bool(ips),
        "qr_svg": qr_svg,
    }
