"""Pure functions for content addressing, independent of HTTP and PostgreSQL."""
import hashlib
import json
import re
from collections.abc import Callable, Iterator
from typing import BinaryIO

CHUNK_SIZE = 256 * 1024
CID_PATTERN = re.compile(r"[0-9a-f]{64}")


def calculate_cid(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def valid_cid(cid: str) -> bool:
    return isinstance(cid, str) and CID_PATTERN.fullmatch(cid) is not None


def split_chunks(data: bytes, chunk_size: int = CHUNK_SIZE) -> list[bytes]:
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    return [data[i:i + chunk_size] for i in range(0, len(data), chunk_size)]


def encode_manifest(manifest: dict) -> bytes:
    return json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")


def build_manifest(data: bytes, chunk_size: int = CHUNK_SIZE) -> tuple[bytes, dict[str, bytes]]:
    chunks = split_chunks(data, chunk_size)
    ids = [calculate_cid(chunk) for chunk in chunks]
    manifest = {"chunks": ids, "size": len(data), "chunk_size": chunk_size}
    return encode_manifest(manifest), dict(zip(ids, chunks))


def parse_manifest(raw: bytes) -> dict:
    try:
        manifest = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise ValueError("Invalid manifest JSON") from exc
    if not isinstance(manifest, dict) or set(manifest) != {"chunks", "size", "chunk_size"}:
        raise ValueError("Invalid manifest fields")
    size, chunk_size, chunks = manifest["size"], manifest["chunk_size"], manifest["chunks"]
    if type(size) is not int or size < 0 or type(chunk_size) is not int or chunk_size <= 0:
        raise ValueError("Invalid manifest sizes")
    if not isinstance(chunks, list) or not all(valid_cid(cid) for cid in chunks):
        raise ValueError("Invalid chunk IDs")
    if len(chunks) != (size + chunk_size - 1) // chunk_size:
        raise ValueError("Invalid number of chunks")
    if encode_manifest(manifest) != raw:
        raise ValueError("Manifest must use canonical JSON")
    return manifest


def assemble_file(raw: bytes, get_block: Callable[[str], bytes]) -> bytes:
    # Convenience helper for small inputs and unit tests, not used by HTTP.
    return b"".join(iter_file(raw, get_block))


def read_chunks(source: BinaryIO, chunk_size: int = CHUNK_SIZE) -> Iterator[bytes]:
    """Read bounded pieces; short reads are combined to preserve canonical CIDs."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    while True:
        buffer = bytearray()
        while len(buffer) < chunk_size:
            part = source.read(chunk_size - len(buffer))
            if not part:
                break
            buffer.extend(part)
        if not buffer:
            return
        yield bytes(buffer)
        if len(buffer) < chunk_size:
            return


def store_stream(source: BinaryIO, put_block: Callable[[str, bytes], None],
                 chunk_size: int = CHUNK_SIZE) -> bytes:
    """Store each block immediately; retain only ordered IDs and size."""
    ids: list[str] = []
    size = 0
    for chunk in read_chunks(source, chunk_size):
        cid = calculate_cid(chunk)
        put_block(cid, chunk)
        ids.append(cid)
        size += len(chunk)
    return encode_manifest({"chunks": ids, "size": size, "chunk_size": chunk_size})


def iter_file(raw: bytes, get_block: Callable[[str], bytes]) -> Iterator[bytes]:
    """Validate and yield one block at a time, retaining manifest order."""
    manifest = parse_manifest(raw)
    for i, cid in enumerate(manifest["chunks"]):
        block = get_block(cid)
        if calculate_cid(block) != cid:
            raise ValueError("Block CID mismatch")
        expected = min(manifest["chunk_size"], manifest["size"] - i * manifest["chunk_size"])
        if len(block) != expected:
            raise ValueError("Block length mismatch")
        yield block
