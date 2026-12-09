"""Application use cases orchestrate the independent content and peer services."""
from typing import BinaryIO, Protocol


class UploadContent(Protocol):
    def store_file(self, source: BinaryIO) -> tuple[str, bytes]: ...


class Discovery(Protocol):
    def discover(self) -> None: ...


class Replicator(Protocol):
    def replicate(self, cid: str, raw: bytes) -> list[str]: ...
    def sync_once(self) -> None: ...


class Node:
    def __init__(self, content: UploadContent, discovery: Discovery, replication: Replicator):
        self.content = content
        self.discovery = discovery
        self.replication = replication

    def upload(self, source: BinaryIO) -> tuple[str, list[str]]:
        cid, raw = self.content.store_file(source)
        self.discovery.discover()
        return cid, self.replication.replicate(cid, raw)

    def sync_once(self) -> None:
        self.discovery.discover()
        self.replication.sync_once()
