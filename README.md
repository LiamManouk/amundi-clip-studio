# Clip Studio – Hack the Mittelstand Vol. 3 · Amundi

Aus einer Event-Aufzeichnung (16:9, zwei Personen, eine Tonspur) werden geprüfte 9:16-Social-Clips,
eine Audio-Kurzfassung und Begleittexte, ohne dass eine Aussage aus dem Zusammenhang gerissen wird.

**Kernidee:** Das Transkript wird in *Claims* zerlegt, also vollständige Aussagen. Ab dann sind Claims unteilbar.
Jede Clip-Version läuft durch eine **Prüfschicht** (Schnittgrenzen, Kontext-Anker, Zahlen-Firewall).
Ein **Sicherheitswert** zeigt dem Menschen nur die Stellen, an denen das System unsicher ist.

## Ablauf

| Schritt | Befehl | Was passiert |
| --- | --- | --- |
| 1–3 | `clipstudio ingest event.mov` | Audio extrahieren · zwei Whisper-Modelle mit Finanz-Glossar · Abgleich Wort für Wort · Claims mit Typ und Disclaimer · Clip-Vorschläge als Text (verzerrte Vorschläge werden aussortiert) |
| 4 | `clipstudio select K1` | Vorschlag auswählen |
| 5 | `clipstudio render K1` | Ähms und Atempausen raus · Sprecher-Tracking (Zuschnitt oder Split oben/unten) · Untertitel aus Wort-Zeitstempeln · Logo · Bauchbinde · Übergänge · Disclaimer-End-Card |
| 6–7 | `clipstudio feedback K1 "ein bisschen kürzer"` | Feedback → Bearbeitungsschritte → Prüfschicht. Ein Schnitt, der einen Claim trennt, wird verworfen und an einer Claim-Grenze ersetzt. |
| 8–9 | `clipstudio review K1` | Nur Stellen unter dem Sicherheitswert: unsichere Wörter (Modell A vs. B vs. Factsheet), unsicherer Bildausschnitt |
| 10 | `clipstudio approve K1 --role compliance --name …` und `--role sprecher` | Freigabe, Claims werden mit SHA-256 versiegelt |
| 10 | `clipstudio export K1` | MP4 + Freigabeprotokoll (JSON/Markdown). Gesperrt, solange etwas offen ist oder sich der Inhalt nach der Freigabe geändert hat. |
| P2 | `clipstudio briefing` | Audio-Kurzfassung (2–3 Min., MP3 über ElevenLabs-Standardstimme) + LinkedIn- und Newsletter-Text, nur aus ganzen Claims, Zahlen-Firewall, Disclaimer |

Alle Befehle nehmen `--project ORDNER` (Standard: `studio_out`).

## Demo-Oberfläche

`demo/index.html` ist die klickbare Pitch-Demo (10 Schritte, eine Datei, im Browser öffnen).
Sie ist ein **Mockup**: Upload, Auswahl, Feedback-Eingabe und Freigabe sind bedienbar, Transkription,
Analyse und Rendering werden simuliert. Die echte Verarbeitung macht die Python-Pipeline in `clipstudio/`.
Vorgerenderte Clips aus der Pipeline lassen sich im Demo-Setup hinterlegen.

## Installation

```bash
# ffmpeg muss installiert sein (macOS: brew install ffmpeg)
python -m venv .venv && source .venv/bin/activate
pip install -e .
export GEMINI_API_KEY=…        # optional: Claims, Vorschläge, Feedback, Texte; ohne Key greifen Regeln
export ELEVENLABS_API_KEY=…    # optional: MP3 der Kurzfassung
cp config.example.json config.json   # Sprecher, Logo, Factsheet-Werte, Glossar eintragen
```

## Beispiel

```bash
clipstudio ingest event.mov --config config.json
clipstudio select K1
clipstudio render K1
clipstudio feedback K1 "ein bisschen kürzer, Untertitel größer"
clipstudio review K1
clipstudio approve K1 --role compliance --name "Name"
clipstudio approve K1 --role sprecher --name "Name"
clipstudio export K1
clipstudio briefing
```

Nur einen Ausschnitt transkribieren (spart Zeit auf dem Laptop):

```bash
clipstudio ingest event.mov --range 05:00-15:00
```

Ohne Whisper-Lauf (z. B. für die Demo): ein vorbereitetes Transkript importieren.
`examples/make_fixture.py` zeigt das Format (Liste von Wörtern mit `w`, `start`, `end`, `p`).

```bash
clipstudio ingest event.mov --transcript-a transcript_a.json --transcript-b transcript_b.json
```

## Tests

```bash
pip install pytest
python -m pytest -q tests
```

Die Tests decken ab: Abgleich der zwei Modelle, Claims und Disclaimer, Prüfschicht (Schnitt im Claim,
Antwort ohne Frage), Zahlen-Firewall, Ähm- und Pausen-Schnitt, Feedback-Reparatur an Claim-Grenzen,
Sicherheitswert und Freigabe-Kopplung, Sprecher-Tracking (inkl. Kameraschnitt, synthetisch),
Prüfung von KI-Antworten sowie den kompletten Ablauf mit ffmpeg bis zum Export.
Bei jedem Push laufen sie automatisch auf GitHub Actions.

## Laufzeit

Spracherkennung ist der langsame Teil. Standard: `large-v3-turbo` (Modell A) und `small` (Modell B).
Auf einem Laptop ohne GPU lohnt sich `--range` für einen 10-Minuten-Ausschnitt. Mit NVIDIA-GPU läuft beides deutlich schneller.

## Datenhoheit

- Video und Audio werden nur lokal verarbeitet (ffmpeg, OpenCV, faster-whisper).
- An Gemini geht nur Transkript-Text, an ElevenLabs nur der Sprechtext. Es gibt keine Stimmklone, nur eine Standardstimme, die als KI gekennzeichnet ist.
- Event-Videos, Clips und MP3s gehören **nicht** ins Repo (siehe `.gitignore` und `docs/data-rules.md` des Cases).

## Module

`transcribe` Zwei-Modell-Transkript · `claims` Claims, Typen, Disclaimer · `suggest` Vorschläge ·
`verify` Prüfschicht · `edit` Feedback · `reframe` Sprecher-Tracking · `render` ffmpeg ·
`review` Sicherheitswert · `briefing` Audio und Texte · `cli` Befehle

## Grenzen (ehrlich)

- Disclaimer-Texte in `config.py` sind Beispiele und müssen von Compliance kommen.
- Ohne Gemini arbeiten Claims und Vorschläge regelbasiert (Satzgrenzen, Stichwörter). Das funktioniert, ist aber gröber.
- Das Sprecher-Tracking nutzt Gesichtserkennung (OpenCV) und Mundbewegung. Die Logik ist mit synthetischen Videos getestet (Sprecherwechsel, beide sprechen, Kameraschnitt); an echten Studioaufnahmen ist sie noch zu prüfen.
- Die Schwellen des Sicherheitswerts (0,9 / 0,6) sind Startwerte und werden mit echten Korrekturen kalibriert.
