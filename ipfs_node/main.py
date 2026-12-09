import logging
import os
import threading
from contextlib import asynccontextmanager

from fastapi import Body, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

from .core import valid_cid
from .errors import MissingData
from .bootstrap import Components, build_node
from .storage import PostgresStorage

log = logging.getLogger(__name__)


class PeerRequest(BaseModel):
    url: str


class UploadResult(BaseModel):
    cid: str
    replicated_to: list[str]


def check_cid(cid: str) -> None:
    if not valid_cid(cid):
        raise HTTPException(400, "CID must be a lowercase SHA-256 hex string")


def create_app(components: Components, background: bool = True) -> FastAPI:
    node = components.node
    content = components.content
    directory = components.peers
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        components.store.initialize()
        stop = threading.Event()

        def sync_loop():
            while not stop.is_set():
                try:
                    node.sync_once()
                except Exception:
                    log.exception("Background sync failed; will retry")
                stop.wait(3)

        worker = threading.Thread(target=sync_loop, daemon=True)
        if background:
            worker.start()
        try:
            yield
        finally:
            stop.set()
            if background:
                worker.join(timeout=10)
            if not worker.is_alive():
                components.client.close()

    app = FastAPI(title="Mini IPFS Node", version="2.0.0", lifespan=lifespan,
                  description="Content-addressed files with HTTP replication and PostgreSQL storage.")

    @app.get("/health", tags=["system"])
    def health():
        return {"status": "ok", "node": directory.self_url}

    @app.get("/peers", tags=["system"])
    def peers():
        return {"node": directory.self_url, "peers": directory.peers()}

    @app.put("/files", response_model=UploadResult, tags=["files"], status_code=201)
    def upload_file(file: UploadFile = File(...)):
        """Store a file and acknowledge only after at least one peer has a complete copy."""
        cid, replicas = node.upload(file.file)
        if not replicas:
            raise HTTPException(503, {"message": "Stored locally; no replica acknowledged. Retry later.", "cid": cid})
        return UploadResult(cid=cid, replicated_to=replicas)

    @app.get("/files/{cid}", tags=["files"], response_class=Response,
             responses={200: {"content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}})
    def download_file(cid: str):
        check_cid(cid)
        try:
            size, chunks = content.prepare_download(cid)
        except MissingData as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(502, str(exc)) from exc
        return StreamingResponse(chunks, media_type="application/octet-stream",
                                 headers={"Content-Length": str(size),
                                          "Content-Disposition": f'attachment; filename="{cid}.bin"'})

    @app.get("/manifests/{cid}", tags=["content"], response_class=Response,
             responses={200: {"content": {"application/json": {"schema": {"type": "object"}}}}})
    def manifest(cid: str, local: bool = False):
        check_cid(cid)
        try:
            return Response(content.get_manifest(cid, local=local), media_type="application/json")
        except MissingData as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(502, str(exc)) from exc

    @app.get("/blocks/{cid}", tags=["content"], response_class=Response,
             responses={200: {"content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}})
    def block(cid: str, local: bool = False):
        check_cid(cid)
        try:
            return Response(content.get_block(cid, local=local), media_type="application/octet-stream")
        except MissingData as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.post("/internal/peers", tags=["replication"])
    def register_peer(request: PeerRequest):
        try:
            directory.add_peer(request.url)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"peers": [directory.self_url, *directory.peers()]}

    @app.get("/internal/manifests", tags=["replication"])
    def list_manifests():
        return {"cids": list(components.store.list_manifests())}

    @app.put("/internal/blocks/{cid}", tags=["replication"])
    def receive_block(cid: str, data: bytes = Body(..., media_type="application/octet-stream")):
        check_cid(cid)
        try:
            content.receive_block(cid, data)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"cid": cid}

    @app.put("/internal/manifests/{cid}", tags=["replication"])
    def receive_manifest(cid: str, data: bytes = Body(..., media_type="application/octet-stream")):
        check_cid(cid)
        try:
            content.receive_manifest(cid, data)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except MissingData as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"cid": cid}

    return app


def app_from_env() -> FastAPI:
    logging.basicConfig(level=logging.INFO)
    store = PostgresStorage(os.environ["DATABASE_URL"])
    seeds = [p.strip() for p in os.getenv("IPFS_PEER", "").split(",") if p.strip()]
    return create_app(build_node(store, os.environ["IPFS_SELF_URL"], seeds))
