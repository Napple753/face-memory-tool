"""
Final image composition.

Responsibilities:
- Given the group photo + list of missing members (with photos or none),
  build a bottom grid of thumbnails, sized from the in-photo face crops.
  Each member photo is face-detected and cropped so the head fills its cell
  the same way an in-photo head box does (centered crop if no face found),
  unless the frontend sent a manually adjusted crop for it.
- Fixed-size, left-aligned cells; auto-fit row count to the photo width;
  expose the computed layout to the frontend for a check/adjust step before finalizing.
- Placeholder thumbnail (gray box + initials/name) for members with no photo.
- Merge group photo + bottom grid into a single final image (in-memory,
  passed to html_generator.py -- not written to disk as a separate file).
"""

import base64
import io
import math

from PIL import Image, ImageDraw, ImageFont

import face_detector

PADDING = 8
BACKGROUND = (255, 255, 255)
PLACEHOLDER_BG = (158, 158, 158)
PLACEHOLDER_TEXT = (255, 255, 255)
DEFAULT_THUMB_SIZE = (120, 150)
# Grid cells are the in-photo head size times this, so missing members read
# a bit larger than the (often small) faces in a wide group photo.
THUMB_SCALE = 1.5
MIN_THUMB_WIDTH = 40


def _decode_data_url(data_url: str) -> Image.Image:
    return Image.open(io.BytesIO(_data_url_bytes(data_url))).convert("RGB")


def _data_url_bytes(data_url: str) -> bytes:
    _, encoded = data_url.split(",", 1)
    return base64.b64decode(encoded)


def _encode_data_url(image: Image.Image) -> str:
    buf = io.BytesIO()
    image.convert("RGB").save(buf, format="JPEG", quality=90)
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def _initials(name: str) -> str:
    parts = [p for p in name.strip().split() if p]
    if not parts:
        return "?"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


def _make_placeholder(w: int, h: int, name: str) -> Image.Image:
    image = Image.new("RGB", (w, h), PLACEHOLDER_BG)
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default()
    text = _initials(name)
    bbox = draw.textbbox((0, 0), text, font=font)
    text_w, text_h = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text(((w - text_w) / 2, (h - text_h) / 2), text, fill=PLACEHOLDER_TEXT, font=font)
    return image


def _cell_crop_around(box: dict, aspect: float, image_w: int, image_h: int) -> dict:
    """The smallest region of the cell's aspect ratio (w / h) that contains
    `box`, centered on it, shifted to stay inside the photo where it fits."""
    crop_w = max(box["w"], box["h"] * aspect)
    crop_h = crop_w / aspect
    left = box["x"] + box["w"] / 2 - crop_w / 2
    top = box["y"] + box["h"] / 2 - crop_h / 2
    if crop_w <= image_w:
        left = min(max(left, 0), image_w - crop_w)
    if crop_h <= image_h:
        top = min(max(top, 0), image_h - crop_h)
    return {"x": left, "y": top, "w": crop_w, "h": crop_h}


def _centered_crop(aspect: float, image_w: int, image_h: int) -> dict:
    """Fallback when no face is found: the largest region of the cell's
    aspect ratio, centered horizontally and biased slightly upward since a
    portrait's face sits above its center."""
    if image_w / image_h > aspect:
        crop_h = image_h
        crop_w = image_h * aspect
    else:
        crop_w = image_w
        crop_h = image_w / aspect
    return {"x": (image_w - crop_w) * 0.5, "y": (image_h - crop_h) * 0.4, "w": crop_w, "h": crop_h}


def _render_crop(image: Image.Image, crop: dict, w: int, h: int) -> Image.Image:
    # Paste onto a background canvas rather than Image.crop(), which fills
    # anything outside the photo with black.
    canvas = Image.new("RGB", (max(1, round(crop["w"])), max(1, round(crop["h"]))), BACKGROUND)
    canvas.paste(image, (-round(crop["x"]), -round(crop["y"])))
    return canvas.resize((w, h), Image.Resampling.LANCZOS)


def _member_thumbnail(
    photo_data_url: str, w: int, h: int, manual_crop: dict | None = None
) -> tuple[Image.Image, dict]:
    """Return the cell image and the crop used, in the photo's own pixels.

    The crop is, in order of preference: `manual_crop` (set by hand in the
    frontend), a region around the detected head so it fills the cell the
    same way an in-photo head box does, or a centered region. Whichever it
    is, it is normalized to the cell's aspect ratio, so a manual crop saved
    when cells had a slightly different shape still renders undistorted."""
    photo_bytes = _data_url_bytes(photo_data_url)
    image = Image.open(io.BytesIO(photo_bytes)).convert("RGB")
    aspect = w / h
    if manual_crop and manual_crop.get("w", 0) > 0 and manual_crop.get("h", 0) > 0:
        crop = _cell_crop_around(manual_crop, aspect, image.width, image.height)
    else:
        try:
            head = face_detector.detect_primary_head(photo_bytes)
        except (FileNotFoundError, ValueError):
            # Model missing, or a format Pillow reads but OpenCV can't decode.
            head = None
        if head is None:
            crop = _centered_crop(aspect, image.width, image.height)
        else:
            crop = _cell_crop_around(head, aspect, image.width, image.height)
    return _render_crop(image, crop, w, h), {k: round(v, 1) for k, v in crop.items()}


def build_composite(
    group_photo_data_url: str,
    missing_members: list[dict],
    rows: int | None = None,
    thumb_size: tuple[int, int] | None = None,
) -> dict:
    group_image = _decode_data_url(group_photo_data_url)
    width, height = group_image.size

    if not missing_members:
        return {
            "compositeImageDataUrl": _encode_data_url(group_image),
            "imageWidth": width,
            "imageHeight": height,
            "rows": 0,
            "gridBoxes": [],
        }

    # Every cell is the same fixed size -- the in-photo head size scaled by
    # THUMB_SCALE -- regardless of how many members are missing, laid out
    # left-aligned. (Cells used to stretch so one row spanned the full photo
    # width, so 3 missing members came out at ~1/3 of the photo width each.)
    base_w, base_h = thumb_size or DEFAULT_THUMB_SIZE
    w = max(MIN_THUMB_WIDTH, round(base_w * THUMB_SCALE))
    w = min(w, max(1, width - 2 * PADDING))
    h = max(1, round(base_h * w / base_w))

    count = len(missing_members)
    max_cols = max(1, (width - PADDING) // (w + PADDING))
    if rows is None or rows < 1:
        cols = min(count, max_cols)
    else:
        cols = min(max_cols, math.ceil(count / rows))
    rows = math.ceil(count / cols)
    grid_height = rows * (h + PADDING) + PADDING

    composite = Image.new("RGB", (width, height + grid_height), BACKGROUND)
    composite.paste(group_image, (0, 0))

    grid_boxes = []
    for index, member in enumerate(missing_members):
        row, col = divmod(index, cols)
        x = PADDING + col * (w + PADDING)
        y = height + PADDING + row * (h + PADDING)

        photo_data_url = member.get("photoDataUrl")
        if photo_data_url:
            thumb, photo_crop = _member_thumbnail(photo_data_url, w, h, member.get("cropBox"))
            location = "bottom-grid"
        else:
            thumb = _make_placeholder(w, h, member.get("name", ""))
            photo_crop = None
            location = "placeholder"
        composite.paste(thumb, (x, y))

        grid_boxes.append(
            {
                "memberId": member["id"],
                "x": x,
                "y": y,
                "w": w,
                "h": h,
                "location": location,
                # Region of the member's own photo shown in this cell, so the
                # frontend's manual crop editor can start from it.
                "photoCrop": photo_crop,
            }
        )

    return {
        "compositeImageDataUrl": _encode_data_url(composite),
        "imageWidth": width,
        "imageHeight": height + grid_height,
        "rows": rows,
        "gridBoxes": grid_boxes,
    }
