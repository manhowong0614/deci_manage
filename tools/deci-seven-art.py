"""Render the original pictogram cards and labelled route diagrams as local PNG assets."""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, PngImagePlugin
from deci_visual_diagrams import icon as diagram_icon


PALETTES = {
    "nature": ("#ECFAF0", "#327B57"),
    "animals": ("#ECFAF0", "#327B57"),
    "places": ("#F0F1FF", "#4C5AA8"),
    "transport": ("#EBF7FF", "#277B9A"),
    "food": ("#FFF4E9", "#A9573C"),
    "people": ("#FFF0F3", "#AB4F72"),
}
DEFAULT = ("#EAF8F5", "#317867")
EDGE = "#CFDFE4"
INK = "#18313C"


def write_png(image, asset_id, destination):
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Deci scene", asset_id)
    image.save(destination, format="PNG", pnginfo=metadata, optimize=True)


def glyph(draw, x, y, label, emoji_path, size):
    font = ImageFont.truetype(str(emoji_path), size=size)
    pieces = label.split()
    spacing = size * 1.15
    for index, piece in enumerate(pieces):
        offset = (index - (len(pieces) - 1) / 2) * spacing
        draw.text((x + offset, y), piece, font=font, anchor="mm", embedded_color=True, fill=INK)


def paste_diagram(image, name, x, y, font, size):
    icon = diagram_icon(name, font)
    icon.thumbnail(size, Image.Resampling.LANCZOS)
    image.paste(icon, (x - icon.width // 2, y - icon.height // 2), icon)


def card(row, emoji, regular):
    bg, accent = PALETTES.get(row["group"], DEFAULT)
    img = Image.new("RGB", (416, 296), "#F7FBFC")
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((14, 15, 402, 280), radius=29, fill=bg, outline=EDGE, width=3)
    draw.ellipse((108, 46, 308, 246), fill="#FFFFFF", outline=EDGE, width=2)
    draw.ellipse((26, 241, 44, 259), fill=accent)
    draw.rounded_rectangle((61, 247, 124, 253), radius=3, fill=EDGE)
    if name := row.get("scene"):
        paste_diagram(img, name, 208, 144, regular, (169, 146))
    else:
        size = 112 if len(row["glyph"].split()) == 1 else 77
        glyph(draw, 208, 144, row["glyph"], emoji, size)
    return img


def route_map(row, emoji, regular):
    bg, accent = PALETTES.get(row["group"], DEFAULT)
    img = Image.new("RGB", (600, 440), "#EDF6F2")
    draw = ImageDraw.Draw(img)
    title = ImageFont.truetype(str(regular), size=25)
    small = ImageFont.truetype(str(regular), size=17)
    draw.rounded_rectangle((14, 14, 586, 426), radius=26, fill="#F9FCFA", outline=EDGE, width=3)
    draw.text((37, 31), "Trail map", font=title, fill=INK)
    draw.line((65, 221, 535, 221), fill="#DDE9E4", width=8)
    draw.line((300, 80, 300, 367), fill="#DDE9E4", width=8)
    x, y = {"left": (145, 215), "right": (455, 215), "above": (300, 113), "below": (300, 321)}[row["relation"]]
    if row.get("layout", "easy") == "easy":
        draw.line([(300, 215), (x, y)], fill=accent, width=9)
    if row.get("layout") == "hard":
        draw.polygon([(490, 70), (481, 92), (499, 92)], fill="#E98938")
        draw.text((456, 99), "Orange marker", font=small, fill=INK)
    if row.get("layout"):
        draw.text((546, 32), "↑ N", font=small, fill=INK)
    draw.ellipse((267, 182, 333, 248), fill="#DBF3DF", outline="#4B9562", width=2)
    draw.line((292, 201, 292, 232), fill="#27674C", width=4)
    draw.polygon([(294, 201), (317, 207), (294, 217)], fill="#36A365")
    draw.text((335, 227), "Green flag", font=small, fill=INK)
    draw.rounded_rectangle((x - 60, y - 42, x + 60, y + 42), radius=14, fill=bg, outline=accent, width=3)
    if name := row.get("scene"):
        paste_diagram(img, name, x, y, regular, (105, 64))
    else:
        glyph(draw, x, y, row["glyph"], emoji, 48 if len(row["glyph"].split()) == 1 else 37)
    draw.rounded_rectangle((39, 374, 561, 411), radius=12, fill="#E4F3EE")
    draw.text((54, 382), f"Destination: {row['head']} station", font=small, fill=INK)
    return img


def cabinet(row, emoji, regular):
    img = Image.new("RGB", (732, 304), "#EEF2FA")
    draw = ImageDraw.Draw(img)
    labels = ImageFont.truetype(str(regular), size=24)
    for i, panel in enumerate(row["panels"], 1):
        offset = 15 + (i - 1) * 240
        bg, accent = PALETTES.get(panel["group"], DEFAULT)
        draw.rounded_rectangle((offset, 12, offset + 220, 291), radius=24, fill=bg, outline=EDGE, width=3)
        draw.ellipse((offset + 30, 37, offset + 190, 203), fill="#FFFFFF", outline=EDGE, width=2)
        if name := panel.get("scene"):
            paste_diagram(img, name, offset + 110, 120, regular, (148, 126))
        else:
            icon = Image.new("RGBA", (420, 200))
            glyph(ImageDraw.Draw(icon), 210, 100, panel["glyph"], emoji, 92 if len(panel["glyph"].split()) == 1 else 57)
            bounds = icon.getbbox()
            if not bounds:
                raise ValueError("Cabinet contains an empty pictogram")
            icon = icon.crop(bounds)
            icon.thumbnail((148, 126), Image.Resampling.LANCZOS)
            img.paste(icon, (offset + 110 - icon.width // 2, 120 - icon.height // 2), icon)
        draw.rounded_rectangle((offset + 75, 222, offset + 145, 275), radius=18, fill="white", outline=accent, width=2)
        draw.text((offset + 110, 249), str(i), font=labels, anchor="mm", fill=INK)
    return img


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--emoji-font", type=Path, default=Path("C:/Windows/Fonts/seguiemj.ttf"))
    parser.add_argument("--text-font", type=Path, default=Path("C:/Windows/Fonts/segoeui.ttf"))
    args = parser.parse_args()
    data = json.loads(args.plan.read_text(encoding="utf-8-sig"))
    if data["format"] not in ("textbook-seven-1", "textbook-depth-audio-1", "textbook-visual-depth-1"):
        raise ValueError("Invalid visual-game plan")
    args.output.mkdir(parents=True, exist_ok=True)
    for row in data["art"]:
        asset_id = row["id"]
        if len(asset_id) != 24 or not all(x in "0123456789abcdef" for x in asset_id):
            raise ValueError("Invalid asset name")
        if "relation" in row:
            image = route_map(row, args.emoji_font, args.text_font)
        elif "panels" in row:
            image = cabinet(row, args.emoji_font, args.text_font)
        else:
            image = card(row, args.emoji_font, args.text_font)
        write_png(image, asset_id, args.output / (asset_id + ".png"))
    print(f"{len(data['art'])} original pictogram and route images rendered")


if __name__ == "__main__":
    main()

