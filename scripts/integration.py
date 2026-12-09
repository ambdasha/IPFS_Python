"""One-command Docker integration scenario (host Python, standard library only)."""
import argparse
import hashlib
import json
import secrets
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NODE1 = "http://127.0.0.1:8001"
NODE2 = "http://127.0.0.1:8002"
NODE3 = "http://127.0.0.1:8004"
UPLOADER = "http://127.0.0.1:8003"


def docker(*args: str, capture: bool = False) -> str:
    result = subprocess.run(["docker", *args], cwd=ROOT, check=True, text=True, capture_output=capture)
    return result.stdout.strip() if capture else ""


def request(url: str, method: str = "GET", data: bytes | None = None, headers: dict | None = None) -> bytes:
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    with urllib.request.urlopen(req, timeout=60) as response:
        return response.read()


def wait_for(check, description: str, timeout: int = 120):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            if check():
                return
        except (OSError, ValueError) as exc:
            last = exc
        time.sleep(1)
    raise RuntimeError(f"Timeout: {description}; last error: {last}")


def upload(data: bytes) -> dict:
    boundary = uuid.uuid4().hex
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"integration.bin\"\r\n"
            "Content-Type: application/octet-stream\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
    return json.loads(request(NODE1 + "/files", "PUT", body, {"Content-Type": f"multipart/form-data; boundary={boundary}"}))


def require(condition: bool, message: str):
    if not condition:
        raise AssertionError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--discovery", action="store_true", help="Also start a new replica and test historical synchronization")
    args = parser.parse_args()
    docker("compose", "up", "-d", "--build", "--wait")
    source_id = docker("compose", "ps", "-q", "ipfs-node-1", capture=True)
    replica_id = docker("compose", "ps", "-q", "ipfs-node-2", capture=True)
    require(bool(source_id and replica_id), "Missing containers")
    data = secrets.token_bytes(600_000)  # 3 chunks; unique on every run
    result = upload(data)
    cid = result["cid"]
    require("http://ipfs-node-2:8000" in result["replicated_to"], "Node 2 did not acknowledge replication")
    print(f"[1/5] Uploaded: {cid}", flush=True)
    # Verify both manifest and each block already reside on the second node.
    raw = request(f"{NODE2}/manifests/{cid}?local=true")
    require(hashlib.sha256(raw).hexdigest() == cid, "Manifest hash mismatch")
    for block in json.loads(raw)["chunks"]:
        contents = request(f"{NODE2}/blocks/{block}?local=true")
        require(hashlib.sha256(contents).hexdigest() == block, "Block hash mismatch")
    print("[2/5] Independent local copy verified on node 2", flush=True)
    try:
        docker("stop", source_id)
        state = docker("inspect", "-f", "{{.State.Running}}", source_id, capture=True)
        require(state == "false", "Source is still running")
        print("[3/5] Node 1 stopped with docker stop", flush=True)
        require(request(f"{NODE2}/files/{cid}") == data, "Downloaded content differs")
        print("[4/5] Download from node 2 matches original byte for byte", flush=True)
        docker("restart", replica_id)
        wait_for(lambda: request(NODE2 + "/health"), "node 2 restart")
        require(request(f"{NODE2}/files/{cid}") == data, "Data lost after restart")
        print("[5/5] Data persisted after node 2 restart while node 1 was offline", flush=True)
    finally:
        docker("start", source_id)
        wait_for(lambda: request(NODE1 + "/health"), "node 1 restart")
    # Check the second service, not just direct uploads.
    generated = json.loads(request(UPLOADER + "/upload?width=512&height=512&seed=123", "POST", b""))
    image = request(NODE2 + "/files/" + generated["cid"])
    require(image.startswith(b"P6\n512 512\n255\n") and len(image) == generated["size"], "Invalid generated image")
    require(b"swagger-ui" in request(NODE1 + "/docs") and b"swagger-ui" in request(UPLOADER + "/docs"), "Swagger missing")
    print("Uploader and Swagger: OK", flush=True)
    if args.discovery:
        docker("compose", "--profile", "extra", "up", "-d", "--wait", "ipfs-node-3")
        wait_for(lambda: "http://ipfs-node-3:8000" in json.loads(request(NODE2 + "/peers"))["peers"], "node 2 discovers node 3")
        wait_for(lambda: request(f"{NODE3}/manifests/{cid}?local=true"), "node 3 syncs historical manifest")
        for block in json.loads(raw)["chunks"]:
            require(hashlib.sha256(request(f"{NODE3}/blocks/{block}?local=true")).hexdigest() == block, "Node 3 missing a local block")
        require(request(f"{NODE3}/files/{cid}") == data, "Node 3 historical copy differs")
        print("New replica discovery and historical replication: OK", flush=True)
    print("INTEGRATION PASSED", flush=True)


if __name__ == "__main__":
    main()
