"""Dünne Hülle um Gemini. Ohne GEMINI_API_KEY (oder bei Fehlern) gibt ask_json None zurück,
und jeder Aufrufer nutzt seine regelbasierte Rückfallebene. Gemini bekommt nur Text, nie Video."""
import json
import os
import re

_client = None
_warned = False


def available():
    return bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))


def ask_json(prompt, cfg):
    global _client, _warned
    if not available():
        if not _warned:
            print("  (kein GEMINI_API_KEY gesetzt: nutze regelbasierte Rückfallebene)")
            _warned = True
        return None
    try:
        from google import genai
        if _client is None:
            _client = genai.Client(api_key=os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))
        r = _client.models.generate_content(
            model=cfg.get("gemini_model", "gemini-2.5-flash"),
            contents=prompt,
            config={"response_mime_type": "application/json", "temperature": 0.2},
        )
        text = r.text or ""
        text = re.sub(r"^```(?:json)?|```$", "", text.strip()).strip()
        return json.loads(text)
    except Exception as e:  # Netzwerk, Kontingent, ungültiges JSON
        print(f"  (Gemini nicht verfügbar: {type(e).__name__}: {str(e)[:120]} – nutze Rückfallebene)")
        return None
