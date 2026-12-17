from array import array
from hashlib import sha256
import io
import wave

from deci import audio_assets, challenge_bank
from deci.h04_audio import CARRIERS, RATE, assemble, forms_for, key_for, plan_for, read_audio


def word(id, term, tier):
    return dict(id=id, headword=term, gloss_zh="教材词义", word_tier=tier)


def test_plan_keeps_all_recorded_targets_attached_to_their_original_unit():
    w = [word("a", "campus", "basic"), word("b", "schedule", "core"), word("c", "application", "stretch")]
    plan = plan_for([dict(book_id="b", unit_id="1", words=w)])
    assert plan["units"][0]["words"] == w
    assert {x["text"] for x in plan["jobs"]} == {*CARRIERS, "campus", "schedule", "application"}


def test_extracted_audio_bounds_match_wav_frames_and_only_one_candidate_grades_correct(tmp_path, monkeypatch):
    words = [word("a", "campus", "basic"), word("b", "schedule", "core"), word("c", "application", "stretch")]
    speech = {
        key_for(label): array("h", [value] * (RATE // 4))
        for value, label in enumerate((*CARRIERS, "campus", "schedule", "application"), 601)
    }
    wav, slots, duration = assemble(words, speech)
    with wave.open(io.BytesIO(wav)) as f:
        assert f.getframerate() == RATE and f.getnframes() * 1000 / RATE == duration
        clips = array("h")
        clips.frombytes(f.readframes(f.getnframes()))
    for word_, (start, end) in zip(words, slots):
        played = clips[start * RATE // 1000 : end * RATE // 1000]
        assert played == speech[key_for(word_["headword"])]
    digest = sha256(wav).hexdigest()
    name = digest[:24] + ".wav"
    manifest = tmp_path / "oss-audio.tsv"
    manifest.write_text(f"assets/h04/{name}\t{digest}\t{len(wav)}\n")
    monkeypatch.setattr(audio_assets, "INDEX", manifest)
    monkeypatch.setattr("deci.h04_audio.read_clip", lambda path: wav)
    assert read_audio(tmp_path / name)
    built = forms_for(words, slots, duration, name)
    for wid, original in built.items():
        focus = next(w["headword"] for w in words if w["id"] == wid)
        for face in original:
            challenge_bank.validate_form(face)
            assert focus in face["face"]["prompt"]
            correct, wrong = (
                face["answer"]["segment"],
                next(o["id"] for o in face["face"]["segments"] if o["id"] != face["answer"]["segment"]),
            )
            assert challenge_bank.grade(face, {"choice_id": correct}) == "correct"
            assert challenge_bank.grade(face, {"choice_id": wrong}) == "incorrect"
            assert challenge_bank.grade(face, {"bounds": face["answer"]["target"]}) == "correct"
