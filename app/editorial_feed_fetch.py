"""HTTPS-only feed transport with DNS pinning and bounded reads."""
import http.client
import ipaddress
import socket
import ssl
from urllib.parse import urlsplit

from app.editorial_discovery import MAX_FEED_BYTES


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, hostname, address):
        super().__init__(hostname, port=443, timeout=15, context=ssl.create_default_context())
        self.address = address

    def connect(self):
        raw = socket.create_connection((self.address, 443), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


def public_addresses(host):
    addresses = {item[4][0] for item in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
    if not addresses or any(not ipaddress.ip_address(a).is_global for a in addresses):
        raise ValueError("Feed host must resolve only to public addresses")
    return sorted(addresses)


def fetch_document(url):
    parts = urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password
            or parts.port not in (None, 443) or parts.fragment):
        raise ValueError("Feed URL must be HTTPS on port 443 without credentials")
    address = public_addresses(parts.hostname)[0]
    connection = PinnedHTTPSConnection(parts.hostname, address)
    try:
        target = (parts.path or "/") + ("?" + parts.query if parts.query else "")
        connection.request("GET", target, headers={"User-Agent": "PatchNotesStudio/2.0",
                                                    "Accept-Encoding": "identity"})
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError(f"Feed HTTP status {response.status}; redirects are not followed")
        if response.getheader("Content-Encoding", "identity").lower() != "identity":
            raise ValueError("Compressed feed responses are not accepted")
        raw = response.read(MAX_FEED_BYTES + 1)
        if len(raw) > MAX_FEED_BYTES:
            raise ValueError("Feed exceeds size limit")
        media_type = response.getheader("Content-Type", "").split(";",1)[0].strip().lower()
        return raw, media_type
    except http.client.HTTPException as exc:
        raise ValueError("Invalid feed HTTP response") from exc
    finally:
        connection.close()


def fetch_feed(url):
    return fetch_document(url)[0]
