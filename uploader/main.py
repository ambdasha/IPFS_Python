import os
import secrets

import httpx
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel
from .generator import iter_image
from .client import HttpFileUploader
from .service import ImageUploadService

app = FastAPI(title="Mini IPFS Uploader", version="2.0.0",
              description="Generates a PPM image and uploads it to an IPFS node.")


class UploadResult(BaseModel):
    cid: str
    filename: str
    size: int
    replicated_to: list[str]


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/upload", response_model=UploadResult, status_code=201)
def generate_and_upload(width: int = Query(512, ge=1, le=1024),
                        height: int = Query(512, ge=1, le=1024),
                        seed: int | None = Query(None, ge=0, le=2**31 - 1)):
    """Generate and upload an image; a fixed seed gives reproducible content."""
    seed = secrets.randbelow(2**31) if seed is None else seed
    target = os.getenv("IPFS_NODE_URL", "http://ipfs-node-1:8000").rstrip("/")
    try:
        with httpx.Client(timeout=60, trust_env=False) as client:
            service = ImageUploadService(iter_image, HttpFileUploader(target, client))
            return UploadResult(**service.run(width, height, seed))
    except httpx.HTTPStatusError as exc:
        raise HTTPException(502, f"IPFS returned {exc.response.status_code}: {exc.response.text}") from exc
    except (httpx.RequestError, ValueError, KeyError) as exc:
        raise HTTPException(502, "IPFS node unavailable or invalid response") from exc
