from __future__ import annotations

import warnings
from io import BytesIO

from PIL import Image, ImageSequence, UnidentifiedImageError


_FORMATS = {
    "image/png": "PNG",
    "image/jpeg": "JPEG",
    "image/gif": "GIF",
    "image/webp": "WEBP",
}


def center_crop_bank_banner(data: bytes, content_type: str) -> bytes:
    expected_format = _FORMATS.get(content_type)
    if expected_format is None:
        raise ValueError("Unsupported bank banner image type.")

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as image:
                if image.format != expected_format:
                    raise ValueError(
                        "Bank banner image content does not match its file type."
                    )

                width, height = image.size
                scale = min(width // 7, height // 3)
                if scale < 1:
                    raise ValueError("Bank banner images must be at least 7 by 3 pixels.")

                crop_width, crop_height = scale * 7, scale * 3
                left = (width - crop_width) // 2
                top = (height - crop_height) // 2
                crop_box = (left, top, left + crop_width, top + crop_height)
                frame_count = getattr(image, "n_frames", 1)
                loop = image.info.get("loop", 0)
                frames = []
                durations = []
                for frame in ImageSequence.Iterator(image):
                    frames.append(_crop_frame(frame, crop_box, expected_format))
                    durations.append(frame.info.get("duration", 100))
                output = BytesIO()
                options = {}
                if frame_count > 1:
                    options = {
                        "save_all": True,
                        "append_images": frames[1:],
                        "duration": durations,
                        "loop": loop,
                    }
                frames[0].save(output, format=expected_format, **options)
                return output.getvalue()
    except (
        UnidentifiedImageError,
        OSError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as error:
        raise ValueError(
            "Bank banner must be a valid PNG, JPEG, GIF, or WebP image."
        ) from error


def _crop_frame(
    frame: Image.Image,
    crop_box: tuple[int, int, int, int],
    image_format: str,
) -> Image.Image:
    mode = "RGB" if image_format == "JPEG" else "RGBA"
    return frame.convert(mode).crop(crop_box)
