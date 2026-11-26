"""Standard-Konfiguration. Eigene Werte per --config config.json überschreiben (flach zusammengeführt)."""
import json
import copy

DEFAULT = {
    "language": "de",
    "asr": {
        # Zwei unterschiedliche Modelle hören dasselbe Audio; Abweichungen senken den Sicherheitswert.
        # turbo: fast bei large-Qualität; small als unabhängiges zweites Ohr
        "model_a": "large-v3-turbo",
        "model_b": "small",
        "device": "auto",
        "compute_type": "auto",
    },
    # Finanz-Kontext: geht als Prompt und Hotwords an beide Modelle.
    "context": "Finanz-Webinar über ETFs, Fonds, Anleihen und nachhaltiges Investieren.",
    "glossary": ["ETF", "ETFs", "ESG", "TER", "ISIN", "MSCI", "Anleihen", "Sparplan",
                 "Basisinformationsblatt", "Verkaufsprospekt", "Rendite", "Volatilität",
                 "Zinsen", "Inflation", "Dividende", "Portfolio", "Amundi"],
    # Schreibweisen, die nach der Transkription vereinheitlicht werden.
    "normalize": {"E.T.F.": "ETF", "e.t.f.": "ETF", "Etf": "ETF"},
    # Reihenfolge = Position im Bild von links nach rechts.
    "speakers": [{"name": "Moderation", "role": ""}, {"name": "Experte", "role": ""}],
    "claim_types": ["Frage", "Fakt", "Einschätzung", "Prognose", "Wertentwicklung",
                    "Produktbezug", "ESG", "Risikohinweis", "Überleitung"],
    # Texte sind Beispiele und müssen von Compliance freigegeben werden.
    "disclaimers": {
        "Basis": "Marketingmitteilung. Keine Anlageberatung. Kapitalanlagen sind mit Risiken verbunden.",
        "Prognose": "Prognosen sind kein verlässlicher Indikator für künftige Entwicklungen.",
        "Wertentwicklung": "Frühere Wertentwicklungen sind kein verlässlicher Indikator für künftige Ergebnisse.",
        "Produktbezug": "Maßgeblich sind Verkaufsprospekt und Basisinformationsblatt.",
        "ESG": "Nachhaltigkeitsmerkmale sind keine Garantie für geringeres Risiko.",
        "KI": "Mit KI-Unterstützung bearbeitet.",
    },
    # Claim-Typen, die unabhängig vom Sicherheitswert immer an Compliance gehen.
    "hard_stop_types": ["Prognose", "Wertentwicklung", "Produktbezug", "ESG"],
    "thresholds": {"auto": 0.9, "check": 0.6},
    "clip": {"min": 30, "max": 60, "count": 3},   # Vorgabe aus dem Case: 30–60 s
    "fillers": ["äh", "ähm", "öhm", "hm", "hmm", "mhm", "ähh", "ähmm", "ehm", "em", "eh"],
    "pause": 0.5,          # Sekunden Stille, ab der eine Atempause gekürzt wird
    "pause_keep": 0.12,    # so viel Stille bleibt stehen
    "gemini_model": "gemini-2.5-flash",
    # Audio-Kurzfassung: ElevenLabs-Standardstimme (kein Stimmklon), Ziel 2–3 Minuten
    "elevenlabs_voice": "21m00Tcm4TlvDq8ikWAM",
    "elevenlabs_model": "eleven_multilingual_v2",
    "briefing_words": [280, 400],
    "event_link": "[Link zur Aufzeichnung]",
    "logo": None,          # Pfad zu PNG/SVG-Export, z. B. assets/amundi-logo.png
    "font": None,          # Pfad zu TTF; sonst DejaVu Sans
    "factsheet": {},       # z. B. {"TER Beispiel-ETF": "0,12 %"}
}


def load(path=None):
    cfg = copy.deepcopy(DEFAULT)
    if path:
        with open(path, encoding="utf-8") as f:
            user = json.load(f)
        for k, v in user.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    return cfg
