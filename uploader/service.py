"""Generate to disk and stream multipart; no complete image in Python memory."""
from collections.abc import Callable, Iterable
from tempfile import TemporaryFile
from .client import FileUploader


class ImageUploadService:
    def __init__(self, generator: Callable[[int, int, int], Iterable[bytes]], uploader: FileUploader):
        self.generator = generator
        self.uploader = uploader

    def run(self, width: int, height: int, seed: int) -> dict:
        filename = "generated.ppm"
        with TemporaryFile(mode="w+b") as file:
            for row in self.generator(width, height, seed):
                file.write(row)
            size = file.tell()
            file.seek(0)
            result = self.uploader.upload(file, filename)
        return {"cid": result["cid"], "replicated_to": result["replicated_to"], "filename": filename, "size": size}
