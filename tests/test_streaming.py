"""Streaming contracts and failure invariants, without Docker or PostgreSQL."""
from io import BytesIO
import tracemalloc
from contextlib import ExitStack

import pytest
from ipfs_node.core import (CHUNK_SIZE, build_manifest, calculate_cid, read_chunks,
                            store_stream, iter_file, parse_manifest)
from ipfs_node.content import ContentService
from ipfs_node.errors import PeerUnavailable
from ipfs_node.replication import ReplicationService
from uploader.service import ImageUploadService
from uploader.generator import iter_image, generate_image
from test_http import MemoryStorage, Network


class ShortReader(BytesIO):
    def read(self, size=-1):
        assert 0 < size <= CHUNK_SIZE, 'Unbounded read'
        return super().read(min(size, 7))


def test_short_reads_keep_canonical_cid():
    data = b'abcdabcdxyz'
    store = {}
    raw = store_stream(ShortReader(data), store.__setitem__, 4)
    assert (raw, store) == build_manifest(data, 4)
    assert list(iter_file(raw, store.__getitem__)) == [b'abcd', b'abcd', b'xyz']


def test_generator_reads_only_when_requested():
    source = BytesIO(b'abcdefghij')
    chunks = read_chunks(source, 4)
    assert source.tell() == 0
    assert next(chunks) == b'abcd'
    assert source.tell() == 4
    assert next(chunks) == b'efgh'
    assert source.tell() == 8
    assert list(chunks) == [b'ij']
    with pytest.raises(ValueError):
        list(read_chunks(source, 0))


@pytest.mark.parametrize('size', [0, CHUNK_SIZE, CHUNK_SIZE + 1, CHUNK_SIZE * 3])
def test_stream_manifest_compatible(size):
    data = b'x' * size
    store = {}
    raw = store_stream(BytesIO(data), store.__setitem__)
    assert (raw, store) == build_manifest(data)
    assert b''.join(iter_file(raw, store.__getitem__)) == data


def test_streaming_memory_does_not_scale_with_file_bytes():
    class SyntheticSource:
        remaining = 32 * 1024 * 1024
        def read(self, size=-1):
            assert 0 < size <= CHUNK_SIZE
            count = min(self.remaining, size)
            self.remaining -= count
            return b'x' * count
    count = 0
    def sink(cid, block):
        nonlocal count
        assert len(block) <= CHUNK_SIZE
        count += len(block)
    tracemalloc.start()
    try:
        raw = store_stream(SyntheticSource(), sink)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert count == parse_manifest(raw)['size'] == 32 * 1024 * 1024
    # Generous bound for Python allocations; storage/HTTP are deliberately excluded.
    assert peak < 4 * 1024 * 1024


class Directory:
    def peers(self): return ['http://peer']


class UnavailableTransport:
    def fetch(self, peer, kind, cid): raise PeerUnavailable(peer)


def test_interrupted_upload_does_not_publish_manifest():
    class FailingSource(BytesIO):
        def read(self, size=-1):
            if self.tell():
                raise OSError('Interrupted upload')
            return super().read(size)
    store = MemoryStorage()
    content = ContentService(store, store, Directory(), UnavailableTransport())
    with pytest.raises(OSError):
        content.store_file(FailingSource(b'x' * (CHUNK_SIZE + 1)))
    assert len(store.blocks) == 1
    assert not store.manifests


def test_replication_sends_blocks_before_manifest_and_only_once():
    store = MemoryStorage()
    content = ContentService(store, store, Directory(), UnavailableTransport())
    cid, raw = content.store_file(BytesIO(b'x' * (CHUNK_SIZE * 2) + b'tail'))
    class Transport:
        sent = []
        def send(self, peer, kind, cid, data):
            assert calculate_cid(data) == cid
            if kind == 'blocks':
                assert len(data) <= CHUNK_SIZE
            self.sent.append((kind, cid))
    transport = Transport()
    service = ReplicationService(content, store, Directory(), transport)
    assert service.replicate(cid, raw) == ['http://peer']
    assert [kind for kind, _ in transport.sent] == ['blocks', 'blocks', 'manifests']
    assert transport.sent[-1] == ('manifests', cid)


def test_partial_replication_is_not_acknowledged():
    store = MemoryStorage()
    content = ContentService(store, store, Directory(), UnavailableTransport())
    cid, raw = content.store_file(BytesIO(b'x' * CHUNK_SIZE + b'y'))
    class Transport:
        calls = []
        def send(self, peer, kind, cid, data):
            self.calls.append(kind)
            if len(self.calls) == 2:
                raise PeerUnavailable(peer)
    transport = Transport()
    assert ReplicationService(content, store, Directory(), transport).replicate(cid, raw) == []
    assert transport.calls == ['blocks', 'blocks']
    assert store.get_manifest(cid) == raw


def test_download_generator_is_lazy_after_preflight():
    store = MemoryStorage()
    content = ContentService(store, store, Directory(), UnavailableTransport())
    cid, _ = content.store_file(BytesIO(b'x' * CHUNK_SIZE + b'tail'))
    size, stream = content.prepare_download(cid)
    assert size == CHUNK_SIZE + 4
    assert next(stream) == b'x' * CHUNK_SIZE
    assert next(stream) == b'tail'
    assert list(stream) == []


def test_http_missing_block_detected_before_streaming():
    with ExitStack() as stack:
        net = Network(stack)
        node, client = net.add('n1', [])
        cid, raw = node.content.store_file(BytesIO(b'x' * CHUNK_SIZE + b'tail'))
        del node.store.blocks[parse_manifest(raw)['chunks'][-1]]
        assert client.get(f'/files/{cid}').status_code == 404


def test_http_stream_has_content_length_and_repairs_corrupt_local_block():
    with ExitStack() as stack:
        net = Network(stack)
        n1, c1 = net.add('n1', ['n2'])
        n2, c2 = net.add('n2', ['n1'])
        data = b'x' * CHUNK_SIZE + b'tail'
        cid = c1.put('/files', files={'file': ('a', data)}).json()['cid']
        block = parse_manifest(n2.store.manifests[cid])['chunks'][0]
        n2.store.blocks[block] = b'corrupt'
        with c2.stream('GET', f'/files/{cid}') as response:
            assert response.status_code == 200
            assert int(response.headers['content-length']) == len(data)
            assert b''.join(response.iter_bytes()) == data
        assert n2.store.blocks[block] == data[:CHUNK_SIZE]


def test_uploader_uses_injected_adapter_and_binary_stream():
    class FakeUploader:
        def upload(self, source, filename):
            assert filename == 'generated.ppm'
            assert source.tell() == 0
            assert source.read(2) == b'P6'
            assert b'P6' + source.read() == generate_image(5, 6, 2)
            return {'cid': 'example', 'replicated_to': ['peer']}
    result = ImageUploadService(iter_image, FakeUploader()).run(5, 6, 2)
    assert result['size'] == len(generate_image(5, 6, 2))
