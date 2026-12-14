import hashlib
import io
from pathlib import Path

from PIL import Image, ImageOps

MAX_BYTES = 32 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 25_000_000


def digest(data):
    return hashlib.sha256(data).hexdigest()


def webp(data):
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Ảnh rỗng hoặc vượt giới hạn 32 MB")
    with Image.open(io.BytesIO(data)) as source:
        if getattr(source, "n_frames", 1) != 1:
            raise ValueError("Chỉ chấp nhận ảnh tĩnh")
        source.load()
        if min(source.size) < 512:
            raise ValueError("Ảnh nguồn có độ phân giải quá thấp")
        source = ImageOps.exif_transpose(source).convert("RGB")
        # Resize the entire independently generated picture. Never split or crop a collage.
        image = ImageOps.pad(source, (1200, 675), method=Image.Resampling.LANCZOS, color="white")
        # Rebuild from raw pixels so no EXIF, XMP, ICC or C2PA data from the source file is carried over.
        clean = Image.frombytes("RGB", image.size, image.tobytes())
        output = io.BytesIO()
        clean.save(output, format="WEBP", quality=95, method=6, exif=b"", xmp=b"", icc_profile=None)
    result = output.getvalue()
    validate(result)
    return result


def validate(data):
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Dung lượng ảnh không hợp lệ")
    with Image.open(io.BytesIO(data)) as image:
        if image.format != "WEBP" or image.size != (1200, 675) or getattr(image, "n_frames", 1) != 1:
            raise ValueError("Ảnh phải là WebP tĩnh 1200 × 675 px")
        image.load()
    return {"sha256": digest(data), "bytes": len(data), "width": 1200, "height": 675,
            "format": "WEBP", "encoder_quality": 95}


class LocalArtifacts:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, key):
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("Đường dẫn không hợp lệ")
        return path

    def read(self, key):
        path = self.path(key)
        return path.read_bytes() if path.exists() else None

    def write(self, key, data, content_type):
        path = self.path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("xb") as output:
                output.write(data)
        except FileExistsError:
            if path.read_bytes() != data:
                raise ValueError("Không được ghi đè ảnh cũ") from None


class CloudArtifacts:
    def __init__(self, project, bucket):
        from google.cloud import storage
        self.bucket = storage.Client(project=project).bucket(bucket)

    def read(self, key):
        from google.api_core.exceptions import NotFound
        try:
            return self.bucket.blob(key).download_as_bytes(timeout=60)
        except NotFound:
            return None

    def write(self, key, data, content_type):
        from google.api_core.exceptions import PreconditionFailed
        try:
            self.bucket.blob(key).upload_from_string(
                data, content_type=content_type, if_generation_match=0, timeout=60)
        except PreconditionFailed:
            if self.read(key) != data:
                raise ValueError("Không được ghi đè ảnh cũ") from None
