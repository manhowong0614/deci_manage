"""Unlabelled visual contrasts for the additional textbook image cards."""

from PIL import Image, ImageDraw
from deci_scene_curriculum import CURRICULUM_SCENES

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


def storage(draw, scene):
    draw.rounded_rectangle((56, 24, 201, 152), radius=7, fill=CREAM, outline=INK, width=5)
    if scene == "locker":
        draw.rounded_rectangle((65, 33, 192, 143), radius=5, fill="#BCCDE6", outline=INK, width=3)
        for y in (52, 61, 70):
            draw.line((84, y, 130, y), fill=BLUE, width=4)
        draw.arc((146, 78, 171, 107), 182, 359, fill=INK, width=5)
        draw.rounded_rectangle((145, 94, 172, 116), radius=3, fill=RUST, outline=INK)
    elif scene == "wardrobe":
        draw.line((62, 51, 193, 51), fill=INK, width=5)
        for x, color in ((93, BLUE), (140, GREEN), (173, RUST)):
            draw.line((x, 51, x, 68, x - 18, 77, x + 14, 77, x, 68), fill=INK, width=3)
            draw.polygon([(x - 10, 76), (x + 8, 76), (x + 17, 90), (x + 9, 96), (x + 8, 132),
                          (x - 11, 132), (x - 12, 96), (x - 20, 90)], fill=color, outline=INK)
    else:
        for y in (81, 132):
            draw.line((62, y, 195, y), fill=INK, width=6)
            for x in (79, 114, 151):
                draw.arc((x + 17, y - 22, x + 34, y - 7), 255, 108, fill=BLUE, width=4)
                draw.rounded_rectangle((x, y - 25, x + 25, y - 5), radius=4, fill="white", outline=BLUE, width=3)


def pitch(draw, scene):
    draw.rounded_rectangle((23, 23, 232, 155), radius=9, fill="#A2CD86", outline=INK, width=4)
    if scene in ("penalty-area", "tennis-court"):
        draw.rectangle((39, 40, 216, 139), outline="white", width=4)
        if scene == "penalty-area":
            for x, r in ((41, 91), (166, 214)):
                draw.rectangle((x, 62, r, 119), outline="white", width=3,
                               fill="#F1D18A" if x < 100 else None)
            draw.line((127, 41, 127, 139), fill="white", width=3)
            draw.ellipse((110, 74, 144, 104), outline="white", width=3)
        else:
            for y in (55, 123):
                draw.line((42, y, 214, y), fill="white", width=3)
            draw.line((127, 39, 127, 143), fill=INK, width=5)
            draw.line((87, 55, 87, 123), fill="white", width=2)
            draw.line((168, 55, 168, 123), fill="white", width=2)
            draw.line((87, 89, 168, 89), fill="white", width=2)
        return
    for x in range(59, 207, 18):
        draw.line((x, 45, x, 123), fill="#E5F1DF", width=2)
    for y in range(49, 124, 14):
        draw.line((51, y, 206, y), fill="#E5F1DF", width=2)
    draw.line((50, 131, 50, 46, 204, 46, 204, 131), fill="white", width=8)
    if scene == "goal-crossbar":
        draw.line((50, 46, 204, 46), fill=RUST, width=10)
    elif scene == "goal-post":
        draw.line((50, 45, 50, 131), fill=RUST, width=10)
    else:
        draw.ellipse((113, 64, 143, 93), fill=CREAM, outline=INK, width=3)
        draw.line((126, 92, 126, 116), fill=BLUE, width=17)
        draw.line((87, 90, 126, 101, 165, 84), fill=BLUE, width=8)
        draw.line((127, 113, 112, 143, 127, 115, 146, 143), fill=INK, width=7)
        draw.ellipse((78, 78, 92, 92), fill="white", outline=INK)
        draw.ellipse((162, 73, 176, 88), fill="white", outline=INK)


def teaching_object(draw, scene):
    if scene == "globe-model":
        draw.arc((72, 13, 192, 147), 277, 84, fill=INK, width=6)
        draw.line((131, 135, 131, 157), fill=INK, width=7)
        draw.ellipse((93, 153, 170, 168), fill=INK)
        draw.ellipse((73, 20, 182, 128), fill=WATER, outline=INK, width=3)
        draw.polygon([(92, 46), (116, 38), (133, 52), (116, 71), (124, 85), (111, 104), (98, 81)], fill=GREEN)
        draw.polygon([(141, 57), (167, 54), (164, 78), (150, 89), (145, 77)], fill=GREEN)
    elif scene == "bird-nest":
        draw.ellipse((48, 69, 210, 137), fill="#BD8F5D", outline=INK, width=4)
        for x, y in ((77, 59), (109, 48), (143, 60)):
            draw.ellipse((x, y, x + 36, y + 49), fill=CREAM, outline=INK, width=3)
        for x in range(66, 196, 16):
            draw.line((x, 105, x - 13, 121), fill="#805A3C", width=4)
    elif scene == "beehive":
        for y in (68, 96, 123):
            draw.rounded_rectangle((62, y, 192, y + 27), radius=4, fill=CREAM, outline=INK, width=3)
        draw.polygon([(51, 68), (78, 38), (178, 38), (202, 68)], fill="#C39B68", outline=INK, width=3)
        draw.rounded_rectangle((110, 130, 153, 144), radius=5, fill=INK)
        for x, y in ((28, 79), (209, 95), (207, 31)):
            draw.ellipse((x, y, x + 15, y + 10), fill="#ECC769", outline=INK, width=2)
            draw.ellipse((x + 4, y - 5, x + 14, y + 2), fill=ICE, outline=BLUE)
    elif scene == "hot-pot":
        draw.ellipse((38, 126, 217, 156), fill=INK)
        draw.ellipse((51, 74, 204, 139), fill=RUST, outline=INK, width=4)
        draw.ellipse((48, 49, 207, 104), fill="#EAA970", outline=INK, width=4)
        for x, y, color in ((80, 70, GREEN), (140, 75, CREAM), (113, 62, RUST), (166, 63, GREEN)):
            draw.ellipse((x, y, x + 17, y + 10), fill=color)
        draw.line((207, 23, 137, 70), fill=INK, width=4)
        draw.line((220, 23, 150, 67), fill=INK, width=4)
        draw.arc((65, 19, 99, 47), 165, 328, fill=BLUE, width=3)
    elif scene == "cheesecake":
        draw.ellipse((35, 112, 219, 154), fill="#D5E9F4", outline=BLUE, width=3)
        draw.polygon([(64, 88), (188, 112), (188, 138), (64, 119)], fill="#B97D4B", outline=INK, width=3)
        draw.polygon([(64, 72), (188, 95), (188, 122), (64, 104)], fill=CREAM, outline=INK, width=3)
        draw.polygon([(64, 72), (102, 45), (188, 95)], fill="#FFF1CD", outline=INK, width=3)
        draw.ellipse((93, 49, 117, 65), fill=RUST, outline=INK)
    elif scene == "pajamas":
        draw.polygon([(52, 52), (77, 41), (103, 41), (129, 52), (120, 83), (106, 79),
                      (106, 144), (73, 144), (73, 79), (59, 83)], fill="#C7D4F4", outline=INK, width=3)
        draw.polygon([(147, 65), (202, 65), (196, 145), (177, 145), (173, 102), (166, 145),
                      (149, 145)], fill="#C7D4F4", outline=INK, width=3)
        for x, a, b in ((89, 60, 132), (161, 80, 120), (185, 80, 131)):
            for y in range(a, b, 14):
                draw.ellipse((x, y, x + 4, y + 4), fill=BLUE)
        draw.ellipse((197, 14, 234, 51), fill=CREAM)
        draw.ellipse((208, 8, 236, 40), fill="#FFFFFF")
    elif scene == "sculpture":
        draw.rectangle((69, 125, 187, 156), fill="#B3C6CA", outline=INK, width=3)
        draw.polygon([(88, 124), (95, 105), (115, 97), (119, 81), (143, 81), (147, 97), (165, 104),
                      (175, 124)], fill="#CBD8DA", outline=INK, width=3)
        draw.ellipse((108, 29, 150, 92), fill="#CBD8DA", outline=INK, width=3)
        draw.line((138, 55, 143, 65, 135, 67), fill="#778F9D", width=2)
        draw.arc((119, 65, 145, 78), 18, 115, fill="#778F9D", width=2)
    else:
        draw.ellipse((29, 67, 226, 151), fill=ICE, outline=BLUE, width=3)
        for x, y in ((56, 89), (101, 70), (142, 102)):
            draw.polygon([(x, y), (x + 29, y - 5), (x + 41, y + 5), (x + 40, y + 27), (x, y + 29)],
                         fill="#FFF4D5", outline="#B39360", width=3)
        for x, y in ((79, 128), (89, 134), (101, 122), (186, 91)):
            draw.ellipse((x, y, x + 13, y + 9), fill=GREEN, outline=INK)


def window_covering(draw, scene):
    draw.rectangle((43, 25, 212, 143), fill=WATER, outline=INK, width=5)
    draw.line((128, 28, 128, 139), fill="white", width=5)
    draw.line((46, 84, 207, 84), fill="white", width=5)
    if scene == "window-curtain":
        draw.line((31, 23, 225, 23), fill=INK, width=5)
        for x, side in ((43, 1), (212, -1)):
            draw.polygon([(x, 26), (x + 59 * side, 26), (x + 36 * side, 85), (x + 51 * side, 139),
                          (x, 144)], fill="#D689A5", outline=INK, width=3)
            for off in (12, 23):
                draw.line((x + off * side, 33, x + off * side, 132), fill="#A55581", width=3)
    elif scene == "window-blind":
        for y in range(39, 109, 12):
            draw.polygon([(48, y), (207, y), (202, y + 8), (50, y + 8)], fill=CREAM,
                         outline="#936741", width=2)
        draw.line((191, 35, 191, 131), fill=INK, width=3)
        draw.ellipse((188, 129, 194, 137), fill=INK)
    else:
        for x, q in ((26, 75), (182, 230)):
            draw.rectangle((x, 35, q, 129), fill=CREAM, outline=INK, width=4)
            for off in (9, 23, 37):
                draw.line((x + off, 41, x + off, 122), fill="#9F7145", width=3)
            draw.line((x + 3, 68, q - 3, 68), fill=RUST, width=5)
            draw.line((x + 3, 104, q - 3, 104), fill=RUST, width=5)


def playground(draw, scene):
    draw.line((25, 152, 230, 152), fill=GREEN, width=6)
    if scene == "swing":
        draw.line((46, 148, 82, 43, 178, 43, 213, 148), fill=INK, width=7, joint="curve")
        for x in (109, 151):
            draw.line((x, 44, x, 121), fill=BLUE, width=4)
        draw.line((99, 123, 162, 123), fill=RUST, width=9)
    elif scene == "slide":
        draw.line((59, 149, 81, 43, 100, 43, 102, 148), fill=INK, width=6, joint="curve")
        for y in (73, 99, 125):
            draw.line((69, y, 102, y), fill=BLUE, width=4)
        draw.line((100, 44, 181, 127, 216, 136), fill=RUST, width=15, joint="curve")
    else:
        draw.polygon([(100, 146), (129, 91), (155, 146)], fill=BLUE, outline=INK, width=3)
        draw.line((52, 120, 205, 63), fill=RUST, width=11)
        draw.line((68, 113, 64, 98), fill=INK, width=4)
        draw.line((186, 70, 179, 54), fill=INK, width=4)


def soft_goods(draw, scene):
    if scene == "handkerchief":
        draw.polygon([(62, 48), (179, 59), (193, 133), (50, 129)], fill="#F4EADB", outline=INK, width=4)
        draw.line((69, 59, 170, 69, 180, 121, 63, 118, 69, 59), fill=BLUE, width=3)
        draw.line((118, 63, 126, 121), fill="#C9AF93", width=3)
    elif scene == "paper-towel":
        draw.rounded_rectangle((62, 34, 162, 133), radius=21, fill="#E7EDF3", outline=INK, width=4)
        draw.ellipse((63, 22, 162, 64), fill="#F7FBFC", outline=INK, width=4)
        draw.ellipse((96, 31, 129, 53), fill="#A98355", outline=INK, width=2)
        draw.polygon([(145, 81), (192, 91), (191, 146), (145, 133)], fill="white", outline=BLUE, width=3)
        for y in (101, 120, 136):
            for x in (155, 168, 180):
                draw.ellipse((x, y, x + 4, y + 4), fill="#ABBFD1")
    elif scene == "tissue-box":
        draw.rounded_rectangle((49, 93, 209, 143), radius=9, fill=BLUE, outline=INK, width=4)
        draw.ellipse((86, 99, 172, 116), fill=INK)
        draw.polygon([(99, 107), (91, 59), (115, 75), (149, 52), (163, 108)], fill="white", outline=INK, width=3)
    else:
        draw.rounded_rectangle((46, 43, 208, 134), radius=19, fill="#E4EBF5", outline=INK, width=4)
        draw.rounded_rectangle((57, 54, 196, 122), radius=15, outline=BLUE, width=3)
        draw.arc((85, 65, 163, 111), 10, 171, fill="#AABED9", width=3)


def botany(draw, scene):
    if scene == "tree-branch":
        draw.line((48, 142, 111, 96, 180, 65, 219, 57), fill="#93613F", width=13, joint="curve")
        draw.line((114, 97, 114, 66, 96, 44), fill="#93613F", width=9)
        draw.line((170, 70, 171, 40, 193, 20), fill="#93613F", width=7, joint="curve")
        for x, y in ((76, 31), (201, 42), (175, 17), (149, 43)):
            draw.ellipse((x, y, x + 25, y + 15), fill=GREEN, outline=INK, width=2)
    elif scene == "single-leaf":
        draw.polygon([(46, 120), (61, 76), (111, 43), (199, 28), (178, 83), (137, 117), (78, 128)],
                     fill=GREEN, outline=INK, width=4)
        draw.line((39, 144, 85, 112, 176, 51), fill="#4C7851", width=5)
        draw.line((107, 96, 102, 65), fill="#4C7851", width=3)
        draw.line((131, 79, 169, 81), fill="#4C7851", width=3)
    else:
        draw.ellipse((58, 104, 202, 147), fill="#D2B189")
        draw.ellipse((73, 44, 185, 117), fill="#9C5E37", outline=INK, width=4)
        draw.arc((91, 55, 166, 108), 18, 261, fill="#DEB080", width=5)


def handheld(draw, scene):
    if scene == "smart-phone":
        draw.rounded_rectangle((88, 22, 167, 151), radius=13, fill=INK)
        draw.rounded_rectangle((94, 31, 161, 142), radius=8, fill="#A9DDF0")
        draw.ellipse((120, 29, 131, 34), fill=INK)
        for x in (104, 126):
            for y in (51, 76, 103):
                draw.rounded_rectangle((x, y, x + 15, y + 14), radius=3, fill=BLUE)
    else:
        draw.rounded_rectangle((46, 36, 211, 140), radius=10, fill=INK)
        draw.rounded_rectangle((54, 43, 203, 132), radius=5, fill="#A9DDF0")
        for x in (70, 104, 137, 170):
            for y in (59, 88):
                draw.rounded_rectangle((x, y, x + 21, y + 19), radius=4, fill=BLUE)


SCENES = {
    **CURRICULUM_SCENES,
    **dict.fromkeys(("cappuccino", "espresso", "caffe-latte"), coffee),
    **dict.fromkeys(("courtyard", "atrium", "alley"), buildings),
    **dict.fromkeys(("coastline", "bay", "strait", "iceberg"), waters),
    **dict.fromkeys(("cage", "tube", "lotus", "hailstorm", "snowdrift"), simple_objects),
    **dict.fromkeys(("covered-surface", "filled-container", "surrounded-object"), surface),
    **dict.fromkeys(("glacier-ribbon", "cargo-van"), scenery),
    **dict.fromkeys(("wardrobe", "locker", "cupboard"), storage),
    **dict.fromkeys(("goal-crossbar", "goal-post", "goalkeeper", "penalty-area", "tennis-court"), pitch),
    **dict.fromkeys(("globe-model", "bird-nest", "beehive", "hot-pot", "cheesecake", "tofu",
                     "pajamas", "sculpture"), teaching_object),
    **dict.fromkeys(("window-curtain", "window-blind", "window-shutter"), window_covering),
    **dict.fromkeys(("swing", "slide", "seesaw"), playground),
    **dict.fromkeys(("handkerchief", "paper-towel", "tissue-box", "pillow"), soft_goods),
    **dict.fromkeys(("tree-branch", "single-leaf", "plant-seed"), botany),
    **dict.fromkeys(("touch-tablet", "smart-phone"), handheld),
}


def curated_icon(scene):
    image = Image.new("RGBA", (256, 180))
    SCENES[scene](ImageDraw.Draw(image), scene)
    return image.crop(image.getbbox())
