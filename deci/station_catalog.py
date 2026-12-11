"""Authored Linden Station stories and structured, validated task prototypes."""

from itertools import permutations

from .store import digest

VERSION = "lili-2.2.1"
STORIES = {
    "C01": dict(title="点亮树屋", steps=["爬上低平台", "走过树枝", "挂起第一盏灯"], artifact="树屋首灯", skill="climb"),
    "C02": dict(
        title="做一只风铃",
        steps=["找对材料", "装好木片与铃铛", "把风铃挂到合适的位置"],
        artifact="屋檐风铃",
        skill="assemble",
    ),
    "C03": dict(
        title="帮小鸟找回家",
        steps=["认出小鸟的物品", "找到路线与路标", "确认小鸟的家"],
        artifact="窗边鸟巢牌",
        skill="navigate",
    ),
}
STORY_ORDER = tuple(STORIES)
TYPE_GATE = {"route": "C01", "build": "C02", "investigate": "C03"}
TYPE_NAMES = {"route": "合作出行", "build": "修造布置", "investigate": "线索调查"}
SKILLS = dict(climb="攀高", assemble="组装", navigate="辨路")
PROJECTS = {
    "platform": dict(
        title="林间观察台",
        stages=["搭起防雨架", "调查观鸟点"],
        types=["build", "investigate"],
        facility="切换地面与高处视角",
    ),
    "shelter": dict(
        title="树屋避雨角", stages=["送来干燥材料", "组装置物架"], types=["route", "build"], facility="在遮雨处临时放篮"
    ),
}
SOUVENIRS = {"route": ["栗子篮", "远行木牌"], "build": ["小木锤", "彩色挂扣"], "investigate": ["线索夹", "小望远镜"]}
# A reviewed entry must match both the headword and one confirmed use of that sense.
MAPPINGS = {
    "across": ("穿过", "横过", "在对面", "在…对面", "从一边到另一边"),
    "under": ("在……下面", "在…下面", "在……下", "在…下", "在下面", "在下方", "在……下方", "在…下方"),
    "beside": ("在旁边", "在……旁边", "在…旁边", "在…旁", "在……旁", "在……旁边"),
    "behind": ("在后面", "在……后面", "在…后面", "在……之后", "在…之后", "在后方"),
    "avoid": ("避免", "避开", "躲避", "防止", "避免；避开"),
    "stripe": ("条纹", "条带", "斑纹"),
}
SCENES = {
    ("C01", 0): ("under", "Take the path under the roof to the low platform.", ["檐下小路", "露天坡道"]),
    ("C01", 1): ("across", "Move to the platform across the branch.", ["枝桥对面的平台", "小得脚边的平台"]),
    ("C01", 2): ("across", "Hang the lantern on the hook across the gap.", ["缺口对岸的挂钩", "脚边的挂钩"]),
    ("C02", 0): ("beside", "Bring the piece of wood beside the bell.", ["铃铛边的木片", "箱子后面的木片"]),
    ("C02", 1): ("under", "Put the bell under the shelf.", ["架子下面", "架子上面"]),
    ("C02", 2): ("beside", "Choose the hook beside the window.", ["窗户旁的钩子", "台阶脚边的钩子"]),
    ("C03", 0): ("stripe", "Find the cloth with a stripe.", ["有条纹的布", "纯色的布"]),
    ("C03", 1): ("behind", "Take the path behind the bench.", ["长椅背后的小路", "长椅正对的小路"]),
    ("C03", 2): ("across", "Find the nest across the stream.", ["溪流另一边的鸟巢", "溪流这边的鸟巢"]),
}
TRIAL = dict(
    title="帮小得送盏灯",
    prompt="Take the path under the roof.",
    choices=[dict(id="roof", label="檐下小路"), dict(id="open", label="露天小路")],
)


def route(variant, family, term, title, instructions, paths, *, blocked=(), avoid=(), need=()):
    # Nodes are numbered for stable connectivity even when the artwork is renamed.
    edges = []
    for i, (label, tags, skill, split) in enumerate(paths):
        if split:
            edges.extend(
                [
                    dict(id=f"{i}a", start=0, end=i + 2, label=label, tags=tags, skill=skill),
                    dict(id=f"{i}b", start=i + 2, end=1, label="继续到终点", tags=[], skill=None),
                ]
            )
        else:
            edges.append(dict(id=str(i), start=0, end=1, label=label, tags=tags, skill=skill))
    return dict(
        id=f"route-{family}-{variant}",
        type="route",
        family=family,
        term=term,
        title=title,
        instruction=instructions,
        world=dict(edges=edges, start=0, end=1),
        rules=dict(blocked=list(blocked), avoid=list(avoid), need=list(need)),
        skills=sorted({e["skill"] for e in edges if e["skill"]}),
        facility="shelter",
    )


def build(variant, family, term, title, instruction, slots, *, tag, adjacent=True, blocked=()):
    # Two labelled parts, at most one part per slot; displayed adjacency matches the actual geometry.
    return dict(
        id=f"build-{family}-{variant}",
        type="build",
        family=family,
        term=term,
        title=title,
        instruction=instruction,
        world=dict(
            parts=[dict(id="main", label="铃铛"), dict(id="tag", label="木片")],
            slots=[dict(id=str(i), label=label, tags=list(tags)) for i, (label, tags) in enumerate(slots)],
            links=[[str(i), str(i + 1)] for i in range(len(slots) - 1)],
        ),
        rules=dict(blocked=list(blocked), tag=tag, adjacent=adjacent),
        skills=["assemble"],
        facility=None,
    )


def inquire(variant, family, term, title, instruction, candidates, required, *, skill=None):
    features = sorted(set().union(*(set(c[1]) for c in candidates)))
    return dict(
        id=f"investigate-{family}-{variant}",
        type="investigate",
        family=family,
        term=term,
        title=title,
        instruction=instruction,
        world=dict(
            targets=[dict(id=str(i), label=label, traits=list(traits)) for i, (label, traits) in enumerate(candidates)],
            clues=[
                dict(id=f"clue-{i}", label=f"观察卡 {i + 1}", trait=feat, skill=skill if feat == required[-1] else None)
                for i, feat in enumerate(features)
            ],
        ),
        rules=dict(required=list(required)),
        skills=[skill] if skill else [],
        facility="platform",
    )


DRY_PATHS = [
    ("干燥石阶", ["dry", "steps"], None, False),
    ("高处枝路", ["dry", "high"], "climb", True),
    ("吊桥", ["dry", "rope"], None, False),
    ("浅水道", ["wet"], None, False),
]
ROOF_PATHS = [
    ("屋檐下的木路", ["roof", "wood"], None, True),
    ("檐下踏板位", ["roof", "stone"], "assemble", False),
    ("露天路", ["open"], None, False),
]
BANK_PATHS = [
    ("跨溪的石桥", ["across", "stone"], None, True),
    ("跨溪的高枝", ["across", "high"], "climb", True),
    ("跨溪的标记小径", ["across", "marked"], "navigate", True),
    ("同岸的小道", ["same"], None, False),
]
SLOTS = [
    ("屋檐下 A", ["roof"]),
    ("屋檐下 B", ["roof", "window"]),
    ("窗边露天 C", ["window"]),
    ("屋檐下 D", ["roof", "window"]),
]
PROTOTYPES = (
    route(0, "dry", "avoid", "送来干燥材料", "Avoid the rope bridge and the water.", DRY_PATHS, avoid=["rope", "wet"]),
    route(
        1,
        "dry",
        "avoid",
        "石阶封闭后的送货",
        "Avoid the rope bridge, the water and the stone steps.",
        DRY_PATHS,
        avoid=["rope", "wet", "steps"],
    ),
    route(0, "roof", "under", "沿屋檐送信", "Take a path under the roof.", ROOF_PATHS, need=["roof"]),
    route(
        1,
        "roof",
        "under",
        "屋檐下绕开木路",
        "Take a path under the roof. The wooden path is closed.",
        ROOF_PATHS,
        blocked=["0a", "0b"],
        need=["roof"],
    ),
    route(0, "bank", "across", "把篮子送到对岸", "Take the basket across the stream.", BANK_PATHS, need=["across"]),
    route(
        1,
        "bank",
        "across",
        "石桥停用时过溪",
        "Take the basket across the stream. Do not use the stone bridge.",
        BANK_PATHS,
        avoid=["stone"],
        need=["across"],
    ),
    build(
        0, "roof", "under", "把风铃挂到檐下", "Hang the bell under the roof. Put the tag beside it.", SLOTS, tag="roof"
    ),
    build(
        1,
        "roof",
        "under",
        "避开原挂位",
        "Hang the bell under the roof. Put the tag beside it. A is occupied.",
        SLOTS,
        tag="roof",
        blocked=["0"],
    ),
    build(
        0,
        "next",
        "beside",
        "给窗边风铃贴名牌",
        "Hang the bell by the window. Put the tag beside it.",
        SLOTS,
        tag="window",
    ),
    build(
        1,
        "next",
        "beside",
        "换到另一处窗边",
        "Hang the bell by the window. Put the tag beside it. B is occupied.",
        SLOTS,
        tag="window",
        blocked=["1"],
    ),
    build(
        0,
        "separate",
        "under",
        "分开放的铃铛和木片",
        "Put the bell under the roof. Leave a gap before the tag.",
        SLOTS,
        tag="roof",
        adjacent=False,
    ),
    build(
        1,
        "separate",
        "under",
        "避开檐下 B",
        "Put the bell under the roof. Leave a gap before the tag. B is occupied.",
        SLOTS,
        tag="roof",
        adjacent=False,
        blocked=["1"],
    ),
    inquire(
        0,
        "bench",
        "behind",
        "找回蓝围巾",
        "Look behind the bench. It has white stripes.",
        [
            ("长椅背后的白条围巾", ["长椅背后", "白条"]),
            ("长椅前的白条围巾", ["长椅前", "白条"]),
            ("长椅背后的纯色围巾", ["长椅背后", "纯色"]),
        ],
        ["长椅背后", "白条"],
        skill="climb",
    ),
    inquire(
        1,
        "bench",
        "behind",
        "换一条要找的围巾",
        "Look behind the bench. It has no stripes.",
        [
            ("长椅背后的白条围巾", ["长椅背后", "白条"]),
            ("长椅前的白条围巾", ["长椅前", "白条"]),
            ("长椅背后的纯色围巾", ["长椅背后", "纯色"]),
        ],
        ["长椅背后", "纯色"],
        skill="climb",
    ),
    inquire(
        0,
        "mark",
        "stripe",
        "有条纹的木牌",
        "Find the board with a stripe and a bird mark.",
        [("条纹鸟牌", ["条纹", "鸟形"]), ("条纹叶牌", ["条纹", "叶形"]), ("纯色鸟牌", ["纯色", "鸟形"])],
        ["条纹", "鸟形"],
    ),
    inquire(
        1,
        "mark",
        "stripe",
        "辨认另一枚图案",
        "Find the board with a stripe and a leaf mark.",
        [("条纹鸟牌", ["条纹", "鸟形"]), ("条纹叶牌", ["条纹", "叶形"]), ("纯色鸟牌", ["纯色", "鸟形"])],
        ["条纹", "叶形"],
    ),
    inquire(
        0,
        "nest",
        "beside",
        "树旁的鸟巢",
        "Find the nest beside the pine tree. It has green thread.",
        [
            ("松树旁的绿线巢", ["松树旁", "绿线"]),
            ("松树旁的蓝线巢", ["松树旁", "蓝线"]),
            ("岩石旁的绿线巢", ["岩石旁", "绿线"]),
        ],
        ["松树旁", "绿线"],
        skill="navigate",
    ),
    inquire(
        1,
        "nest",
        "beside",
        "更换巢的线索",
        "Find the nest beside the pine tree. It has blue thread.",
        [
            ("松树旁的绿线巢", ["松树旁", "绿线"]),
            ("松树旁的蓝线巢", ["松树旁", "蓝线"]),
            ("岩石旁的绿线巢", ["岩石旁", "绿线"]),
        ],
        ["松树旁", "蓝线"],
        skill="navigate",
    ),
)


def evaluate(task, answer, learned, inspected=()):
    world, key = task["world"], task["rules"]
    if task["type"] == "route":
        edges = {edge["id"]: edge for edge in world["edges"]}
        path = answer.get("ids", [])
        if not path or len(set(path)) != len(path) or not set(path) <= edges.keys():
            return "incomplete", []
        at, tags, used = world["start"], set(), set()
        for id in path:
            edge = edges[id]
            if edge["start"] != at:
                return "disconnected", []
            if id in key["blocked"]:
                return "blocked", []
            skill = edge["skill"]
            if skill and (skill not in learned or answer.get("skill") != skill):
                return "skill_required", []
            if skill:
                used.add(skill)
            tags.update(edge["tags"])
            if tags.intersection(key["avoid"]):
                return "constraint", []
            at = edge["end"]
        if at != world["end"]:
            return "destination", []
        if not set(key["need"]) <= tags:
            return "required_path", []
        return "correct", sorted(used)
    if task["type"] == "build":
        slots = {slot["id"]: slot for slot in world["slots"]}
        placed = answer.get("fields", {})
        if set(placed) != {p["id"] for p in world["parts"]} or not set(placed.values()) <= slots.keys():
            return "incomplete", []
        main, tag = placed["main"], placed["tag"]
        if main == tag:
            return "occupied", []
        if {main, tag}.intersection(key["blocked"]):
            return "blocked", []
        if key["tag"] not in slots[main]["tags"]:
            return "constraint", []
        pair = sorted((main, tag))
        if (pair in world["links"]) != key["adjacent"]:
            return "position", []
        return "correct", ["assemble"]
    targets = {item["id"]: item for item in world["targets"]}
    clues = {item["id"]: item for item in world["clues"]}
    selection = answer.get("ids", [])
    target = answer.get("choice_id")
    if target not in targets or len(set(selection)) != len(selection) or not set(selection) <= clues.keys():
        return "incomplete", []
    if not set(selection) <= set(inspected):
        return "unseen_evidence", []
    selected = [clues[id] for id in selection]
    traits = {item["trait"] for item in selected}
    if set(key["required"]) != traits or len(traits) < 2:
        return "evidence", []
    matching = [item["id"] for item in world["targets"] if traits <= set(item["traits"])]
    if matching != [target]:
        return "target", []
    used = {c["skill"] for c in selected if c["skill"]}
    if not used <= set(learned):
        return "skill_required", []
    return "correct", sorted(used)


def solutions(task):
    """Enumerate the small authored worlds and verify the same rules production uses."""
    world = task["world"]
    if task["type"] == "route":
        options = []

        def walk(at, ids):
            if at == world["end"]:
                used = {e["skill"] for e in world["edges"] if e["id"] in ids and e["skill"]}
                options.append(dict(ids=ids, skill=next(iter(used), "none")))
            else:
                for edge in world["edges"]:
                    if edge["start"] == at and edge["id"] not in ids:
                        walk(edge["end"], ids + [edge["id"]])

        walk(world["start"], [])
    elif task["type"] == "build":
        options = [dict(fields={"main": i, "tag": j}) for i, j in permutations([s["id"] for s in world["slots"]], 2)]
    else:
        required = set(task["rules"]["required"])
        ids = [c["id"] for c in world["clues"] if c["trait"] in required]
        options = [dict(choice_id=item["id"], ids=ids) for item in world["targets"]]
    approved = [
        a for a in options if evaluate(task, a, SKILLS, [c["id"] for c in world.get("clues", [])])[0] == "correct"
    ]
    return approved


def signature(task):
    # Use geometry, roles and constraints, never copy, artwork, rewards or titles.
    world = task["world"]
    if task["type"] == "route":
        structure = dict(
            start=world["start"],
            end=world["end"],
            edges=sorted(
                [e["start"], e["end"], sorted(e["tags"]), e["skill"] or "", e["id"] in task["rules"]["blocked"]]
                for e in world["edges"]
            ),
        )
        rules = {k: sorted(v) for k, v in task["rules"].items() if k != "blocked"}
    elif task["type"] == "build":
        structure = dict(slots=[sorted(s["tags"]) for s in world["slots"]], links=sorted(world["links"]))
        rules = task["rules"]
    else:
        structure = [sorted(t["traits"]) for t in world["targets"]]
        rules = dict(
            required=sorted(task["rules"]["required"]),
            required_skill=sorted(c["skill"] or "" for c in world["clues"] if c["trait"] in task["rules"]["required"]),
        )
    return digest([task["type"], task["term"], sorted(task["skills"]), structure, rules])


def catalog():
    return {task["id"]: dict(task, signature=signature(task), version=VERSION) for task in PROTOTYPES}
