import ipaddress, socket
from urllib.parse import urlparse
from fastapi import HTTPException


class TemporaryDNSFailure(HTTPException):
    """A transient DNS error with the existing HTTP response for API callers."""


def validate_url(url: str, allow_private: bool = False):
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise HTTPException(400, "Only absolute http/https URLs are allowed.")
    if p.username or p.password:
        raise HTTPException(400, "URLs with embedded credentials are not allowed.")
    if allow_private:
        return
    if p.hostname.lower() == "localhost" or p.hostname.lower().endswith(".localhost"):
        raise HTTPException(400, "Localhost is blocked.")
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80))
    except socket.gaierror as exc:
        error = TemporaryDNSFailure if exc.errno == socket.EAI_AGAIN else HTTPException
        raise error(400, "Hostname could not be resolved.") from exc
    for info in infos:
        if not ipaddress.ip_address(info[4][0]).is_global:
            raise HTTPException(400, "Private, loopback, link-local and reserved IPs are blocked.")
