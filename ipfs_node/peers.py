"""Peer membership and discovery, independent of file contents."""
import logging
import threading
from urllib.parse import urlsplit
from .contracts import DiscoveryTransport
from .errors import PeerUnavailable

log = logging.getLogger(__name__)


def normalize_peer(url: str) -> str:
    url = url.strip().rstrip("/")
    p = urlsplit(url)
    if p.scheme != "http" or not p.hostname or p.username or p.password or p.path or p.query or p.fragment:
        raise ValueError("Peer must be an HTTP base URL")
    _ = p.port
    return url


class PeerManager:
    def __init__(self, self_url: str, seeds: list[str], transport: DiscoveryTransport):
        self.self_url = normalize_peer(self_url)
        self.transport = transport
        self._peers: set[str] = set()
        self._lock = threading.Lock()
        for peer in seeds:
            self.add_peer(peer)

    def add_peer(self, url: str) -> None:
        url = normalize_peer(url)
        if url != self.self_url:
            with self._lock:
                self._peers.add(url)

    def peers(self) -> list[str]:
        with self._lock:
            return sorted(self._peers)

    def discover(self) -> None:
        for peer in self.peers():
            try:
                for url in self.transport.register(peer, self.self_url):
                    self.add_peer(url)
            except (PeerUnavailable, ValueError):
                log.debug("Discovery: peer unavailable: %s", peer)
