"""Multipart adapter streams a binary file instead of accepting all bytes."""
from typing import BinaryIO, Protocol
import httpx


class FileUploader(Protocol):
    def upload(self, source: BinaryIO, filename: str) -> dict: ...


class HttpFileUploader:
    def __init__(self, target: str, client: httpx.Client):
        self.target = target.rstrip("/")
        self.client = client

    def upload(self, source: BinaryIO, filename: str) -> dict:
        response = self.client.put(f"{self.target}/files", files={"file": (filename, source, "image/x-portable-pixmap")})
        response.raise_for_status()
        return response.json()
