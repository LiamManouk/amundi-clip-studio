"""Schritt 2b: Transkript in Claims zerlegen, Typ erkennen, Disclaimer zuordnen.
Claims sind ab hier unteilbar: Schnitte dürfen nur an Claim-Grenzen liegen."""
import re

from . import llm, util

MERGE_START = re.compile(r"^(aber|allerdings|jedoch|das heißt|wobei|außer|sondern|trotzdem)\b", re.I)
ADVICE = re.compile(r"\b(kaufen|verkaufen|sollten sie|sollte man|empfehle|empfehlen|greifen sie zu)\b", re.I)

RULES = [
    ("Frage", re.compile(r"\?\s*$")),
    ("Überleitung", re.compile(r"^(danke|vielen dank|kommen wir|gut,|okay|alles klar|herzlich willkommen|willkommen)", re.I)),
    ("Wertentwicklung", re.compile(r"\b(rendite|wertentwicklung|seit auflage|performance|zugelegt|im letzten jahr)\b", re.I)),
    ("Produktbezug", re.compile(r"\b(kosten|ter|gebühr|isin|unser(?:es|em|en)? .*(etf|fonds))\b", re.I)),
    ("Prognose", re.compile(r"\b(wird|werden|dürfte|dürften|erwarte|erwarten|könnte|künftig|zukünftig|prognose)\b", re.I)),
    ("ESG", re.compile(r"\b(nachhaltig\w*|esg|klima\w*|co2|umwelt)\b", re.I)),
    ("Risikohinweis", re.compile(r"\b(risiko|risiken|garantie|verlust\w*|schwankung\w*)\b", re.I)),
    ("Überleitung", re.compile(r"^(danke|vielen dank|kommen wir|gut,|okay|alles klar|herzlich willkommen|willkommen)", re.I)),
]


def sentences(words):
    out, start = [], 0
    for i, w in enumerate(words):
        if re.search(r"[.?!]$", w["w"]) or i == len(words) - 1:
            out.append((start, i))
            start = i + 1
    return out


def rule_groups(sents, words):
    groups = []
    for k, (a, b) in enumerate(sents):
        first = words[a]["w"]
        text = util.join_words(words[a:b + 1])
        prev_text = util.join_words(words[sents[groups[-1][-1]][0]:sents[groups[-1][-1]][1] + 1]) if groups else ""
        if groups and (MERGE_START.match(text) or prev_text.endswith(":") or
                       (re.match(r"^(wenn|falls)\b", prev_text, re.I) and len(prev_text.split()) < 6)):
            groups[-1].append(k)
        else:
            groups.append([k])
    return groups


def rule_type(text):
    for name, rx in RULES:
        if rx.search(text):
            return name
    return "Fakt"


def llm_groups(sents, words, cfg):
    numbered = "\n".join(f"{k}: {util.join_words(words[a:b + 1])}" for k, (a, b) in enumerate(sents))
    prompt = (
        "Du zerlegst das Transkript eines Finanz-Webinars in Claims. Ein Claim ist eine vollständige Aussage, "
        "die allein ihren Sinn behält. Fasse aufeinanderfolgende Sätze zusammen, wenn einer ohne den anderen "
        "verzerrt wäre (Bedingung und Folge, Aussage und Einschränkung). Fragen sind eigene Claims.\n"
        f"Erlaubte Typen: {', '.join(cfg['claim_types'])}.\n"
        "Antworte nur mit JSON: {\"claims\":[{\"sentences\":[0,1],\"type\":\"Prognose\"}]} – "
        "alle Sätze in Reihenfolge, jeder genau einmal.\n\nSätze:\n" + numbered)
    r = llm.ask_json(prompt, cfg)
    try:
        groups = [list(c["sentences"]) for c in r["claims"]]
        types = [c.get("type") for c in r["claims"]]
        flat = [s for g in groups for s in g]
        if flat != list(range(len(sents))):
            raise ValueError("Sätze fehlen oder sind vertauscht")
        return groups, types
    except Exception:
        return None, None


def clean_text(ws, cfg):
    fillers = set(cfg["fillers"])
    return util.join_words([w for w in ws if w["w"].lower().strip(",.!?;:") not in fillers])


def build(words, cfg):
    sents = sentences(words)
    groups, types = llm_groups(sents, words, cfg)
    if not groups:
        groups, types = rule_groups(sents, words), None
    claims = []
    for k, g in enumerate(groups):
        w0, w1 = sents[g[0]][0], sents[g[-1]][1]
        text = clean_text(words[w0:w1 + 1], cfg)
        ctype = types[k] if types and types[k] in cfg["claim_types"] else rule_type(text)
        claims.append({
            "id": f"C{k + 1}", "w0": w0, "w1": w1,
            "start": words[w0]["start"], "end": words[w1]["end"],
            "text": text, "type": ctype,
            "disclaimer": ctype if ctype in cfg["disclaimers"] else None,
            "advice": bool(ADVICE.search(text)),
            "hash": util.sha256_text(text),
        })
    return claims


def refresh_text(claims, words, cfg):
    """Nach einer Wortkorrektur: Text und Hash neu, Siegel verfällt."""
    for c in claims:
        text = clean_text(words[c["w0"]:c["w1"] + 1], cfg)
        if text != c["text"]:
            c["text"], c["hash"] = text, util.sha256_text(text)
            c["rechecked"] = True
    return claims
