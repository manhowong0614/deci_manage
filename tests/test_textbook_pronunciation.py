import json

from game_fixtures import BOOK, UNIT
from test_animal_games import Player, app  # noqa: F401
from test_profile_features import send
from vocab_fixture import BOOK as OFFICIAL_BOOK, textbook_fixture


def test_training_and_textbook_list_return_the_pronunciation_of_the_playable_clip(app, tmp_path):
    app.config["DECI_TEXTBOOK_PRONUNCIATION_DIR"] = str(tmp_path)
    p = Player(app)
    path = f"books/{BOOK}/units/{UNIT}?mode=free"
    word = p.call(path)["words"][0]
    clip = "a" * 24 + ".mp3"
    audio = tmp_path / "audio"
    audio.mkdir()
    data = b"ID3" + (b"reference audio fixture" * 20)
    (audio / clip).write_bytes(data)
    pronunciation = dict(pronunciations=[dict(ipa="kʌlə", label="教材音标", source="textbook")],
                         clip=clip, audio_ipa="ˈkʌlər", audio_locale="en-US", audio_source="synthetic")
    (tmp_path / "index.json").write_text(json.dumps({
        "format": "deci-textbook-pronunciation-v1",
        "entries": {
            word["id"]: dict(pronunciation, headword=word["headword"], gloss_zh=word["gloss_zh"]),
            "fixture-entry-1": dict(pronunciation, headword="colour", gloss_zh="颜色"),
            "fixture-entry-2": dict(pronunciation, headword="another term", gloss_zh="一些"),
        },
    }), encoding="utf-8")
    with app.app_context():
        textbook_fixture()
    train = p.call(path)["words"][0]
    listed = send(p, "/words?book_id=" + OFFICIAL_BOOK + "&unit_id=u1")["items"]
    for shown in (train, listed[0]):
        assert shown["phonetic"] == "ˈkʌlər"
        assert shown["pronunciations"] == pronunciation["pronunciations"]
        assert shown["audio_url"] == "/deci/textbook-audio/" + clip
        assert shown["audio_source"] == "synthetic"
    assert "audio_url" not in listed[1]  # Stale entry IDs cannot serve the wrong reading.
    browser = app.test_client()
    response = browser.get(train["audio_url"], headers={"Range": "bytes=0-8"})
    assert response.status_code == 206
    assert response.mimetype == "audio/mpeg" and response.data == data[:9]
    assert response.cache_control.public and response.cache_control.max_age > 0
    assert "Set-Cookie" not in response.headers
    assert browser.get("/deci/textbook-audio/index.json").status_code == 404
