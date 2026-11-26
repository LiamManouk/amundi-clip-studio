"""Schritt 2a: Transkript mit Finanz-Kontext, von zwei Modellen, Wort für Wort abgeglichen."""
import difflib
import os
import re

from . import util


def extract_audio(video, wav, rng=None):
    cmd = ["ffmpeg", "-y", "-v", "error"]
    if rng:
        cmd += ["-ss", f"{rng[0]:.3f}", "-t", f"{rng[1] - rng[0]:.3f}"]
    util.run(cmd + ["-i", video, "-vn", "-ac", "1", "-ar", "16000", wav])


def parse_range(text):
    """„05:00-12:30“ oder „300-750“ → (300.0, 750.0)"""
    def sec(x):
        parts = [float(p) for p in x.strip().split(":")]
        v = 0.0
        for p in parts:
            v = v * 60 + p
        return v
    a, b = text.split("-")
    a, b = sec(a), sec(b)
    if b <= a:
        raise ValueError("Ende muss nach dem Anfang liegen")
    return a, b


def _shift(words, off):
    return [dict(w, start=round(w["start"] + off, 3), end=round(w["end"] + off, 3)) for w in words]


def prompt_for(cfg):
    names = ", ".join(s["name"] for s in cfg["speakers"] if s.get("name"))
    p = f"{cfg['context']} Fachbegriffe: {', '.join(cfg['glossary'])}."
    if names:
        p += f" Sprecher: {names}."
    return p + " Zahlen als Ziffern, z. B. 0,12 %."


def run_asr(wav, model_name, cfg):
    """Ein Modell, Wörter mit Zeitstempel und Wahrscheinlichkeit."""
    from faster_whisper import WhisperModel
    print(f"  Transkribiere mit {model_name} (Finanz-Kontext aktiv) …")
    m = WhisperModel(model_name, device=cfg["asr"]["device"], compute_type=cfg["asr"]["compute_type"])
    kw = dict(language=cfg["language"], word_timestamps=True, initial_prompt=prompt_for(cfg),
              vad_filter=False, beam_size=5, condition_on_previous_text=False)
    try:
        segs, _ = m.transcribe(wav, hotwords=" ".join(cfg["glossary"]), **kw)
    except TypeError:  # ältere faster-whisper-Versionen ohne hotwords
        segs, _ = m.transcribe(wav, **kw)
    words = []
    for s in segs:
        for w in s.words or []:
            t = w.word.strip()
            if t:
                words.append({"w": t, "start": round(w.start, 3), "end": round(w.end, 3),
                              "p": round(float(w.probability), 3)})
    return words


def normalize(words, cfg):
    """Glossar-Schreibweisen vereinheitlichen, „Prozent“ nach Zahl zu „%“."""
    out = []
    for w in words:
        w = dict(w)
        core = w["w"].strip(",.;:!?")
        tail = w["w"][len(core):] if w["w"].startswith(core) else ""
        if core in cfg["normalize"]:
            w["w"] = cfg["normalize"][core] + tail
        if core.lower() == "prozent" and out and util.NUM.fullmatch(out[-1]["w"].strip(",.")):
            w["w"] = "%" + tail
        out.append(w)
    return out


def _key(t):
    return re.sub(r"[^\wäöüß%,]", "", t.lower())


def merge(a, b):
    """Wörter von Modell A behalten; wo Modell B anders gehört hat, Alternative merken
    und den Sicherheitswert halbieren."""
    sm = difflib.SequenceMatcher(a=[_key(x["w"]) for x in a], b=[_key(x["w"]) for x in b], autojunk=False)
    out = [dict(x, agree=True, alt=None) for x in a]
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        alt = " ".join(b[j]["w"] for j in range(j1, j2)) or None
        for i in range(i1, i2):
            out[i]["agree"] = False
            out[i]["alt"] = alt
    for i, w in enumerate(out):
        w["i"] = i
        w["score"] = round(w["p"] * (1.0 if w["agree"] else 0.5), 3)
    return out


def transcribe(video, proj_dir, cfg, import_a=None, import_b=None, rng=None):
    off = rng[0] if rng else 0.0
    if import_a:
        print("  Importiere vorbereitetes Transkript A")
        a = util.load(import_a)
    else:
        wav = os.path.join(proj_dir, "audio.wav")
        extract_audio(video, wav, rng)
        a = _shift(run_asr(wav, cfg["asr"]["model_a"], cfg), off)
    if import_b:
        print("  Importiere vorbereitetes Transkript B")
        b = util.load(import_b)
    elif import_a:
        b = a
    else:
        b = _shift(run_asr(os.path.join(proj_dir, "audio.wav"), cfg["asr"]["model_b"], cfg), off)
    a, b = normalize(a, cfg), normalize(b, cfg)
    util.save(os.path.join(proj_dir, "transcript_a.json"), a)
    util.save(os.path.join(proj_dir, "transcript_b.json"), b)
    words = merge(a, b)
    util.save(os.path.join(proj_dir, "words.json"), words)
    unsure = sum(1 for w in words if not w["agree"])
    print(f"  {len(words)} Wörter, {unsure} davon von den Modellen unterschiedlich gehört")
    return words
