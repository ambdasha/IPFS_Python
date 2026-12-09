"""Generate PPM data row by row, independent of HTTP."""
from collections.abc import Iterator


def iter_image(width: int, height: int, seed: int) -> Iterator[bytes]:
    yield f"P6\n{width} {height}\n255\n".encode("ascii")
    for y in range(height):
        row = bytearray()
        for x in range(width):
            row.extend(((x + seed) % 256, (y + seed // 2) % 256, (x + y + seed // 3) % 256))
        yield bytes(row)


def generate_image(width: int, height: int, seed: int) -> bytes:
    """Convenience function for small fixtures; production uses iter_image."""
    return b"".join(iter_image(width, height, seed))
