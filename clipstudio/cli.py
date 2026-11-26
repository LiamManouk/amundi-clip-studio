"""Clip Studio – Befehlszeile. Ablauf:
  ingest → select → render → feedback → review → approve → export"""
import argparse
import datetime as dt
import os
import shutil
import sys

from . import claims as claims_mod
from . import briefing, config, edit, render, review, suggest, transcribe, util

BAR = "─" * 60


def ask(prompt, default=""):
    """input(), das bei geschlossener Eingabe (Pipe, CI) den Standardwert nimmt statt abzustürzen."""
    try:
        return input(prompt).strip()
    except EOFError:
        print()
        return default


def _now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


class Project:
    def __init__(self, path):
        self.dir = path
        self.meta = util.load(os.path.join(path, "project.json"))
        if not self.meta:
            sys.exit(f"Kein Projekt in {path}. Zuerst: clipstudio ingest VIDEO --project {path}")
        self.cfg = config.load(os.path.join(path, "config.json"))
        self.words = util.load(os.path.join(path, "words.json"))
        self.claims = util.load(os.path.join(path, "claims.json"))

    def save_words_claims(self):
        util.save(os.path.join(self.dir, "words.json"), self.words)
        util.save(os.path.join(self.dir, "claims.json"), self.claims)

    def clip(self, cid):
        path = os.path.join(self.dir, "clips", cid, "state.json")
        st = util.load(path)
        if not st:
            sys.exit(f"Clip {cid} ist nicht ausgewählt. Zuerst: clipstudio select {cid}")
        st["dir"] = os.path.dirname(path)
        return st

    def save_clip(self, st):
        util.save(os.path.join(st["dir"], "state.json"), st)


def cmd_ingest(a):
    util.need("ffmpeg"); util.need("ffprobe")
    os.makedirs(a.project, exist_ok=True)
    cfg = config.load(a.config)
    util.save(os.path.join(a.project, "config.json"), cfg)
    video = os.path.abspath(a.video)
    info = util.probe(video)
    util.save(os.path.join(a.project, "project.json"), {"video": video, "video_info": info, "created": _now()})
    print(f"\n1 · Video: {os.path.basename(video)} ({util.fmt(info['duration'])}, {info['width']}×{info['height']})")
    print("2 · Transkript mit Finanz-Kontext")
    rng = transcribe.parse_range(a.range) if a.range else None
    if rng:
        print(f"  Nur Ausschnitt {util.fmt(rng[0])}–{util.fmt(rng[1])}")
    words = transcribe.transcribe(video, a.project, cfg, a.transcript_a, a.transcript_b, rng)
    if not words:
        sys.exit("Keine Sprache erkannt. Tonspur prüfen.")
    print("  Zerlege in Claims …")
    cl = claims_mod.build(words, cfg)
    util.save(os.path.join(a.project, "claims.json"), cl)
    print(f"  {len(cl)} Claims, jeder mit Typ und Disclaimer\n")
    print("3 · Clip-Vorschläge (nur Text)")
    kept, dropped = suggest.build(cl, cfg)
    util.save(os.path.join(a.project, "suggestions.json"), {"clips": kept, "dropped": dropped})
    _print_suggestions(kept, dropped, cl)
    print(f"\nWeiter mit: clipstudio select {' '.join(k['id'] for k in kept[:1]) or 'K1'} --project {a.project}")


def _print_suggestions(kept, dropped, cl):
    by = {c["id"]: c for c in cl}
    for k in kept:
        print(f"\n  [{k['id']}] {k['title']}  ({k['duration']:.0f} s, {', '.join(k['claims'])})")
        print(f"       „{by[k['claims'][0]]['text'][:90]}“")
        print(f"       Warum: {k['reason']}")
    if dropped:
        print(f"\n  Von der Prüfschicht aussortiert: {len(dropped)}")
        for d in dropped:
            print(f"   – {d['title'][:50]}: {d['issues'][0]['text']}")


def cmd_claims(a):
    p = Project(a.project)
    for c in p.claims:
        d = c.get("disclaimer") or "Basis"
        print(f"{c['id']:>4} {util.fmt(c['start'])} [{c['type']}, Disclaimer: {d}] {c['text']}")


def cmd_suggestions(a):
    p = Project(a.project)
    s = util.load(os.path.join(a.project, "suggestions.json"))
    _print_suggestions(s["clips"], s["dropped"], p.claims)


def cmd_select(a):
    p = Project(a.project)
    s = util.load(os.path.join(a.project, "suggestions.json"))
    by = {k["id"]: k for k in s["clips"]}
    for cid in a.clips:
        if cid not in by:
            sys.exit(f"Unbekannter Vorschlag {cid}. Verfügbar: {', '.join(by)}")
        d = os.path.join(a.project, "clips", cid)
        os.makedirs(d, exist_ok=True)
        util.save(os.path.join(d, "state.json"), {"id": cid, "title": by[cid]["title"], "claims": by[cid]["claims"],
                                                 "style": {}, "version": 0, "history": [], "review": [],
                                                 "approvals": {}, "needs_render": True})
        print(f"4 · {cid} ausgewählt: {by[cid]['title']}")
    print(f"\nWeiter mit: clipstudio render {a.clips[0]} --project {a.project}")


def _render(p, st):
    info = render.render(p.meta, st, p.words, p.claims, p.cfg)
    st["render"] = {k: v for k, v in info.items()}
    st["needs_render"] = False
    items = review.build(st, info, p.words, p.claims, p.cfg)
    p.save_clip(st)
    o, n = review.summary(items)
    print(f"  Fertig: {info['file']}  ({info['length']} s + End-Card)")
    print(f"  Sicherheitswert: {o} Stelle(n) brauchen einen Menschen" + (" → clipstudio review " + st["id"] if o else ""))


def cmd_render(a):
    p = Project(a.project)
    st = p.clip(a.clip)
    print(f"\n5 · Generierung {st['id']}: {st['title']}")
    _render(p, st)


def cmd_feedback(a):
    p = Project(a.project)
    st = p.clip(a.clip)
    print(f"\n6 · Feedback: „{a.text}“")
    entry = edit.apply(st, a.text, p.claims, p.words, p.cfg)
    print("7 · Prüfschicht")
    for s in entry["steps"]:
        print(f"  Vorschlag: {s['proposal']}")
        if s.get("accepted"):
            print(f"  ✓ übernommen. {s.get('result', '')}")
        else:
            print(f"  ✕ verworfen. {s.get('reason', '')}")
            if s.get("repair"):
                print(f"  ✓ stattdessen: {s['repair']}")
        if s.get("warning"):
            print(f"  ! {s['warning']}")
    p.save_clip(st)
    print()
    _render(p, st)


def cmd_review(a):
    p = Project(a.project)
    st = p.clip(a.clip)
    if st.get("needs_render"):
        sys.exit("Erst neu rendern: clipstudio render " + st["id"])
    items = [i for i in st["review"] if i["status"] == "offen" and i["role"] == "cutter"]
    print(f"\n9 · Sicherheitswert {st['id']}: {len(items)} Stelle(n) für dich"
          f" · Rest automatisch gesichert (≥ {p.cfg['thresholds']['auto']})")
    rerender = False
    for it in items:
        print(BAR)
        if it["kind"] == "wort":
            print(f"  {util.fmt(it['t'])} · Wert {it['score']:.2f} · Claim {it['claim']}")
            print(f"  Modell A: {it['heard_a']}   Modell B: {it['heard_b'] or '–'}"
                  + (f"   Factsheet: {it['factsheet']} ✓" if it.get("factsheet") else ""))
            default = it["heard_a"]
            if it.get("factsheet") and it["factsheet"] not in it["heard_a"] and it["heard_b"]:
                default = it["heard_b"]
            ans = default if a.yes else (ask(f"  Enter = „{default}“ übernehmen, sonst Korrektur tippen: ") or default)
            idx = it.get("words") or [int(it["id"][1:])]
            if ans != it["heard_a"]:
                # ganze Stelle ersetzen: erstes Wort trägt die Korrektur, die übrigen entfallen
                p.words[idx[0]]["w"] = ans
                for i in idx[1:]:
                    p.words[i]["w"] = ""
                rerender = True
                print(f"  Korrigiert → Claim {it['claim']} wird neu geprüft")
            for i in idx:
                p.words[i].update(score=1.0, agree=True, confirmed=_now())
            it["status"] = "bestätigt"; it["value"] = ans
        elif it["kind"] == "bild":
            print(f"  {util.fmt(it['t0'])}–{util.fmt(it['t1'])} · Wert {it['score']:.2f} · {it['hint']}")
            ans = "" if a.yes else ask("  Enter = passt, s = Split oben/unten: ").lower()
            if ans == "s":
                st.setdefault("force_split", []).append([it["t0"], it["t1"]]); rerender = True
            it["status"] = "bestätigt"
        else:
            print(f"  {it['kind'].upper()} · {it['hint']}")
            if it.get("blocking"):
                print("  Blockiert: über Feedback oder andere Claim-Auswahl lösen.")
                continue
            ans = "" if a.yes else ask("  Enter = bestätigen: ")
            it["status"] = "bestätigt"
    if rerender:
        changed = claims_mod.refresh_text(p.claims, p.words, p.cfg)
        p.save_words_claims()
        if set(changed) & set(st["claims"]):
            st["approvals"] = {}
            print(f"  Geändert: {', '.join(changed)} – bisherige Freigaben verfallen")
        p.save_clip(st)
        print("\n  Änderungen am Inhalt → Claim-Check und neuer Render")
        _render(p, st)
    else:
        p.save_words_claims()
        p.save_clip(st)
    rest = [i for i in st["review"] if i["role"] == "compliance"]
    if rest:
        print(f"\n  {len(rest)} Punkt(e) gehen an Compliance: clipstudio approve {st['id']} --role compliance --name …")


def cmd_approve(a):
    p = Project(a.project)
    st = p.clip(a.clip)
    if st.get("needs_render"):
        sys.exit("Erst neu rendern.")
    sel = [c for c in p.claims if c["id"] in st["claims"]]
    print(f"\n10 · Freigabe {st['id']} als {a.role}: {a.name}")
    if a.role == "compliance":
        for it in st["review"]:
            if it["role"] == "compliance":
                print(f"  • {it['claim']}: {it['hint']}")
        print("  End-Card:")
        for t, d in st["render"]["disclaimers"]:
            print(f"    [{t}] {d}")
    for c in sel:
        print(f"  {c['id']} „{c['text']}“")
    if not a.yes and ask("  Freigeben? [j/N] ").lower() not in ("j", "ja", "y"):
        sys.exit("Nicht freigegeben.")
    if a.role == "compliance":
        for it in st["review"]:
            if it["role"] == "compliance":
                it["status"] = "bestätigt"
    st.setdefault("approvals", {})[a.role] = {"name": a.name, "time": _now(),
                                               "claims": {c["id"]: c["hash"] for c in sel}}
    p.save_clip(st)
    print("  ✓ freigegeben")


def cmd_export(a):
    p = Project(a.project)
    st = p.clip(a.clip)
    problems = []
    if st.get("needs_render"):
        problems.append("Clip muss neu gerendert werden.")
    for it in st.get("review", []):
        if it["status"] != "bestätigt":
            problems.append(f"Offen: {it['kind']} {it.get('claim') or ''} {it.get('hint') or it.get('heard_a') or ''}".strip())
    sel = {c["id"]: c for c in p.claims if c["id"] in st["claims"]}
    for role in ("compliance", "sprecher"):
        ap = st.get("approvals", {}).get(role)
        if not ap:
            problems.append(f"Freigabe fehlt: {role}")
        elif any(sel[i]["hash"] != h for i, h in ap["claims"].items() if i in sel) or set(ap["claims"]) != set(sel):
            problems.append(f"Freigabe {role} ist veraltet (Inhalt hat sich geändert).")
    if problems:
        print("Export gesperrt:")
        for x in problems:
            print("  – " + x)
        sys.exit(1)
    out = os.path.join(a.project, "export"); os.makedirs(out, exist_ok=True)
    dst = os.path.join(out, f"{st['id']}_9x16.mp4")
    shutil.copyfile(st["render"]["file"], dst)
    proto = {
        "clip": st["id"], "titel": st["title"], "datei": os.path.basename(dst), "sha256": util.sha256_file(dst),
        "quelle": os.path.basename(p.meta["video"]), "fenster_s": st["render"]["window"],
        "laenge_s": st["render"]["length"], "bereinigt": st["render"]["stats"],
        "claims": [{"id": c["id"], "typ": c["type"], "text": c["text"], "sha256": c["hash"]} for c in sel.values()],
        "disclaimer": [{"typ": t, "text": d} for t, d in st["render"]["disclaimers"]],
        "pruefschicht": st.get("history", []),
        "sicherheitswert": st.get("review", []),
        "freigaben": st["approvals"], "exportiert": _now(),
    }
    util.save(os.path.join(out, f"{st['id']}_Freigabeprotokoll.json"), proto)
    with open(os.path.join(out, f"{st['id']}_Freigabeprotokoll.md"), "w", encoding="utf-8") as f:
        f.write(f"# Freigabeprotokoll {st['id']}: {st['title']}\n\n")
        f.write(f"- Datei: `{proto['datei']}` (SHA-256 `{proto['sha256'][:16]}…`)\n- Länge: {proto['laenge_s']} s + End-Card\n")
        f.write(f"- Exportiert: {proto['exportiert']}\n\n## Claims\n\n")
        for c in proto["claims"]:
            f.write(f"- **{c['id']}** ({c['typ']}): {c['text']}\n")
        f.write("\n## End-Card\n\n" + "".join(f"- [{d['typ']}] {d['text']}\n" for d in proto["disclaimer"]))
        f.write("\n## Prüfschicht\n\n")
        for h in proto["pruefschicht"]:
            for s in h["steps"]:
                f.write(f"- „{h['feedback']}“ → {s['proposal']}: {'übernommen' if s.get('accepted') else 'verworfen – ' + s.get('reason', '')}"
                        + (f" → {s['repair']}" if s.get("repair") else "") + "\n")
        f.write("\n## Freigaben\n\n" + "".join(f"- {r}: {v['name']} ({v['time']})\n" for r, v in proto["freigaben"].items()))
    print(f"\n✓ Export: {dst}\n✓ Protokoll: {out}/{st['id']}_Freigabeprotokoll.md")


def cmd_briefing(a):
    p = Project(a.project)
    states = [p.clip(c) for c in a.clips] if a.clips else None
    title = a.title or p.cfg.get("event_title") or os.path.splitext(os.path.basename(p.meta["video"]))[0]
    print(f"\nP2 · Audio-Kurzfassung und Begleittexte: {title}")
    out, rep = briefing.build(p.dir, p.claims, p.words, p.cfg, title, states)
    print(f"  {len(rep['claims'])} Claims, {rep['woerter']} Wörter (≈ {rep['geschaetzt_min']} Min.)"
          + (f", MP3 {rep.get('dauer_s', '?')} s" if rep["mp3"] else ""))
    lo, hi = p.cfg["briefing_words"]
    if rep["woerter"] < lo:
        print("  Hinweis: zu wenig Material für 2 Minuten – weitere Claims/Clips einbeziehen.")
    print(f"  Zahlen-Firewall: {'✓' if not rep['zahlen_firewall'] else '✕ ' + '; '.join(z['text'] for z in rep['zahlen_firewall'])}")
    if rep["ki_entwurf_verworfen"]:
        print("  KI-Textentwurf verworfen (Vorlage genutzt): " + rep["ki_entwurf_verworfen"][0])
    if rep["compliance_pflicht"]:
        print(f"  Compliance-Pflicht: {', '.join(rep['compliance_pflicht'])}")
    print(f"  Dateien: {out}/ (sprechtext.md, linkedin.md, newsletter.md, pruefbericht.json"
          + (", kurzfassung.mp3)" if rep["mp3"] else ")"))
    print("  Status: Entwurf – vor Veröffentlichung von Compliance freigeben")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="clipstudio", description="Event-Video → geprüfte 9:16-Clips")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--project", default="studio_out", help="Projektordner (Standard: studio_out)")
    sp = ap.add_subparsers(dest="cmd", required=True)
    _add = sp.add_parser
    sp.add_parser = lambda *x, **k: _add(*x, parents=[common], **k)
    x = sp.add_parser("ingest", help="Schritt 1–3: Video, Transkript, Claims, Vorschläge")
    x.add_argument("video"); x.add_argument("--config")
    x.add_argument("--transcript-a", help="vorbereitetes Transkript (JSON-Wortliste) statt Modell A")
    x.add_argument("--transcript-b", help="vorbereitetes Transkript statt Modell B")
    x.add_argument("--range", help="nur diesen Ausschnitt transkribieren, z. B. 05:00-12:00 (spart Zeit)")
    x.set_defaults(f=cmd_ingest)
    sp.add_parser("claims", help="Claims anzeigen").set_defaults(f=cmd_claims)
    sp.add_parser("suggestions", help="Vorschläge anzeigen").set_defaults(f=cmd_suggestions)
    x = sp.add_parser("select", help="Schritt 4: Vorschläge auswählen"); x.add_argument("clips", nargs="+"); x.set_defaults(f=cmd_select)
    x = sp.add_parser("render", help="Schritt 5/8: Clip rendern"); x.add_argument("clip"); x.set_defaults(f=cmd_render)
    x = sp.add_parser("feedback", help="Schritt 6/7: Feedback + Prüfschicht"); x.add_argument("clip"); x.add_argument("text"); x.set_defaults(f=cmd_feedback)
    x = sp.add_parser("review", help="Schritt 9: kritische Stellen prüfen"); x.add_argument("clip")
    x.add_argument("--yes", action="store_true", help="Vorschläge ohne Rückfrage übernehmen"); x.set_defaults(f=cmd_review)
    x = sp.add_parser("approve", help="Schritt 10: Freigabe"); x.add_argument("clip")
    x.add_argument("--role", choices=["compliance", "sprecher"], required=True); x.add_argument("--name", required=True)
    x.add_argument("--yes", action="store_true"); x.set_defaults(f=cmd_approve)
    x = sp.add_parser("export", help="Schritt 10: Export mit Freigabeprotokoll"); x.add_argument("clip"); x.set_defaults(f=cmd_export)
    x = sp.add_parser("briefing", help="P2: Audio-Kurzfassung (MP3) + LinkedIn/Newsletter-Text")
    x.add_argument("--clips", nargs="*", help="nur Claims dieser Clips (Standard: ganzes Event)")
    x.add_argument("--title"); x.set_defaults(f=cmd_briefing)
    a = ap.parse_args(argv)
    a.f(a)


if __name__ == "__main__":
    main()
