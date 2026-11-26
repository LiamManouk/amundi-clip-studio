"""Priorität 2: Audio-Kurzfassung (2–3 Min., MP3) und Begleittexte für LinkedIn und Newsletter.
Regeln wie beim Clip: nur ganze Claims, jede Zahl muss aus einem Claim stammen,
Disclaimer werden angehängt, die KI-Stimme ist gekennzeichnet. Alles ist ein Entwurf bis zur Freigabe."""
import json
import os
import re
import urllib.request

from . import llm, util, verify

SKIP = {"Überleitung"}
PRIORITY = {"Fakt": 3, "Einschätzung": 3, "Risikohinweis": 3, "Prognose": 2, "ESG": 2, "Produktbezug": 2,
            "Wertentwicklung": 1, "Frage": 1}


def pick_claims(pool, claims, cfg):
    """Kernaussagen wählen, bis das Wortbudget für 2–3 Minuten erreicht ist."""
    lo, hi = cfg["briefing_words"]
    by = {c["id"]: k for k, c in enumerate(claims)}
    listing = "\n".join(f"{c['id']} [{c['type']}]: {c['text']}" for c in pool)
    r = llm.ask_json(
        "Wähle die wichtigsten Kernaussagen dieses Finanz-Webinars für eine Audio-Kurzfassung von 2–3 Minuten "
        f"(insgesamt {lo}–{hi} Wörter). Nur ganze Claims, chronologisch. Antworte nur mit JSON "
        "{\"ids\":[\"C2\",\"C3\"],\"themen\":[\"kurzes Thema je Abschnitt\"]}.\n\n" + listing, cfg)
    ids = []
    if r and isinstance(r.get("ids"), list):
        ids = [i for i in r["ids"] if i in by and any(p["id"] == i for p in pool)]
    if not ids:
        ranked = sorted([c for c in pool if c["type"] not in SKIP],
                        key=lambda c: (-PRIORITY.get(c["type"], 1), c["start"]))
        total = 0
        for c in ranked:
            n = len(c["text"].split())
            if total + n > hi:
                continue
            ids.append(c["id"]); total += n
    ids = sorted(set(ids), key=lambda i: by[i])
    # Kontext-Anker: hängt ein Claim am Satz davor, kommt der Satz davor mit
    out = []
    for i in ids:
        k = by[i]
        if verify.DEPENDENT.match(claims[k]["text"]) and k > 0 and claims[k - 1]["id"] not in out:
            out.append(claims[k - 1]["id"])
        if i not in out:
            out.append(i)
    return [claims[by[i]] for i in sorted(out, key=lambda x: by[x])]


def script(sel, cfg, title):
    """Sprechtext: neutrale Überleitungen, die Aussagen selbst wörtlich."""
    parts = [f"Die Kurzfassung zum Webinar „{title}“. Diese Zusammenfassung wurde mit KI-Unterstützung erstellt "
             "und mit einer synthetischen Stimme vertont. Die Aussagen stammen wörtlich aus dem Webinar."]
    lead = {"Frage": "Die Ausgangsfrage:", "Prognose": "Eine Einschätzung zur weiteren Entwicklung:",
            "Risikohinweis": "Wichtig dabei:", "ESG": "Zum Thema Nachhaltigkeit:",
            "Produktbezug": "Zu den Kosten:", "Wertentwicklung": "Zur bisherigen Entwicklung:"}
    last_type = None
    for c in sel:
        intro = lead.get(c["type"]) if c["type"] != last_type else None
        parts.append((intro + " " if intro else "") + c["text"])
        last_type = c["type"]
    types = []
    for c in sel:
        if c.get("disclaimer") and c["disclaimer"] not in types:
            types.append(c["disclaimer"])
    d = cfg["disclaimers"]
    parts.append("Wichtige Hinweise: " + " ".join([d["Basis"]] + [d[t] for t in types if t in d]))
    return "\n\n".join(parts), [("Basis", d["Basis"])] + [(t, d[t]) for t in types if t in d]


def tts(text, path, cfg):
    key = os.environ.get("ELEVENLABS_API_KEY")
    if not key:
        print("  (kein ELEVENLABS_API_KEY: Sprechtext gespeichert, MP3 wird übersprungen)")
        return False
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{cfg['elevenlabs_voice']}?output_format=mp3_44100_128"
    body = json.dumps({"text": text, "model_id": cfg["elevenlabs_model"],
                       "voice_settings": {"stability": 0.5, "similarity_boost": 0.75}}).encode()
    req = urllib.request.Request(url, data=body, headers={"xi-api-key": key, "Content-Type": "application/json",
                                                          "Accept": "audio/mpeg"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r, open(path, "wb") as f:
            f.write(r.read())
        return True
    except Exception as e:
        print(f"  (ElevenLabs-Fehler: {e} – Sprechtext gespeichert)")
        return False


def _pinned_ok(text, sel):
    """Jeder Satz muss mindestens einen gültigen Claim-Pin [C3] tragen; Zahlen nur aus den gepinnten Claims."""
    by = {c["id"]: c for c in sel}
    problems = []
    for sent in re.split(r"(?<=[.!?])\s+", text.strip()):
        if not sent or sent.startswith(("#", "Hinweis", "Wichtige")):
            continue
        pins = re.findall(r"\[(C\d+)\]", sent)
        if not pins or any(p not in by for p in pins):
            problems.append(f"Satz ohne gültigen Claim-Bezug: „{sent[:50]}…“")
            continue
        allowed = {n for p in pins for n in util.numbers(by[p]["text"])}
        bad = [n for n in util.numbers(re.sub(r"\[C\d+\]", "", sent)) if n not in allowed]
        if bad:
            problems.append(f"Zahl {', '.join(bad)} steht in keinem zitierten Claim.")
    return problems


def texts(sel, disc, cfg, title):
    """LinkedIn-Post und Newsletter-Absatz. KI-Entwurf nur, wenn jeder Satz belegt ist; sonst Vorlage."""
    listing = "\n".join(f"{c['id']}: {c['text']}" for c in sel)
    r = llm.ask_json(
        "Schreibe einen LinkedIn-Post (max. 120 Wörter) und einen Newsletter-Absatz (max. 90 Wörter) zu diesem "
        "Webinar eines Vermögensverwalters. Sachlich, keine Kauf-Empfehlung, keine Versprechen, keine neuen Zahlen. "
        "Setze hinter JEDEN Satz die Claim-IDs, auf die er sich stützt, z. B. [C3]. "
        "Antworte nur mit JSON {\"linkedin\":\"…\",\"newsletter\":\"…\"}.\n\nClaims:\n" + listing, cfg)
    notes = []
    out = {}
    if r and isinstance(r.get("linkedin"), str) and isinstance(r.get("newsletter"), str):
        for k in ("linkedin", "newsletter"):
            probs = _pinned_ok(r[k], sel)
            if probs:
                notes += [f"{k}: {p}" for p in probs]
            else:
                out[k] = re.sub(r"\s*\[C\d+(?:,\s*C\d+)*\]", "", r[k]).strip()
    q = next((c for c in sel if c["type"] == "Frage"), None)
    core = [c for c in sel if c["type"] != "Frage"][:3]
    if "linkedin" not in out:
        hook = q["text"] if q else title
        out["linkedin"] = (f"{hook}\n\nDrei Aussagen aus unserem Webinar „{title}“:\n" +
                           "\n".join(f"→ {c['text']}" for c in core) +
                           f"\n\nDie ganze Aufzeichnung: {cfg['event_link']}")
    if "newsletter" not in out:
        out["newsletter"] = (f"Im Webinar „{title}“ ging es um {('die Frage: ' + q['text']) if q else 'aktuelle Kapitalmarktthemen'} "
                             + " ".join(c["text"] for c in core) + f" Zur Aufzeichnung: {cfg['event_link']}")
    foot = "\n\n" + "\n".join(t for _, t in disc)
    return {k: v + foot for k, v in out.items()}, notes


def build(proj_dir, claims, words, cfg, title, clip_states=None):
    pool = claims
    if clip_states:
        keep = {i for st in clip_states for i in st["claims"]}
        pool = [c for c in claims if c["id"] in keep]
    sel = pick_claims(pool, claims, cfg)
    text, disc = script(sel, cfg, title)
    n = len(text.split())
    out = os.path.join(proj_dir, "briefing"); os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "sprechtext.md"), "w", encoding="utf-8") as f:
        f.write(f"# Audio-Kurzfassung (Entwurf)\n\n{text}\n")
    mp3 = os.path.join(out, "kurzfassung.mp3")
    has_mp3 = tts(text, mp3, cfg)
    posts, notes = texts(sel, disc, cfg, title)
    for k, v in posts.items():
        with open(os.path.join(out, f"{k}.md"), "w", encoding="utf-8") as f:
            f.write(v + "\n")
    fw = verify.numbers_firewall([text] + list(posts.values()), words, cfg)
    hard = [c["id"] for c in sel if c["type"] in cfg["hard_stop_types"] or c.get("advice")]
    report = {"claims": [c["id"] for c in sel], "woerter": n, "geschaetzt_min": round(n / 140, 1),
              "mp3": os.path.basename(mp3) if has_mp3 else None, "zahlen_firewall": fw,
              "compliance_pflicht": hard, "ki_entwurf_verworfen": notes,
              "status": "Entwurf – vor Veröffentlichung von Compliance freigeben"}
    if has_mp3:
        try:
            report["dauer_s"] = round(util.probe_audio(mp3), 1)
        except Exception:
            pass
    util.save(os.path.join(out, "pruefbericht.json"), report)
    return out, report
