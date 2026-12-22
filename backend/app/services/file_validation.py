"""Content-signature (magic-byte) sniffing for upload validation.

Best-effort detection from leading bytes. Used to block disguised uploads:
image-only handlers require an image signature; the documents handler rejects
positively-detected executables.
"""

import warnings
from pathlib import Path

from PIL import Image as PILImage

# Largest images accepted, in pixels. Drone cameras shoot 48 to 64 megapixels and
# panoramas run larger; a logo has no reason to come near either.
PHOTO_MAX_PIXELS = 120_000_000
LOGO_MAX_PIXELS = 50_000_000
# Pillow's own guard sits at the largest limit, so it never refuses an image
# before the check above has had its say.
PILImage.MAX_IMAGE_PIXELS = PHOTO_MAX_PIXELS


def enable_decompression_bomb_errors() -> None:
    """Count Pillow's DecompressionBombWarning as an error for the whole process.
    Between its limit and twice it, Pillow only warns and goes on to decode.
    Called once at app startup."""
    warnings.simplefilter("error", PILImage.DecompressionBombWarning)

IMAGE_TYPES = frozenset({"jpeg", "png", "gif", "webp", "bmp", "tiff"})
EXECUTABLE_TYPES = frozenset({"exe", "elf"})

# Content types the server assigns from a file's allowlisted extension. The
# browser-supplied Content-Type is never stored or served: an uploader could
# label any bytes text/html and have them render as a page on this origin.
PDF = "application/pdf"
_MIME_BY_EXT = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp",
    ".tiff": "image/tiff", ".tif": "image/tiff",
    ".pdf": PDF,
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".odt": "application/vnd.oasis.opendocument.text",
    ".ods": "application/vnd.oasis.opendocument.spreadsheet",
    ".odp": "application/vnd.oasis.opendocument.presentation",
    ".csv": "text/csv",
    ".txt": "text/plain",
    ".rtf": "application/rtf",
}
OCTET_STREAM = "application/octet-stream"

# Sent with every user-uploaded file. Opened directly in a tab, the file can run
# no script and load nothing. PDFs are exempt: sandbox disables the browser's
# built-in PDF viewer, and that viewer does not run page script on this origin.
USER_FILE_CSP = "sandbox; default-src 'none'; img-src 'self'; style-src 'unsafe-inline'"


def mime_for_filename(name: str) -> str:
    """Server-assigned content type for a stored file, from its extension."""
    return _MIME_BY_EXT.get(Path(name).suffix.lower(), OCTET_STREAM)


def is_inline_safe(mime: str) -> bool:
    """True for types that may be shown inline: PDFs and raster images."""
    return mime == PDF or mime.startswith("image/")


def user_file_headers(mime: str) -> dict[str, str]:
    """Response headers for serving a user-uploaded file of this type.

    no-store: the file's URL is the same for every user and session, so a
    kept copy could be shown after sign-out, or to the next account in this
    browser, without the permission check."""
    headers = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"}
    if mime != PDF:
        headers["Content-Security-Policy"] = USER_FILE_CSP
    return headers


def sniff_type(head: bytes) -> str | None:
    """Return a short type name for recognized leading bytes, else None."""
    if not head:
        return None
    if head[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head[:2] == b"BM":
        return "bmp"
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff"
    if head[:5] == b"%PDF-":
        return "pdf"
    if head[:2] == b"PK\x03\x04"[:2]:  # zip / docx / xlsx / pptx / odt
        return "zip"
    if head[:4] == b"\xd0\xcf\x11\xe0":  # legacy OLE doc/xls/ppt
        return "ole"
    if head[:2] == b"MZ":
        return "exe"
    if head[:4] == b"\x7fELF":
        return "elf"
    return None


# The signature a file must carry when its extension names a type shown inline
# (PDFs and images). Other types are not sniffed.
_SIGNATURE_BY_EXT = {
    ".jpg": "jpeg", ".jpeg": "jpeg", ".png": "png", ".gif": "gif", ".webp": "webp",
    ".bmp": "bmp", ".tiff": "tiff", ".tif": "tiff",
}


def matches_extension(head: bytes, ext: str) -> bool:
    """False when ``ext`` names a PDF or image type the leading bytes are not.
    A PDF may start with a little junk before its header, as readers allow."""
    ext = ext.lower()
    if ext == ".pdf":
        return b"%PDF-" in head[:1024]
    expected = _SIGNATURE_BY_EXT.get(ext)
    return expected is None or sniff_type(head) == expected


def is_image(head: bytes) -> bool:
    """True if the leading bytes are a recognized raster image signature."""
    return sniff_type(head) in IMAGE_TYPES


def is_executable(head: bytes) -> bool:
    """True if the leading bytes look like a native executable (PE/ELF)."""
    return sniff_type(head) in EXECUTABLE_TYPES


def check_pixel_limit(img: PILImage.Image, limit: int) -> None:
    """Refuse an opened image whose header claims more than ``limit`` pixels,
    before any pixel data is decoded.

    Raises:
        PILImage.DecompressionBombError: the image is over the limit.
    """
    width, height = img.size
    if width * height > limit:
        raise PILImage.DecompressionBombError(f"{width}x{height} image is over the pixel limit")


def exceeds_pixel_limit(source, limit: int) -> bool:
    """True if the image at ``source`` (a path or file object) has more than
    ``limit`` pixels. Reads the header only. A file Pillow cannot read is left to the
    decoder to refuse."""
    try:
        with PILImage.open(source) as img:
            check_pixel_limit(img, limit)
    except (PILImage.DecompressionBombError, PILImage.DecompressionBombWarning):
        return True
    except (OSError, ValueError):
        return False  # not an image Pillow reads; its decoder refuses it later
    return False
