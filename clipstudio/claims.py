"""Schritt 2b: Transkript in Claims zerlegen, Typ erkennen, Disclaimer zuordnen.
Claims sind ab hier unteilbar: Schnitte dürfen nur an Claim-Grenzen liegen."""
import re

from . import llm, util

MERGE_START = re.compile(r"^(aber|allerdings|jedoch|das heißt|wobei|außer|sondern|trotzdem)\b", re.I)
ADVICE = re.compile(r"\b(kaufen sie|verkaufen sie|sollten sie|sollte man (jetzt )?(kaufen|verkaufen|investieren)|"
                    r"ich empfehle|wir empfehlen|greifen sie zu)\b", re.I)
GREETING = re.compile(r"^(danke|vielen dank|kommen wir|gut,|okay|alles klar|herzlich willkommen|willkommen)", re.I)

RULES = [
    ("Frage", re.compile(r"\?\s*$")),
    ("Überleitung", GREETING),
    ("Wertentwicklung", re.compile(r"\b(rendite|wertentwicklung|seit auflage|performance|zugelegt|im letzten jahr)\b", re.I)),
    ("Produktbezug", re.compile(r"\b(kosten|ter|gebühr\w*|isin)\b", re.I)),
    ("Prognose", re.compile(r"\b(wird|werden|dürfte|dürften|erwarte\w*|könnte\w*|künftig|zukünftig|prognose)\b", re.I)),
    ("ESG", re.compile(r"\b(nachhaltig\w*|esg|klima\w*|co2|umwelt)\b", re.I)),
    ("Risikohinweis", re.compile(r"\b(risiko|risiken|garantie|verlust\w*|schwankung\w*)\b", re.I)),
]

MAX_SENT_WORDS = 45   # Whisper setzt nicht immer Satzzeichen: lange Strecken an Pausen trennen
SENT_GAP = 1.2        # so lange Stille beendet einen Satz auch ohne Punkt
CHUNK = 80            # Sätze pro Gemini-Aufruf, damit lange Events nicht an der Antwortlänge scheitern


def sentences(words):
    out, start = [], 0
    for i, w in enumerate(words):
        last = i == len(words) - 1
        gap = (words[i + 1]["start"] - w["end"]) if not last else 0
        too_long = i - start + 1 >= MAX_SENT_WORDS and gap > 0.3
        if re.search(r"[.?!]$", w["w"]) or last or gap > SENT_GAP or too_long:
            out.append((start, i))
            start = i + 1
    return out


def clean_text(ws, cfg):
    fillers = set(cfg["fillers"])
    return util.join_words([w for w in ws if w["w"] and w["w"].lower().strip(",.!?;:") not in fillers])


def rule_groups(sents, words, cfg):
    """Ohne KI: Einschränkungen („aber …“) und abgebrochene Bedingungen an den Satz davor hängen."""
    groups, prev = [], ""
    for k, (a, b) in enumerate(sents):
        text = clean_text(words[a:b + 1], cfg)
        attach = groups and (MERGE_START.match(text) or prev.endswith(":") or
                             (re.match(r"^(wenn|falls)\b", prev, re.I) and len(prev.split()) < 6))
        if attach:
            groups[-1].append(k)
            prev = prev + " " + text
        else:
            groups.append([k])
            prev = text
    return groups


def rule_type(text):
    for name, rx in RULES:
        if rx.search(text):
            return name
    return "Fakt"


def _llm_chunk(sents, offset, words, cfg):
    numbered = "\n".join(f"{offset + k}: {clean_text(words[a:b + 1], cfg)}" for k, (a, b) in enumerate(sents))
    r = llm.ask_json(
        "Du zerlegst das Transkript eines Finanz-Webinars in Claims. Ein Claim ist eine vollständige Aussage, "
        "die allein ihren Sinn behält. Fasse aufeinanderfolgende Sätze zusammen, wenn einer ohne den anderen "
        "verzerrt wäre (Bedingung und Folge, Aussage und Einschränkung). Fragen sind eigene Claims.\n"
        f"Erlaubte Typen: {', '.join(cfg['claim_types'])}.\n"
        "Antworte nur mit JSON: {\"claims\":[{\"sentences\":[" + str(offset) + "," + str(offset + 1) +
        "],\"type\":\"Prognose\"}]} – alle Sätze in Reihenfolge, jeder genau einmal.\n\nSätze:\n" + numbered, cfg)
    groups = [[int(s) for s in c["sentences"]] for c in r["claims"]]
    types = [c.get("type") for c in r["claims"]]
    if [s for g in groups for s in g] != list(range(offset, offset + len(sents))):
        raise ValueError("Sätze fehlen, doppelt oder vertauscht")
    return groups, types


def llm_groups(sents, words, cfg):
    if not llm.available():
        return None, None
    groups, types = [], []
    for off in range(0, len(sents), CHUNK):
        try:
            g, t = _llm_chunk(sents[off:off + CHUNK], off, words, cfg)
        except Exception:
            # Dieser Abschnitt regelbasiert; der Rest bleibt bei der KI
            g = [[off + i for i in grp] for grp in rule_groups(sents[off:off + CHUNK], words, cfg)]
            t = [None] * len(g)
        groups += g
        types += t
    return groups, types


def build(words, cfg):
    sents = sentences(words)
    groups, types = llm_groups(sents, words, cfg)
    if not groups:
        groups = rule_groups(sents, words, cfg)
        types = [None] * len(groups)
    claims = []
    for k, g in enumerate(groups):
        w0, w1 = sents[g[0]][0], sents[g[-1]][1]
        text = clean_text(words[w0:w1 + 1], cfg)
        if not text:
            continue
        ctype = types[k] if types[k] in cfg["claim_types"] else rule_type(text)
        claims.append({
            "id": f"C{len(claims) + 1}", "w0": w0, "w1": w1,
            "start": words[w0]["start"], "end": words[w1]["end"],
            "text": text, "type": ctype,
            "disclaimer": ctype if ctype in cfg["disclaimers"] else None,
            "advice": bool(ADVICE.search(text)),
            "hash": util.sha256_text(text),
        })
    return claims


def refresh_text(claims, words, cfg):
    """Nach einer Wortkorrektur: Text und Hash neu. Ändert sich der Hash, verfällt jede Freigabe."""
    changed = []
    for c in claims:
        text = clean_text(words[c["w0"]:c["w1"] + 1], cfg)
        if text != c["text"]:
            c["text"], c["hash"] = text, util.sha256_text(text)
            c["advice"] = bool(ADVICE.search(text))
            changed.append(c["id"])
    return changed
