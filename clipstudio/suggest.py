"""Schritt 3: textbasierte Clip-Vorschläge, nur aus ganzen Claims.
Jeder Vorschlag läuft durch die Prüfschicht; was den Kontext verzerrt, wird aussortiert."""
from . import llm, util, verify


def _title(text):
    t = text.strip().rstrip("?.!")
    return t if len(t) <= 60 else t[:57].rsplit(" ", 1)[0] + " …"


def heuristic(claims, cfg):
    lo, hi = cfg["clip"]["min"], cfg["clip"]["max"]
    cands = []
    for i in range(len(claims)):
        for j in range(i, len(claims)):
            d = claims[j]["end"] - claims[i]["start"]
            if d > hi:
                break
            if d < lo:
                continue
            ids = [c["id"] for c in claims[i:j + 1]]
            score = 2.0 if claims[i]["type"] == "Frage" else 0.0
            score += sum(1 for c in claims[i:j + 1] if util.numbers(c["text"])) * 0.5
            score += 1.0 if claims[j]["type"] in ("Risikohinweis", "Fakt", "Einschätzung") else 0
            score -= 0.02 * abs(d - 40)
            score -= 3.0 * sum(1 for c in claims[i:j] if c["type"] == "Überleitung")  # Themenwechsel im Clip
            if claims[i]["type"] == "Überleitung":
                continue
            cands.append((score, i, j, ids))
    cands.sort(key=lambda x: -x[0])
    out, used = [], set()
    for score, i, j, ids in cands:
        if used & set(range(i, j + 1)):
            continue
        used |= set(range(i, j + 1))
        out.append({"title": _title(claims[i]["text"]), "claims": ids,
                    "reason": "Abgeschlossener Gedanke aus ganzen Claims in passender Länge."})
        if len(out) >= cfg["clip"]["count"] + 2:
            break
    return out


def from_llm(claims, cfg):
    listing = "\n".join(f"{c['id']} [{c['type']}, {c['end'] - c['start']:.0f}s]: {c['text']}" for c in claims)
    prompt = (
        f"Schlage {cfg['clip']['count'] + 1} Social-Media-Clips ({cfg['clip']['min']}–{cfg['clip']['max']} s) "
        "aus diesem Finanz-Webinar vor. Ein Clip besteht nur aus aufeinanderfolgenden ganzen Claims, ist ohne "
        "Vorwissen verständlich und hat einen starken Einstieg. Antworte nur mit JSON: "
        "{\"clips\":[{\"title\":\"…\",\"claims\":[\"C3\",\"C4\"],\"reason\":\"ein Satz\"}]}\n\nClaims:\n" + listing)
    r = llm.ask_json(prompt, cfg)
    try:
        return [{"title": c["title"], "claims": list(c["claims"]), "reason": c.get("reason", "")} for c in r["clips"]]
    except Exception:
        return None


def build(claims, cfg):
    raw = from_llm(claims, cfg) or heuristic(claims, cfg)
    kept, dropped = [], []
    for s in raw:
        issues = verify.check_clip(s["claims"], claims, cfg)
        d = verify.duration(s["claims"], claims)
        if issues:
            dropped.append(dict(s, issues=issues))
            continue
        if not (cfg["clip"]["min"] - 5 <= d <= cfg["clip"]["max"] + 5):
            dropped.append(dict(s, issues=[{"kind": "länge", "text": f"{d:.0f} s außerhalb der Ziel-Länge"}]))
            continue
        kept.append(dict(s, duration=round(d, 1)))
    kept = kept[:cfg["clip"]["count"]]
    for k, s in enumerate(kept):
        s["id"] = f"K{k + 1}"
    return kept, dropped
