"""Small textbook pictograms with distinct visual cues, drawn without target-word labels."""

from PIL import Image, ImageDraw, ImageFont
from deci_scene_curated import SCENES, curated_icon
from deci_scene_storyboards import catalogue as storyboard_catalogue, picture as storyboard_picture


INK = "#233954"
BLUE = "#437BD9"
PALE = "#ECF4FF"
GREEN = "#4D9D61"
TEAL = "#52AFAF"
GOLD = "#FFCC62"
CORAL = "#E66868"


def note(draw, dark=BLUE):
    draw.rounded_rectangle((53, 18, 201, 159), radius=11, fill="#FFFFFF", outline=dark, width=5)


def paper_scene(draw, key, font):
    if key == "brochure":
        for x, color, y in [(33, "#ADC9FF", 40), (96, "#EAF3FA", 27), (159, "#BAF0D0", 44)]:
            draw.polygon([(x, y), (x + 64, y - 14), (x + 64, y + 102), (x, y + 116)], fill=color)
            draw.line((x + 4, y + 41, x + 53, y + 30), fill=BLUE, width=4)
            draw.line((x + 4, y + 51, x + 48, y + 41), fill="#55759D", width=3)
            draw.line((x + 4, y + 63, x + 43, y + 53), fill="#55759D", width=3)
        return
    note(draw, CORAL if key == "prescription" else BLUE)
    if key == "promotion":
        draw.rounded_rectangle((66, 32, 186, 89), radius=7, fill=CORAL)
        draw.text((126, 60), "SALE", font=font(29), fill="#FFFFFF", anchor="mm")
        draw.line((73, 105, 180, 105), fill=BLUE, width=5)
        draw.line((73, 122, 146, 122), fill="#7C96AE", width=4)
        draw.ellipse((139, 128, 191, 174), fill=GOLD, outline=CORAL, width=3)
        draw.text((165, 151), "%", font=font(21), fill=INK, anchor="mm")
    elif key == "prescription":
        draw.text((83, 55), "Rx", font=font(33), fill=CORAL, anchor="lm")
        for y in (91, 109, 127):
            draw.line((71, y, 151, y), fill="#85A2BB", width=4)
        draw.rounded_rectangle((159, 116, 214, 145), radius=13, fill="#F4A9AB", outline=CORAL, width=3)
        draw.line((186, 117, 186, 144), fill="#FFFFFF", width=4)
    elif key == "application":
        for y in (57, 88, 119):
            draw.rectangle((72, y, 89, y + 15), outline=BLUE, width=3)
            draw.line((103, y + 9, 176, y + 9), fill="#7891A9", width=4)
        draw.line((74, 64, 78, 70, 91, 55), fill=GREEN, width=3)
        draw.line((159, 145, 217, 77), fill=GOLD, width=12)
        draw.polygon(((152, 155), (157, 138), (166, 147)), fill=INK)
    else:
        for y in (62, 93, 124):
            draw.rounded_rectangle((67, y - 12, 112, y + 8), radius=3, fill=PALE)
            draw.line((123, y, 184, y), fill="#7891A9", width=4)
        for time, y in (("08:00", 60), ("10:30", 91), ("13:15", 122)):
            draw.text((89, y), time, font=font(11), fill=INK, anchor="mm")
        draw.ellipse((158, 120, 215, 169), fill="#FFFFFF", outline=BLUE, width=3)
        draw.line((186, 131, 186, 144, 197, 149), fill=BLUE, width=3)


def molecular(draw, key, font):
    if key == "hydrogen":
        atoms = [(95, 93, "H", BLUE), (157, 93, "H", BLUE)]
        connect = [(0, 1)]
    elif key == "carbon-dioxide":
        atoms = [(64, 96, "O", CORAL), (128, 96, "C", INK), (192, 96, "O", CORAL)]
        connect = [(0, 1), (1, 2)]
    else:
        atoms = [(80, 125, "H", BLUE), (128, 87, "O", CORAL), (176, 125, "H", BLUE)]
        connect = [(0, 1), (1, 2)]
        for x in (87, 128, 168):
            draw.line((x, 43, x, 19), fill=TEAL, width=5)
            draw.polygon([(x, 12), (x - 7, 25), (x + 7, 25)], fill=TEAL)
    for i, j in connect:
        draw.line((atoms[i][:2], atoms[j][:2]), fill="#839AB2", width=8)
    for x, y, symbol, shade in atoms:
        draw.ellipse((x - 24, y - 24, x + 24, y + 24), fill=shade, outline="white", width=3)
        draw.text((x, y), symbol, font=font(23), fill="white", anchor="mm")


def globe(draw, key, font):
    bounds = (50, 16, 206, 161)
    draw.ellipse(bounds, fill="#CBEEFF", outline=BLUE, width=4)
    draw.ellipse((95, 17, 162, 160), outline="#75ABCC", width=2)
    draw.arc((51, 39, 204, 104), 1, 178, fill="#75ABCC", width=2)
    draw.arc((51, 73, 204, 137), 1, 178, fill="#75ABCC", width=2)
    draw.line((50, 89, 206, 89), fill=TEAL if key != "equator" else CORAL, width=5 if key == "equator" else 2)
    if key == "equator":
        draw.text((211, 91), "0°", fill=CORAL, font=font(20), anchor="lm")
        return
    y = 23 if key == "north-pole" else 153
    mark = "90°N" if key == "north-pole" else "90°S"
    draw.ellipse((119, y - 9, 137, y + 9), fill=CORAL, outline="white", width=3)
    draw.line((135, y, 165, y), fill=CORAL, width=3)
    draw.text((172, y), mark, fill=INK, font=font(19), anchor="lm")


def greenhouse(draw):
    draw.polygon([(32, 146), (32, 76), (128, 19), (225, 76), (225, 146)], fill="#DCFAF1", outline=TEAL, width=5)
    draw.line((32, 77, 225, 77), fill=TEAL, width=4)
    for x in (81, 127, 176):
        draw.line((x, 54 if x != 127 else 22, x, 142), fill=TEAL, width=4)
    draw.line((33, 145, 224, 145), fill=GREEN, width=7)
    for x in (62, 103, 151, 196):
        draw.rectangle((x - 10, 126, x + 10, 144), fill="#BD8053")
        draw.line((x, 111, x, 128), fill=GREEN, width=4)
        draw.ellipse((x - 12, 104, x - 1, 114), fill=GREEN)
        draw.ellipse((x + 2, 100, x + 13, 111), fill=GREEN)


def kindergarten(draw, font):
    draw.rounded_rectangle((49, 53, 205, 145), radius=10, fill="#FFE8B7", outline="#CC8241", width=4)
    draw.polygon([(36, 56), (128, 17), (218, 56)], fill=CORAL)
    draw.text((127, 76), "A B C", font=font(21), fill=INK, anchor="mm")
    for x, color in ((80, CORAL), (121, BLUE), (165, GREEN)):
        draw.ellipse((x - 9, 96, x + 9, 114), fill="#F7B884")
        draw.rounded_rectangle((x - 11, 114, x + 11, 138), radius=4, fill=color)
    draw.rectangle((173, 140, 196, 162), fill=GOLD, outline=CORAL, width=2)
    draw.ellipse((190, 143, 212, 166), fill=TEAL)


def writing_scene(draw, key, font):
    if key == "hieroglyphics":
        draw.rounded_rectangle((49, 28, 206, 148), radius=6, fill="#FFF0D7", outline="#B28352", width=5)
        draw.polygon([(67, 70), (99, 56), (121, 69), (98, 81)], outline=INK, width=4)
        draw.ellipse((94, 65, 102, 74), fill=INK)
        draw.arc((140, 52, 181, 91), 140, 345, fill=INK, width=4)
        draw.ellipse((171, 47, 183, 60), fill=INK)
        draw.line((148, 87, 145, 113, 158, 113), fill=INK, width=4)
        draw.line((164, 88, 161, 112, 175, 112), fill=INK, width=4)
        draw.line((67, 108, 79, 98, 91, 109, 103, 99, 116, 109), fill=TEAL, width=4)
        return
    note(draw)
    strokes = [
        ((109, 56), (121, 64)), ((77, 83), (134, 83)), ((109, 75), (107, 137), (98, 144)),
        ((101, 97), (91, 120), (74, 133)), ((124, 91), (115, 107), (137, 130)),
    ]
    for i, stroke in enumerate(strokes):
        draw.line(stroke, fill=INK, width=(7, 6, 5, 6, 5)[i], joint="curve")
    draw.line((147, 123, 207, 56), fill="#AE713E", width=12)
    draw.polygon([(136, 141), (143, 119), (151, 129)], fill=INK)


def outdoor_scene(draw, key):
    if key == "scarecrow":
        draw.line((30, 142, 220, 142), fill=GREEN, width=5)
        draw.line((127, 86, 127, 156), fill="#80522A", width=10)
        draw.line((65, 91, 185, 91), fill="#99754D", width=8)
        draw.polygon([(83, 85), (168, 85), (155, 131), (99, 131)], fill=CORAL, outline=INK)
        draw.ellipse((106, 45, 146, 82), fill="#FFE5A5", outline=INK, width=3)
        draw.rectangle((101, 39, 152, 51), fill=BLUE)
        draw.polygon([(110, 40), (115, 23), (142, 23), (148, 40)], fill=BLUE)
        return
    if key == "submarine":
        draw.line((27, 52, 227, 52), fill=TEAL, width=5)
        draw.rounded_rectangle((42, 86, 209, 133), radius=22, fill="#F5B84D", outline=INK, width=4)
        draw.rectangle((108, 71, 148, 91), fill="#F5B84D", outline=INK, width=3)
        draw.line((126, 72, 126, 59, 145, 59), fill=INK, width=4)
        for x in (81, 109, 137, 166):
            draw.ellipse((x - 6, 100, x + 6, 112), fill=PALE, outline=INK, width=2)
        draw.line((207, 110, 221, 110), fill=INK, width=4)
        draw.ellipse((217, 91, 230, 130), outline=BLUE, width=3)
        return
    draw.ellipse((42, 82, 175, 137), fill="#ACC1CE", outline=INK, width=4)
    draw.ellipse((153, 61, 202, 108), fill="#ACC1CE", outline=INK, width=4)
    draw.ellipse((178, 76, 184, 82), fill=INK)
    draw.ellipse((194, 89, 201, 95), fill=INK)
    for y, dy in ((95, -3), (100, 3), (104, 8)):
        draw.line((190, y, 213, y + dy), fill=INK, width=2)
    draw.polygon([(55, 102), (25, 94), (18, 120), (51, 126)], fill="#ACC1CE", outline=INK)
    draw.polygon([(127, 119), (93, 150), (154, 141)], fill="#829FB1", outline=INK)
    draw.line((28, 160, 222, 160), fill=TEAL, width=5)


def lighting(draw, scene):
    if scene == "streetlight":
        draw.polygon(((140, 45), (186, 45), (225, 159), (100, 159)), fill="#FFF1B5")
        draw.line((76, 161, 76, 59, 103, 37, 166, 37), fill=INK, width=10, joint="curve")
        draw.rounded_rectangle((137, 29, 189, 48), radius=8, fill=GOLD, outline=INK, width=3)
        draw.line((22, 164, 231, 164), fill=BLUE, width=6)
    elif scene == "light-bulb":
        draw.ellipse((80, 22, 176, 115), fill="#FFED9B", outline=INK, width=4)
        draw.rounded_rectangle((103, 90, 153, 152), radius=7, fill="#8BA4BA", outline=INK, width=4)
        draw.rectangle((105, 90, 150, 110), fill="#FFED9B")
        draw.line((114, 105, 111, 79, 127, 87, 144, 79, 140, 105), fill="#B47A21", width=4)
        for y in (117, 128, 139):
            draw.line((108, y, 146, y), fill=INK, width=2)
    else:
        draw.rounded_rectangle((30, 35, 226, 144), radius=14, fill=INK)
        path = [(128, 119), (72, 83), (66, 70), (72, 55), (88, 50), (101, 54), (128, 72),
                (155, 54), (168, 50), (184, 55), (190, 70), (184, 83), (128, 119)]
        for color, width in (("#94557B", 24), ("#F78BDD", 11), ("#FFD1F2", 3)):
            draw.line(path, fill=color, width=width, joint="curve")


def room_appliance(draw, scene):
    if scene == "air-conditioner":
        draw.rounded_rectangle((31, 33, 225, 95), radius=15, fill=PALE, outline=INK, width=4)
        draw.rounded_rectangle((49, 70, 207, 85), radius=5, fill=INK)
        for x in range(68, 195, 32):
            draw.line((x, 77, x, 83), fill="#ADC5D6", width=3)
        for x in (87, 128, 169):
            draw.arc((x - 12, 96, x + 12, 145), 270, 90, fill=BLUE, width=5)
    elif scene == "electric-fan":
        draw.line((127, 103, 127, 151), fill=INK, width=9)
        draw.ellipse((91, 146, 165, 161), fill=INK)
        draw.ellipse((78, 19, 178, 121), fill=PALE, outline=INK, width=5)
        for box in ((112, 30, 144, 71), (98, 63, 130, 103), (127, 62, 162, 95)):
            draw.ellipse(box, fill=TEAL, outline=INK, width=2)
        draw.ellipse((117, 60, 139, 82), fill=INK)
    else:
        draw.line((48, 102, 208, 102), fill=INK, width=13)
        for x in range(63, 196, 25):
            draw.rounded_rectangle((x - 10, 62, x + 10, 145), radius=7, fill=PALE, outline=INK, width=4)
        for x in (75, 127, 179):
            draw.arc((x - 12, 18, x + 12, 52), 90, 270, fill=CORAL, width=4)


def water_scene(draw, scene):
    if scene == "waterfall":
        draw.polygon(((32, 60), (128, 60), (128, 138), (221, 138), (221, 168), (32, 168)),
                     fill="#AB977C", outline=INK)
        draw.line((28, 53, 140, 53, 140, 133, 222, 143), fill=BLUE, width=22, joint="curve")
        draw.line((31, 50, 133, 50, 136, 130, 209, 142), fill="#B1EFFF", width=5, joint="curve")
    else:
        draw.ellipse((24, 119, 230, 159), fill="#C8AF88", outline=INK, width=4)
        draw.ellipse((87, 122, 162, 141), fill="#7EC8E4", outline=INK, width=3)
        draw.line((126, 133, 116, 82, 129, 36, 120, 19), fill=BLUE, width=19, joint="curve")
        draw.line((126, 109, 150, 52, 167, 41), fill=TEAL, width=7)
        draw.line((120, 100, 91, 59, 68, 47), fill=TEAL, width=7)
        for x, y in ((73, 23), (105, 27), (148, 19), (175, 27)):
            draw.ellipse((x, y, x + 8, y + 8), fill="#93C8D6")


def skating(draw, scene):
    draw.line((35, 162, 222, 162), fill="#98BFE2", width=4)
    draw.ellipse((126, 16, 155, 45), fill=GOLD, outline=INK, width=3)
    draw.line((132, 47, 111, 85), fill=CORAL, width=19)
    draw.line((67, 66, 106, 62, 143, 61, 177, 47), fill=CORAL, width=8, joint="curve")
    draw.line((111, 84, 139, 105, 147, 137), fill=INK, width=10, joint="curve")
    other = (87, 110, 95, 136) if scene == "skateboarding" else (78, 102, 63, 128)
    draw.line((109, 85, *other), fill=INK, width=10, joint="curve")
    for x, y in ((148, 138), (95, 136) if scene == "skateboarding" else (63, 128)):
        draw.line((x - 6, y + 2, x + 19, y + 2), fill=BLUE, width=7)
        if scene == "roller-skating":
            for start in (x - 5, x + 10):
                draw.ellipse((start, y + 6, start + 8, y + 14), fill=TEAL, outline=INK, width=2)
        elif scene == "ice-skating":
            draw.line((x - 6, y + 6, x - 6, y + 11, x + 19, y + 11, x + 24, y + 6),
                      fill="#8197B2", width=3, joint="curve")
    if scene == "skateboarding":
        draw.line((70, 141, 81, 148, 171, 148, 184, 139), fill=GOLD, width=7, joint="curve")
        for x in (81, 156):
            draw.ellipse((x, 151, x + 13, 164), fill=INK)


def icon(scene, font_path):
    if scene in SCENES:
        return curated_icon(scene)
    if scene in storyboard_catalogue():
        return storyboard_picture(scene, font_path)
    image = Image.new("RGBA", (256, 180))
    draw = ImageDraw.Draw(image)
    def font(size):
        return ImageFont.truetype(str(font_path), size)
    if scene in {"brochure", "promotion", "prescription", "application", "schedule"}:
        paper_scene(draw, scene, font)
    elif scene in {"carbon-dioxide", "hydrogen", "water-vapour"}:
        molecular(draw, scene, font)
    elif scene in {"south-pole", "north-pole", "equator"}:
        globe(draw, scene, font)
    elif scene == "greenhouse":
        greenhouse(draw)
    elif scene == "kindergarten":
        kindergarten(draw, font)
    elif scene in {"calligraphy", "hieroglyphics"}:
        writing_scene(draw, scene, font)
    elif scene in {"scarecrow", "submarine", "seal"}:
        outdoor_scene(draw, scene)
    elif scene in {"streetlight", "neon-light", "light-bulb"}:
        lighting(draw, scene)
    elif scene in {"air-conditioner", "electric-fan", "radiator"}:
        room_appliance(draw, scene)
    elif scene in {"waterfall", "geyser"}:
        water_scene(draw, scene)
    elif scene in {"roller-skating", "ice-skating", "skateboarding"}:
        skating(draw, scene)
    elif scene == "binoculars":
        draw.rounded_rectangle((102, 64, 154, 114), radius=8, fill="#606A84", outline=INK, width=4)
        for x in (83, 173):
            draw.polygon([(x - 32, 110), (x - 22, 38), (x + 22, 38), (x + 31, 110)], fill="#687C9B", outline=INK)
            draw.ellipse((x - 33, 91, x + 33, 151), fill=INK)
            draw.ellipse((x - 24, 100, x + 24, 142), fill="#97D5EB")
            draw.arc((x - 17, 108, x + 17, 134), 175, 278, fill="#FFFFFF", width=4)
    else:
        raise ValueError(f"Unreviewed pictogram scene {scene!r}")
    bounds = image.getbbox()
    if not bounds:
        raise ValueError(f"Empty pictogram scene {scene!r}")
    return image.crop(bounds)
