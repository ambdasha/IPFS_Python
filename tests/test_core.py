import json

import pytest

from ipfs_node.core import assemble_file, build_manifest, calculate_cid, parse_manifest, split_chunks
from uploader.generator import generate_image


def test_split_chunks():
    assert split_chunks(b"abcdefghij", 4) == [b"abcd", b"efgh", b"ij"]
    assert split_chunks(b"abcd", 4) == [b"abcd"]
    assert split_chunks(b"", 4) == []
    with pytest.raises(ValueError):
        split_chunks(b"abc", 0)


def test_cid_known_sha256():
    assert calculate_cid(b"abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert calculate_cid(b"abc") != calculate_cid(b"abd")


def test_assemble_and_deduplication():
    data = b"abcdabcdxy"
    raw, blocks = build_manifest(data, 4)
    manifest = parse_manifest(raw)
    assert manifest["chunks"][0] == manifest["chunks"][1]
    assert len(blocks) == 2
    assert assemble_file(raw, blocks.__getitem__) == data
    assert build_manifest(data, 4)[0] == raw
    assert calculate_cid(build_manifest(b"abcdabcdxz", 4)[0]) != calculate_cid(raw)


def test_empty_file():
    raw, blocks = build_manifest(b"")
    assert blocks == {}
    assert assemble_file(raw, blocks.__getitem__) == b""


def test_corrupt_block_rejected():
    raw, _ = build_manifest(b"abcdef", 4)
    with pytest.raises(ValueError, match="CID mismatch"):
        assemble_file(raw, lambda _: b"evil")


def test_invalid_manifest_rejected():
    with pytest.raises(ValueError):
        parse_manifest(json.dumps({"chunks": [], "size": 1, "chunk_size": 4}).encode())


def test_image_generation():
    data = generate_image(3, 2, 1)
    header = b"P6\n3 2\n255\n"
    assert data.startswith(header)
    assert len(data) == len(header) + 18
    assert data == generate_image(3, 2, 1)
    assert data != generate_image(3, 2, 2)
