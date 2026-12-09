class MissingData(Exception):
    """Requested content cannot be found."""


class PeerUnavailable(Exception):
    """Peer request failed or returned an invalid response."""
