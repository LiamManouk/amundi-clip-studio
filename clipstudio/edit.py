"""Schritt 6/7: Feedback des Cutters umsetzen – und jeden Vorschlag durch die Prüfschicht schicken.
Ein zeitbasierter Schnitt, der einen Claim trennt, wird verworfen und an einer Claim-Grenze ersetzt."""
import re

from . import llm, util, verify


def interpret(text, cfg, duration):
    prompt = (
        "Übersetze das Feedback eines Video-Cutters zu einem Social-Media-Clip in Bearbeitungsschritte. "
        f"Der Clip ist {duration:.0f} s lang. Erlaubte Schritte (nur JSON): "
        "{\"ops\":[{\"op\":\"shorten\",\"seconds\":6} | {\"op\":\"trim_start\",\"seconds\":3} | "
        "{\"op\":\"trim_end\",\"seconds\":3} | {\"op\":\"style\",\"size\":\"large|normal\",\"box\":true,"
        "\"highlight\":true,\"logo\":\"left|right\"} | {\"op\":\"split\"}]}. Inhalt wird nie umformuliert.\n"
        f"Feedback: {text}")
    r = llm.ask_json(prompt, cfg)
    if r and isinstance(r.get("ops"), list):
        return r["ops"]
    l = text.lower()
    ops = []
    secs = re.search(r"(\d+)\s*(s|sek)", l)
    secs = int(secs.group(1)) if secs else max(3, round(duration * 0.18))
    if re.search(r"einstieg|anfang|später (an|ein)", l) and re.search(r"kürz|später|weg", l):
        ops.append({"op": "trim_start", "seconds": secs})
    elif re.search(r"ende|schluss", l) and re.search(r"kürz|früher|weg", l):
        ops.append({"op": "trim_end", "seconds": secs})
    elif re.search(r"kürzer|kürzen|zu lang|straff", l):
        ops.append({"op": "shorten", "seconds": secs})
    style = {}
    if re.search(r"größer|grösser|lesbar", l): style["size"] = "large"
    if re.search(r"kleiner", l): style["size"] = "normal"
    if re.search(r"hintergrund|box|kontrast", l): style["box"] = True
    if re.search(r"hervorheb|gelb|farbig|markier", l): style["highlight"] = True
    if "logo" in l: style["logo"] = "left" if "links" in l else "right"
    if style:
        ops.append({"op": "style", **style})
    if re.search(r"split|beide (im bild|zeigen)|geteilt", l):
        ops.append({"op": "split"})
    return ops


def _bounds(ids, claims):
    sel = [c for c in claims if c["id"] in ids]
    return sel[0]["start"], sel[-1]["end"]


def _repair(ids, target, claims, cfg):
    """Gleiche Kürzung, aber nur an Claim-Grenzen: ganze Claims vorn oder hinten weglassen."""
    by = {c["id"]: c for c in claims}
    full = verify.duration(ids, claims)
    best = None
    for k in range(1, len(ids)):
        for cand, where in ((ids[:len(ids) - k], "hinten"), (ids[k:], "vorn")):
            if verify.check_clip(cand, claims, cfg):
                continue
            new = verify.duration(cand, claims)
            if new < 5:  # kürzer ergibt keinen sinnvollen Clip; unter der Ziel-Länge wird gewarnt
                continue
            dropped = [i for i in ids if i not in cand]
            bonus = -2 if all(by[i]["type"] == "Überleitung" for i in dropped) else 0
            score = abs((full - new) - target) + bonus
            if best is None or score < best[0]:
                best = (score, cand, dropped, where)
    return best


def apply(st, text, claims, words, cfg):
    ids = list(st["claims"])
    s, e = _bounds(ids, claims)
    dur = e - s
    ops = interpret(text, cfg, dur)
    entry = {"feedback": text, "ops": ops, "steps": []}
    changed_content = False
    for op in ops:
        kind = op.get("op")
        if kind in ("shorten", "trim_start", "trim_end"):
            secs = float(op.get("seconds") or max(3, dur * 0.18))
            side = "end" if kind == "trim_end" else "start"
            cut = (e - secs) if side == "end" else (s + secs)
            step = {"proposal": f"{'Ende' if side == 'end' else 'Einstieg'} um {secs:.0f} s kürzen (Schnitt bei {cut - s:.1f} s)"}
            issue = verify.cut_issue(cut, claims, words, side)
            if issue is None:
                cand = [i for i in ids if (side == "start" and next(c for c in claims if c["id"] == i)["start"] >= cut - 0.35)
                        or (side == "end" and next(c for c in claims if c["id"] == i)["end"] <= cut + 0.35)]
                issues = verify.check_clip(cand, claims, cfg) if cand else [{"text": "Clip wäre leer."}]
                if not issues:
                    new = verify.duration(cand, claims)
                    step.update(accepted=True, result=f"{dur:.0f} s → {new:.0f} s")
                    if new < cfg["clip"]["min"]:
                        step["warning"] = f"{new:.0f} s liegt unter der Ziel-Länge von {cfg['clip']['min']} s."
                    ids = cand; changed_content = True
                    entry["steps"].append(step); continue
                issue = issues[0]
            step.update(accepted=False, reason=issue["text"])
            fix = _repair(ids, secs, claims, cfg)
            if fix:
                _, cand, dropped, where = fix
                new = verify.duration(cand, claims)
                step["repair"] = (f"An Claim-Grenze gekürzt: {dur:.0f} s → {new:.0f} s. "
                                  f"Entfällt ganz ({where}): {', '.join(dropped)}.")
                if new < cfg["clip"]["min"]:
                    step["warning"] = f"{new:.0f} s liegt unter der Ziel-Länge von {cfg['clip']['min']} s."
                ids = cand; changed_content = True
            else:
                step["repair"] = "Keine Kürzung möglich, ohne einen Claim zu trennen. Clip bleibt unverändert."
            entry["steps"].append(step)
        elif kind == "style":
            style = {k: v for k, v in op.items() if k != "op"}
            st.setdefault("style", {}).update(style)
            entry["steps"].append({"proposal": "Gestaltung: " + ", ".join(f"{k}={v}" for k, v in style.items()),
                                   "accepted": True, "result": "Claims unverändert, Siegel bleibt"})
        elif kind == "split":
            st["force_split"] = [[s - 1, e + 1]]
            entry["steps"].append({"proposal": "Split oben/unten", "accepted": True, "result": "Claims unverändert"})
    if not ops:
        entry["steps"].append({"proposal": "Feedback nicht verstanden", "accepted": False,
                               "reason": "Bitte konkreter formulieren, z. B. „ein bisschen kürzer“ oder „Untertitel größer“."})
    st["claims"] = ids
    st.setdefault("history", []).append(entry)
    if changed_content:
        st["approvals"] = {}
    return entry
