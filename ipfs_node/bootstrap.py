"""Composition root: only this layer chooses concrete production adapters."""
from dataclasses import dataclass
from typing import Protocol
import httpx
from .contracts import BlockStore, ManifestStore, ManifestCatalog
from .content import ContentService
from .node import Node
from .peers import PeerManager
from .replication import ReplicationService
from .transport import HttpPeerTransport


class Storage(BlockStore, ManifestStore, ManifestCatalog, Protocol):
    def initialize(self) -> None: ...


@dataclass
class Components:
    store: Storage
    client: httpx.Client
    peers: PeerManager
    content: ContentService
    node: Node


def build_node(store: Storage, self_url: str, seeds: list[str],
               client: httpx.Client | None = None) -> Components:
    client = client if client is not None else httpx.Client(timeout=3.0, trust_env=False)
    transport = HttpPeerTransport(client)
    peers = PeerManager(self_url, seeds, transport)
    content = ContentService(store, store, peers, transport)
    replication = ReplicationService(content, store, peers, transport)
    return Components(store, client, peers, content, Node(content, peers, replication))
