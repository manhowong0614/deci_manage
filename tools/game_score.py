"""Render original, loopable instrumental game scores. Offline dependencies: numpy and imageio-ffmpeg."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import subprocess

import imageio_ffmpeg
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "instance/game-score"
RATE = 32000
# Tempo, tonic, beats in a bar, lead, accompaniment style, harmonic sequence,
# two-bar call, two-bar response. Scale degrees start at 1. Dots are rests.
SCORES = {
    "match": (108, 60, 4, "marimba", "skip", "16452541", "3.5.6..5", "2.3..1.."),
    "maze": (88, 62, 4, "pluck", "walk", "62514151", "3..2.5..", ".6.5..3."),
    "sorting": (104, 59, 4, "keys", "hop", "14516451", "1.35..2.", "3..6.5.."),
    "meaning-switch": (78, 65, 3, "felt", "sway", "16254151", "5..32.", "1...3."),
    "courier": (86, 60, 4, "felt", "air", "14251541", "1...5...", "..3...2."),
    "fireworks": (90, 57, 3, "glass", "air", "15641451", "3...5.", ".6...3"),
    "sound-scout": (74, 64, 4, "wood", "air", "62513651", "..3...2.", "1....5.."),
    "sound-spell": (72, 62, 4, "felt", "air", "16412541", "5....3..", "2...1..."),
    "listen-order": (84, 59, 4, "wood", "air", "14156251", "1...2.3.", "5.....3."),
    "mine": (98, 65, 4, "marimba", "hop", "16251451", "3.1.2.35", "..6.53.."),
    "detective": (82, 58, 4, "pluck", "walk", "64152651", "6..5.3..", ".2..1.3."),
    "word-vault": (80, 60, 4, "wood", "pulse", "62516451", "2..3..5.", "..3.2.1."),
    "word-rebuild": (94, 63, 4, "keys", "skip", "15642541", "1.2..35.", "6.5...3."),
    "radio": (68, 60, 4, "felt", "air", "14652541", "3......2", "1...5..."),
    "relay": (76, 57, 3, "keys", "air", "14256541", "1...3.", "..2.1."),
    "claw": (102, 62, 4, "pluck", "skip", "14612551", "5.6..53.", "2.3.1..."),
    "blocks": (96, 60, 4, "wood", "pulse", "14516251", "1.3.5..3", "6..5.2.."),
    "phrase-spotlight": (86, 59, 3, "glass", "sway", "15641451", ".3.5.6", "5..2.."),
    "phrase-edit": (84, 65, 4, "marimba", "walk", "16412551", "3.2.1...", "5..6..3."),
    "camera": (88, 60, 4, "keys", "walk", "14513651", "5...3.2.", "1.35..6."),
    "comic": (96, 57, 4, "marimba", "skip", "14251651", ".1.3.56.", "3..2.1.."),
    "sentence-canvas": (72, 63, 3, "felt", "sway", "16451251", "3..5..", "6.5..2"),
    "sentence-translate": (70, 62, 3, "wind", "sway", "14652541", "1..23.", "5...3."),
    "phrase-note": (78, 60, 3, "pluck", "sway", "16451451", "3.5..6", "..5.3."),
    "word-form": (90, 58, 4, "marimba", "pulse", "16254511", "1..1.3.5", "2...3.1."),
    "sentence-gap": (80, 64, 4, "felt", "walk", "14156251", "5..3..1.", ".2.5..3."),
    "sentence-repair": (76, 59, 4, "wood", "pulse", "16412541", "1.3..2..", "5...6.3."),
    "postcard": (66, 65, 3, "wind", "sway", "15641451", "5...6.", "3..2.1"),
    "double-context": (74, 60, 4, "keys", "walk", "62514651", "3...5.2.", "6..3..1."),
}
# Partial frequency, relative amplitude and decay. Treble stays gentle on small phone speakers.
VOICES = {
    "marimba": ((1, 1, 4.8), (3.99, .16, 16), (2, .10, 12)),
    "wood": ((1, 1, 6.5), (2, .32, 14), (3, .09, 19)),
    "felt": ((1, 1, 2.5), (2.003, .24, 4.3), (3.007, .08, 9), (1.003, .23, 3)),
    "keys": ((1, 1, 3.8), (2, .26, 6), (3, .13, 10), (5, .045, 15)),
    "glass": ((1, 1, 3.6), (2.01, .11, 8), (3.01, .085, 6), (1.006, .22, 5)),
    "pluck": ((1, 1, 5.4), (2, .4, 8), (3, .18, 13), (4, .08, 18)),
    "wind": ((1, 1, .8), (2, .10, 2), (3, .06, 4)),
    "pad": ((1, .66, .42), (1.004, .36, .55), (2, .105, 1)),
    "bass": ((1, .8, 3.3), (2, .33, 5), (3, .088, 6.5)),
}
SCALE = (0, 2, 4, 5, 7, 9, 11)
RHYTHMS = {
    "skip": ((0, 2.5), (.5, 2, 3.5), .075),
    "walk": ((0, 2), (1, 2.5), .018),
    "pulse": ((0, 2), (.5, 1.5, 3), 0),
    "sway": ((0,), (1, 2), .027),
    "hop": ((0, 1.5), (.5, 2.5, 3), .05),
    "air": ((0,), (), 0),
}


def tone(voice, midi, seconds):
    t = np.arange(max(1, round(seconds * RATE)), dtype=np.float32) / RATE
    freq = 440 * 2 ** ((midi - 69) / 12)
    if voice == "tap":
        return np.sin(2*np.pi*(85*t+2.5*(1-np.exp(-28*t))))*np.exp(-22*t)
    attack = {"wind": .065, "pad": .18, "bass": .024}.get(voice, .009)
    env = np.minimum(1, t / attack) * np.clip((seconds-t)/min(.15, seconds*.44), 0, 1)
    phase = 2*np.pi*freq*t
    if voice == "wind":
        phase += .085*np.sin(29*t)*np.minimum(t*4, 1)
    return env * sum(amp*np.sin(phase*multiple)*np.exp(-t*decay) for multiple, amp, decay in VOICES[voice])


def render(game):
    bpm, key, meter, voice, style, progression, call, response = SCORES[game]
    beat = 60 / bpm
    bars = 16
    # MPEG-1 Layer III stores 1152 samples per frame. Fit an exact cycle.
    size = round(bars*meter*beat*RATE/1152)*1152
    beat = size/(RATE*bars*meter)
    track = np.zeros(size, np.float32)
    rng = np.random.default_rng(int(sha256(game.encode()).hexdigest()[:8], 16))
    low, offbeats, swing = RHYTHMS[style]
    air = style == "air"

    def note(degree):
        return key + SCALE[(degree-1) % 7] + 12*((degree-1)//7)

    def add(at, instrument, pitch, duration, level):
        # All tails wrap in the time domain, including the last note and room reflections.
        start = round(at * beat * RATE)
        samples = tone(instrument, pitch, duration * beat) * level
        index = start % size
        n = min(len(samples), size-index)
        track[index:index+n] += samples[:n]
        if n < len(samples):
            track[:len(samples)-n] += samples[n:]

    for bar in range(bars):
        base = bar * meter
        root = int(progression[bar % 8])
        if bar in (8, 9):
            root = 4 if bar == 8 else 1
        chord = [note(root+offset) for offset in (0, 2, 4)]
        chord = sorted(p-12 if p >= key+7 else p for p in chord)
        for i, pitch in enumerate(chord):
            add(base+.012*i, "pad", pitch-12 if pitch >= key else pitch, meter+.24, .070 if air else .047)
        for i, offset in enumerate(low):
            pitch = note(root) - 24 + (7 if i and bar % 2 else 0)
            add(base+offset, "bass", pitch, 1.85 if not i else 1.05, .22 if not i else .12)
        for i, offset in enumerate(offbeats):
            delay = swing if offset%1 else 0
            pitch = chord[(bar+i)%3]
            add(base+offset+delay, "felt" if voice != "felt" else "pluck", pitch, .83, .106 + .016*(i%2))
        if style in ("hop","pulse","skip") and bar not in (7, 15):
            add(base, "tap", 0, .35, .113)
            add(base+2, "tap", 0, .28, .056)
        # Call, response, contrasting middle and a cadence with breathing room.
        phrase = call if bar % 4 in (0, 3) else response
        if bar in (3, 11, 15):
            phrase = "3." + ("."*(meter*2-2)) if bar == 3 else "1" + "."*(meter*2-1)
        if bar in (7, 10) or (air and bar%4==2):
            continue
        for i, digit in enumerate(phrase):
            if digit == ".":
                continue
            d = int(digit)
            if 8 <= bar < 12:
                d = {1:3, 2:5, 3:6, 5:3, 6:5}[d]
            # Anchor downbeats to the closest chord tone and leave offbeats pentatonic.
            pitch = note(d)
            if i == 0:
                pitch = min([p+octave for p in chord for octave in (0, 12)], key=lambda p:abs(p-pitch))
            gap = next((j for j,c in enumerate(phrase[i+1:],1) if c != "."), 4)
            scale = .72 if air else 1
            add(base+i/2+(swing if i%2 else 0)+rng.uniform(0,.012), voice, pitch,
                min(1.7, gap*.44) if voice=="wind" else min(1.9,.55+gap*.42),
                (.245 if not i else .187)*scale*rng.uniform(.90,1.04))
    track += np.roll(track, int(.145*RATE))*.089 + np.roll(track, int(.272*RATE))*.048
    # Join at a zero crossing. Smooth the few milliseconds of encoder padding.
    track = np.roll(track, -int(np.argmin(abs(track[:400]))))
    ramp = np.linspace(0,1,round(RATE*.009))
    track[:len(ramp)] *= ramp
    track[-len(ramp):] *= ramp[::-1]
    yield "music", track, -21 if not air else -24
    for name, degrees, gap in [("correct",(3,5),.075),("incorrect",(3,2),.098),
                               ("clear",(1,3,5),.09),("clap",(1,3,5,8),.118)]:
        gap *= 92/bpm
        bell = "felt" if name == "incorrect" else voice
        cue = np.zeros(int(np.ceil(RATE*(gap*(len(degrees)-1)+.38)/1152))*1152,np.float32)
        for pos, degree in enumerate(degrees):
            n = round(pos*gap*RATE)
            samples = tone(bell, note(degree)-(12 if name=="incorrect" else 0), .37)
            cue[n:n+len(samples)] += samples*(1-.12*pos)
        yield name, cue, -22 if name=="incorrect" else -19


def produce(game):
    manifest = {}
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    for name, samples, target in render(game):
        gain = min(.76/abs(samples).max(), 10**(target/20)/np.sqrt(np.mean(samples**2)))
        pcm = (samples*gain).astype("<f4").tobytes()
        file = OUT/f"{game}-{name}.mp3"
        cmd = [ffmpeg, "-v","error","-y","-f","f32le","-ar",str(RATE),"-ac","1","-i","pipe:0",
               "-map_metadata","-1","-codec:a","libmp3lame","-b:a","80k","-threads","1",str(file)]
        subprocess.run(cmd, input=pcm, check=True)
        sound = subprocess.check_output([ffmpeg,"-v","error","-i",str(file),"-f","f32le","pipe:1"])
        check = np.frombuffer(sound, "<f4")
        rms = float(20*np.log10(np.sqrt(np.mean(check**2))))
        assert len(check)==len(samples) and abs(check).max()<.9 and -30<rms<-15, (file, len(check), len(samples), rms)
        if name=="music":
            assert abs(check[0]-check[-1]) < .005
        data = file.read_bytes()
        manifest[name] = dict(file=file.name, size=len(data), seconds=round(len(check)/RATE,3),
                              rms_db=round(rms,2), peak=round(float(abs(check).max()),3), sha256=sha256(data).hexdigest())
    print(game, manifest["music"]["seconds"], manifest["music"]["rms_db"], flush=True)
    return game, manifest


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True, parents=True)
    with ThreadPoolExecutor(max_workers=3) as tasks:
        results = dict(tasks.map(produce, SCORES))
    assert len({r["music"]["sha256"] for r in results.values()}) == len(SCORES) == 29
    (OUT/"manifest.json").write_text(json.dumps(results, indent=2), encoding="utf8")
