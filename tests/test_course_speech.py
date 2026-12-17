"""Title expansions must retain word boundaries and distinguish titles from initials."""

import pytest

from tools.release_course_practice import spoken_text, textbook_utterance


@pytest.mark.parametrize(('written', 'spoken'), [
    ('MR', 'mister'), ('Mr.', 'mister'), ('MR. WHITE', 'mister WHITE'),
    ('Hello, Mr Li!', 'Hello, mister Li!'), ('Mrs. Green', 'missus Green'),
    ('MRS GREEN', 'missus GREEN'), ('Ms Wang', 'miz Wang'),
    ('Dr. Brown', 'doctor Brown'), ('OK', 'okay'),
    ('M R', 'M R'), ('MRSA', 'MRSA'), ('MrsGreen', 'MrsGreen'),
    ('Mr.Smith', 'mister Smith'),
    ('take care of sb.', 'take care of somebody'),
    ('do sth.', 'do something'),
    ('PE', 'P E'), ('watch TV', 'watch T V'), ('the USA', 'the U S A'),
    ('IT', 'I T'), ('it', 'it'), ('the USSR','the U S S R'),
    ('I am happy.', 'I am happy.'), ('a.m.', 'A M'),
])
def test_titles(written, spoken):
    assert spoken_text(written) == spoken


@pytest.mark.parametrize(('written', 'spoken'), [
    ('MR', 'mister'), ('MR (mixed reality)', 'M R, mixed reality'),
    ('Mr Jenkins', 'mister Jenkins'), ('EQ and IQ', 'E Q and I Q'),
    ('compare … with/to …', 'compare something with something, or compare something to something'),
    ('range from ... to ...', 'range from something to something'),
    ('good/bad-tempered', 'good-tempered, or bad-tempered'),
    ("help sb to one's feet", 'help somebody to their feet'),
    ('set sb / sth apart', 'set somebody apart, or set something apart'),
    ('take ... for granted', 'take something for granted'),
    ('in good / bad shape', 'in good shape, or in bad shape'),
    ('PhD (Doctor of Philosophy)', 'P H D, Doctor of Philosophy'),
    ('AD', 'A D'), ('ad', 'ad'), ('BBQ', 'barbecue'), ('vol.', 'volume'),
    ('take … into account', 'take something into account'),
    ('keep pace with sb./sth.', 'keep pace with somebody or something'),
    ('in the short/long term', 'in the short term, or in the long term'),
])
def test_glossary_readings(written, spoken):
    assert textbook_utterance(written) == spoken


def test_windows_pcm_is_wrapped_as_a_playable_wav(monkeypatch):
    from base64 import b64encode
    import io
    import json
    from pathlib import Path
    from types import SimpleNamespace
    import wave
    from tools import release_course_practice as speech

    uploaded=[]
    pcm=b'\x10\x00'*4000
    def render(command,**kwargs):
        plan=json.loads(Path(command[-1]).read_text(encoding='utf-8'))
        assert [row['text'] for row in plan]==['mister','missus Green']
        return SimpleNamespace(stdout='\n'.join(json.dumps(dict(id=row['id'],audio=b64encode(pcm).decode())) for row in plan))
    class Store:
        def put_verified(self,key,data,mime):
            assert mime=='audio/wav'
            with wave.open(io.BytesIO(data)) as clip:
                assert (clip.getnchannels(),clip.getsampwidth(),clip.getframerate())==(1,2,16000)
                assert clip.readframes(4000)==pcm
            uploaded.append(key)
    monkeypatch.setattr(speech,'sys',SimpleNamespace(platform='win32'))
    monkeypatch.setattr(speech.subprocess,'run',render)
    assets=speech.voice_assets(Store(),'test-edition',['MR','Mr.','Mrs. Green'])
    assert len(uploaded)==2
    assert assets['MR']['id']==assets['Mr.']['id']
