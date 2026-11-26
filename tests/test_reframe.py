"""Sprecher-Tracking ohne echte Gesichter: Gesichtsboxen fest vorgegeben, Mundbewegung synthetisch."""
import cv2
import numpy as np

from clipstudio import reframe

FACES = [(133, 100, 100, 100), (433, 100, 100, 100)]   # im 640-px-Messbild: links, rechts


def _video(path, fps=25, seconds=9):
    w = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (1920, 1080))
    rng = np.random.default_rng(0)
    for k in range(fps * seconds):
        t = k / fps
        img = np.full((1080, 1920, 3), 90, np.uint8)
        for side, (x, y, fw, fh) in enumerate(FACES):
            X, Y, S = x * 3, y * 3, fw * 3
            cv2.rectangle(img, (X, Y), (X + S, Y + S), (160, 160, 160), -1)
            talking = (side == 0 and t < 3) or (side == 1 and 3 <= t < 6) or t >= 6
            if talking:   # „Mund“ bewegt sich
                m = rng.integers(0, 255, (int(S * 0.3), S, 3), dtype=np.uint8)
                img[Y + int(S * 0.65):Y + int(S * 0.65) + m.shape[0], X:X + S] = m
        w.write(img)
    w.release()


def test_zuschnitt_folgt_dem_sprecher(tmp_path, monkeypatch):
    path = str(tmp_path / "zwei.mp4")
    _video(path)
    monkeypatch.setattr(reframe, "_faces", lambda gray, det: list(FACES))
    segs, (W, H) = reframe.analyze(path, 0, 9)
    def at(t):
        return next(s for s in segs if s["t0"] <= t < s["t1"])
    assert at(1.5)["mode"] == "single" and at(1.5)["faces"][0][0] < W / 2      # links spricht
    assert at(4.5)["mode"] == "single" and at(4.5)["faces"][0][0] > W / 2      # rechts spricht
    assert at(7.5)["mode"] == "split"                                          # beide sprechen
    assert at(1.5)["speaker"] == 0 and at(4.5)["speaker"] == 1


def test_erzwungener_split(tmp_path, monkeypatch):
    path = str(tmp_path / "zwei.mp4")
    _video(path, seconds=4)
    monkeypatch.setattr(reframe, "_faces", lambda gray, det: list(FACES))
    segs, _ = reframe.analyze(path, 0, 4, force_split=[(0, 4)])
    assert all(s["mode"] == "split" and len(s["faces"]) == 2 for s in segs)


def test_kameraschnitt(tmp_path, monkeypatch):
    """Totale mit zwei Personen, dann Schnitt auf eine Nahaufnahme: Ausschnitt folgt der neuen Einstellung."""
    path = str(tmp_path / "schnitt.mp4")
    fps = 25
    w = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (1920, 1080))
    rng = np.random.default_rng(1)
    close = (220, 60, 200, 200)
    for k in range(fps * 8):
        t = k / fps
        if t < 4:
            img = np.full((1080, 1920, 3), 90, np.uint8)
            x, y, s = FACES[0][0] * 3, FACES[0][1] * 3, FACES[0][2] * 3
        else:
            img = np.full((1080, 1920, 3), 200, np.uint8)
            x, y, s = close[0] * 3, close[1] * 3, close[2] * 3
        cv2.rectangle(img, (x, y), (x + s, y + s), (140, 140, 140), -1)
        m = rng.integers(0, 255, (int(s * 0.3), s, 3), dtype=np.uint8)
        img[y + int(s * 0.65):y + int(s * 0.65) + m.shape[0], x:x + s] = m
        w.write(img)
    w.release()
    monkeypatch.setattr(reframe, "_faces", lambda gray, det: list(FACES) if gray.mean() < 150 else [close])
    segs, (W, H) = reframe.analyze(path, 0, 8)
    early = next(s for s in segs if s["t0"] <= 1.5 < s["t1"])
    late = next(s for s in segs if s["t0"] <= 6.5 < s["t1"])
    assert early["mode"] == "single" and early["faces"][0][0] < W / 3
    assert late["mode"] == "single" and abs(late["faces"][0][0] - close[0] * 3) < 30
