"""HTTP adapter. Domain services never construct URLs or handle HTTP errors."""
import httpx
from .errors import PeerUnavailable


class HttpPeerTransport:
    def __init__(self, client: httpx.Client):
        self.client = client

    def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        try:
            response = self.client.request(method, url, **kwargs)
            response.raise_for_status()
            return response
        except httpx.HTTPError as exc:
            raise PeerUnavailable(url) from exc

    def _list(self, response: httpx.Response, key: str) -> list[str]:
        try:
            values = response.json()[key]
            if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
                raise ValueError("Expected list of strings")
            return values
        except (ValueError, KeyError, TypeError) as exc:
            raise PeerUnavailable("Invalid peer response") from exc

    def register(self, peer: str, self_url: str) -> list[str]:
        return self._list(self._request("POST", f"{peer}/internal/peers", json={"url": self_url}), "peers")

    def fetch(self, peer: str, kind: str, cid: str) -> bytes:
        return self._request("GET", f"{peer}/{kind}/{cid}", params={"local": "true"}).content

    def send(self, peer: str, kind: str, cid: str, data: bytes) -> None:
        self._request("PUT", f"{peer}/internal/{kind}/{cid}", content=data,
                      headers={"Content-Type": "application/octet-stream"})

    def catalog(self, peer: str) -> list[str]:
        return self._list(self._request("GET", f"{peer}/internal/manifests"), "cids")
