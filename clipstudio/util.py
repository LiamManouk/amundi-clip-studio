import hashlib
import json
import os
import re
import shutil
import subprocess

NUM = re.compile(r"\d+(?:[.,]\d+)*")


def save(path, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def run(cmd, cwd=None):
    """Startet ffmpeg/ffprobe; bei Fehler die letzten Zeilen der Ausgabe zeigen."""
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if p.returncode != 0:
        tail = "\n".join((p.stderr or "").strip().splitlines()[-15:])
        raise RuntimeError(f"Befehl fehlgeschlagen: {' '.join(cmd[:3])} …\n{tail}")
    return p.stdout


def need(binary):
    if not shutil.which(binary):
        raise SystemExit(f"{binary} nicht gefunden. Bitte installieren (z. B. brew install ffmpeg).")


def probe(video):
    out = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
               "stream=width,height:format=duration", "-of", "json", video])
    d = json.loads(out)
    s = d["streams"][0]
    a = run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", video])
    return {"width": int(s["width"]), "height": int(s["height"]), "duration": float(d["format"]["duration"]),
            "has_audio": bool(a.strip())}


def probe_audio(path):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path])
    return float(out.strip())


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def join_words(words):
    text = " ".join(w["w"] for w in words if w.get("w"))
    return re.sub(r"\s+([,.;:!?])", r"\1", text)


def numbers(text):
    return [n.replace(".", ",") if re.fullmatch(r"\d+\.\d+", n) else n for n in NUM.findall(text)]


def fmt(t):
    t = max(0, int(round(t)))
    return f"{t // 60:02d}:{t % 60:02d}"


def find_font(cfg, bold=True):
    if cfg.get("font") and os.path.exists(cfg["font"]):
        return cfg["font"]
    try:
        out = subprocess.run(["fc-match", "-f", "%{file}", "DejaVu Sans:bold" if bold else "DejaVu Sans"],
                             capture_output=True, text=True).stdout.strip()
        if out and os.path.exists(out):
            return out
    except FileNotFoundError:
        pass
    for p in ["/Library/Fonts/Arial Bold.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
              "C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]:
        if os.path.exists(p):
            return p
    return None
