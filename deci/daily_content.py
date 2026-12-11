"""Prepare daily contests from bundled bilingual vocabulary and working recordings."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from random import Random
import wave

import click
from flask.cli import with_appcontext

from ext import db
from . import catalog, daily_rules as rules, daily_settlement as boards, store as s


DATA = Path(__file__).parent / "data"
STATIC = Path(__file__).parent / "static"


def bundled_vocab():
    cohorts = json.loads((DATA / "daily-grade-words.json").read_text(encoding="utf-8-sig"))
    phonetics = dict(line.split("\t") for line in
                     (DATA / "daily-word-phonetics.tsv").read_text(encoding="utf-8-sig").splitlines() if line)
    words = {word["en"]: word for word in catalog.WORDS.values()}
    for grade in rules.GRADES:
        pool = cohorts[str(grade)].split()
        rules.require(len(pool) >= 10 and len(set(pool)) == len(pool), f"{grade} 年级词池不足或出现重复")
        for head in pool:
            rules.require(head in words and bool(phonetics.get(head)), f"缺少 {head} 词义或音标")
    return cohorts, phonetics, words


def viable_audio(word):
    path = STATIC / word["audio"]
    with wave.open(str(path), "rb") as audio:
        rules.require(audio.getnframes() >= audio.getframerate() / 6, "听力音频过短")
        pcm = audio.readframes(audio.getnframes())
        silence = 128 if audio.getsampwidth() == 1 else 0
        rules.require(any(byte != silence for byte in pcm), "听力音频没有可播放信号")
    return "/deci/static/" + word["audio"]


def target_rotation(date, grade, pool):
    # Fixed daily ordering for every participant. Adjacent dates shift target words
    # as well as changing which skill and answer position is tested.
    shift = ((date.toordinal() * 7) + grade) % len(pool)
    selected = (pool[shift:] + pool[:shift])[:10]
    rng = Random(int.from_bytes(sha256(f"{date}:{grade}:bundled-v1".encode()).digest()[:8]))
    rng.shuffle(selected)
    return selected, rng


def build_pack(date, grade, vocab, selected_words=None):
    cohorts, phonetics, words = vocab
    pool = cohorts[str(grade)].split()
    selected, rng = target_rotation(date, grade, pool)
    if selected_words is not None:
        rules.require(len(selected_words) == 10 and len(set(selected_words)) == 10
                      and all(head in pool for head in selected_words), "请选择 10 个不重复的本年级词")
        selected = selected_words
    kinds = list(Counter(rules.FORMAT).elements())
    questions = []
    for i, (head, kind) in enumerate(zip(selected, kinds), 1):
        word = words[head]
        q = dict(id=f"q{i}", kind=kind, word_id=word["sense_id"], sense=word["zh"],
                 explanation=f"{head}（/{phonetics[head]}/）表示「{word['zh']}」。{word['translation']}")
        if kind == "spelling":
            keys = list(head) + rng.sample([ch for ch in "abcdefghijklmnopqrstuvwxyz" if ch not in head], 3)
            rng.shuffle(keys)
            q.update(gloss=word["zh"], phonetics=f"/{phonetics[head]}/", answer=head, keys=keys)
        else:
            field = "zh" if kind == "meaning" else "en"
            distractors = {words[en][field]: en for en in pool if words[en][field] != word[field]}
            labels = [(head, word[field])] + [(distractors[label], label) for label in rng.sample(list(distractors), 3)]
            rng.shuffle(labels)
            options = [dict(id=f"o{j}", label=label) for j, (_, label) in enumerate(labels, 1)]
            correct = next(options[j]["id"] for j, (en, _) in enumerate(labels) if en == head)
            q.update(options=options, answer=correct)
            if kind == "meaning":
                q.update(headword=head, phonetics=f"/{phonetics[head]}/")
            else:
                q["audio_url"] = viable_audio(word)
        questions.append(q)
    identity = sha256(json.dumps(questions, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]
    pack = dict(day=date.isoformat(), grade=grade, version="bundled-v1-" + identity, reviewed=True, questions=questions)
    rules.review_pack(pack)
    return pack


@click.command("deci-daily-release-bundled")
@click.option("--from", "start", required=True, help="起始日 YYYY-MM-DD。")
@click.option("--through", required=True, help="结束日 YYYY-MM-DD。")
@click.option("--publish", is_flag=True, help="仅在原来没有版本时写入。默认预检。")
@with_appcontext
def release_daily(start, through, publish):
    """Validate or release date/grade packs without replacing reviewed live content."""
    try:
        first, last = rules.parse_day(start), rules.parse_day(through)
        rules.require(first >= rules.day_at(rules.now_ms()) and first <= last
                      and (last - first).days < 14 and rules.season(first) == rules.season(last),
                      "只能预发布本月内尚未截止、最多 14 天的题包")
        vocab = bundled_vocab()
        planned = existing = 0
        for date in rules.days(first, last):
            for grade in rules.GRADES:
                if publish:
                    s.lock(rules.board_owner(date, grade))
                if rules.pack_record(date, grade, fresh=publish):
                    existing += 1
                    continue
                pack = build_pack(date, grade, vocab)
                if publish:
                    boards.publish_pack(pack)
                planned += 1
        if publish:
            db.session.commit()
    except (ValueError, KeyError, OSError, wave.Error) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    verb = "已发布" if publish else "通过预检"
    click.echo(f"{first} 至 {last} · {verb} {planned} 套 · 保留已有 {existing} 套")

