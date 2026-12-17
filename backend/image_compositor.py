"""
Final image composition.

Responsibilities:
- Given the group photo + list of missing members (with photos or none),
  build a bottom grid of thumbnails, sized from the in-photo face crops.
  Each member photo is face-detected and cropped so the head fills its cell
  the same way an in-photo head box does (centered crop if no face found).
- Fixed-size, left-aligned cells; auto-fit row count to the photo width;
  expose the computed layout to the frontend for a check/adjust step before finalizing.
- Placeholder thumbnail (gray box + initials/name) for members with no photo.
- Merge group photo + bottom grid into a single final image (in-memory,
  passed to html_generator.py -- not written to disk as a separate file).
"""

import base64
import io
import math

from PIL import Image, ImageDraw, ImageFont, ImageOps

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


def _fit_thumbnail(image: Image.Image, w: int, h: int) -> Image.Image:
    # Fallback when no face is found: scale to *cover* the whole cell
    # (upscaling small photos too) and crop the overflow. The crop is biased
    # slightly upward since a portrait's face sits above its center.
    return ImageOps.fit(image, (w, h), method=Image.Resampling.LANCZOS, centering=(0.5, 0.4))


def _head_thumbnail(image: Image.Image, head: dict, w: int, h: int) -> Image.Image:
    """Crop `image` so the head box fills a w x h cell like an in-photo head
    box fills its own: the smallest cell-shaped region that contains the head,
    centered on it. Kept inside the photo where it fits; where it can't (head
    at the photo's edge), the missing area is filled with the background."""
    aspect = w / h
    crop_w = max(head["w"], head["h"] * aspect)
    crop_h = crop_w / aspect
    left = head["x"] + head["w"] / 2 - crop_w / 2
    top = head["y"] + head["h"] / 2 - crop_h / 2
    if crop_w <= image.width:
        left = min(max(left, 0), image.width - crop_w)
    if crop_h <= image.height:
        top = min(max(top, 0), image.height - crop_h)

    # Paste onto a background canvas rather than Image.crop(), which fills
    # anything outside the photo with black.
    canvas = Image.new("RGB", (max(1, round(crop_w)), max(1, round(crop_h))), BACKGROUND)
    canvas.paste(image, (-round(left), -round(top)))
    return canvas.resize((w, h), Image.Resampling.LANCZOS)


def _member_thumbnail(photo_data_url: str, w: int, h: int) -> Image.Image:
    photo_bytes = _data_url_bytes(photo_data_url)
    image = Image.open(io.BytesIO(photo_bytes)).convert("RGB")
    try:
        head = face_detector.detect_primary_head(photo_bytes)
    except (FileNotFoundError, ValueError):
        # Model missing, or a format Pillow reads but OpenCV can't decode.
        head = None
    if head is None:
        return _fit_thumbnail(image, w, h)
    return _head_thumbnail(image, head, w, h)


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
            thumb = _member_thumbnail(photo_data_url, w, h)
            location = "bottom-grid"
        else:
            thumb = _make_placeholder(w, h, member.get("name", ""))
            location = "placeholder"
        composite.paste(thumb, (x, y))

        grid_boxes.append(
            {"memberId": member["id"], "x": x, "y": y, "w": w, "h": h, "location": location}
        )

    return {
        "compositeImageDataUrl": _encode_data_url(composite),
        "imageWidth": width,
        "imageHeight": height + grid_height,
        "rows": rows,
        "gridBoxes": grid_boxes,
    }
