from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
from urllib.parse import urljoin, urlsplit, urlunsplit

CONNECT_TIMEOUT = 15
MAX_REDIRECTS = 5


class RemoteFetchError(ValueError):
    pass


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host: str, port: int, address: str):
        super().__init__(host, port, timeout=CONNECT_TIMEOUT)
        self.address = address

    def connect(self):
        self.sock = socket.create_connection((self.address, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, port: int, address: str):
        super().__init__(host, port, timeout=CONNECT_TIMEOUT, context=ssl.create_default_context())
        self.address = address

    def connect(self):
        sock = socket.create_connection((self.address, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except Exception:
            sock.close()
            raise


def _validated_address(url: str):
    if not isinstance(url, str) or not url or len(url) > 8192:
        raise RemoteFetchError("Enter a valid public HTTP or HTTPS file URL.")
    if any(ord(char) < 32 for char in url):
        raise RemoteFetchError("The URL contains invalid control characters.")
    try:
        parsed = urlsplit(url)
        scheme = parsed.scheme.lower()
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise RemoteFetchError("The URL is malformed.") from exc
    if scheme not in {"http", "https"} or not host:
        raise RemoteFetchError("Only public HTTP and HTTPS URLs are supported.")
    if parsed.username is not None or parsed.password is not None:
        raise RemoteFetchError("URLs containing usernames or passwords are not allowed.")
    expected_port = 443 if scheme == "https" else 80
    if port not in (None, expected_port):
        raise RemoteFetchError("Custom URL ports are not allowed.")
    try:
        ipaddress.ip_address(host.split("%", 1)[0])
        normalized_host = host
    except ValueError:
        try:
            normalized_host = host.encode("idna").decode("ascii")
        except UnicodeError as exc:
            raise RemoteFetchError("The remote hostname is invalid.") from exc

    try:
        address_info = socket.getaddrinfo(normalized_host, expected_port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise RemoteFetchError("The remote host could not be resolved.") from exc
    addresses = []
    for info in address_info:
        address = info[4][0]
        try:
            parsed_address = ipaddress.ip_address(address.split("%", 1)[0])
        except ValueError:
            raise RemoteFetchError("The remote host resolved to an invalid address.")
        if not parsed_address.is_global:
            raise RemoteFetchError("Private, local, and reserved network addresses are not allowed.")
        if address not in addresses:
            addresses.append(address)
    if not addresses:
        raise RemoteFetchError("The remote host did not resolve to a public address.")
    return parsed, normalized_host, expected_port, addresses[0]


def validate_public_url(url: str) -> None:
    _validated_address(url)


def _request_once(url: str, headers: dict[str, str]):
    parsed, host, port, address = _validated_address(url)
    if parsed.scheme.lower() == "https":
        connection = _PinnedHTTPSConnection(host, port, address)
    else:
        connection = _PinnedHTTPConnection(host, port, address)
    request_path = urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
    request_headers = {
        "Accept-Encoding": "identity",
        "Connection": "close",
        "User-Agent": "LAN-Media-Hub/1.0",
    }
    host_header = f"[{host}]" if ":" in host else host
    if parsed.port is not None:
        host_header = f"{host_header}:{parsed.port}"
    request_headers["Host"] = host_header
    request_headers.update(headers)
    try:
        connection.putrequest("GET", request_path, skip_host=True, skip_accept_encoding=True)
        for name, value in request_headers.items():
            connection.putheader(name, value)
        connection.endheaders()
        return connection.getresponse(), connection
    except (OSError, ssl.SSLError, http.client.HTTPException, ValueError) as exc:
        connection.close()
        raise RemoteFetchError("Could not connect to the public media URL.") from exc


def open_public_url(url: str, range_header: str | None = None,
                    if_range: str | None = None):
    headers = {}
    if range_header:
        headers["Range"] = range_header
    if if_range:
        headers["If-Range"] = if_range
    current_url = url
    for redirect_number in range(MAX_REDIRECTS + 1):
        response, connection = _request_once(current_url, headers)
        if response.status not in {301, 302, 303, 307, 308}:
            return response, connection, current_url
        location = response.getheader("Location")
        response.close()
        connection.close()
        if not location or redirect_number == MAX_REDIRECTS:
            raise RemoteFetchError("The remote URL has too many or invalid redirects.")
        next_url = urljoin(current_url, location)
        if urlsplit(current_url).scheme.lower() == "https" and urlsplit(next_url).scheme.lower() == "http":
            raise RemoteFetchError("HTTPS links cannot redirect to an insecure HTTP URL.")
        current_url = next_url
    raise RemoteFetchError("The remote URL could not be opened.")
