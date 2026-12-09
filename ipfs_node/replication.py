"""Replication policy and historical synchronization; only one block per request."""
import logging
from typing import Protocol
from .contracts import ReplicationTransport, PeerDirectory, ManifestStore
from .core import parse_manifest, valid_cid
from .errors import MissingData, PeerUnavailable

log = logging.getLogger(__name__)


class LocalContent(Protocol):
    def get_block(self, cid: str, local: bool = False, preferred: str | None = None) -> bytes: ...
    def get_manifest(self, cid: str, local: bool = False, preferred: str | None = None) -> bytes: ...


class ReplicationService:
    def __init__(self, content: LocalContent, manifests: ManifestStore,
                 peers: PeerDirectory, transport: ReplicationTransport):
        self.content = content
        self.manifests = manifests
        self.peers = peers
        self.transport = transport

    def replicate(self, cid: str, raw: bytes) -> list[str]:
        confirmed = []
        ids = dict.fromkeys(parse_manifest(raw)["chunks"])
        for peer in self.peers.peers():
            try:
                for block_cid in ids:
                    self.transport.send(peer, "blocks", block_cid, self.content.get_block(block_cid, local=True))
                self.transport.send(peer, "manifests", cid, raw)
                confirmed.append(peer)
            except (PeerUnavailable, MissingData):
                log.warning("Replication to %s failed for %s", peer, cid)
        return confirmed

    def sync_once(self) -> None:
        for peer in self.peers.peers():
            try:
                for cid in self.transport.catalog(peer):
                    if not valid_cid(cid) or self.manifests.get_manifest(cid) is not None:
                        continue
                    try:
                        self.content.get_manifest(cid, preferred=peer)
                    except (MissingData, ValueError):
                        log.warning("Could not sync %s", cid)
            except PeerUnavailable:
                log.debug("Sync: peer unavailable: %s", peer)
