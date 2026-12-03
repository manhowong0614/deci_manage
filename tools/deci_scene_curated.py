"""Unlabelled visual contrasts for the additional textbook image cards."""

from PIL import Image, ImageDraw

INK = "#233954"
BLUE = "#4784C4"
WATER = "#96DDF5"
CREAM = "#F9E1AF"
ICE = "#C6EBFA"
RUST = "#DA7A56"
GREEN = "#72AD6C"


def coffee(draw, scene):
    draw.ellipse((29, 140, 224, 164), fill="#D9E8ED")
    if scene == "caffe-latte":
        draw.polygon([(78, 22), (176, 22), (164, 145), (89, 145)], fill="#DAAA75", outline=INK, width=4)
        draw.polygon([(84, 80), (169, 80), (164, 142), (91, 142)], fill="#FFF0D9")
        draw.ellipse((78, 16, 176, 40), fill=CREAM, outline=INK, width=4)
        return
    small = scene == "espresso"
    left, top, right = (88, 82, 163) if small else (58, 57, 189)
    draw.arc((right - 13, top + 9, right + 31, 132), 260, 95, fill=INK, width=8)
    draw.rounded_rectangle((left, top, right, 146), radius=19, fill="#E9F4F7", outline=INK, width=4)
    draw.ellipse((left, top - 10, right, top + 23), fill="#54362E" if small else CREAM, outline=INK, width=4)
    if not small:
        draw.arc((left + 20, top - 5, right - 18, top + 17), 12, 315, fill="white", width=5)


def buildings(draw, scene):
    draw.rectangle((13, 23, 243, 161), fill="#EBF5F3")
    if scene == "alley":
        draw.polygon([(17, 28), (90, 28), (111, 122), (17, 154)], fill="#A9BDDC", outline=INK, width=3)
        draw.polygon([(239, 28), (166, 28), (144, 122), (239, 154)], fill="#C5ACA1", outline=INK, width=3)
        draw.polygon([(106, 50), (148, 50), (144, 122), (238, 153), (19, 153), (111, 122)], fill=CREAM)
        for x in (44, 188):
            draw.rectangle((x, 75, x + 28, 93), fill=BLUE, outline=INK)
        return
    draw.polygon([(24, 50), (109, 20), (232, 51), (196, 143), (66, 162)], fill="#ACB9CF", outline=INK, width=4)
    draw.polygon([(58, 68), (113, 45), (196, 67), (171, 118), (90, 135)],
                 fill=ICE if scene == "atrium" else CREAM, outline=INK, width=4)
    for x, y in ((32, 64), (47, 93), (208, 65), (197, 94), (99, 144), (136, 139), (171, 131)):
        draw.rectangle((x, y, x + 10, y + 8), fill=BLUE)
    if scene == "atrium":
        for dx in (0, 22, 44, 66, 88):
            draw.line((74 + dx, 61, 91 + dx, 127 - dx // 9), fill=BLUE, width=3)
        draw.line((65, 87, 181, 95), fill="white", width=4)
    else:
        for x, y in ((106, 81), (143, 70), (151, 106)):
            draw.ellipse((x - 11, y - 10, x + 11, y + 10), fill=GREEN, outline=INK, width=2)


def waters(draw, scene):
    draw.rounded_rectangle((18, 24, 237, 155), radius=8, fill=WATER, outline=INK, width=3)
    if scene == "coastline":
        boundary = [(160, 25), (143, 53), (160, 77), (139, 100), (142, 127), (117, 154)]
        draw.polygon([(20, 25), *boundary, (20, 154)], fill=GREEN)
        draw.line(boundary, fill=RUST, width=7)
    elif scene == "bay":
        coast = [(21, 25), (234, 25), (234, 110), (178, 99), (166, 67),
                 (131, 58), (98, 65), (82, 90), (74, 108), (21, 103)]
        draw.polygon(coast, fill=GREEN)
        draw.arc((104, 100, 154, 131), 8, 170, fill=BLUE, width=5)
    elif scene == "strait":
        draw.polygon([(18, 24), (113, 24), (88, 73), (109, 118), (84, 154), (18, 154)], fill=GREEN)
        draw.polygon([(237, 24), (175, 24), (167, 59), (146, 105), (161, 154), (237, 154)], fill=CREAM)
        draw.line((132, 47, 132, 119), fill=BLUE, width=5)
        draw.polygon([(121, 111), (143, 111), (132, 128)], fill=BLUE)
    else:
        draw.rectangle((20, 26, 235, 75), fill="#EDF8FC")
        draw.line((20, 75, 235, 75), fill=BLUE, width=4)
        draw.polygon([(58, 76), (102, 39), (164, 77), (192, 101), (165, 143), (117, 153), (72, 119)],
                     fill=ICE, outline=INK, width=3)
        draw.line((61, 75, 161, 75), fill=BLUE, width=3)


def simple_objects(draw, scene):
    if scene == "cage":
        draw.rounded_rectangle((50, 32, 206, 145), radius=22, outline=INK, width=5)
        draw.arc((101, 10, 153, 57), 182, 354, fill=INK, width=5)
        draw.ellipse((100, 68, 137, 108), fill=CREAM, outline=INK, width=2)
        draw.polygon([(131, 74), (152, 81), (131, 86)], fill=RUST)
        draw.line((79, 116, 180, 116), fill=RUST, width=4)
        for x in range(63, 199, 23):
            draw.line((x, 34, x, 144), fill=BLUE, width=3)
    elif scene == "tube":
        draw.polygon([(42, 75), (179, 47), (217, 105), (80, 134)], fill=BLUE, outline=INK, width=3)
        draw.ellipse((40, 72, 107, 136), fill=ICE, outline=INK, width=4)
        draw.ellipse((51, 83, 95, 125), fill=INK)
        draw.arc((169, 46, 221, 108), 268, 95, fill=INK, width=5)
    elif scene == "lotus":
        draw.line((120, 91, 120, 155), fill=GREEN, width=6)
        draw.ellipse((139, 99, 231, 139), fill=GREEN, outline=INK, width=2)
        draw.ellipse((28, 119, 96, 147), fill=GREEN, outline=INK, width=2)
        for x in (72, 102, 132, 159):
            draw.ellipse((x, 39 + abs(x - 119) // 3, x + 49, 94), fill="#F6A8BD", outline="#AA5B71", width=2)
        draw.ellipse((111, 67, 151, 86), fill=CREAM, outline=INK, width=2)
        draw.line((28, 154, 236, 154), fill=WATER, width=7)
    elif scene == "hailstorm":
        for x, y, right in ((48, 48, 153), (88, 31, 177), (111, 47, 216)):
            draw.ellipse((x, y, right, 96), fill="#9CACCC", outline=INK, width=3)
        for x, y in ((64, 109), (99, 124), (132, 107), (169, 144), (165, 112), (202, 126), (83, 148)):
            draw.ellipse((x, y, x + 16, y + 12), fill=ICE, outline=BLUE, width=3)
    else:
        draw.line((40, 150, 225, 150), fill=BLUE, width=5)
        for x in (156, 172, 188, 204):
            draw.line((x, 53, x, 151), fill=INK, width=5)
        draw.line((148, 73, 211, 73), fill=RUST, width=8)
        draw.line((148, 109, 211, 109), fill=RUST, width=8)
        draw.polygon([(30, 149), (76, 134), (122, 115), (155, 72), (177, 82), (178, 148)],
                     fill=ICE, outline=BLUE, width=3)
        draw.arc((43, 39, 129, 77), 185, 339, fill=BLUE, width=4)


def surface(draw, scene):
    if scene == "filled-container":
        draw.rounded_rectangle((65, 48, 190, 144), radius=12, fill="#FFF3D3", outline=INK, width=5)
        draw.rounded_rectangle((72, 58, 183, 137), radius=8, fill=WATER)
        draw.line((73, 57, 182, 57), fill=BLUE, width=5)
        draw.line((83, 70, 83, 127), fill="white", width=3)
        draw.ellipse((65, 39, 190, 61), fill=None, outline=INK, width=4)
        return
    top = [(63, 67), (153, 48), (194, 68), (107, 89)]
    draw.polygon([(63, 67), (107, 88), (107, 133), (63, 109)], fill="#E0AD65", outline=INK, width=3)
    draw.polygon([(107, 88), (194, 68), (194, 112), (107, 133)], fill=CREAM, outline=INK, width=3)
    draw.polygon(top, fill=BLUE if scene == "covered-surface" else "#FFF3D3", outline=INK, width=3)
    if scene == "covered-surface":
        draw.polygon([(60, 66), (107, 89), (195, 67), (192, 87), (172, 85), (148, 98),
                      (121, 98), (113, 107), (98, 98), (84, 94), (65, 85)], fill=BLUE, outline=INK, width=3)
    else:
        for x, y in ((48, 34), (88, 26), (133, 26), (180, 31), (207, 66), (206, 113),
                     (185, 153), (143, 155), (100, 155), (56, 146), (39, 111), (39, 67)):
            draw.ellipse((x, y, x + 13, y + 12), fill=BLUE, outline=INK, width=2)


def scenery(draw, scene):
    if scene == "cargo-van":
        draw.rounded_rectangle((28, 46, 170, 129), radius=7, fill="#DAEDF8", outline=INK, width=4)
        draw.polygon([(162, 66), (198, 66), (223, 98), (226, 128), (162, 128)],
                     fill=BLUE, outline=INK, width=4)
        draw.polygon([(174, 74), (194, 74), (212, 98), (174, 98)], fill=WATER, outline=INK, width=3)
        draw.line((44, 55, 44, 115, 153, 115), fill="#BBCFDE", width=3)
        for x in (57, 169):
            draw.ellipse((x, 110, x + 43, 153), fill=INK)
            draw.ellipse((x + 12, 122, x + 30, 140), fill="#CFD9EC")
    else:
        draw.polygon([(20, 139), (68, 40), (99, 93), (135, 26), (231, 139)], fill="#AEBDAE", outline=INK, width=3)
        draw.polygon([(43, 94), (64, 47), (86, 81), (78, 76), (73, 90)], fill="white")
        draw.polygon([(107, 79), (135, 31), (176, 79), (152, 68), (142, 76), (128, 64)], fill="white")
        draw.polygon([(132, 64), (151, 69), (163, 90), (150, 113), (181, 131), (206, 145), (126, 157),
                      (97, 143), (114, 117), (120, 92)], fill=ICE, outline=BLUE, width=4)
        draw.line((135, 77, 133, 99, 124, 125, 150, 143), fill="#72AFE0", width=5)


SCENES = {
    **dict.fromkeys(("cappuccino", "espresso", "caffe-latte"), coffee),
    **dict.fromkeys(("courtyard", "atrium", "alley"), buildings),
    **dict.fromkeys(("coastline", "bay", "strait", "iceberg"), waters),
    **dict.fromkeys(("cage", "tube", "lotus", "hailstorm", "snowdrift"), simple_objects),
    **dict.fromkeys(("covered-surface", "filled-container", "surrounded-object"), surface),
    **dict.fromkeys(("glacier-ribbon", "cargo-van"), scenery),
}


def curated_icon(scene):
    image = Image.new("RGBA", (256, 180))
    SCENES[scene](ImageDraw.Draw(image), scene)
    return image.crop(image.getbbox())
