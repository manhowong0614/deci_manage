"""Generate a verified, compact textbook audio index from a read-only source export."""

import argparse
from array import array
from collections import Counter
import ctypes as c
from difflib import SequenceMatcher
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import unicodedata

FORMAT = "deci-textbook-pronunciation-v1"
REVISION = "espeak-ng-loader-0.2.4-rate146-mp3v1"
CLIP_ID = re.compile(r"[a-f0-9]{24}\.mp3\Z")
UTF8, PHONEME_INPUT, IPA_MODE = 1, 0x100, 2
AMERICAN, BRITISH = "en-US", "en-GB"
VOWELS = re.compile("[aeiouyæɑɒɔəɛɜɚɝʌʊɪɐɨɘɵøœɞᵻ]", re.I)
IPA_LETTERS = re.compile(r"[a-zɑ-ʯæŋðθˈˌːᵻ .-]", re.I)
# An isolated form can have a different reading than a tagged grammatical use.
AMBIGUOUS = set("""
abstract abuse accent address advocate affect alternate appropriate articulate associate attribute
august bass bow buffet close combat combine compact compound compress concert conduct conflict console
construct contest contract contrast converse convert convict coordinate decrease defect delegate deliberate
desert detail digest discount dispute does dove duplicate elaborate entrance envelope escort estimate
excuse exploit export extract frequent graduate house impact implant import incense incline increase
indent insert insult interchange interest intimate invalid invite lead learned live lives minute
moderate mouth number object obscure offset perfect permit polish present produce progress project
prospect protest read rebel recall record recount recreate recruit redirect refuse reject relay
release remake research reserve resign resume retail rewrite row separate sewer slough sow subject
subordinate suspect survey tear transfer transform transport translate transplant transpose update upgrade
upset use used wind winds wound aged blessed beloved routed content absent attribute entrance complex
""".split())


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".tmp")
    partial.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(partial, path)


def spoken_text(headword):
    """Speak one representative variant of a textbook pattern, and show exactly what was read."""
    value = unicodedata.normalize("NFKC", headword).strip().replace("’", "'").replace("‘", "'")
    value = re.sub(r"\(\s*s\s*\)", "", value, flags=re.I)
    value = re.sub(r"(?<![\w.])(?:sb|smb)\.(?![a-z])", "somebody", value, flags=re.I)
    value = re.sub(r"(?<![\w.])(?:sth|smth)\.(?![a-z])", "something", value, flags=re.I)
    value = re.sub(r"\b(?:sb|smb)\b", "somebody", value, flags=re.I)
    value = re.sub(r"\b(?:sth|smth)\b", "something", value, flags=re.I)
    # Textbook slashes denote alternatives. Keep the first, not both readings in one recording.
    value = re.sub(r"/\s*([A-Za-z][\w'-]*)", "", value)
    value = re.sub(r"[()\[\]{}]", " ", value)
    value = re.sub(r"\s*\.{3,}\s*(?=[A-Za-z])", " something ", value)
    value = re.sub(r"\.{3,}", "", value)
    value = re.sub(r"[^\w .,!?'\-]", " ", value)
    return " ".join(value.split()).strip(" ,!?")


def canonical_ipa(raw):
    text = unicodedata.normalize("NFC", raw).strip().strip("/[]")
    # Keep legitimate period separators and transform the dictionary's ASCII stress convention.
    text = text.replace("'", "ˈ").replace("’", "ˈ").replace(":", "ː").replace("g", "ɡ")
    # Printed transcriptions may mark an optional sound, such as /ˈsuːpə(r)/.
    plain = re.sub(r"\(([^()]*)\)", r"\1", text)
    if VOWELS.search(plain) and all(IPA_LETTERS.fullmatch(ch) for ch in plain):
        return " ".join(text.split())
    return ""


def references(row):
    result = []
    for item in row.get("pronunciations", ()):
        if not isinstance(item, dict) or not isinstance(item.get("ipa"), str):
            continue
        ipa = canonical_ipa(item["ipa"])
        if ipa:
            result.append(dict(ipa=ipa, label=item.get("label") or "教材音标", source="textbook"))
    if result:
        return result
    for item in row.get("related", ()):
        for source, label in (("us", "美式词典音标"), ("uk", "英式词典音标")):
            for raw in re.split(r"[/;,；，]", str(item.get(source) or "").strip("/[]")):
                if ipa := canonical_ipa(raw):
                    reading = dict(ipa=ipa, label=label, source="dictionary")
                    if reading not in result:
                        result.append(reading)
    return result


def ipa_for_display(raw):
    parts = []
    for part in raw.replace("ᵻ", "ɪ").replace("ɹ", "r").replace("g", "ɡ").split():
        # eSpeak places primary stress before the stressed vowel. Move initial onset into its syllable.
        marker = part.find("ˈ")
        if marker > 0 and not VOWELS.search(part[:marker]) and "ˌ" not in part[:marker]:
            part = "ˈ" + part[:marker] + part[marker + 1:]
        parts.append(part)
    return " ".join(parts)


def comparable(ipa):
    phones = re.sub(r"\([^()]*\)", "", ipa)
    phones = phones.replace("ɹ", "r").replace("ᵻ", "ɪ").replace("g", "ɡ").replace("ː", "").replace(".", "")
    phonemes = re.sub("[ˈˌ ]", "", phones)
    stress = phones.find("ˈ")
    position = len(VOWELS.findall(phones[:stress])) if stress >= 0 else None
    return phonemes, position


def similarity(candidate, standard):
    first, a = comparable(candidate)
    second, b = comparable(standard)
    score = SequenceMatcher(None, first, second).ratio()
    if a is not None and b is not None and a != b:
        score -= .35
    return score


class Engine:
    def __init__(self):
        from espeakng_loader import get_data_path, get_library_path

        lib = self.lib = c.CDLL(str(get_library_path()))
        lib.espeak_Initialize.argtypes = [c.c_int, c.c_int, c.c_char_p, c.c_int]
        lib.espeak_SetVoiceByName.argtypes = [c.c_char_p]
        lib.espeak_SetParameter.argtypes = [c.c_int, c.c_int, c.c_int]
        lib.espeak_TextToPhonemes.argtypes = [c.POINTER(c.c_void_p), c.c_int, c.c_int]
        lib.espeak_TextToPhonemes.restype = c.c_char_p
        lib.espeak_Synth.argtypes = [c.c_char_p, c.c_size_t, c.c_uint, c.c_int, c.c_uint, c.c_uint, c.c_void_p, c.c_void_p]
        self.rate = lib.espeak_Initialize(2, 50, os.fsencode(Path(get_data_path()).parent), 0)
        if self.rate <= 0:
            raise RuntimeError("eSpeak NG did not load voice data")
        self.voice = None
        self.buffers = []
        callback_type = c.CFUNCTYPE(c.c_int, c.c_void_p, c.c_int, c.c_void_p)

        @callback_type
        def pcm(address, count, _events):
            if address and count > 0:
                self.buffers.append(c.string_at(address, count * 2))
            return 0

        self.callback = pcm
        lib.espeak_SetSynthCallback.argtypes = [callback_type]
        lib.espeak_SetSynthCallback(pcm)
        lib.espeak_SetParameter(1, 146, 0)

    def select(self, locale):
        if self.voice != locale:
            voice = b"en" if locale == BRITISH else b"en-us"
            if self.lib.espeak_SetVoiceByName(voice) != 0:
                raise RuntimeError("Unable to select pronunciation voice")
            self.voice = locale

    def translate(self, value, locale, mode):
        self.select(locale)
        source = c.create_string_buffer(value.encode("utf-8"))
        pointer = c.c_void_p(c.addressof(source))
        parts = []
        for _ in range(32):
            if not pointer.value:
                return " ".join(parts)
            part = self.lib.espeak_TextToPhonemes(c.byref(pointer), UTF8, mode)
            if part and (piece := part.decode().strip()):
                parts.append(piece)
        raise ValueError("Unterminated pronunciation text")

    def render(self, value, locale, force):
        import lameenc

        self.select(locale)
        self.buffers.clear()
        spoken = (f"[[{value}]]" if force else value).encode("utf-8")
        status = self.lib.espeak_Synth(spoken, len(spoken)+1, 0, 1, 0,
                                       UTF8 | (PHONEME_INPUT if force else 0), None, None)
        if status != 0 or not self.buffers:
            raise ValueError("Speech engine produced no audio")
        data = b"".join(self.buffers)
        samples = array("h", data)
        sound = sum(abs(sample) >= 300 for sample in samples)
        millis = len(samples) * 1000 // self.rate
        if sound < self.rate // 22 or not 120 <= millis <= 14000:
            raise ValueError(f"Invalid spoken clip {millis} ms")
        encoder = lameenc.Encoder()
        encoder.set_bit_rate(48)
        encoder.set_in_sample_rate(self.rate)
        encoder.set_channels(1)
        encoder.set_quality(3)
        return bytes(encoder.encode(data) + encoder.flush()), millis


def choose(engine, text, pos, original):
    token = text.casefold()
    exact = [(value, locale, False, engine.translate(value, locale, IPA_MODE))
             for value, locale in ((text, AMERICAN), (text, BRITISH))]
    if token in AMBIGUOUS:
        for locale in (AMERICAN, BRITISH):
            for prefix in ("the ", "will "):
                frame = prefix + token
                phones = engine.translate(frame, locale, 0).split()
                ipa = engine.translate(frame, locale, IPA_MODE).split()
                if len(phones) == len(ipa) == 2:
                    exact.append((phones[-1], locale, True, ipa[-1]))
    exact = [item for item in exact if VOWELS.search(item[3])]
    if not exact:
        raise ValueError("Pronunciation is empty")
    if original:
        candidates = [x["ipa"] for x in original]
        return max(exact, key=lambda item: max(similarity(item[3], preferred) for preferred in candidates))
    if token in AMBIGUOUS and pos and re.match(r"(?:vt|vi|v)\.", pos, re.I):
        conditional = [item for item in exact if item[1] == AMERICAN and item[2]]
        if len(conditional) >= 2:
            return conditional[-1]
    return exact[0]


def check_clip(path):
    if not CLIP_ID.fullmatch(path.name):
        return False
    try:
        with path.open("rb") as handle:
            header = handle.read(3)
            return path.stat().st_size >= 500 and (header == b"ID3" or
                                                   len(header) == 3 and header[0] == 255 and header[1] & 224 == 224)
    except OSError:
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--deps", type=Path, required=True)
    parser.add_argument("--sample", type=int)
    args = parser.parse_args()
    sys.path.insert(0, str(args.deps.resolve()))
    source = load(args.source)
    rows = source[: args.sample] if args.sample else source
    engine = Engine()
    destination = args.destination
    clips = destination / "audio"
    clips.mkdir(parents=True, exist_ok=True)
    completed, profiles, stats, failures = {}, {}, Counter(), []
    used_clips = set()
    for row in rows:
        ident, head = row["entry_id"], row["headword"]
        try:
            spoken = spoken_text(head)
            if not re.search(r"[A-Za-z0-9]", spoken) or len(spoken) > 200:
                raise ValueError("Needs an explicit spoken form")
            original = references(row)
            key = spoken, row.get("pos"), tuple(r["ipa"] for r in original)
            if key not in profiles:
                media, locale, forced, transcription = choose(engine, spoken, row.get("pos"), original)
                filename = hashlib.sha256(
                    json.dumps([REVISION, locale, forced, media], ensure_ascii=False).encode()
                ).hexdigest()[:24] + ".mp3"
                target = clips / filename
                if not check_clip(target):
                    audio, _ = engine.render(media, locale, forced)
                    partial = target.with_suffix(".tmp")
                    partial.write_bytes(audio)
                    os.replace(partial, target)
                    if not check_clip(target):
                        raise ValueError("Invalid MP3 header")
                profiles[key] = filename, locale, ipa_for_display(transcription)
            filename, locale, ipa = profiles[key]
            used_clips.add(filename)
            stats["textbook_ipa" if original and original[0]["source"] == "textbook" else
                  "dictionary_ipa" if original else "generated_ipa"] += 1
            if spoken.casefold() != head.casefold():
                stats["spoken_patterns"] += 1
            if not original:
                original = [dict(ipa=ipa, label="合成参考音标", source="synthetic")]
            completed[ident] = dict(headword=head, gloss_zh=row["gloss_zh"], pronunciations=original,
                                    audio_ipa=ipa, audio_locale=locale, audio_source="synthetic",
                                    spoken_text=spoken, clip=filename)
            if len(completed) % 2500 == 0:
                print(f"Verified {len(completed)} entries, {len(used_clips)} audio files", flush=True)
        except ValueError as exc:
            failures.append(dict(entry_id=ident, headword=head, error=str(exc)))
    report = dict(total=len(rows), ready=len(completed), unique_clips=len(used_clips),
                  bytes=sum((clips / name).stat().st_size for name in used_clips), counts=dict(stats), failures=failures)
    write(args.report, report)
    print(json.dumps({k: v for k, v in report.items() if k != "failures"}, ensure_ascii=False))
    if failures or len(completed) != len(rows) or not rows:
        print(json.dumps(failures[:15], ensure_ascii=False))
        raise SystemExit("Pronunciation index was not activated because coverage is incomplete.")
    if not args.sample:
        write(destination / "index.json", dict(format=FORMAT, entries=completed))


if __name__ == "__main__":
    main()
