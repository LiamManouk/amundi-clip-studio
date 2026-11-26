"""Erzeugt ein Beispiel-Transkript (zwei Modelle) im Format, das `ingest --transcript-a/-b` erwartet.
So sieht auch ein vorbereitetes Transkript aus: eine Liste von Wörtern mit Zeit und Wahrscheinlichkeit."""
import json
import sys

LINES = [
    (0.5, "Herzlich willkommen zu unserem Webinar."),
    (4.0, "Lohnt sich ein ETF-Sparplan auch bei schwankenden Märkten?"),
    (9.0, "Ein ETF bündelt viele Einzelwerte in einem Produkt und streut damit das Risiko."),
    (15.5, "Wer regelmäßig investiert, kauft bei fallenden Kursen ähm automatisch mehr Anteile."),
    (22.5, "Eine Garantie für Gewinne gibt es nicht."),
    (25.5, "Kurse können auch über längere Zeit fallen."),
    (30.5, "Wenn die Zinsen weiter sinken, dürften Anleihen wieder attraktiver werden."),
    (37.0, "Die laufenden Kosten unseres Beispiel-ETFs liegen bei 0,12 Prozent pro Jahr."),
    (44.5, "Danke, das war sehr anschaulich."),
    (48.0, "Beim nachhaltigen Investieren achten wir auf Kriterien aus Umwelt, Sozialem und Unternehmensführung."),
    (56.0, "Nachhaltig heißt aber nicht automatisch risikoärmer."),
]


def build(variant):
    words = []
    for t, line in LINES:
        for tok in line.split():
            d = 0.18 + 0.045 * len(tok)
            p = 0.97
            w = tok
            if variant == "b" and tok == "0,12":
                w, p = "0,20", 0.61
            if variant == "a" and tok == "0,12":
                p = 0.71
            words.append({"w": w, "start": round(t, 2), "end": round(t + d, 2), "p": p})
            t += d + 0.06
    return words


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "."
    for v in "ab":
        with open(f"{out}/transcript_{v}.json", "w", encoding="utf-8") as f:
            json.dump(build(v), f, ensure_ascii=False, indent=1)
    print("transcript_a.json und transcript_b.json geschrieben")
