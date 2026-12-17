"""Free-practice games built from the selected MySQL textbook's words and examples."""

from base64 import urlsafe_b64encode
from hashlib import sha256
import hmac
import json
from random import SystemRandom
import re
from difflib import SequenceMatcher
from secrets import token_urlsafe
from time import time

from flask import current_app, g, jsonify, request
from cryptography.fernet import Fernet, InvalidToken
from itsdangerous import BadData, URLSafeTimedSerializer

from .course_lab import match_sounds, media_url
from .course_game_material import (course_material, course_words as match_course_words, practice_books,
                                   practice_database as match_course_database, round_level, round_question_count)
from .writing_games import BASIC_WORDS, WORD, catalogue, clean, full_sentence, mask, writing, writing_error
from . import store as s
from .accounts import day
from .api import endpoint
from .learned_textbook import recall_words
from . import course_route_books, orchard


WORD_GAMES = {'match', 'maze', 'sorting', 'courier', 'fireworks', 'sound-scout', 'mine', 'detective',
              'word-vault', 'sound-spell', 'word-rebuild'}
PHRASE_GAMES = {'claw', 'blocks', 'phrase-edit'}
SENTENCE_GAMES = {'radio', 'relay', 'picture-reporter', 'phrase-spotlight', 'camera', 'comic',
                  'sentence-canvas', 'meaning-switch', 'listen-order', 'question-order',
                  'sentence-translate', 'double-context'}
AUDIO_GAMES = {'courier', 'fireworks', 'sound-scout', 'sound-spell', 'radio', 'relay', 'picture-reporter', 'listen-order'}
POS = {'n':'名词', 'v':'动词', 'vt':'动词', 'vi':'动词', 'adj':'形容词', 'adv':'副词',
       'pron':'代词', 'prep':'介词', 'conj':'连词', 'num':'数词', 'int':'感叹词', 'interj':'感叹词'}
WORD_GROUPS = {
    '家人': 'brother sister mother father family mum dad grandma grandpa uncle aunt',
    '家具': 'desk chair bed sofa table',
    '玩具': 'kite doll toy ball',
    '水果': 'apple banana orange grape pear peach watermelon',
    '动物': 'bear bird cat dog duck elephant fish monkey panda pig tiger rabbit bee lion horse',
    '学习用品': 'book crayon eraser pen pencil ruler notebook chalk dictionary',
    '食物饮料': 'bread cake egg juice milk rice water tea coffee soup noodles chicken meat fruit candy',
    '身体部位': 'arm ear eye face foot hand head leg mouth nose',
    '颜色': 'black blue brown green red white yellow purple pink grey gray',
    '数字': 'one two three four five six seven eight nine ten eleven twelve',
    '天气': 'rainy snowy windy sunny cloudy hot cold',
    '季节': 'spring summer autumn winter',
    '衣物': 'sweater skirt shirt coat cap trousers sock shorts raincoat',
    '星期': 'monday tuesday wednesday thursday friday saturday sunday',
}
SEMANTIC_LABEL = {word: label for label, words in WORD_GROUPS.items() for word in words.split()}
HOMOPHONES = {word: group for group in (
    'to too two', 'right write', 'see sea', 'here hear', 'buy by bye', 'no know', 'there their',
    'meet meat', 'red read reed reid', 'one won', 'son sun', 'be bee', 'blue blew', 'eight ate', 'our hour',
    'four for', 'pair pear', 'week weak', 'dear deer', 'eye i', 'where wear', 'new knew', 'tail tale',
    'flower flour', 'piece peace', 'weather whether', 'which witch', 'not knot', 'night knight',
    'colour color', 'favourite favorite', 'centre center', 'grey gray', 'theatre theater',
    # Also group words that have identical audio in the teaching library. Some
    # contrasts depend on the regional accent, so the recording alone is unsafe.
    "your you're", "who's whose", "its it's", 'gym jim', 'cite sight site', 'root route',
    'do dew', 'bare bear', 'ant aunt', 'vary very', 'hall haul', 'pi pie', 'ad add',
    'hi high', 'few phew', 'cheap cheep', 'madam madame', 'mail male', 'straight strait',
    'way weigh', 'tailor taylor', 'stair stare', 'seoul soul', 'profit prophet', 'some sum',
    'cell sell', 'rap wrap', 'oh owe', 'boarder border', 'pray prey', 'plain plane',
    'hostel hostile', 'disc disk', 'heal heel', 'barbecue bbq', 'centimetre cm', 'vol volume',
    'yoghurt yogurt', 'organisation organization', 'behavior behaviour', 'criticise criticize',
    'apologise apologize', 'fiber fibre', 'gram gramme', 'licence license',
    'fulfillment fulfilment', 'colorful colourful',
) for word in group.split()}


def sound_key(line):
    word = ' '.join(re.sub(r'[.?!…()]+', ' ', line.casefold().replace('’', "'")).split())
    return HOMOPHONES.get(word, word)


def distinct_audio(row, peer):
    return (sound_key(peer['line']) != sound_key(row['line'])
            and (not row.get('audio') or peer.get('audio') != row['audio']))


def category(row):
    head = row['headword'].casefold()
    if head == 'orange' and '色' in row['clue']:
        return '颜色'
    if head == 'chicken' and '肉' not in row['clue']:
        return '动物'
    return SEMANTIC_LABEL.get(head)
PREPOSITIONS = ('in', 'on', 'at', 'to', 'with', 'for', 'from', 'of', 'by', 'about', 'after', 'before')
REPORT_CUES = {'老师':'🧑‍🏫','学校':'🏫','教室':'🏫','同学':'👫','学生':'🎒','早上':'🌅','晚上':'🌙',
               '妈妈':'👩','爸爸':'👨','孩子':'🧒','朋友':'👫','书':'📚','家':'🏡','车':'🚗','走':'🚶',
               '猫':'🐱','狗':'🐶','鸟':'🐦','鱼':'🐟','水':'💧','餐':'🍽️','吃':'🍽️','水果':'🍎',
               '公园':'🌳','花':'🌷','树':'🌳','街':'🛣️','球':'⚽','电影':'🎬','电话':'☎️','天气':'🌤️',
               '时间':'🕒','音乐':'🎵','比赛':'🏅','医院':'🏥','跑':'🏃','海':'🌊','太阳':'☀️'}
ENGLISH = re.compile(r"[A-Za-z]+(?:[-'][A-Za-z]+)*")
MATCH_MIN_PAIRS = 3
MATCH_MAX_PAIRS = 12
MATCH_SINGLE_BOARD_PAIRS = 15
GAME_POOL = WORD_GAMES | PHRASE_GAMES | SENTENCE_GAMES
LIMITED_GAMES = {'listen-order', 'question-order', 'sentence-translate', 'double-context'}
DAILY_GAME_LIMIT = 2


@endpoint('GET', '/free-practice/limits')
def practice_limits():
    plus = s.profile()['member_until'] > s.now()
    used = s.get('practice_daily', day(), {})
    return dict(plus=plus, daily_limit=DAILY_GAME_LIMIT,
                games={mode: None if plus else max(0, DAILY_GAME_LIMIT - used.get(mode, 0))
                       for mode in sorted(LIMITED_GAMES)})


@endpoint('POST', '/free-practice/rounds')
def start_limited_round(body):
    game = body['game']
    s.check(game in LIMITED_GAMES, 'GAME_INPUT')
    today = day()
    used = s.get('practice_daily', today, {})
    count = used.get(game, 0)
    plus = s.profile()['member_until'] > s.now()
    s.check(plus or count < DAILY_GAME_LIMIT, 'DAILY_GAME_LIMIT', 403)
    result = build_game_round(game, body['book'], body.get('level'), owner=g.owner)
    if not plus:
        count += 1
        used[game] = count
        s.put('practice_daily', today, used)
    return dict(result, remaining=None if plus else DAILY_GAME_LIMIT - count)


def query_source(kind, book, identifiers=None):
    with match_course_database() as conn:
        pool = course_material(conn, kind, book)
    return [row for row in pool if row['id'] in identifiers] if identifiers else pool


def source_pool(kind, book):
    result, seen = [], set()
    for row in query_source(kind, book):
        row['line'], row['clue'] = clean(row['line']), clean(row['clue'])
        row['headword'] = clean(row['headword']).casefold()
        unique = row['line'].casefold()
        if not row['line'] or not row['clue'] or len(row['clue']) > 96 or unique in seen:
            continue
        if kind == 'word' and not ENGLISH.fullmatch(row['line']):
            continue
        if kind == 'sentence' and not full_sentence(row['line']):
            continue
        if kind == 'phrase' and not (2 <= len(row['line'].split()) <= 6 and len(row['line']) <= 52):
            continue
        seen.add(unique)
        result.append(row)
    return result


def options(correct, alternatives, rng, size=3):
    unique = {str(value).casefold(): value for value in alternatives if value and str(value).casefold() != str(correct).casefold()}
    if len(unique) < size - 1:
        return None, None
    choices = [correct, *rng.sample(list(unique.values()), size - 1)]
    rng.shuffle(choices)
    return [dict(id=str(i), label=label) for i, label in enumerate(choices)], str(choices.index(correct))


def ordered(parts, rng):
    order = list(range(len(parts)))
    rng.shuffle(order)
    if [parts[i] for i in order] == parts:
        order = order[1:] + order[:1]
    return [dict(id=str(i), label=parts[i]) for i in order], parts


def pos_label(row):
    codes = re.findall(r'[a-z]+', clean(row.get('part')).casefold())
    labels = {POS[code] for code in codes if code in POS}
    return next(iter(labels)) if len(labels) == 1 else None


def question(kind, clue='', prompt='', hint='', **fields):
    return dict(kind=kind, clue=clue, prompt=prompt, hint=hint, **fields)


def match_item(row, pool, rng):
    peers = [other for other in pool if other is not row and other['clue'] != row['clue']]
    if len(peers) < 2:
        return None
    selected, seen = [row], {row['clue']}
    for peer in peers:
        if peer['clue'] not in seen:
            selected.append(peer)
            seen.add(peer['clue'])
        if len(selected) == 3:
            break
    if len(selected) != 3:
        return None
    chips, answer = ordered([p['clue'] for p in selected], rng)
    return question('order', '为每个词依次选中文释义', stems=[p['line'] for p in selected], chips=chips), answer, selected


def word_item(game, row, pool, rng, size=3, max_letters=16):
    en, zh = row['line'], row['clue']
    if game == 'match':
        return match_item(row, pool, rng)
    if game == 'sound-scout':
        peers = [p for p in pool if p['audio'] and distinct_audio(row, p)]
        ipa = clean(row.get('phonetic_us'))
        if ipa:
            peers = [p for p in peers if clean(p.get('phonetic_us')) != ipa]
        def similarity(peer):
            peer_ipa = clean(peer.get('phonetic_us'))
            left, right = (ipa, peer_ipa) if ipa and peer_ipa else (en.casefold(), peer['line'].casefold())
            return SequenceMatcher(None, left, right).ratio()
        other = max(peers, key=similarity, default=None)
        if other and row['audio']:
            key = rng.randrange(3)
            clues = [dict(id=str(i), label=label) for i, label in enumerate(('A', 'B', 'C'))]
            clips = [other['audio'] if i == key else row['audio'] for i in range(3)]
            return question('choice', '完整听三段，选出不同的一段', chips=clues, clips=clips), str(key), [other,row]
        return None
    if game in ('maze', 'sorting', 'courier', 'fireworks'):
        if game == 'sorting':
            semantic = [label for peer in pool if (label := category(peer))]
            if len(semantic)>=5 and len(set(semantic))>=2:
                correct, values = category(row), semantic
                clue, prompt = '选择这张卡所属的类别', en+' · '+zh
            else:
                correct = pos_label(row)
                values = [value for peer in pool if (value := pos_label(peer))]
                clue, prompt = '按这条词义选择词性', en+' · '+zh
            if not correct:
                return None
        elif game == 'fireworks':
            correct, values = en, [peer['line'] for peer in pool if distinct_audio(row, peer)]
            clue, prompt = '听清单词，再选拼写', ''
        else:
            correct, values = zh, [peer['clue'] for peer in pool if game != 'courier' or distinct_audio(row, peer)]
            clue, prompt = ('听单词，送到对应的释义' if game == 'courier' else '选择通往正确释义的路'), ('' if game == 'courier' else en)
        size = min(size,len(set(values))) if game=='sorting' else size
        if size<2:
            return None
        chips, answer = options(correct, values, rng, size)
        if chips and (game not in AUDIO_GAMES or row['audio']):
            clips = [row['audio']] if game in AUDIO_GAMES else []
            return question('choice', clue, prompt, chips=chips, clips=clips), answer, [row]
        return None
    if not re.fullmatch(r'[a-z]{3,' + str(max_letters) + '}', en.casefold()):
        return None
    if game == 'mine':
        vowels = ''.join(char for char in en.casefold() if char in 'aeiou')
        if not vowels or len(vowels) == len(en):
            return None
        return question('typed', zh, re.sub(r'[aeiou]', '_', en, flags=re.I), '只写横线处的元音，按从左到右的顺序'), vowels, [row]
    if game == 'detective':
        index = rng.randrange(1, len(en))
        changed = rng.choice([char for char in 'bcdfghklmnpqrstvw' if char != en[index].lower()])
        return question('typed', zh, en[:index]+changed+en[index+1:], '有一个字母错了，请写出完整单词'), en, [row]
    if game == 'word-vault':
        pronunciation = clean(row.get('phonetic_us'))
        cue = f'/{pronunciation.strip("/")}/' if pronunciation else ''
        return question('typed', zh, cue, f'首字母 {en[0].upper()}'), en, [row]
    if game == 'sound-spell':
        cue = zh if en.casefold() in HOMOPHONES or any(
            p['line'] != en and not distinct_audio(row, p) for p in pool) else ''
        return (question('typed', '听录音，默写完整单词', hint=cue, clips=[row['audio']]), en, [row]) if row['audio'] else None
    chunks = re.findall(r'ch|sh|th|ph|ck|ng|qu|ee|oo|ea|ai|[a-z]', en.casefold())
    if len(chunks) < 2 or len(set(chunks)) < 2:
        return None
    chips, answer = ordered(chunks, rng)
    return question('order', zh, hint='把字母块按正确顺序拼起来', chips=chips), answer, [row]


def phrase_item(game, row, pool, rng, size=3):
    en, zh = row['line'], row['clue']
    if game == 'claw':
        chips, answer = options(en, [peer['line'] for peer in pool], rng, size)
        return (question('choice', zh, chips=chips), answer, [row]) if chips else None
    if game == 'blocks':
        parts = en.split()
        if len(set(parts)) < 2:
            return None
        chips, answer = ordered(parts, rng)
        return question('order', zh, hint='按搭配顺序拼积木', chips=chips), answer, [row]
    hidden = mask(en, set(PREPOSITIONS))
    if hidden:
        prompt, target = hidden
        chips, answer = options(target, PREPOSITIONS, rng, size)
        return question('choice', zh, prompt, '选合适的介词接起来', chips=chips), answer, [row]
    return None


def spotlight(row, phrases):
    tokens = row['line'].split()
    for phrase in phrases:
        if phrase.get('source_sentence') and phrase['source_sentence'] != row['id']:
            continue
        target = [word.casefold() for word in WORD.findall(phrase['line'])]
        if len(target) < 2:
            continue
        normalized = [word.strip('.,!?;:').casefold() for word in tokens]
        spans = [offset for offset in range(len(tokens)-len(target)+1) if normalized[offset:offset+len(target)] == target]
        if len(spans) == 1:
            start = spans[0]
            marks = [dict(id=str(i),label=word) for i,word in enumerate(tokens)]
            return question('mark', phrase['clue'], hint='从搭配的第一个词点到最后一个词', chips=marks), [str(start),str(start+len(target)-1)], [row, phrase]
    return None


def context_pool(pool):
    """Only for whole-book practice. Prefer glossary words, then shared words in the printed examples."""
    result = []
    for row in pool:
        extra = (word for word in WORD.findall(row['line'])
                 if 4 <= len(word) <= 24 and word.isalpha() and word.islower() and word not in BASIC_WORDS)
        targets = tuple(dict.fromkeys((*row['headwords'], *extra)))
        # A basic word is useful when the two printed structures contrast noun and verb.
        # Restrict the additional pair to one unambiguous blank in each sentence.
        frame = None
        if 'look' not in targets and mask(row['line'], {'look'}):
            if re.search(r'\b[Tt]ake a look at\b', row['line']):
                frame = 'noun'
            elif re.search(r'\blook around\b', row['line']):
                frame = 'verb'
        if frame:
            targets += ('look',)
        result.append(dict(row, headwords=targets, look_frame=frame))
    return result


def sentence_item(game, row, pool, phrases, rng, size=3):
    en, zh, word = row['line'], row['clue'], row['headword']
    if game in ('radio', 'relay', 'picture-reporter'):
        if not row['audio']:
            return None
        # The reporter gets an illustrated subject card. The relay keeps its
        # English model concealed until the learner finishes a take.
        icon = {'radio':'📻','relay':'💬'}.get(game)
        if game in ('picture-reporter', 'relay'):
            icon = next((art for label, art in REPORT_CUES.items() if label in zh), icon)
            if not icon:
                return None
        prompt = en if game == 'radio' else ''
        return question('speak', zh, prompt, icon=icon, clips=[row['audio']], modelFirst=game=='radio'), 'compared', [row]
    if game in ('camera', 'listen-order', 'question-order'):
        if game == 'question-order' and not en.endswith('?') or game == 'listen-order' and not row['audio']:
            return None
        parts = en.split()
        if len(set(parts)) < 2:
            return None
        chips, answer = ordered(parts, rng)
        return question('order', zh if game!='listen-order' else '听完整句，再把车厢排好', chips=chips,
                        hint='注意问句词序' if game in ('camera', 'question-order') and en.endswith('?') else '',
                        clips=[row['audio']] if game=='listen-order' else []), answer, [row]
    if game == 'phrase-spotlight':
        return spotlight(row, phrases)
    if game == 'double-context':
        for target in row['headwords']:
            if not (blank := mask(en, {target})):
                continue
            for peer in pool:
                if target == 'look' and (row.get('look_frame') or peer.get('look_frame')):
                    if {row.get('look_frame'),peer.get('look_frame')} != {'noun','verb'}:
                        continue
                if peer['id'] != row['id'] and target in peer['headwords'] and (other := mask(peer['line'], {target})):
                    return question('typed', '两个句子缺的是同一个词', blank[0]+'\n'+other[0], zh+' / '+peer['clue']), target, [row,peer]
        return None
    if game == 'meaning-switch':
        hidden = mask(en, {word})
        if not hidden or not ENGLISH.fullmatch(word):
            return None
        chips, answer = options(hidden[1], [peer['headword'] for peer in pool if ENGLISH.fullmatch(peer['headword'])], rng, size)
        return (question('choice', zh, hidden[0], '根据这一次的语境选词', chips=chips), answer, [row]) if chips else None
    if game == 'sentence-canvas':
        tokens = [word.strip('.,!?').casefold() for word in en.split()]
        content = [value for value in tokens if len(value)>3 and tokens.count(value)==1 and value.isalpha()]
        if len(content) < 2:
            return None
        key = content[0], content[-1]
        alternatives = [value.casefold() for peer in pool for value in WORD.findall(peer['line'])
                        if len(value)>3 and value.casefold() not in tokens]
        unique = list(dict.fromkeys(alternatives))
        chips, answer = options(key, [(p, q) for p in unique[:12] for q in unique[12:24]], rng, size)
        if not chips:
            return None
        choices = [dict(id=chip['id'], label=' · '.join(chip['label'])) for chip in chips]
        return question('choice','选出原句里真实出现的两处细节',en,chips=choices), answer, [row]
    correct = en if game == 'comic' else zh
    other = [p['line'] if game == 'comic' else p['clue'] for p in pool]
    chips, answer = options(correct, other, rng, size)
    return (question('choice', zh if game=='comic' else '选择整句话的意思', '' if game=='comic' else en, chips=chips), answer, [row]) if chips else None


def signer():
    return URLSafeTimedSerializer(current_app.secret_key, salt='deci-textbook-game-v1')


def fingerprint(answer):
    def normalized(value):
        return clean(value).casefold()
    value = [normalized(part) for part in answer] if isinstance(answer, list) else normalized(answer)
    return hmac.new(current_app.secret_key.encode(), json.dumps(value, ensure_ascii=False).encode(), sha256).hexdigest()


def review_cipher():
    key = sha256(b'deci-practice-review:' + current_app.secret_key.encode()).digest()
    return Fernet(urlsafe_b64encode(key))


def match_cipher():
    key = sha256(b'deci-textbook-match:' + current_app.secret_key.encode()).digest()
    return Fernet(urlsafe_b64encode(key))


def signed_match_board(ticket):
    try:
        board = json.loads(match_cipher().decrypt(ticket.encode(), ttl=3600))
    except (InvalidToken, ValueError):
        raise s.Failure('GAME_EXPIRED', 410, message='这一局已过期，请重新开始。') from None
    if 'number' not in board or int(time()) - board['opened'] > 3600:
        raise s.Failure('GAME_EXPIRED', 410, message='这一局已过期，请重新开始。')
    return board


@endpoint('POST', '/free-practice/match-completed')
def save_match_recall(body):
    board = signed_match_board(body['ticket'])
    s.check(board['finished'], 'GAME_STATE', 409)
    s.check(not board.get('garden_owner'), 'GAME_STATE', 409)
    if not s.get('shop_recall_run', board['id']):
        labels = {card['id']: card['label'] for card in board['cards']}
        for pair in board['pairs']:
            en, zh = labels[pair['en']], labels[pair['zh']]
            s.put('shop_recall_word', [en.casefold(), zh], dict(en=en, zh=zh, at=s.now()))
        s.put('shop_recall_run', board['id'], True)
    return dict(saved=True)


def match_board_payload(board, sounds=None):
    by_id = {card['id']:card for card in board['cards']}
    pairs = board['pairs']
    cleared = set(board['cleared'])
    token = match_cipher().encrypt(json.dumps(board, ensure_ascii=False, separators=(',', ':')).encode()).decode()
    round_data = dict(id=board['id'], token=token, total=len(pairs), matched=len(cleared)//2,
                      number=board['number'], total_rounds=board['total_rounds'],
                      mistakes=board['mistakes'], complete=bool(board['finished']),
                      elapsed=max(0,(board['finished'] or int(time()))-board['opened']),
                      cards=[dict(**card, cleared=card['id'] in cleared) for card in board['cards']])
    words = [dict(en=by_id[pair['en']]['label'], zh=by_id[pair['zh']]['label'],
                  forms=[dict(en=by_id[pair['en']]['label'], ipa=pair['ipa'], audio_url=pair['audio'])]) for pair in pairs]
    lesson = dict(title=board['title'], book_id=board['book'], words=words)
    if sounds is not None:
        lesson['sounds'] = sounds
    return dict(round=round_data, lesson=lesson)


def eligible_match_pairs(pool):
    distinct_en, distinct_zh = set(), set()
    for row in pool:
        line = clean(row['line'])
        meaning = match_meaning(row['clue'])
        english = line.casefold()
        if (not ENGLISH.fullmatch(line) or not meaning or len(meaning) > 30
                or not re.search(r'[\u3400-\u9fff]', meaning) or english in distinct_en or meaning in distinct_zh):
            continue
        distinct_en.add(english)
        distinct_zh.add(meaning)
        yield {**row, 'line': line, 'meaning': meaning}


def match_meaning(value):
    return re.split(r'[;；]', clean(value), maxsplit=1)[0].strip()


def learned_match_keys(words):
    return {(clean(word['en']).casefold(), match_meaning(word['zh'])) for word in words}


def match_round_sizes(pair_count):
    if MATCH_MIN_PAIRS <= pair_count <= MATCH_SINGLE_BOARD_PAIRS:
        return [pair_count]
    return progressive_match_round_sizes(pair_count)


def progressive_match_round_sizes(pair_count):
    if pair_count < MATCH_MIN_PAIRS:
        return []
    sizes = []
    while pair_count > min(6 + len(sizes), MATCH_MAX_PAIRS):
        size = min(6 + len(sizes), MATCH_MAX_PAIRS)
        sizes.append(size)
        pair_count -= size
    if sizes and pair_count <= sizes[0] and sum(MATCH_MAX_PAIRS - size for size in sizes[1:]) >= pair_count:
        for index in range(len(sizes) - 1, 0, -1):
            extra = min(pair_count, MATCH_MAX_PAIRS - sizes[index])
            sizes[index] += extra
            pair_count -= extra
            if not pair_count:
                return sizes
    if sizes and pair_count < 6:
        tail = sizes.pop() + pair_count
        if tail <= MATCH_MAX_PAIRS:
            pair_count = tail
        else:
            sizes.append(tail // 2)
            pair_count = tail - sizes[-1]
    return sorted([*sizes, pair_count])


def match_board_revision(sizes, pool):
    return sha256(json.dumps([3, sizes, [(row['line'], row['meaning']) for row in pool]],
                             ensure_ascii=False).encode()).hexdigest()


@writing.get('/match-books')
def match_books():
    items = []
    with match_course_database() as conn:
        if conn is not None:
            for book in practice_books(conn):
                pair_count = sum(1 for _ in eligible_match_pairs(match_course_words(conn, book['id'])))
                total_rounds = len(match_round_sizes(pair_count))
                if total_rounds:
                    items.append(dict(id=book['id'], title=book['title'], stage=book['stage'],
                                      pair_count=pair_count, total_rounds=total_rounds))
    return jsonify(items=items, default=items[0]['id'] if items else None)


def open_match_board(book, previous=None, action=None):
    with match_course_database() as conn:
        selected = next((item for item in practice_books(conn) if item['id']==book), None)
        if not selected:
            return writing_error('GAME_BOOK','请选择已导入教材库的册次。',404)
        pool = list(eligible_match_pairs(match_course_words(conn, book)))
        sounds = match_sounds(conn)
    sizes = match_round_sizes(len(pool))
    if not sizes:
        return writing_error('GAME_POOL','这册教材的可用词对不足 3 对。',404)
    revision = match_board_revision(sizes, pool)
    number = 1
    if previous:
        if previous['revision'] != revision:
            previous_sizes = progressive_match_round_sizes(len(pool))
            if previous['revision'] != match_board_revision(previous_sizes, pool):
                return writing_error('GAME_EXPIRED','教材词汇已更新，请重新开始。',410)
            if action != 'restart_book':
                sizes, revision = previous_sizes, previous['revision']
        number = previous['number']
        if not action:
            active = {row['line']:row for row in pool}
            cards = {card['id']:card for card in previous['cards']}
            for pair in previous['pairs']:
                row = active.get(cards[pair['en']]['label'])
                if row:
                    pair.update(match_pronunciation(row))
            return jsonify(match_board_payload(previous, sounds))
        if action == 'next':
            if not previous['finished'] or number >= len(sizes):
                return writing_error('GAME_STATE','请完成当前局再继续。',409)
            number += 1
        elif action == 'restart_book':
            if not previous['finished'] or number != previous['total_rounds']:
                return writing_error('GAME_STATE','请完成整册练习后再从头开始。',409)
            number = 1
    start = sum(sizes[:number - 1])
    board = build_match_board(selected, pool[start:start + sizes[number - 1]], revision, number, len(sizes))
    return jsonify(match_board_payload(board, sounds))


def match_pronunciation(row):
    return dict(ipa=clean(row['phonetic_us']).strip('/'), audio=media_url(row['asset_id']))


def build_match_board(book, rows, revision=None, number=1, total_rounds=1):
    cards, pairs = [], []
    for row in rows:
        en_id, zh_id = token_urlsafe(8), token_urlsafe(8)
        cards.extend([dict(id=en_id, side='en', label=row['line']),dict(id=zh_id, side='zh', label=row['meaning'])])
        pairs.append(dict(en=en_id, zh=zh_id, **match_pronunciation(row)))
    SystemRandom().shuffle(cards)
    return dict(id=token_urlsafe(12), book=book['id'], title=book['title'], cards=cards, pairs=pairs,
                revision=revision, number=number, total_rounds=total_rounds,
                cleared=[], mistakes=0, opened=int(time()), finished=0)


@endpoint('GET', '/garden/practice')
def garden_practice():
    with match_course_database() as conn:
        book = course_route_books.selected_course(conn)
        s.check(book, 'GARDEN_NEEDS_WORDS', 409)
        pool = list(eligible_match_pairs(match_course_words(conn, book['id'])))
        sounds = match_sounds(conn)
    s.check(len(pool) >= MATCH_MIN_PAIRS, 'GARDEN_NEEDS_WORDS', 409)
    known = learned_match_keys(recall_words())
    fresh, reviewed = [], []
    for row in pool:
        group = reviewed if (row['line'].casefold(), row['meaning']) in known else fresh
        group.append(row)
    s.check(fresh, 'GARDEN_PRACTICE_DONE', 409)
    board = build_match_board(book, (fresh + reviewed)[:6])
    board['garden_owner'] = g.owner
    return match_board_payload(board, sounds)


@endpoint('POST', '/garden/practice')
def garden_practice_answer(body):
    board = signed_match_board(body['token'])
    s.check(board.get('garden_owner') == g.owner, 'ACCOUNT_ROUND_REQUIRED', 403)
    result = match_move(board, body['ids'])
    if not board['finished']:
        return result
    receipt = s.get('shop_recall_run', board['id'])
    if receipt is None:
        garden = orchard.state()
        before = recall_words()
        known = learned_match_keys(before)
        labels = {card['id']:card['label'] for card in board['cards']}
        new_words = 0
        for pair in board['pairs']:
            en, zh = labels[pair['en']], labels[pair['zh']]
            key = en.casefold(), zh
            if key not in known:
                s.put('shop_recall_word', list(key), dict(en=en, zh=zh, at=s.now()))
                new_words += 1
        progress = orchard.seed_progress(garden, recall_words())
        receipt = dict(progress, new_words=new_words,
                       seeds_earned=progress['seeds'] - orchard.wallet_seeds(garden, before))
        s.put('shop_recall_run', board['id'], receipt)
    return dict(result, garden=receipt)


@writing.get('/match-board')
def new_match_board():
    return open_match_board(request.args.get('book'))


@writing.post('/match-board')
def update_match_board():
    data = request.get_json(silent=True)
    token = data.get('token') if isinstance(data,dict) else None
    if not isinstance(token,str) or len(token)>16384:
        return writing_error('GAME_INPUT','请重新打开这一局。')
    try:
        board = signed_match_board(token)
        s.check(not board.get('garden_owner'), 'ACCOUNT_ROUND_REQUIRED', 403)
    except s.Failure as error:
        return writing_error(error.payload['code'], error.payload['message'], error.status)
    if 'ids' not in data:
        action = data.get('action')
        if action not in (None, 'next', 'replay', 'restart_book'):
            return writing_error('GAME_INPUT','请选择有效的开局操作。')
        return open_match_board(board['book'], previous=board, action=action)
    if 'action' in data:
        return writing_error('GAME_INPUT','请先完成当前操作。')
    try:
        return jsonify(match_move(board, data['ids']))
    except s.Failure as error:
        return writing_error(error.payload['code'], error.payload['message'], error.status)


def match_move(board, ids):
    s.check(isinstance(ids,list) and len(ids)==2 and all(isinstance(id_,str) for id_ in ids) and ids[0]!=ids[1],
            'GAME_INPUT', 400, message='请选择两张不同的卡片。')
    by_id = {card['id']:card for card in board['cards']}
    s.check(all(id_ in by_id and id_ not in board['cleared'] for id_ in ids) and by_id[ids[0]]['side']!=by_id[ids[1]]['side'],
            'GAME_INPUT', 400, message='请选择一张英文卡和一张中文卡。')
    en, zh = sorted(ids, key=lambda id_:by_id[id_]['side'])
    correct = any(p['en']==en and p['zh']==zh for p in board['pairs'])
    if correct:
        board['cleared'].extend(ids)
        if len(board['cleared'])==len(board['cards']):
            board['finished'] = int(time())
    else:
        board['mistakes'] += 1
    return dict(match_board_payload(board), verdict='correct' if correct else 'incorrect',
                matched_word=by_id[en]['label'] if correct else None)


def review_answer(face, correct, references):
    if face['kind']=='speak':
        return references[0]['line']
    if face['kind']=='choice':
        if len(face.get('clips',[]))>1:
            return f"声音 {int(correct)+1} · {references[0]['line']}"
        return next(chip['label'] for chip in face['chips'] if chip['id']==correct)
    if face['kind']=='mark':
        lo, hi = map(int, correct)
        return ' '.join(chip['label'] for chip in face['chips'][lo:hi+1])
    if isinstance(correct,list):
        separator = ' / ' if face.get('stems') else ' '
        return separator.join(correct)
    return correct


@writing.get('/game-round')
def game_round():
    game, book = request.args.get('game'), request.args.get('book')
    if game in LIMITED_GAMES:
        return writing_error('ACCOUNT_ROUND_REQUIRED','请登录后开始这款游戏。',403)
    try:
        return jsonify(build_game_round(game, book, request.args.get('level')))
    except s.Failure as error:
        return writing_error(error.payload['code'], error.payload['message'], error.status)


def build_game_round(game, book, level, *, owner=None):
    if game not in GAME_POOL or not book or len(book)>100:
        raise s.Failure('GAME_INPUT', 400, message='请选择教材和玩法。')
    selected = next((item for item in catalogue() if item['id']==book), None)
    if not selected:
        raise s.Failure('GAME_BOOK', 404, message='请选择可用的教材。')
    level = round_level(level)
    size = 3 if level <= 2 else 4
    kind = 'word' if game in WORD_GAMES else 'phrase' if game in PHRASE_GAMES else 'sentence'
    pool = source_pool(kind,book)
    if game == 'double-context':
        pool = context_pool(pool)
    rng = SystemRandom()
    rng.shuffle(pool)
    if kind=='sentence':
        pool.sort(key=lambda row: len(WORD.findall(row['line']))//3, reverse=level>=4)
    elif level>=4:
        pool.sort(key=lambda row: len(row['line'])//3, reverse=True)
    phrases = source_pool('phrase',book) if game=='phrase-spotlight' else []
    items, seen = [], set()
    tickets = signer()
    cipher = review_cipher()
    for row in pool:
        if kind=='word':
            result = word_item(game,row,pool,rng,size)
        elif kind=='phrase':
            result = phrase_item(game,row,pool,rng,size)
        else:
            result = sentence_item(game,row,pool,phrases,rng,size)
        if not result:
            continue
        face, correct, references = result
        if face['kind'] == 'typed' and WORD.fullmatch(correct):
            face['answer_length'] = len(correct)
        keys = [ref['id'] for ref in references]
        if tuple(sorted(keys)) in seen:
            continue
        seen.add(tuple(sorted(keys)))
        tool = None
        if face['kind'] == 'choice':
            tool = next((chip['id'] for chip in face['chips'] if chip['id'] != correct), None)
        elif face['kind'] == 'order':
            tool = correct[0]
        elif face['kind'] == 'typed' and WORD.fullmatch(correct) and len(correct) >= 3:
            tool = correct[:2]
        review = cipher.encrypt(json.dumps(dict(answer=review_answer(face,correct,references),
                                                kind=face['kind'], hint=tool),ensure_ascii=False).encode()).decode()
        claims = dict(g=game,b=book,s=kind,i=keys,h=fingerprint(correct),r=review)
        if owner:
            claims['owner'] = s.digest(owner)
        items.append(dict(**face,ticket=tickets.dumps(claims)))
        if len(items)==round_question_count(6):
            break
    if len(items)<3:
        raise s.Failure('GAME_POOL', 404, message='这本教材可用的题量不足，请切换教材。')
    levels=max(1,len(items)-4)
    level=min(level,levels)
    return dict(items=items[:round_question_count(level)],level=level,total_levels=levels)


def checked_ticket(ticket):
    item = signer().loads(ticket, max_age=3600)
    decoded = review_cipher().decrypt(item.get('r','').encode()).decode()
    # Accept questions opened before the shop rollout until their ticket expires.
    content = json.loads(decoded) if decoded.startswith('{"answer":') else {'answer': decoded}
    return item, content


@writing.post('/game-check')
def game_check():
    try:
        return jsonify(check_game_answer(request.get_json(silent=True)))
    except s.Failure as error:
        return writing_error(error.payload['code'], error.payload['message'], error.status)


@endpoint('POST', '/free-practice/check')
def check_limited_game(body):
    return check_game_answer(body, owner=g.owner)


def check_game_answer(data, *, owner=None):
    if not isinstance(data,dict) or not isinstance(data.get('ticket'),str) or len(data['ticket'])>2048:
        raise s.Failure('GAME_INPUT', 400, message='请重新打开这一轮。')
    answer = data.get('answer')
    parts = answer if isinstance(answer,list) else [answer]
    if not 1<=len(parts)<=16 or any(not isinstance(part,str) or not clean(part) or len(part)>180 for part in parts):
        raise s.Failure('GAME_INPUT', 400, message='完成当前操作再提交。')
    try:
        item, content = checked_ticket(data['ticket'])
    except (BadData, InvalidToken):
        raise s.Failure('GAME_EXPIRED', 410, message='这一轮已过期，请重新开局。') from None
    if item['g'] in LIMITED_GAMES:
        s.check(owner and item.get('owner') == s.digest(owner), 'ACCOUNT_ROUND_REQUIRED', 403)
    records = {row['id']:row for row in query_source(item['s'],item['b'],item['i'])}
    if len(records)!=len(item['i']):
        raise s.Failure('GAME_EXPIRED', 410, message='教材题目已更新，请重新开局。')
    correct = hmac.compare_digest(fingerprint(answer),item['h'])
    comparison = item['g'] in ('radio','relay','picture-reporter') and correct
    verdict = 'compare' if comparison else 'correct' if correct else 'review'
    references = [dict(line=clean(records[id]['line']),clue=clean(records[id]['clue'])) for id in item['i']]
    proof = signer().dumps(['retry', s.digest(data['ticket'])]) if not correct else None
    return dict(verdict=verdict,answer=content['answer'],retry_proof=proof,reference=references[0]['line'],
                   clue=references[0]['clue'],references=references)
