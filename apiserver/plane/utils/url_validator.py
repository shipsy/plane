# Python imports
import ipaddress
import logging
import socket
from urllib.parse import urlparse


class BlockedURLError(ValueError):
    """Raised when an outbound URL points at a disallowed destination"""


class HostResolutionError(BlockedURLError):
    """Raised when the hostname cannot be resolved (may be temporary)"""


# NAT64 well-known prefix: the last 32 bits are an IPv4 address
NAT64_NETWORK = ipaddress.ip_network("64:ff9b::/96")

# IPv6 ranges that are never a webhook destination, not even an allowed internal one
BLOCKED_IPV6_NETWORKS = tuple(
    ipaddress.ip_network(network)
    for network in (
        "::/96",  # IPv4-compatible
        "::ffff:0:0:0/96",  # IPv4-translated (RFC 6145)
        "64:ff9b:1::/48",  # local NAT64
        "2002::/16",  # 6to4
        "2001::/32",  # Teredo
        "fec0::/10",  # site-local
        "100::/64",  # discard
        "fd00:ec2::254/128",  # AWS metadata
    )
)


def is_blocked_ip(value, allow_private=False):
    """
    Block every address that is not publicly routable: private, loopback,
    link-local (incl. cloud metadata 169.254.169.254), shared, reserved,
    unspecified and multicast ranges. IPv4-mapped IPv6 is checked as IPv4.
    With allow_private, only loopback, link-local, multicast, unspecified,
    reserved and BLOCKED_IPV6_NETWORKS addresses are blocked.
    """
    ip = ipaddress.ip_address(value)
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    elif ip.version == 6 and ip in NAT64_NETWORK:
        ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    elif ip.version == 6 and any(ip in net for net in BLOCKED_IPV6_NETWORKS):
        return True
    if allow_private:
        return (
            ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_unspecified
            or ip.is_reserved
        )
    return not ip.is_global or ip.is_multicast


def is_blocked_ip_before_ipv6_fix(value, allow_private=False):
    """is_blocked_ip without BLOCKED_IPV6_NETWORKS"""
    ip = ipaddress.ip_address(value)
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    elif ip.version == 6 and ip in NAT64_NETWORK:
        ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    if allow_private:
        return (
            ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_unspecified
            or ip.is_reserved
        )
    return not ip.is_global or ip.is_multicast


def is_allowed_internal_url(url, allowed_urls):
    """True if url has an allowed prefix's scheme, host, port and path."""
    parsed = urlparse(url)
    if ".." in parsed.path.split("/"):
        return False
    for allowed in allowed_urls:
        prefix = urlparse(allowed)
        if (
            parsed.scheme == prefix.scheme
            and parsed.hostname == prefix.hostname
            and parsed.port == prefix.port
            and parsed.path.startswith(prefix.path)
        ):
            return True
    return False


def validate_outbound_url(url, blocked_domains=(), allowed_urls=()):
    """
    Validate a user supplied URL before the server makes a request to it.
    Resolves the hostname and rejects it if any resolved address is blocked.
    Returns the hostname; raises BlockedURLError otherwise.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise BlockedURLError("Invalid schema. Only HTTP and HTTPS are allowed.")

    hostname = (parsed.hostname or "").rstrip(".").lower()
    if not hostname:
        raise BlockedURLError("Invalid URL: No hostname found.")

    if hostname == "localhost" or hostname.endswith(".localhost"):
        raise BlockedURLError("Local URLs are not allowed.")

    if any(
        hostname == domain or hostname.endswith("." + domain)
        for domain in blocked_domains
    ):
        raise BlockedURLError("URL domain or its subdomain is not allowed.")

    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        addresses = socket.getaddrinfo(hostname, port)
    except (socket.gaierror, UnicodeError, ValueError):
        raise HostResolutionError("Hostname could not be resolved.")

    if not addresses:
        raise BlockedURLError("No IP addresses found for the hostname.")

    allow_private = is_allowed_internal_url(url, allowed_urls)
    for address in addresses:
        ip = address[4][0]
        if is_blocked_ip_before_ipv6_fix(ip, allow_private=allow_private):
            raise BlockedURLError("URL resolves to a blocked IP address.")
        if is_blocked_ip(ip, allow_private=allow_private):
            # Log-only until Mon 4 Jan 2027. To enforce, raise here instead.
            # Error level: production drops anything lower from this logger
            logging.getLogger("plane").error(
                "SSRF_IPV6_CHECK host=%s address=%s", hostname, ip
            )

    return hostname
