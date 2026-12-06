"""Small context illustrations made from placements of recognisable objects."""

from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from deci_scene_curriculum import BLUE, GREEN, INK, PAPER, RED, arrow


# Scenes are unlabelled. All 3 choices in a family use the same visual layout.
# Every frame is separately composed so a foil cannot be created by renaming
# an identical image. Situations can use one view or a left-to-right timeline.
@lru_cache(maxsize=1)
def catalogue():
    from json import loads
    path = Path(__file__).resolve().parents[1] / "deci/data/seven-storyboards.json"
    packs = loads(path.read_text(encoding="utf-8"))
    return {entry["scene"]: entry["frames"] for entry in packs}


@lru_cache(maxsize=16)
def font_at(path, size):
    return ImageFont.truetype(str(path), size)


def pictogram(icon, font_path, size):
    base = Image.new("RGBA", (size * 2, size * 2))
    ImageDraw.Draw(base).text((size, size), icon, font=font_at(font_path, size), anchor="mm",
                              fill=INK, embedded_color=True)
    bounds = base.getbbox()
    if not bounds:
        raise ValueError(f"Empty scene element {icon!r}")
    return base.crop(bounds)


def marks(draw, left, top, width, height, name):
    x, y, r = left + width - 19, top + 19, 13
    if name == "-":
        return
    shade = RED if name in ("cross", "bang", "drop") else BLUE if name in ("ask", "turn", "lock") else GREEN
    draw.ellipse((x - r, y - r, x + r, y + r), fill="white", outline=shade, width=2)
    if name == "check":
        draw.line((x-7, y-1, x-2, y+5, x+7, y-7), fill=shade, width=3)
    elif name == "cross":
        draw.line((x-6, y-6, x+6, y+6), fill=shade, width=3)
        draw.line((x-6, y+6, x+6, y-6), fill=shade, width=3)
    elif name == "ask":
        draw.arc((x-5, y-8, x+6, y+2), 185, 405, fill=shade, width=2)
        draw.line((x+3, y-1, x, y+3), fill=shade, width=2)
        draw.ellipse((x-1, y+6, x+1, y+8), fill=shade)
    elif name == "bang":
        draw.line((x, y-7, x, y+3), fill=shade, width=3)
        draw.ellipse((x-1, y+6, x+1, y+8), fill=shade)
    elif name == "turn":
        draw.arc((x-8, y-7, x+7, y+7), 35, 305, fill=shade, width=3)
        draw.polygon([(x+2, y-9), (x+8, y-6), (x+4, y-2)], fill=shade)
    elif name == "lock":
        draw.arc((x-5, y-7, x+5, y+3), 180, 360, fill=shade, width=2)
        draw.rectangle((x-7, y, x+7, y+7), fill=shade)
    elif name == "drop":
        draw.line((x, y-6, x, y+6), fill=shade, width=3)
        draw.line((x-5, y+1, x, y+7, x+5, y+1), fill=shade, width=3)
    elif name == "rise":
        draw.line((x, y-6, x, y+6), fill=shade, width=3)
        draw.line((x-5, y-1, x, y-7, x+5, y-1), fill=shade, width=3)
    else:
        raise ValueError(f"Unknown storyboard annotation {name!r}")


def panel(im, font_path, rect, frame):
    left, top, right, bottom = rect
    width, height = right - left, bottom - top
    draw = ImageDraw.Draw(im)
    draw.rounded_rectangle(rect, radius=12, fill=PAPER, outline="#B7C9D9", width=2)
    draw.line((left+11, bottom-22, right-11, bottom-22), fill="#D6E4EC", width=2)
    bits = frame.split()
    note, objects = bits[0], bits[1:]
    if not 1 <= len(objects) <= 4:
        raise ValueError(f"Storyboard needs 1–4 scene objects: {frame!r}")
    for i, picture in enumerate(objects):
        x = left + round(width * (i // 2 + 1) / (1 + (len(objects) + 1)//2))
        y = top + (int(height*.44) if len(objects) <= 2 else int(height*(.29 if i % 2 == 0 else .65)))
        if len(objects) == 2:
            x = left + round(width * (i+1) / 3)
        size = 51 if len(objects) == 1 else 38 if len(objects) == 2 else 34
        art = pictogram(picture, font_path, size)
        im.paste(art, (x - art.width//2, y - art.height//2), art)
    marks(draw, left, top, width, height, note)


def picture(scene, regular_font):
    frames = catalogue()[scene]
    if not isinstance(frames, list) or not 1 <= len(frames) <= 2:
        raise ValueError(f"Invalid frame count for {scene!r}")
    emoji_font = Path(regular_font).with_name("seguiemj.ttf")
    if not emoji_font.is_file():
        emoji_font = Path("C:/Windows/Fonts/seguiemj.ttf")
    im = Image.new("RGBA", (256, 151))
    if len(frames) == 1:
        panel(im, emoji_font, (20, 12, 236, 140), frames[0])
    else:
        panel(im, emoji_font, (2, 12, 115, 140), frames[0])
        panel(im, emoji_font, (141, 12, 254, 140), frames[1])
        arrow(ImageDraw.Draw(im), (119, 80), (135, 80), BLUE)
    return im.crop(im.getbbox())
