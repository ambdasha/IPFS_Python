"""Content operations: verify, cache and publish immutable objects."""
from collections.abc import Iterator
from typing import BinaryIO
from .contracts import BlockStore, ManifestStore, PeerDirectory, FetchTransport
from .core import calculate_cid, parse_manifest, store_stream, iter_file
from .errors import MissingData, PeerUnavailable


class ContentService:
    def __init__(self, blocks: BlockStore, manifests: ManifestStore,
                 peers: PeerDirectory, transport: FetchTransport):
        self.blocks = blocks
        self.manifests = manifests
        self.peers = peers
        self.transport = transport

    def _fetch(self, kind: str, cid: str, preferred: str | None = None) -> bytes:
        peers = self.peers.peers()
        if preferred:
            peers = [preferred] + [p for p in peers if p != preferred]
        for peer in peers:
            try:
                data = self.transport.fetch(peer, kind, cid)
                if calculate_cid(data) != cid:
                    continue
                if kind == "manifests":
                    parse_manifest(data)
                return data
            except (PeerUnavailable, ValueError):
                continue
        raise MissingData(f"{kind}/{cid} not available")

    def get_block(self, cid: str, local: bool = False, preferred: str | None = None) -> bytes:
        data = self.blocks.get_block(cid)
        if data is not None and calculate_cid(data) == cid:
            return data
        if local:
            raise MissingData(f"blocks/{cid} not found locally")
        data = self._fetch("blocks", cid, preferred)
        self.blocks.put_block(cid, data)
        return data

    def _verify_blocks(self, raw: bytes, local: bool = False, preferred: str | None = None) -> None:
        for _ in iter_file(raw, lambda cid: self.get_block(cid, local, preferred)):
            pass

    def get_manifest(self, cid: str, local: bool = False, preferred: str | None = None) -> bytes:
        raw = self.manifests.get_manifest(cid)
        if raw is not None and calculate_cid(raw) == cid:
            parse_manifest(raw)
            return raw
        if local:
            raise MissingData(f"manifests/{cid} not found locally")
        raw = self._fetch("manifests", cid, preferred)
        self._verify_blocks(raw, preferred=preferred)
        self.manifests.put_manifest(cid, raw)
        return raw

    def store_file(self, source: BinaryIO) -> tuple[str, bytes]:
        raw = store_stream(source, self.blocks.put_block)
        cid = calculate_cid(raw)
        self.manifests.put_manifest(cid, raw)
        return cid, raw

    def receive_block(self, cid: str, data: bytes) -> None:
        if calculate_cid(data) != cid:
            raise ValueError("Block CID mismatch")
        self.blocks.put_block(cid, data)

    def receive_manifest(self, cid: str, raw: bytes) -> None:
        if calculate_cid(raw) != cid:
            raise ValueError("Manifest CID mismatch")
        self._verify_blocks(raw, local=True)
        self.manifests.put_manifest(cid, raw)

    def prepare_download(self, cid: str) -> tuple[int, Iterator[bytes]]:
        raw = self.get_manifest(cid)
        # Preflight before HTTP headers: recover missing blocks, detect corruption.
        self._verify_blocks(raw)
        return parse_manifest(raw)["size"], iter_file(raw, lambda c: self.get_block(c, local=True))
