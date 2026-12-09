"""Small structural interfaces: domain code depends on contracts, not adapters."""
from typing import Protocol
from collections.abc import Iterable


class BlockReader(Protocol):
    def get_block(self, cid: str) -> bytes | None: ...


class BlockWriter(Protocol):
    def put_block(self, cid: str, data: bytes) -> None: ...


class BlockStore(BlockReader, BlockWriter, Protocol):
    pass


class ManifestStore(Protocol):
    def get_manifest(self, cid: str) -> bytes | None: ...
    def put_manifest(self, cid: str, raw: bytes) -> None: ...


class ManifestCatalog(Protocol):
    def list_manifests(self) -> Iterable[str]: ...


class PeerDirectory(Protocol):
    def peers(self) -> list[str]: ...


class DiscoveryTransport(Protocol):
    def register(self, peer: str, self_url: str) -> list[str]: ...


class FetchTransport(Protocol):
    def fetch(self, peer: str, kind: str, cid: str) -> bytes: ...


class ReplicationTransport(Protocol):
    def send(self, peer: str, kind: str, cid: str, data: bytes) -> None: ...
    def catalog(self, peer: str) -> list[str]: ...
