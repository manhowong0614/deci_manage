"""Unlabelled visual minimal pairs for textbook words and their picture foils."""

from math import atan2, cos, pi, sin

INK, BLUE, GREEN, RED = "#20364D", "#4D87C6", "#72AC7D", "#C95255"
PAPER, SKIN, METAL, WOOD = "#EDF3F8", "#F1BE8D", "#BACAD5", "#A56F48"


def arrow(d, start, end, color=RED):
    x, y = end
    theta = atan2(y - start[1], x - start[0])
    d.line([start, end], fill=color, width=7)
    d.polygon([end, *[(x - 16*cos(theta + a), y - 16*sin(theta + a)) for a in (-pi/5, pi/5)]], fill=color)


def steps(d, scene):
    d.rectangle((12, 17, 244, 159), fill=PAPER)
    tread = [(25, 128), (80, 128), (80, 109), (104, 109), (104, 90), (128, 90),
             (128, 71), (152, 71), (152, 52), (230, 52)]
    d.line(tread, fill=INK, width=5, joint="curve")
    if scene == "downstairs-direction":
        arrow(d, (181, 28), (85, 104))
    elif scene == "upstairs-direction":
        arrow(d, (81, 106), (177, 28), BLUE)
    else:
        arrow(d, (90, 140), (181, 140), GREEN)


def human(d, x, y, shirt=BLUE, scale=1):
    def box(a, b, c, e):
        return (x+a*scale, y+b*scale, x+c*scale, y+e*scale)
    d.ellipse(box(-13, -24, 13, 3), fill=SKIN, outline=INK, width=2)
    d.rounded_rectangle(box(-18, 5, 18, 42), radius=6, fill=shirt, outline=INK, width=2)
    d.line([(x-9*scale, y+41*scale), (x-11*scale, y+64*scale)], fill=INK, width=4)
    d.line([(x+9*scale, y+41*scale), (x+11*scale, y+64*scale)], fill=INK, width=4)


def workplace(d, scene):
    d.rounded_rectangle((14, 16, 243, 162), radius=11, fill=PAPER)
    if scene == "class-teacher":
        d.rectangle((106, 28, 221, 103), fill="#5C897A", outline=INK, width=4)
        d.polygon([(130, 81), (157, 43), (189, 81)], outline="white", width=3)
        human(d, 73, 72, GREEN)
        d.line((84, 88, 126, 70, 153, 62), fill=WOOD, width=5)
        for x in (150, 190):
            human(d, x, 120, BLUE, .58)
            d.rectangle((x-16, 141, x+16, 146), fill=WOOD)
    elif scene == "still-photographer":
        human(d, 69, 69, GREEN)
        d.line((76, 85, 103, 78, 119, 63), fill=WOOD, width=6)
        d.rounded_rectangle((99, 47, 145, 74), radius=4, fill=INK)
        d.ellipse((125, 50, 146, 70), fill=METAL, outline=INK)
        d.line((150, 57, 164, 50), fill=BLUE, width=2)
        d.line((150, 63, 166, 68), fill=BLUE, width=2)
        human(d, 191, 73, RED, .82)
    else:
        human(d, 71, 70, "#FFFFFF")
        d.rectangle((127, 60, 190, 124), fill="#B7E4EB", outline=INK, width=3)
        tooth = [(143, 77), (152, 72), (160, 78), (169, 72), (177, 80),
                 (173, 100), (168, 114), (161, 99), (154, 113), (149, 100)]
        d.polygon(tooth, fill="white", outline=INK)
        d.line((91, 89, 132, 95, 154, 86), fill=METAL, width=5)


def tobacco(d, scene):
    d.rounded_rectangle((15, 23, 242, 152), radius=10, fill=PAPER)
    if scene == "smoking-pipe":
        d.arc((69, 39, 232, 110), 20, 172, fill=INK, width=14)
        d.rounded_rectangle((38, 64, 113, 126), radius=19, fill=WOOD, outline=INK, width=4)
        d.ellipse((39, 61, 112, 86), fill=INK)
    elif scene == "single-cigar":
        d.rounded_rectangle((39, 65, 219, 111), radius=22, fill=WOOD, outline=INK, width=4)
        d.rectangle((151, 67, 174, 109), fill="#D3AD5B")
    else:
        d.rounded_rectangle((32, 74, 224, 103), radius=5, fill="#FFFCF1", outline=INK, width=3)
        d.rectangle((164, 77, 220, 100), fill="#DDAD70")
        d.arc((28, 74, 44, 103), 90, 270, fill=WOOD, width=4)


def kitchen_step(d, scene):
    d.rounded_rectangle((19, 20, 239, 158), radius=10, fill=PAPER)
    if scene == "one-ingredient":
        d.ellipse((28, 45, 106, 127), outline=RED, width=3)
        d.polygon([(52, 87), (77, 63), (87, 72), (66, 106)], fill="#E09043", outline=INK)
        d.line((79, 63, 79, 52, 92, 48), fill=GREEN, width=5)
        d.arc((126, 74, 214, 135), 0, 180, fill=INK, width=5)
        arrow(d, (106, 83), (141, 83), GREEN)
    elif scene == "mixing-bowl":
        d.pieslice((64, 48, 191, 142), 0, 180, fill="#A6CBDF", outline=INK, width=4)
        d.ellipse((68, 70, 189, 98), fill="#9BAB65", outline=INK, width=4)
        for x, y in ((93, 84), (130, 82), (158, 88)):
            d.ellipse((x-7, y-4, x+7, y+4), fill="#F29152")
        d.line((119, 87, 185, 43), fill=WOOD, width=8)
    else:
        d.ellipse((46, 51, 211, 144), fill="white", outline=INK, width=3)
        d.ellipse((84, 70, 160, 118), fill=GREEN)
        d.polygon([(101, 105), (137, 74), (163, 104)], fill="#E39151")
        d.line((53, 56, 51, 137), fill=INK, width=3)


def boat(d, scene):
    d.rounded_rectangle((13, 25, 244, 156), radius=10, fill="#B5E2F6")
    if scene == "canal-barge":
        d.polygon([(27, 100), (228, 100), (209, 128), (43, 128)], fill=WOOD, outline=INK, width=4)
        for x in (56, 91, 126, 161):
            d.rectangle((x, 71, x+32, 99), fill=METAL, outline=INK, width=3)
        d.rectangle((197, 74, 220, 99), fill="#E9F2F6", outline=INK, width=3)
    elif scene == "small-speedboat":
        d.polygon([(38, 107), (225, 89), (184, 124), (71, 128)], fill="white", outline=INK, width=4)
        d.polygon([(105, 101), (127, 77), (145, 80), (158, 97)], fill=METAL, outline=INK, width=2)
        d.line((33, 112, 17, 119), fill="white", width=7)
        d.line((52, 130, 23, 134), fill="white", width=5)
    else:
        d.polygon([(29, 92), (98, 106), (162, 107), (225, 91), (199, 121), (62, 124)], fill=RED, outline=INK, width=4)
        human(d, 124, 81, GREEN, .45)
        d.line((95, 75, 164, 123), fill=WOOD, width=5)
        d.ellipse((151, 113, 173, 129), fill=WOOD)
    d.line((22, 140, 79, 140), fill=BLUE, width=4)
    d.line((128, 144, 231, 142), fill=BLUE, width=4)


def body_point(d, scene):
    d.rounded_rectangle((22, 16, 234, 163), radius=9, fill=PAPER)
    if scene == "upper-forehead":
        d.ellipse((91, 31, 162, 139), fill=SKIN, outline=INK, width=4)
        d.pieslice((89, 30, 162, 92), 180, 355, fill=INK)
        d.ellipse((109, 80, 117, 88), fill=INK)
        d.ellipse((136, 80, 144, 88), fill=INK)
        tip = (121, 67)
    else:
        d.polygon([(93, 35), (144, 35), (145, 104), (187, 116), (207, 135),
                   (192, 146), (96, 146), (85, 132), (94, 107)], fill=SKIN, outline=INK, width=4)
        tip = (109, 104) if scene == "ankle-joint" else (92, 134)
    d.ellipse((tip[0]-10, tip[1]-10, tip[0]+10, tip[1]+10), outline=RED, width=4)
    arrow(d, (34, tip[1]-22), (tip[0]-13, tip[1]-3))


def residence(d, scene):
    d.polygon([(16, 142), (16, 23), (239, 23), (239, 142), (192, 160), (56, 160)], fill=PAPER, outline=INK, width=2)
    if scene == "student-dormitory":
        for x in (32, 126):
            d.rectangle((x, 44, x + 70, 47), fill=INK)
            d.rectangle((x, 83, x + 70, 86), fill=INK)
            for y in (50, 89):
                d.rounded_rectangle((x, y, x+68, y+18), radius=4, fill=BLUE)
                d.ellipse((x+6, y+3, x+23, y+12), fill="white")
            for line_x in (x, x+68):
                d.line((line_x, 45, line_x, 122), fill=INK, width=4)
            d.rounded_rectangle((x+24, 120, x+50, 143), radius=5, fill=GREEN, outline=INK)
    elif scene == "hotel-guest-room":
        d.rounded_rectangle((75, 42, 186, 130), radius=8, fill=WOOD, outline=INK, width=3)
        d.rounded_rectangle((79, 57, 181, 130), radius=7, fill=BLUE)
        for x in (86, 135):
            d.rounded_rectangle((x, 65, x+34, 84), radius=5, fill="white")
        d.rounded_rectangle((37, 107, 64, 140), radius=3, fill=METAL, outline=INK, width=2)
    else:
        for x in (36, 141):
            d.rounded_rectangle((x, 88, x+83, 111), radius=6, fill="white", outline=INK)
            d.line((x, 112, x, 130), fill=INK, width=3)
        d.rectangle((110, 43, 145, 78), fill="white", outline=INK, width=2)
        d.rectangle((124, 48, 131, 72), fill=RED)
        d.rectangle((115, 57, 140, 64), fill=RED)


def directions(d, scene):
    d.rounded_rectangle((15, 18, 239, 155), radius=9, fill=PAPER)
    if scene == "road-signpost":
        d.line((124, 139, 124, 36), fill=WOOD, width=9)
        d.polygon([(67, 43), (163, 43), (186, 56), (163, 69), (67, 69)], fill=GREEN, outline=INK)
        d.polygon([(155, 78), (72, 78), (51, 91), (72, 104), (155, 104)], fill=BLUE, outline=INK)
    elif scene == "road-signal":
        d.line((125, 141, 125, 35), fill=INK, width=10)
        d.rounded_rectangle((100, 33, 151, 113), radius=8, fill=INK)
        for y, color in ((47, RED), (71, "#E6B249"), (94, GREEN)):
            d.ellipse((116, y-7, 134, y+8), fill=color)
    else:
        d.line((126, 143, 126, 44), fill=WOOD, width=8)
        d.ellipse((88, 33, 164, 108), fill=RED, outline=INK, width=4)
        d.ellipse((98, 43, 154, 98), fill="white")
        d.rounded_rectangle((108, 63, 143, 76), radius=2, fill=RED)


def position(d, scene):
    d.rounded_rectangle((19, 19, 238, 160), radius=9, fill=PAPER)
    d.line((32, 91, 222, 91), fill=METAL, width=3)
    human(d, 122, 100, BLUE, .7)
    arrow(d, (174, 141), (223, 141), INK)
    x, y = {
        "side-by-side": (122, 56),
        "farther-forward": (184, 105),
        "farther-back": (62, 105),
    }[scene]
    human(d, x, y, RED, .7)


def teamwork(d, scene):
    d.rounded_rectangle((16, 13, 239, 166), radius=9, fill=PAPER)
    if scene == "lift-together":
        for x, color in ((68, BLUE), (184, RED)):
            human(d, x, 82, color)
        d.rectangle((94, 69, 159, 126), fill=WOOD, outline=INK, width=4)
        d.line((84, 102, 100, 93), fill=SKIN, width=7)
        d.line((171, 102, 153, 93), fill=SKIN, width=7)
    elif scene == "race-against":
        d.line((31, 145, 225, 145), fill=BLUE, width=4)
        d.line((32, 92, 224, 92), fill=METAL, width=4)
        for x, y, color in ((92, 50, BLUE), (130, 106, RED)):
            human(d, x, y, color, .57)
            arrow(d, (x+13, y+10), (x+48, y+10), color)
        for i in range(6):
            d.rectangle((215, 41+i*17, 228, 57+i*17), fill=INK if i % 2 else "white")
    else:
        human(d, 147, 76, GREEN)
        d.rectangle((54, 104, 127, 146), fill=WOOD, outline=INK, width=4)
        d.line((112, 100, 138, 96), fill=SKIN, width=7)


def scope_map(d, scene):
    d.rounded_rectangle((17, 16, 239, 163), radius=10, fill=PAPER)
    world = [
        [(53, 68), (76, 47), (111, 54), (102, 74), (86, 82), (91, 109), (74, 102), (71, 83)],
        [(82, 99), (108, 107), (119, 121), (96, 145), (92, 124)],
        [(120, 66), (143, 50), (178, 53), (203, 62), (213, 73), (190, 88),
         (171, 81), (159, 104), (148, 119), (139, 110), (136, 84)],
        [(181, 124), (199, 111), (218, 122), (213, 140), (185, 140)],
    ]
    d.rounded_rectangle((30, 36, 227, 151), radius=20, fill="#B8E2F4")
    for points in world:
        d.polygon(points, fill=GREEN, outline=INK, width=1)
    centers = [(72, 65), (108, 116), (151, 66), (196, 70), (191, 126)]
    if scene == "worldwide-extent":
        for x, y in centers:
            d.ellipse((x-8, y-8, x+8, y+8), outline=RED, width=4)
    elif scene == "regional-extent":
        d.rectangle((119, 46, 174, 121), outline=RED, width=5)
    else:
        x, y = centers[0]
        d.ellipse((x-6, y-6, x+6, y+6), fill=RED)
        d.line((45, 33, x-8, y-7), fill=RED, width=3)


def storms(d, scene):
    d.rounded_rectangle((16, 15, 241, 163), radius=11, fill="#C6D8E4")
    d.rectangle((17, 128, 240, 161), fill=GREEN)
    if scene == "ground-reaching-funnel":
        for x in (47, 83, 120, 171):
            d.ellipse((x-25, 27, x+32, 62), fill=INK)
        d.polygon([(64, 56), (173, 54), (159, 69), (133, 79), (142, 91), (126, 102),
                   (138, 116), (135, 131), (118, 129), (123, 116), (113, 100), (115, 85),
                   (105, 76), (80, 72)], fill="#607F97", outline=INK, width=3)
        d.line((91, 134, 113, 130), fill=WOOD, width=4)
    elif scene == "cyclone-from-above":
        d.rectangle((17, 16, 240, 162), fill="#70B4D7")
        for offset in range(3):
            cells = []
            for i in range(71):
                angle = i / 10 + offset * 2*pi/3
                r = 72 - .85*i
                cells.append((130 + r * cos(angle), 88 + r * sin(angle)))
            d.line(cells, fill="white", width=9)
        d.ellipse((124, 82, 136, 94), fill="#33759A")
    else:
        for x in (48, 83, 120, 158, 194):
            d.ellipse((x-19, 31, x+28, 66), fill=INK)
        for x in (55, 75, 152, 177, 193):
            d.line((x, 79, x-13, 120), fill=BLUE, width=5)
        d.polygon([(110, 58), (143, 58), (130, 79), (145, 79),
                   (107, 126), (117, 93), (102, 93)], fill="#F2CE64", outline=INK, width=2)


def technology(d, scene):
    d.rounded_rectangle((19, 16, 241, 164), radius=11, fill=PAPER)
    if scene == "linear-cell":
        d.rounded_rectangle((44, 63, 199, 113), radius=14, fill=GREEN, outline=INK, width=4)
        d.rectangle((196, 74, 208, 102), fill=METAL, outline=INK)
        d.line((69, 87, 89, 87), fill=INK, width=4)
        d.line((155, 87, 177, 87), fill=INK, width=4)
        d.line((166, 76, 166, 97), fill=INK, width=4)
    elif scene == "powered-generator":
        d.rounded_rectangle((46, 46, 210, 140), radius=12, fill=METAL, outline=INK, width=6)
        d.rectangle((60, 76, 180, 121), fill=BLUE, outline=INK, width=3)
        d.arc((79, 29, 169, 76), 180, 360, fill=INK, width=9)
        for x in (112, 127, 145):
            d.line((x, 81, x, 112), fill=INK, width=3)
        d.ellipse((184, 94, 198, 109), fill="white", outline=INK, width=3)
    else:
        d.line((31, 135, 224, 135), fill=GREEN, width=5)
        d.polygon([(73, 69), (208, 69), (191, 116), (53, 116)], fill=BLUE, outline=INK, width=4)
        for x in (104, 138, 171):
            d.line((x, 69, x-15, 116), fill="#B1D7EE", width=3)
        d.line((64, 93, 198, 93), fill="#B1D7EE", width=3)
        d.line((140, 115, 140, 134), fill=INK, width=6)
        d.ellipse((39, 29, 79, 65), fill="#E6B249")


def meetings(d, scene):
    d.rounded_rectangle((17, 17, 241, 164), radius=11, fill=PAPER)
    if scene == "conference-roundtable":
        for x in (65, 126, 186):
            human(d, x, 60, BLUE, .65)
        d.ellipse((36, 83, 215, 149), fill=WOOD, outline=INK, width=3)
        for x in (63, 119, 174):
            d.rounded_rectangle((x, 106, x+21, 119), radius=2, fill="white", outline=INK)
        human(d, 105, 119, GREEN, .61)
        human(d, 161, 119, RED, .61)
    elif scene == "speaker-with-slides":
        d.rounded_rectangle((89, 30, 224, 103), radius=6, fill="white", outline=INK, width=3)
        for i, h in enumerate((18, 42, 31)):
            d.rectangle((114+i*28, 86-h, 131+i*28, 86), fill=BLUE)
        human(d, 60, 78, GREEN, .83)
        d.line((73, 95, 124, 66), fill=WOOD, width=5)
        for x in (143, 182, 217):
            human(d, x, 121, BLUE, .55)
    else:
        d.rounded_rectangle((27, 29, 145, 128), radius=6, fill="white", outline=INK, width=3)
        d.rectangle((30, 32, 142, 55), fill=RED)
        for x in (51, 72, 93, 114):
            for y in (70, 87, 105):
                d.rectangle((x, y, x+8, y+6), fill=METAL)
        d.ellipse((86, 79, 108, 100), outline=RED, width=3)
        d.ellipse((165, 67, 219, 122), fill="white", outline=BLUE, width=3)
        d.line((193, 81, 193, 94, 205, 97), fill=INK, width=4)
        d.line((109, 89, 165, 93), fill=BLUE, width=3)


def electronics(d, scene):
    d.rounded_rectangle((18, 18, 240, 164), radius=10, fill=PAPER)
    if scene == "electronic-component":
        d.rounded_rectangle((152, 50, 224, 135), radius=9, fill=GREEN, outline=INK, width=3)
        d.rectangle((168, 67, 202, 104), outline="white", width=3)
        d.rectangle((44, 54, 94, 106), fill=INK)
        for p in (53, 65, 77, 89):
            d.line((p, 48, p, 60), fill=METAL, width=5)
            d.line((p, 105, p, 114), fill=METAL, width=5)
        arrow(d, (108, 83), (157, 83))
    elif scene == "electronics-kit":
        d.rounded_rectangle((36, 33, 222, 146), radius=8, fill=WOOD, outline=INK, width=3)
        for x in (47, 104, 161):
            d.rectangle((x, 46, x+49, 131), fill="white", outline=INK, width=2)
        d.rectangle((61, 77, 82, 100), fill=INK)
        d.arc((117, 60, 140, 114), 42, 320, fill=BLUE, width=6)
        d.rounded_rectangle((174, 69, 197, 113), radius=4, fill=GREEN, outline=INK)
    else:
        d.rounded_rectangle((55, 44, 198, 142), radius=9, fill=GREEN, outline=INK, width=4)
        d.line((76, 67, 98, 67, 98, 111, 170, 111), fill="#EDD185", width=4)
        for x, y in ((89, 55), (136, 69), (109, 103)):
            d.rectangle((x, y, x+24, y+25), fill=INK)
        for x, y in ((70, 56), (183, 56), (71, 128), (181, 124)):
            d.ellipse((x-4, y-4, x+4, y+4), fill="white")


CURRICULUM_SCENES = {
    **dict.fromkeys(("downstairs-direction", "upstairs-direction", "same-floor-direction"), steps),
    **dict.fromkeys(("class-teacher", "still-photographer", "clinic-dentist"), workplace),
    **dict.fromkeys(("single-cigarette", "single-cigar", "smoking-pipe"), tobacco),
    **dict.fromkeys(("one-ingredient", "mixing-bowl", "plated-serving"), kitchen_step),
    **dict.fromkeys(("canal-barge", "small-speedboat", "river-canoe"), boat),
    **dict.fromkeys(("upper-forehead", "ankle-joint", "heel-point"), body_point),
    **dict.fromkeys(("student-dormitory", "hotel-guest-room", "hospital-ward"), residence),
    **dict.fromkeys(("road-signpost", "road-signal", "regulatory-sign"), directions),
    **dict.fromkeys(("side-by-side", "farther-forward", "farther-back"), position),
    **dict.fromkeys(("lift-together", "race-against", "working-alone"), teamwork),
    **dict.fromkeys(("worldwide-extent", "regional-extent", "local-extent"), scope_map),
    **dict.fromkeys(("ground-reaching-funnel", "cyclone-from-above", "storm-with-lightning"), storms),
    **dict.fromkeys(("linear-cell", "powered-generator", "photovoltaic-panel"), technology),
    **dict.fromkeys(("conference-roundtable", "speaker-with-slides", "scheduled-appointment"), meetings),
    **dict.fromkeys(("electronic-component", "electronics-kit", "assembled-circuit"), electronics),
}
