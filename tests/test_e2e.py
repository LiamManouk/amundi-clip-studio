"""Ganzer Ablauf mit ffmpeg: Testvideo + vorbereitetes Transkript → Export und Kurzfassung.
Wird übersprungen, wenn ffmpeg fehlt."""
import json
import os
import shutil
import subprocess
import sys

import pytest

from clipstudio import cli, util

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg fehlt")


def _video(path, audio=True, seconds=62):
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=1920x1080:rate=25:d={seconds}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=220:d={seconds}", "-c:a", "aac"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", path]
    subprocess.run(cmd, check=True)


@pytest.fixture
def proj(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    subprocess.run([sys.executable, os.path.join(ROOT, "examples", "make_fixture.py"), str(tmp_path)], check=True)
    (tmp_path / "cfg.json").write_text(json.dumps({"clip": {"min": 12, "max": 30, "count": 3},
                                                   "factsheet": {"TER": "0,12 %"}}))
    return tmp_path


def run(*args):
    cli.main([str(a) for a in args])


@pytest.mark.parametrize("audio", [True, False])
def test_ganzer_ablauf(proj, audio, monkeypatch):
    video = proj / "event.mp4"
    _video(str(video), audio=audio)
    p = proj / "out"
    run("ingest", video, "--project", p, "--config", proj / "cfg.json",
        "--transcript-a", proj / "transcript_a.json", "--transcript-b", proj / "transcript_b.json")
    sug = util.load(str(p / "suggestions.json"))
    k = next(s for s in sug["clips"] if "Zinsen" in s["title"])
    run("select", k["id"], "--project", p)
    run("render", k["id"], "--project", p)
    run("feedback", k["id"], "ein bisschen kürzer, Untertitel größer", "--project", p)
    st = util.load(str(p / "clips" / k["id"] / "state.json"))
    step = st["history"][0]["steps"][0]
    assert step["accepted"] is False and "Wenn die Zinsen" in step["reason"]

    with pytest.raises(SystemExit):              # Export ohne Freigaben ist gesperrt
        run("export", k["id"], "--project", p)

    monkeypatch.setattr("builtins.input", lambda *_: "")
    run("review", k["id"], "--project", p)
    run("approve", k["id"], "--role", "compliance", "--name", "Test", "--yes", "--project", p)
    run("approve", k["id"], "--role", "sprecher", "--name", "Test", "--yes", "--project", p)
    run("export", k["id"], "--project", p)
    out = p / "export" / f"{k['id']}_9x16.mp4"
    info = util.probe(str(out))
    assert (info["width"], info["height"]) == (1080, 1920) and info["has_audio"]
    proto = util.load(str(p / "export" / f"{k['id']}_Freigabeprotokoll.json"))
    assert proto["sha256"] == util.sha256_file(str(out))
    assert [d["typ"] for d in proto["disclaimer"]][:3] == ["Basis", "Prognose", "Produktbezug"]

    run("briefing", "--project", p)
    rep = util.load(str(p / "briefing" / "pruefbericht.json"))
    assert rep["zahlen_firewall"] == [] and (p / "briefing" / "linkedin.md").exists()


def test_inhaltsaenderung_nach_freigabe_sperrt_export(proj, monkeypatch):
    video = proj / "event.mp4"
    _video(str(video))
    p = proj / "out"
    run("ingest", video, "--project", p, "--config", proj / "cfg.json",
        "--transcript-a", proj / "transcript_a.json", "--transcript-b", proj / "transcript_b.json")
    kid = util.load(str(p / "suggestions.json"))["clips"][0]["id"]
    run("select", kid, "--project", p)
    run("render", kid, "--project", p)
    monkeypatch.setattr("builtins.input", lambda *_: "")
    run("review", kid, "--project", p)
    for role in ("compliance", "sprecher"):
        run("approve", kid, "--role", role, "--name", "Test", "--yes", "--project", p)
    run("feedback", kid, "ein bisschen kürzer", "--project", p)
    with pytest.raises(SystemExit):
        run("export", kid, "--project", p)
