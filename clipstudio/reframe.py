"""Sprecher-Tracking für den 9:16-Zuschnitt.
Statische Kameras: Gesichter pro Einstellung finden (OpenCV), Mundbewegung messen,
der aktivere Kopf bekommt den Ausschnitt. Sprechen beide, oder ist es unklar: Split oben/unten."""
import os

import cv2
import numpy as np

STEP = 0.2       # Sekunden zwischen Messpunkten
WINDOW = 0.8     # Sekunden pro Entscheidung
MIN_SEG = 1.2    # kürzere Abschnitte werden mit dem Nachbarn verschmolzen


def _faces(gray, det):
    h = gray.shape[0]
    found = det.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=6, minSize=(h // 10, h // 10))
    return [tuple(map(int, f)) for f in found]


def _cluster(boxes, width):
    """Gesichter einer Einstellung nach x-Position gruppieren, die zwei größten Gruppen behalten."""
    groups = []
    for b in boxes:
        cx = b[0] + b[2] / 2
        for g in groups:
            if abs(g["cx"] - cx) < width * 0.12:
                g["boxes"].append(b)
                g["cx"] = np.mean([x[0] + x[2] / 2 for x in g["boxes"]])
                break
        else:
            groups.append({"cx": cx, "boxes": [b]})
    groups.sort(key=lambda g: -len(g["boxes"]))
    faces = [tuple(np.median(np.array(g["boxes"]), axis=0).astype(int)) for g in groups[:2] if len(g["boxes"]) >= 2]
    return sorted(faces, key=lambda f: f[0])  # links nach rechts


def analyze(video, t0, t1, force_split=()):
    cap = cv2.VideoCapture(video)
    if not cap.isOpened():
        raise RuntimeError("Video lässt sich mit OpenCV nicht öffnen")
    W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)); H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    det = cv2.CascadeClassifier(os.path.join(getattr(cv2, "data", None) and cv2.data.haarcascades or "",
                                             "haarcascade_frontalface_default.xml"))
    if det.empty():
        print("  (OpenCV ohne Gesichtsmodell – bitte opencv-python-headless<5 installieren; nutze Mittel-Zuschnitt)")
        return [{"t0": t0, "t1": t1, "mode": "center", "faces": [], "conf": 0.5, "speaker": None}], (W, H)
    cap.set(cv2.CAP_PROP_POS_MSEC, t0 * 1000)
    every = max(1, int(round(fps * STEP)))
    samples, n, t = [], 0, t0
    while t < t1:
        ok, frame = cap.read()
        if not ok:
            break
        pos = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
        t = pos if pos > 0 else t0 + n / fps
        if t < t0 - 0.5:      # Decoder steht vor dem Ziel: vorspulen
            n += 1
            continue
        if n % every == 0:
            small = cv2.resize(frame, (640, int(640 * H / W)))
            samples.append((t, cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)))
        n += 1
    cap.release()
    if not samples:
        return [{"t0": t0, "t1": t1, "mode": "center", "faces": [], "conf": 0.5, "speaker": None}], (W, H)
    sx = W / 640

    # Einstellungen (Kameraschnitte) über Histogramm-Sprünge
    shots, start = [], 0
    for k in range(1, len(samples)):
        h1 = cv2.calcHist([samples[k - 1][1]], [0], None, [32], [0, 256])
        h2 = cv2.calcHist([samples[k][1]], [0], None, [32], [0, 256])
        if cv2.compareHist(h1, h2, cv2.HISTCMP_CORREL) < 0.7:
            shots.append((start, k)); start = k
    shots.append((start, len(samples)))
    # Sehr kurze „Einstellungen“ (Blitz, Bewegung, erster Frame) mit dem Nachbarn verschmelzen
    merged_shots = []
    for a, b in shots:
        if merged_shots and (b - a < 5 or merged_shots[-1][1] - merged_shots[-1][0] < 5):
            merged_shots[-1] = (merged_shots[-1][0], b)
        else:
            merged_shots.append((a, b))
    shots = merged_shots

    decisions = []  # (t, mode, faces, conf)
    for a, b in shots:
        probe_idx = np.linspace(a, b - 1, num=min(6, b - a)).astype(int)
        boxes = [f for i in probe_idx for f in _faces(samples[i][1], det)]
        faces = _cluster(boxes, 640)
        faces_full = [(int(x * sx), int(y * sx), int(w * sx), int(h * sx)) for x, y, w, h in faces]
        energy = np.zeros((b - a, len(faces)))
        for k in range(a + 1, b):
            for fi, (x, y, w, h) in enumerate(faces):
                y0 = y + int(h * 0.62); y1 = min(samples[k][1].shape[0], y + int(h * 1.05))
                m1 = samples[k][1][y0:y1, x:x + w]; m0 = samples[k - 1][1][y0:y1, x:x + w]
                if m1.size and m0.size == m1.size:
                    energy[k - a, fi] = float(np.mean(cv2.absdiff(m1, m0)))
        per = max(1, int(round(WINDOW / STEP)))
        for k in range(0, b - a, per):
            tt = samples[a + k][0]
            if len(faces) == 0:
                decisions.append((tt, "center", [], 0.5, []))
            elif len(faces) == 1:
                decisions.append((tt, "single", faces_full, 1.0, faces_full))
            else:
                e = energy[k:k + per].mean(axis=0)
                hi, lo = float(e.max()), float(e.min())
                ratio = (hi + 1e-3) / (lo + 1e-3)
                if hi > 2.0 and ratio < 1.4:
                    decisions.append((tt, "split", faces_full, 0.75, faces_full))
                else:
                    act = int(np.argmax(e))
                    conf = float(np.clip(0.5 + (ratio - 1.0) * 0.5, 0.5, 1.0)) if hi > 0.5 else 0.6
                    decisions.append((tt, "single", [faces_full[act]], conf, faces_full))

    # zu Abschnitten zusammenfassen und glätten
    segs = []
    for k, (tt, mode, faces, conf, allf) in enumerate(decisions):
        end = decisions[k + 1][0] if k + 1 < len(decisions) else t1
        key = (mode, tuple(f[0] // 40 for f in faces))
        if segs and segs[-1]["key"] == key:
            segs[-1]["t1"] = end; segs[-1]["confs"].append(conf)
        else:
            segs.append({"t0": tt, "t1": end, "mode": mode, "faces": faces, "all": allf, "key": key, "confs": [conf]})
    merged = []
    for s in segs:
        if merged and s["t1"] - s["t0"] < MIN_SEG:
            merged[-1]["t1"] = s["t1"]; merged[-1]["confs"] += s["confs"]
        else:
            merged.append(s)
    out = []
    for s in merged:
        mode = s["mode"]
        faces = s["faces"]
        if any(a < s["t1"] and s["t0"] < b for a, b in force_split) and len(s["all"]) >= 2:
            mode, faces = "split", s["all"]
        out.append({"t0": round(s["t0"], 3), "t1": round(s["t1"], 3), "mode": mode,
                    "faces": [list(map(int, f)) for f in faces],
                    "speaker": (s["all"].index(faces[0]) if mode == "single" and len(s["all"]) >= 2 and faces[0] in s["all"] else None),
                    "conf": round(float(np.mean(s["confs"])), 2)})
    out[0]["t0"] = t0; out[-1]["t1"] = t1
    return out, (W, H)
