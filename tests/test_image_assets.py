import json

from deci.challenge_bank import media_url
from deci.image_assets import image_digest, resolve_payload, verified_image
from game_fixtures import BOOK, IMAGE, UNIT
from test_animal_games import Player, app  # noqa: F401


def test_storage_rewrites_round_reads_and_idempotent_responses_without_touching_audio(app, tmp_path):
    player = Player(app)
    body = dict(book_id=BOOK, unit_id=UNIT, game="H02")
    old = player.call("rounds", body, key="stored-oss-round")
    clip = old["items"][0]["face"]["media"]
    digest = "a" * 64
    image = "https://deci-images.example/deci/images/" + digest + ".png"
    manifest = tmp_path / "oss.json"
    manifest.write_text(json.dumps({"version": 1, "images": {"backend": {IMAGE: image}}}), encoding="utf-8")
    app.config["DECI_IMAGE_MANIFEST"] = str(manifest)
    replayed = player.call("rounds", body, key="stored-oss-round")
    again = player.call("rounds/" + replayed["id"])
    for data in (replayed, again):
        face = data["items"][0]["face"]
        assert data["id"] == old["id"] and face["media"] == clip
        assert all(c["image_url"] == image for c in face["choices"])
    with app.app_context():
        assert media_url(IMAGE) and image_digest(IMAGE) == digest
        assert not media_url("https://[")
        assert not verified_image(image.replace("https://", "https://secret@"))
        sample = {"picture": IMAGE, "note": "old note " + IMAGE}
        assert resolve_payload(sample) == {"picture": image, "note": sample["note"]}
        assert sample["picture"] == IMAGE
        app.config['DECI_CDN_ORIGIN'] = 'https://cdn.example'
        assert resolve_payload(sample)['picture'] == image.replace('deci-images.example','cdn.example')
        app.config['DECI_CDN_ORIGIN'] = 'https://invalid.example/path'
        assert resolve_payload(sample)['picture'] == image


def test_admin_art_is_same_origin_css_with_exact_oss_image_origins(app, tmp_path):
    url = "https://deci-images.example/deci/images/" + "c" * 64 + ".svg"
    path = tmp_path / "oss.json"
    path.write_text(json.dumps({"version": 1, "images": {"backend": {"/deci/static/admin/orbit.svg": url}}}), encoding="utf-8")
    app.config["DECI_IMAGE_MANIFEST"] = str(path)
    client = app.test_client()
    art = client.get("/deci/admin-art.css")
    assert art.mimetype == "text/css" and url in art.get_data(as_text=True)
    assert "Set-Cookie" not in art.headers
    admin = client.get("/deci/admin/login")
    assert "img-src 'self' https://deci-images.example;" in admin.headers["Content-Security-Policy"]
