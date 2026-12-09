"""Exercise real FastAPI routes and HTTP contracts with independent in-memory stores.
The Docker/PostgreSQL test is scripts/integration.py.
"""
from contextlib import ExitStack

import httpx
from fastapi.testclient import TestClient

from ipfs_node.core import CHUNK_SIZE, build_manifest, calculate_cid
from ipfs_node.main import create_app
from ipfs_node.bootstrap import build_node
from uploader.generator import generate_image
from uploader import main as uploader


class MemoryStorage:
    def __init__(self):
        self.blocks = {}
        self.manifests = {}

    def initialize(self): pass
    def get_block(self, cid): return self.blocks.get(cid)
    def get_manifest(self, cid): return self.manifests.get(cid)
    def put_block(self, cid, data): self.blocks[cid] = data
    def put_manifest(self, cid, manifest): self.manifests[cid] = manifest
    def list_manifests(self): return sorted(self.manifests)


class Network:
    def __init__(self, stack):
        self.stack = stack
        self.routes = {}

    def request(self, request):
        target = self.routes.get(request.url.host)
        if target is None:
            raise httpx.ConnectError("offline", request=request)
        response = target.request(request.method, str(request.url), content=request.content, headers=request.headers)
        return httpx.Response(response.status_code, content=response.content, headers=response.headers)

    def add(self, name, seeds):
        transport = httpx.MockTransport(self.request)
        node = build_node(MemoryStorage(), f"http://{name}", [f"http://{p}" for p in seeds], httpx.Client(transport=transport))
        client = self.stack.enter_context(TestClient(create_app(node, background=False)))
        self.routes[name] = client
        return node, client


def test_replicated_upload_survives_source_offline():
    with ExitStack() as stack:
        net = Network(stack)
        n1, c1 = net.add("n1", ["n2"])
        n2, c2 = net.add("n2", ["n1"])
        data = bytes(range(256)) * 2200 + b"tail"
        result = c1.put("/files", files={"file": ("test.bin", data)} )
        assert result.status_code == 201, result.text
        cid = result.json()["cid"]
        assert result.json()["replicated_to"] == ["http://n2"]
        assert cid in n2.store.manifests
        assert c1.put("/files", files={"file": ("other-name.bin", data)}).json()["cid"] == cid
        del net.routes["n1"]
        assert c2.get(f"/files/{cid}").content == data
        manifest = c2.get(f"/manifests/{cid}")
        assert calculate_cid(manifest.content) == cid
        for block in manifest.json()["chunks"]:
            assert calculate_cid(c2.get(f"/blocks/{block}").content) == block
        assert c2.get("/files/invalid").status_code == 400
        assert c2.get("/files/" + "0" * 64).status_code == 404


def test_lazy_block_cache_and_manifest_sync():
    with ExitStack() as stack:
        net = Network(stack)
        n1, c1 = net.add("n1", ["n2"])
        n2, c2 = net.add("n2", ["n1"])
        raw, blocks = build_manifest(b"hello", 3)
        cid = calculate_cid(raw)
        for block_cid, data in blocks.items():
            n1.store.put_block(block_cid, data)
        n1.store.put_manifest(cid, raw)
        block = next(iter(blocks))
        assert c2.get(f"/blocks/{block}?local=true").status_code == 404
        assert c2.get(f"/blocks/{block}").content == blocks[block]
        assert c2.get(f"/blocks/{block}?local=true").content == blocks[block]
        assert c2.get(f"/files/{cid}").content == b"hello"
        assert n2.store.get_manifest(cid) == raw


def test_new_replica_discovers_existing_nodes_and_syncs_old_files():
    with ExitStack() as stack:
        net = Network(stack)
        n1, c1 = net.add("n1", ["n2"])
        n2, c2 = net.add("n2", ["n1"])
        data = b"older data"
        cid = c1.put("/files", files={"file": ("a", data)}).json()["cid"]
        n3, c3 = net.add("n3", ["n1"])
        n3.node.sync_once()
        n2.peers.discover()
        assert "http://n3" in n1.peers.peers() and "http://n3" in n2.peers.peers()
        assert set(n3.peers.peers()) == {"http://n1", "http://n2"}
        assert c3.get(f"/manifests/{cid}?local=true").status_code == 200
        del net.routes["n1"]
        del net.routes["n2"]
        assert c3.get(f"/files/{cid}").content == data


def test_no_replica_returns_503_and_retains_local_data():
    with ExitStack() as stack:
        net = Network(stack)
        n1, c1 = net.add("n1", ["n2"])
        result = c1.put("/files", files={"file": ("a", b"data")})
        assert result.status_code == 503
        cid = result.json()["detail"]["cid"]
        assert c1.get(f"/files/{cid}").content == b"data"


def test_rejects_bad_replication_data():
    with ExitStack() as stack:
        net = Network(stack)
        n1, c1 = net.add("n1", [])
        headers = {"Content-Type": "application/octet-stream"}
        assert c1.put("/internal/blocks/" + "0" * 64, content=b"bad", headers=headers).status_code == 400
        raw, _ = build_manifest(b"data")
        assert c1.put("/internal/manifests/" + calculate_cid(raw), content=raw, headers=headers).status_code == 409


def test_swagger_and_uploader(monkeypatch):
    with ExitStack() as stack:
        net = Network(stack)
        n1, c1 = net.add("n1", ["n2"])
        n2, c2 = net.add("n2", ["n1"])
        client_class = httpx.Client
        # Replace only the uploader's HTTP client, not TestClient's transport.
        class HTTPModule:
            HTTPStatusError = httpx.HTTPStatusError
            RequestError = httpx.RequestError
            @staticmethod
            def Client(**kwargs):
                return client_class(transport=httpx.MockTransport(net.request), **kwargs)
        monkeypatch.setattr(uploader, "httpx", HTTPModule)
        monkeypatch.setenv("IPFS_NODE_URL", "http://n1")
        up = stack.enter_context(TestClient(uploader.app))
        r = up.post("/upload?width=8&height=8&seed=2")
        assert r.status_code == 201, r.text
        assert c2.get("/files/" + r.json()["cid"]).content == generate_image(8, 8, 2)
        assert up.get("/docs").status_code == 200
        assert c1.get("/docs").status_code == 200
        assert "/files" in c1.get("/openapi.json").json()["paths"]
