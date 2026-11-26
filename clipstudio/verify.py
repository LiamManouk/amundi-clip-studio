"""Prüfschicht: jede Clip-Version wird gegen die Claim-Bibliothek geprüft.
Deterministisch (keine KI): Schnittgrenzen, Kontext-Anker, Zahlen-Firewall."""
import re

from . import util

DEPENDENT = re.compile(r"^(und|aber|also|ja|nein|genau|deshalb|dann|allerdings|trotzdem|das heißt|sondern|außer|"
                       r"dafür|dadurch|daher|darum)\b", re.I)


def claim_at(t, claims):
    for c in claims:
        if c["start"] - 0.05 < t < c["end"] + 0.05:
            return c
    return None


def on_boundary(t, claims, tol=0.35):
    """Liegt ein Schnitt zwischen zwei Claims (oder in der Lücke davor/danach)?"""
    c = claim_at(t, claims)
    if c is None:
        return True
    return abs(t - c["start"]) <= tol or abs(t - c["end"]) <= tol


def cut_issue(t, claims, words, side):
    """Beschreibt, was ein Schnitt bei t innerhalb eines Claims abtrennen würde."""
    c = claim_at(t, claims)
    if c is None or on_boundary(t, claims):
        return None
    span = words[c["w0"]:c["w1"] + 1]
    lost = [w for w in span if (w["end"] <= t if side == "start" else w["start"] >= t)]
    return {"kind": "schnitt", "claim": c["id"], "lost": util.join_words(lost),
            "text": f"Schnitt würde Claim {c['id']} trennen: „{util.join_words(lost)}“ fiele weg."}


def check_clip(ids, claims, cfg):
    """Kontext-Anker: Ist der Clip aus vollständigen, zusammenhängenden Claims und allein verständlich?"""
    by = {c["id"]: k for k, c in enumerate(claims)}
    idx = [by[i] for i in ids if i in by]
    issues = []
    if not idx or idx != list(range(idx[0], idx[0] + len(idx))):
        return [{"kind": "kontext", "text": "Claims sind nicht zusammenhängend."}]
    first, last = claims[idx[0]], claims[idx[-1]]
    if DEPENDENT.match(first["text"]):
        issues.append({"kind": "kontext", "claim": first["id"],
                       "text": f"Einstieg „{first['text'][:40]}…“ hängt am Satz davor."})
    if idx[0] > 0 and claims[idx[0] - 1]["type"] == "Frage" and first["type"] != "Frage" \
            and first["start"] - claims[idx[0] - 1]["end"] < 3:
        issues.append({"kind": "kontext", "claim": first["id"],
                       "text": f"Antwort ohne Frage: Claim {claims[idx[0] - 1]['id']} gehört davor."})
    if re.search(r"[,:;]$", last["text"]):
        issues.append({"kind": "kontext", "claim": last["id"], "text": "Clip endet mitten im Gedanken."})
    if last["type"] == "Frage":
        issues.append({"kind": "kontext", "claim": last["id"], "text": "Clip endet mit einer offenen Frage."})
    return issues


def numbers_firewall(texts, words, cfg, ids=None, claims=None):
    """Jede Zahl in Untertitel, Einblendung oder Text muss im Transkript stehen.
    Prozentangaben werden zusätzlich gegen das Factsheet geprüft, falls hinterlegt."""
    heard = set()
    for w in words:
        heard.update(util.numbers(w["w"]))
    facts = {n for v in cfg.get("factsheet", {}).values() for n in util.numbers(str(v))}
    out = []
    for t in texts:
        for n in util.numbers(t):
            if n not in heard:
                out.append({"kind": "zahl", "value": n, "ok": False, "text": f"Zahl {n} steht nicht im Transkript."})
        for m in re.finditer(r"(\d+(?:[.,]\d+)?)\s*%", t):
            n = m.group(1).replace(".", ",")
            if facts and n not in facts:
                out.append({"kind": "zahl", "value": n, "ok": False, "text": f"{n} % passt zu keinem Factsheet-Wert."})
    return out


def duration(ids, claims):
    sel = [c for c in claims if c["id"] in ids]
    return sel[-1]["end"] - sel[0]["start"] if sel else 0
