"""Schritt 9: Sicherheitswert pro kritischer Stelle. Nur was unter der Schwelle liegt,
landet beim Menschen. Bestimmte Claim-Typen gehen immer an Compliance."""
from . import llm, util, verify


def _claim_of(i, claims):
    for c in claims:
        if c["w0"] <= i <= c["w1"]:
            return c["id"]
    return None


def _context_score(c, words, cfg):
    """Optional (Gemini): Bedeutet der Claim allein dasselbe wie mit ±30 s Kontext?"""
    if not llm.available():
        return None
    ctx = [w for w in words if c["start"] - 30 <= w["start"] <= c["end"] + 30]
    r = llm.ask_json(
        "Bewerte, ob diese Aussage allein dieselbe Bedeutung hat wie im Zusammenhang. "
        "Antworte nur mit JSON {\"score\":0.0-1.0,\"reason\":\"ein Satz\"}.\n"
        f"Aussage: {c['text']}\nZusammenhang: {util.join_words(ctx)}", cfg)
    try:
        return max(0.0, min(1.0, float(r["score"]))), str(r.get("reason", ""))
    except Exception:
        return None


def word_groups(words_out, words, th):
    """Unsichere Wörter; aufeinanderfolgende mit derselben Alternative werden eine Stelle."""
    groups = []
    for wo in words_out:
        w = words[wo["i"]]
        if w["score"] >= th:
            continue
        g = groups[-1] if groups else None
        if g and g["idx"][-1] == w["i"] - 1 and w.get("alt") and words[g["idx"][-1]].get("alt") == w.get("alt"):
            g["idx"].append(w["i"])
            g["score"] = min(g["score"], w["score"])
        else:
            groups.append({"idx": [w["i"]], "t": wo["s"], "score": w["score"]})
    return groups


def build(st, info, words, claims, cfg):
    th = cfg["thresholds"]
    old = {it["id"]: it for it in st.get("review", [])}
    facts = {n for v in cfg.get("factsheet", {}).values() for n in util.numbers(str(v))}
    sel = [c for c in claims if c["id"] in st["claims"]]
    items = []

    for g in word_groups(info["words_out"], words, th["auto"]):
        heard_a = util.join_words([words[i] for i in g["idx"]])
        heard_b = words[g["idx"][0]].get("alt")
        nums = util.numbers(heard_a) + util.numbers(heard_b or "")
        match = next((n for n in nums if n in facts), None)
        items.append({"id": f"w{g['idx'][0]}", "kind": "wort", "words": g["idx"], "t": round(g["t"], 1),
                      "score": g["score"], "heard_a": heard_a, "heard_b": heard_b, "factsheet": match,
                      "claim": _claim_of(g["idx"][0], claims), "role": "cutter", "must": g["score"] < th["check"]})

    for seg in info["layout"]:
        if seg["conf"] < th["auto"]:
            items.append({"id": f"b{seg['t0']:.1f}", "kind": "bild", "t0": seg["t0"], "t1": seg["t1"],
                          "score": seg["conf"], "mode": seg["mode"], "role": "cutter",
                          "must": seg["conf"] < th["check"],
                          "hint": "Sprecher evtl. nicht sauber im Bild – bestätigen oder auf Split umstellen."})

    for c in sel:
        if c["type"] in cfg["hard_stop_types"] or c.get("advice"):
            why = "Nähe zur Anlageberatung" if c.get("advice") else c["type"]
            items.append({"id": f"c{c['id']}", "kind": "compliance", "claim": c["id"], "score": None,
                          "role": "compliance", "must": True, "hint": f"{why}: immer Compliance-Prüfung."})

    for iss in verify.check_clip(st["claims"], claims, cfg):
        items.append({"id": f"k{iss.get('claim', '')}", "kind": "kontext", "score": 0.0, "role": "cutter",
                      "must": True, "blocking": True, "hint": iss["text"]})

    texts = [c["text"] for c in info["subs"]] + [t for _, t in info["disclaimers"]]
    for z in verify.numbers_firewall(texts, words, cfg):
        items.append({"id": f"z{z['value']}", "kind": "zahl", "score": 0.0, "role": "cutter", "must": True,
                      "blocking": "Transkript" in z["text"], "hint": z["text"]})

    if sel:
        cs = _context_score(sel[0], words, cfg)
        if cs and cs[0] < th["auto"]:
            items.append({"id": "kki", "kind": "kontext", "score": round(cs[0], 2), "role": "cutter",
                          "must": cs[0] < th["check"], "hint": f"KI-Kontextprüfung: {cs[1]}"})

    approved = st.get("approvals", {}).get("compliance", {}).get("claims", {})
    hashes = {c["id"]: c["hash"] for c in sel}
    for it in items:
        if it.get("blocking"):
            it["status"] = "offen"
        elif it["kind"] == "compliance":
            ok = approved.get(it["claim"]) == hashes.get(it["claim"])
            it["status"] = "bestätigt" if ok else "offen"
        else:
            prev = old.get(it["id"])
            it["status"] = prev["status"] if prev else "offen"
    st["review"] = items
    return items


def summary(items):
    open_ = [i for i in items if i["status"] == "offen"]
    return len(open_), len(items)
