"""Prepare daily contests from bundled bilingual vocabulary and working recordings."""

from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from random import Random
import re
import wave

import click
from flask.cli import with_appcontext

from ext import db
from . import catalog, daily_rules as rules, daily_settlement as boards, store as s
from .audio_assets import PREFIX, lookup, read_audio


DATA = Path(__file__).parent / "data"


def bundled_vocab():
    cohorts = json.loads((DATA / "daily-grade-words.json").read_text(encoding="utf-8-sig"))
    phonetics = dict(line.split("\t") for line in
                     (DATA / "daily-word-phonetics.tsv").read_text(encoding="utf-8-sig").splitlines() if line)
    words = {word["en"]: word for word in catalog.WORDS.values()}
    for line in (DATA / "daily-extra.tsv").read_text(encoding="utf-8-sig").splitlines():
        head, meaning, ipa, example, translation, audio = line.split("\t")
        rules.require(re.fullmatch("[a-z]{2,24}", head) and head not in words and head in example.split()
                      and re.search("[一-鿿]", meaning) and re.search("[一-鿿]", translation)
                      and re.fullmatch(r"assets/(h01|seven|depth-audio)/[0-9a-f]{24}\.wav", audio),
                      f"每日词条内容或发音路径异常，{head}")
        phonetics[head] = ipa
        words[head] = dict(en=head, zh=meaning, sense_id="daily."+head, audio=audio,
                           translation=f"例：{example}（{translation}）。")
    for grade in rules.GRADES:
        pool = cohorts[str(grade)].split()
        rules.require(len(pool) == 30 and len(set(pool)) == len(pool), f"{grade} 年级需要 30 个不同目标词")
        for head in pool:
            rules.require(head in words and bool(phonetics.get(head)), f"缺少 {head} 词义或音标")
        rules.require(len({words[w]["zh"] for w in pool}) == len(pool), f"{grade} 年级有相同释义")
    return cohorts, phonetics, words


def viable_audio(word):
    url = PREFIX + word["audio"]
    entry = lookup(url)
    rules.require(entry is not None, f"{word['en']} 录音未登记")
    if word["sense_id"].startswith("daily."):
        rules.require(entry[0][:24] == Path(url).stem, f"{word['en']} 录音内容有变")
    with wave.open(BytesIO(read_audio(url)), "rb") as audio:
        rules.require(audio.getnframes() >= audio.getframerate() / 6, "听力音频过短")
        pcm = audio.readframes(audio.getnframes())
        silence = 128 if audio.getsampwidth() == 1 else 0
        rules.require(any(byte != silence for byte in pcm), "听力音频没有可播放信号")
    return url


def target_rotation(date, grade, pool):
    # Interleave original and supplementary vocabulary. Eleven is coprime to 30.
    # Consecutive days are disjoint, with every skill balanced over 30 days.
    pool = [head for pair in zip(pool[:15], pool[15:]) for head in pair]
    shift = ((date.toordinal() * 11) + grade) % len(pool)
    ring = (pool[shift:] + pool[:shift])[:10]
    rng = Random(int.from_bytes(sha256(f"{date}:{grade}:bundled-v3".encode()).digest()[:8]))
    selected = []
    for size in rules.FORMAT.values():
        group = ring[len(selected):len(selected)+size]
        rng.shuffle(group)
        selected.extend(group)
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
    # No other target can appear among the foils. Don't repeat a foil in one format.
    foils = {}
    for kind in ("meaning", "listening"):
        foils[kind] = rng.sample([head for head in pool if head not in selected], 3 * rules.FORMAT[kind])
    positions = list(range(4)) + rng.sample(range(4), 3)
    rng.shuffle(positions)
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
            labels = [words[foils[kind].pop()][field] for _ in range(3)]
            position = positions.pop()
            labels.insert(position, word[field])
            options = [dict(id=f"o{j}", label=label) for j, label in enumerate(labels, 1)]
            q.update(options=options, answer=options[position]["id"])
            if kind == "meaning":
                q.update(headword=head, phonetics=f"/{phonetics[head]}/")
            else:
                q["audio_url"] = viable_audio(word)
        questions.append(q)
    identity = sha256(json.dumps(questions, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]
    pack = dict(day=date.isoformat(), grade=grade, version="bundled-v3-" + identity, reviewed=True, questions=questions)
    rules.review_pack(pack)
    return pack


def prepare_issue(*, dry_run=False):
    """One Shanghai day, one transaction. Never rewrite a reviewed or cancelled board."""
    day = rules.day_at(rules.now_ms())
    created, kept, cancelled = [], [], []
    vocab = None
    try:
        for grade in rules.GRADES:
            if not dry_run:
                s.lock(rules.board_owner(day, grade))
            existing = rules.pack_record(day, grade, fresh=not dry_run)
            if existing is not None:
                rules.require(existing.get("day") == day.isoformat() and existing.get("grade") == grade,
                              f"已有题包日期或年级不符，年级 {grade}")
                if existing.get("state") == "cancelled":
                    cancelled.append(grade)
                    continue
                rules.require(existing.get("state") == "published", f"已有题包状态异常，年级 {grade}")
                rules.review_pack({k: v for k, v in existing.items() if k != "state"})
                kept.append(grade)
                continue
            vocab = vocab or bundled_vocab()
            pack = build_pack(day, grade, vocab)
            if not dry_run:
                boards.publish_pack(pack)
            created.append(grade)
        rules.require(day == rules.day_at(rules.now_ms()), "备题期间发生换日，请重新运行")
        if dry_run:
            db.session.rollback()
        else:
            db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return dict(day=day.isoformat(), created=created, kept=kept, cancelled=cancelled)


@click.command("deci-daily-prepare")
@click.option("--dry-run", is_flag=True, help="只预检当期，不写入任何题包。")
@with_appcontext
def prepare_daily(dry_run):
    """Prepare only today's contest in Asia/Shanghai."""
    try:
        issue = prepare_issue(dry_run=dry_run)
    except (ValueError, KeyError, OSError, wave.Error) as exc:
        raise click.ClickException(str(exc)) from exc
    verb = "预检待补" if dry_run else "新增"
    click.echo(f"{issue['day']} · {verb} {len(issue['created'])} 套 · 保留 {len(issue['kept'])} 套"
               f" · 已取消 {len(issue['cancelled'])} 套")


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

