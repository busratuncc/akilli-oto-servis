from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 30_000_000
MAX_PHOTOS = 12


def normalize_photo(data: bytes) -> bytes:
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Fotoğraf 8 MB sınırını aşmamalı ve boş olamaz")
    try:
        with Image.open(BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as source:
            if source.width * source.height > MAX_PIXELS or getattr(source, "n_frames", 1) != 1:
                raise ValueError("En fazla 30 megapiksel, tek kareli fotoğraf yükleyin")
            oriented = ImageOps.exif_transpose(source)
            oriented.thumbnail((1920, 1920))
            rgba = oriented.convert("RGBA")
            clean = Image.new("RGB", rgba.size, "white")
            clean.paste(rgba, mask=rgba.getchannel("A"))
            output = BytesIO()
            clean.save(output, format="JPEG", quality=85, optimize=True)
            return output.getvalue()
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("Geçerli bir JPEG, PNG veya WebP fotoğrafı yükleyin") from exc
