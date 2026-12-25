"""Qt-free image helpers shared by backend services.

View code converts ``QImage`` to a numpy array at the UI boundary; services
never need a Qt image type.  The conversion behaviour mirrors the historical
``qt_img_to_rgb_cv_img`` helper so model adapters keep their existing image
normalisation semantics.
"""

from __future__ import annotations

import base64
import io
import os

import cv2
import numpy as np
import PIL.Image

EXTRA_IMAGE_EXTENSIONS = (".heic", ".heif")
_PILLOW_HEIF_REGISTERED = False


def ensure_pillow_heif_registered() -> bool:
    global _PILLOW_HEIF_REGISTERED
    if _PILLOW_HEIF_REGISTERED:
        return True
    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except ImportError:
        return False
    _PILLOW_HEIF_REGISTERED = True
    return True


def img_data_to_pil(img_data):
    ensure_pillow_heif_registered()
    buffer = io.BytesIO()
    buffer.write(img_data)
    return PIL.Image.open(buffer)


def img_data_to_arr(img_data):
    return np.array(img_data_to_pil(img_data))


def img_b64_to_arr(img_b64):
    return img_data_to_arr(base64.b64decode(img_b64))


def img_pil_to_data(img_pil):
    buffer = io.BytesIO()
    img_pil.save(buffer, format="PNG")
    return buffer.getvalue()


def get_pil_img_dim(img_path):
    """Return ``(width, height)`` for a path, bytes or PIL image."""

    ensure_pillow_heif_registered()
    if isinstance(img_path, str):
        with PIL.Image.open(img_path) as img:
            return img.size[0], img.size[1]
    if isinstance(img_path, bytes):
        with PIL.Image.open(io.BytesIO(img_path)) as img:
            return img.size[0], img.size[1]
    if isinstance(img_path, PIL.Image.Image):
        return img_path.size[0], img_path.size[1]
    raise TypeError("Unsupported image type: %s" % type(img_path))


def to_rgb_array(image=None, image_path=None):
    """Normalise a numpy/PIL image or an image path to uint8 RGB.

    When ``image_path`` exists it is read directly (the historical behaviour
    avoids a stale in-memory copy being used during batch inference).
    """

    if image_path and os.path.exists(image_path):
        raw = np.fromfile(image_path, dtype=np.uint8)
        cv_image = cv2.imdecode(raw, -1)
        decoded_with_cv2 = cv_image is not None
        if cv_image is None:
            # OpenCV has no HEIC/HEIF decoder; fall back to Pillow (and
            # pillow-heif when registered) so the backend covers the same
            # extensions as the UI loader.
            ensure_pillow_heif_registered()
            try:
                with PIL.Image.open(image_path) as pil_image:
                    cv_image = np.array(pil_image.convert("RGB"))
            except Exception as exc:
                raise ValueError(
                    f"Cannot read image: {image_path}"
                ) from exc
        if decoded_with_cv2 and cv_image.ndim == 3 and cv_image.shape[2] >= 3:
            cv_image = cv2.cvtColor(cv_image, cv2.COLOR_BGR2RGB)
    elif isinstance(image, PIL.Image.Image):
        cv_image = np.array(image.convert("RGB"))
    elif isinstance(image, np.ndarray):
        cv_image = image
    else:
        raise TypeError("Unsupported image object: %s" % type(image))

    if cv_image.dtype != np.uint8:
        cv_image = np.asarray(cv_image)
        if np.issubdtype(cv_image.dtype, np.integer):
            # Preserve the historical 16-bit -> 8-bit scaling; integer
            # images are normalised with OpenCV's min/max.
            cv2.normalize(cv_image, cv_image, 0, 255, cv2.NORM_MINMAX)
        cv_image = np.array(cv_image, dtype=np.uint8)
    if cv_image.ndim == 2:
        cv_image = cv2.merge([cv_image, cv_image, cv_image])
    elif cv_image.shape[2] == 1:
        cv_image = cv2.merge([cv_image[:, :, 0]] * 3)
    elif cv_image.shape[2] > 3:
        cv_image = cv_image[:, :, :3]
    return cv_image


def load_image_array(path):
    """Load an image file as uint8 RGB without a Qt dependency."""

    ensure_pillow_heif_registered()
    with PIL.Image.open(path) as img:
        return np.array(img.convert("RGB"))


__all__ = [
    "EXTRA_IMAGE_EXTENSIONS",
    "ensure_pillow_heif_registered",
    "get_pil_img_dim",
    "img_b64_to_arr",
    "img_data_to_arr",
    "img_data_to_pil",
    "img_pil_to_data",
    "load_image_array",
    "to_rgb_array",
]
