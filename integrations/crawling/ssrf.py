from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse


class UnsafeURLError(ValueError):
    """Raised when a target URL violates SSRF safety rules."""


BLOCKED_HOSTNAMES = {"localhost", "metadata.google.internal", "metadata", "0.0.0.0"}


def _assert_global_ip(raw_ip: str) -> None:
    ip = ipaddress.ip_address(raw_ip)
    # Unwrap IPv4-mapped IPv6 addresses like ::ffff:127.0.0.1
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
        raise UnsafeURLError(f"Blocked non-public IP address: {ip}")


def validate_safe_url(raw_url: str, *, fail_closed_dns: bool = True) -> str:
    if not raw_url or not isinstance(raw_url, str):
        raise UnsafeURLError("URL is required")
    url = raw_url.strip()
    if "://" in url and not url.lower().startswith(("http://", "https://")):
        raise UnsafeURLError(f"Unsupported URL scheme: {url.split('://', 1)[0]}")
    if not url.lower().startswith(("http://", "https://")):
        url = f"https://{url}"

    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise UnsafeURLError(f"Unsupported URL scheme: {parsed.scheme}")
    if parsed.username or parsed.password:
        raise UnsafeURLError("URLs with embedded credentials are not allowed")
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        raise UnsafeURLError("URL is missing a hostname")
    if host in BLOCKED_HOSTNAMES or host.endswith(".local") or host.endswith(".internal") or host.endswith(".localhost"):
        raise UnsafeURLError(f"Blocked internal hostname: {host}")

    # Direct IP literal check
    try:
        _assert_global_ip(host)
        return url
    except ValueError as exc:
        if isinstance(exc, UnsafeURLError):
            raise

    # Resolve ALL DNS records; fail closed if resolution fails or any record is non-public
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        if fail_closed_dns:
            raise UnsafeURLError(f"Hostname could not be resolved safely: {host}") from exc
        return url

    if not infos:
        raise UnsafeURLError(f"Hostname resolved to no addresses: {host}")
    for info in infos:
        _assert_global_ip(info[4][0])

    return url
