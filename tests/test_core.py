"""Kernlogik ohne Video und ohne KI: python -m pytest -q"""
import copy
import os

import pytest

from clipstudio import claims as C
from clipstudio import config, edit, render, review, transcribe, util, verify

os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("GOOGLE_API_KEY", None)


def W(text, t=0.0, p=0.97, step=0.4, gap=0.05):
    out = []
    for tok in text.split():
        out.append({"w": tok, "start": round(t, 2), "end": round(t + step, 2), "p": p})
        t += step + gap
    return out


@pytest.fixture
def cfg():
    c = config.load()
    c["clip"] = {"min": 8, "max": 30, "count": 3}
    c["factsheet"] = {"TER": "0,12 %"}
    return c


def event(cfg):
    """Frage, Antwort, Prognose mit Bedingung, Kosten mit Zahl, Überleitung."""
    lines = [(0, "Lohnt sich ein ETF-Sparplan auch bei schwankenden Märkten?"),
             (4, "Ein ETF bündelt viele Einzelwerte und streut damit das Risiko."),
             (9, "Wenn die Zinsen weiter sinken, dürften Anleihen wieder attraktiver werden."),
             (15, "Die laufenden Kosten liegen bei 0,12 Prozent pro Jahr."),
             (20, "Danke, das war sehr anschaulich.")]
    a = [w for t, l in lines for w in W(l, t)]
    b = copy.deepcopy(a)
    for w in b:
        if w["w"] == "0,12":
            w["w"] = "0,20"
    a, b = transcribe.normalize(a, cfg), transcribe.normalize(b, cfg)
    words = transcribe.merge(a, b)
    return words, C.build(words, cfg)


def test_prozent_wird_normalisiert(cfg):
    w = transcribe.normalize(W("bei 0,12 Prozent pro Jahr."), cfg)
    assert util.join_words(w) == "bei 0,12 % pro Jahr."


def test_abweichung_der_modelle_senkt_wert(cfg):
    words, _ = event(cfg)
    w = next(x for x in words if x["w"] == "0,12")
    assert w["agree"] is False and w["alt"] == "0,20" and w["score"] < 0.6
    assert all(x["agree"] for x in words if x["w"] != "0,12")


def test_claims_typen_und_disclaimer(cfg):
    _, cl = event(cfg)
    types = [c["type"] for c in cl]
    assert types == ["Frage", "Risikohinweis", "Prognose", "Produktbezug", "Überleitung"]
    assert cl[2]["disclaimer"] == "Prognose" and cl[3]["disclaimer"] == "Produktbezug"
    assert cl[3]["text"].endswith("0,12 % pro Jahr.")


def test_saetze_ohne_satzzeichen_werden_getrennt(cfg):
    words = W("das ist ein langer satz ohne punkt") + W("und hier geht es weiter", t=10)
    assert len(C.sentences(words)) == 2


def test_aehm_steht_nicht_im_claim(cfg):
    words = transcribe.merge(W("Wer investiert, kauft ähm mehr Anteile."), W("Wer investiert, kauft ähm mehr Anteile."))
    assert C.build(words, cfg)[0]["text"] == "Wer investiert, kauft mehr Anteile."


def test_schnitt_im_claim_wird_erkannt(cfg):
    words, cl = event(cfg)
    c = cl[2]
    issue = verify.cut_issue(c["start"] + 1.5, cl, words, "start")
    assert issue and issue["claim"] == c["id"] and "Wenn die Zinsen" in issue["lost"]
    assert verify.cut_issue(c["start"] - 0.1, cl, words, "start") is None


def test_antwort_ohne_frage(cfg):
    _, cl = event(cfg)
    issues = verify.check_clip([cl[1]["id"]], cl, cfg)
    assert any("Antwort ohne Frage" in i["text"] for i in issues)
    assert verify.check_clip([cl[0]["id"], cl[1]["id"]], cl, cfg) == []


def test_nicht_zusammenhaengend(cfg):
    _, cl = event(cfg)
    assert verify.check_clip([cl[0]["id"], cl[2]["id"]], cl, cfg)


def test_zahlen_firewall(cfg):
    words, _ = event(cfg)
    assert verify.numbers_firewall(["liegen bei 0,12 % pro Jahr"], words, cfg) == []
    bad = verify.numbers_firewall(["Rendite von 7 %"], words, cfg)
    assert any("Transkript" in b["text"] for b in bad)


def test_kuerzen_wird_verworfen_und_an_grenze_repariert(cfg):
    words, cl = event(cfg)
    st = {"claims": [cl[2]["id"], cl[3]["id"], cl[4]["id"]], "style": {}}
    entry = edit.apply(st, "ein bisschen kürzer", cl, words, cfg)
    step = entry["steps"][0]
    assert step["accepted"] is False and "trennen" in step["reason"]
    assert cl[4]["id"] not in st["claims"]                 # Überleitung fällt weg
    assert st["claims"] == [cl[2]["id"], cl[3]["id"]]      # Prognose bleibt vollständig


def test_gestaltung_aendert_keine_claims(cfg):
    words, cl = event(cfg)
    ids = [cl[0]["id"], cl[1]["id"]]
    st = {"claims": list(ids), "style": {}, "approvals": {"compliance": {}}}
    edit.apply(st, "Untertitel größer und Logo rechts", cl, words, cfg)
    assert st["claims"] == ids and st["style"]["size"] == "large" and st["style"]["logo"] == "right"
    assert st["approvals"] == {"compliance": {}}           # Siegel bleibt


def test_aehm_und_pausen_werden_geschnitten(cfg):
    words = W("Das ist ähm gut.") + W("Weiter geht es.", t=4)
    keep, stats = render.keep_intervals(0, 6, words, cfg)
    assert stats["aehm"] == 1 and stats["pausen"] == 1
    aehm = words[2]
    assert all(not (a < aehm["start"] + 0.01 and b > aehm["end"] - 0.01) for a, b in keep)
    for w in words:
        if w["w"] != "ähm":
            assert any(a <= w["start"] + 1e-6 and w["end"] <= b + 1e-6 for a, b in keep), w


def test_untertitel_zeilen_passen(cfg):
    out = [{"w": t, "s": i * 0.3, "e": i * 0.3 + 0.25} for i, t in
           enumerate("Die laufenden Kosten unseres Beispiel-ETFs liegen bei 0,12 % pro Jahr.".split())]
    for style in ({}, {"size": "large"}):
        lim = render.line_limit(style)
        for c in render.cues(out, 2 * lim):
            assert all(len(ln) <= lim + 8 for ln in render._two_lines(c["text"], lim))


def test_review_gruppiert_und_koppelt_freigabe(cfg):
    words, cl = event(cfg)
    ids = [cl[2]["id"], cl[3]["id"]]
    st = {"claims": ids, "review": [], "approvals": {}}
    wo = [{"i": w["i"], "s": w["start"], "e": w["end"], "w": w["w"]} for w in words if cl[2]["w0"] <= w["i"] <= cl[3]["w1"]]
    info = {"words_out": wo, "layout": [{"t0": 0, "t1": 10, "mode": "single", "faces": [], "conf": 1.0}],
            "subs": [{"text": cl[3]["text"]}], "disclaimers": [("Basis", cfg["disclaimers"]["Basis"])]}
    items = review.build(st, info, words, cl, cfg)
    wort = [i for i in items if i["kind"] == "wort"]
    assert len(wort) == 1 and wort[0]["factsheet"] == "0,12"
    comp = [i for i in items if i["kind"] == "compliance"]
    assert {i["claim"] for i in comp} == set(ids) and all(i["status"] == "offen" for i in comp)
    st["approvals"] = {"compliance": {"claims": {c["id"]: c["hash"] for c in cl if c["id"] in ids}}}
    items = review.build(st, info, words, cl, cfg)
    assert all(i["status"] == "bestätigt" for i in items if i["kind"] == "compliance")


def test_disclaimer_der_endcard(cfg):
    _, cl = event(cfg)
    d = render.disclaimers_for([cl[2]["id"], cl[3]["id"]], cl, cfg)
    assert [t for t, _ in d] == ["Basis", "Prognose", "Produktbezug", "KI"]


def test_whisper_pfad_mit_ausschnitt(cfg, tmp_path, monkeypatch):
    """Echter Code-Pfad von transcribe() mit gefälschtem Whisper-Modell (ohne Download)."""
    import types
    import faster_whisper

    class FakeModel:
        def __init__(self, name, **kw):
            self.name = name

        def transcribe(self, wav, **kw):
            assert "ETF" in kw["initial_prompt"] and "ETF" in kw["hotwords"] and kw["word_timestamps"]
            val = "0,12" if self.name == cfg["asr"]["model_a"] else "0,20"
            ws = [types.SimpleNamespace(word=f" {t}", start=i * 0.4, end=i * 0.4 + 0.3, probability=0.9)
                  for i, t in enumerate(["Kosten", "von", val, "Prozent."])]
            return iter([types.SimpleNamespace(words=ws)]), None

    monkeypatch.setattr(faster_whisper, "WhisperModel", FakeModel)
    monkeypatch.setattr(transcribe, "extract_audio", lambda *a, **k: None)
    words = transcribe.transcribe("x.mp4", str(tmp_path), cfg, rng=(100.0, 110.0))
    assert util.join_words(words) == "Kosten von 0,12 %."
    assert words[0]["start"] == 100.0                      # Zeitstempel auf das Gesamtvideo verschoben
    assert words[2]["alt"] == "0,20" and not words[2]["agree"]


def test_ki_claims_werden_geprueft(cfg, monkeypatch):
    """Gemini-Antwort mit fehlendem Satz wird verworfen; gültige Antwort wird übernommen."""
    from clipstudio import llm
    words, _ = event(cfg)
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "ask_json", lambda p, c: {"claims": [{"sentences": [0], "type": "Frage"}]})
    cl = C.build(words, cfg)
    assert len(cl) == 5                                   # Rückfall auf Regeln, nichts verloren
    good = {"claims": [{"sentences": [0, 1], "type": "Frage"}, {"sentences": [2], "type": "Prognose"},
                       {"sentences": [3], "type": "Produktbezug"}, {"sentences": [4], "type": "Überleitung"}]}
    monkeypatch.setattr(llm, "ask_json", lambda p, c: good)
    cl = C.build(words, cfg)
    assert len(cl) == 4 and cl[0]["text"].startswith("Lohnt sich") and cl[0]["text"].endswith("Risiko.")


def test_begleittext_braucht_belege(cfg):
    from clipstudio import briefing
    _, cl = event(cfg)
    sel = cl[2:4]
    ok = f"Sinkende Zinsen könnten Anleihen stützen [{sel[0]['id']}]. Die Kosten: 0,12 % [{sel[1]['id']}]."
    assert briefing._pinned_ok(ok, sel) == []
    assert briefing._pinned_ok("Die Rendite liegt bei 7 % [" + sel[1]["id"] + "].", sel)
    assert briefing._pinned_ok("Ein Satz ohne Beleg.", sel)


def test_kurzfassung_nimmt_bezugssatz_mit(cfg):
    from clipstudio import briefing
    words = transcribe.merge(W("Die Zinsen sinken."), W("Die Zinsen sinken."))
    words2 = W("Deshalb steigen Anleihen.", t=3)
    for k, w in enumerate(words2):
        w.update(i=len(words) + k, agree=True, alt=None, score=0.97)
    allw = words + words2
    cl = C.build(allw, cfg)
    sel = briefing.pick_claims([cl[1]], cl, cfg)
    assert [c["id"] for c in sel] == [cl[0]["id"], cl[1]["id"]]
