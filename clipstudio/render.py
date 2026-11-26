"""Schritt 5/8: 9:16-Clip rendern – Ähms und Atempausen raus, Sprecher-Zuschnitt,
Untertitel aus den Wort-Zeitstempeln, Logo, Bauchbinde, Disclaimer-End-Card. Ein ffmpeg-Durchlauf."""
import os
import re
import textwrap

from PIL import Image, ImageDraw, ImageFont

from . import reframe, util

OUT_W, OUT_H, FPS = 1080, 1920, 30


def window(ids, claims, words):
    sel = [c for c in claims if c["id"] in ids]
    first, last = sel[0], sel[-1]
    prev_end = words[first["w0"] - 1]["end"] if first["w0"] > 0 else 0.0
    next_start = words[last["w1"] + 1]["start"] if last["w1"] + 1 < len(words) else last["end"] + 1.0
    s = max(prev_end + 0.02, first["start"] - 0.15)
    e = min(next_start - 0.02, last["end"] + 0.3)
    return s, e, words[first["w0"]:last["w1"] + 1]


def keep_intervals(s, e, cw, cfg):
    """Ähms und lange Pausen herausschneiden – nur zwischen Wörtern, nie in einem Wort."""
    fillers = set(cfg["fillers"])
    keep, cur, prev = [], s, None
    stats = {"aehm": 0, "pausen": 0}
    for w in cw:
        if prev is not None:
            gap = w["start"] - prev["end"]
            if gap > cfg["pause"]:
                a = prev["end"] + cfg["pause_keep"] / 2
                b = w["start"] - cfg["pause_keep"] / 2
                if a > cur:
                    keep.append((cur, a))
                cur = max(cur, b)
                stats["pausen"] += 1
        if not w["w"]:
            continue
        if w["w"].lower().strip(",.!?;:") in fillers:
            if w["start"] > cur:
                keep.append((cur, w["start"]))
            cur = max(cur, w["end"])
            stats["aehm"] += 1
        prev = w
    keep.append((cur, e))
    keep = [(round(a, 3), round(b, 3)) for a, b in keep if b - a > 0.05]
    stats["sek"] = round((e - s) - sum(b - a for a, b in keep), 1)
    return keep, stats


def mapper(keep):
    offs, acc = [], 0.0
    for a, b in keep:
        offs.append((a, b, acc))
        acc += b - a

    def m(t):
        for a, b, o in offs:
            if t < a:
                return o
            if t <= b:
                return o + (t - a)
        return acc
    return m, acc


def _layout_filter(seg, W, H, tag):
    cw = int(H * 9 / 16) // 2 * 2
    if seg["mode"] == "split" and len(seg["faces"]) >= 2:
        h2 = int(H * 0.62) // 2 * 2
        w2 = min(W, int(h2 * 1.125)) // 2 * 2
        parts = []
        for f in seg["faces"][:2]:
            x, y, w, h = f
            X = int(min(max(x + w / 2 - w2 / 2, 0), W - w2))
            Y = int(min(max(y + h / 2 - h2 * 0.45, 0), H - h2))
            parts.append(f"crop={w2}:{h2}:{X}:{Y},scale={OUT_W}:{OUT_H // 2}")
        return (f"split=2[{tag}a][{tag}b];[{tag}a]{parts[0]}[{tag}c];[{tag}b]{parts[1]}[{tag}d];"
                f"[{tag}c][{tag}d]vstack")
    if seg["mode"] in ("single", "split") and seg["faces"]:
        x, y, w, h = seg["faces"][0]
        X = int(min(max(x + w / 2 - cw / 2, 0), W - cw))
    else:
        X = (W - cw) // 2
    return f"crop={cw}:{H}:{X}:0,scale={OUT_W}:{OUT_H}"


def _ass_time(t):
    t = max(0, t)
    h = int(t // 3600); m = int(t % 3600 // 60); s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _ass_escape(t):
    return t.replace("\\", "/").replace("{", "(").replace("}", ")")


def line_limit(style):
    size = 82 if style.get("size") == "large" else 66
    return max(14, int(920 / (size * 0.58)))


def cues(words_out, max_chars=48):
    """Wörter (mit Ausgabezeiten) zu Untertiteln: max. 2 Zeilen, ca. 3,5 s."""
    out, cur = [], []
    for w in words_out:
        cur.append(w)
        text = " ".join(x["w"] for x in cur)
        dur = cur[-1]["e"] - cur[0]["s"]
        if len(text) > max_chars or dur > 3.5 or re.search(r"[.?!]$", w["w"]) or (w["w"].endswith(",") and len(text) > max_chars * 0.6):
            out.append(cur); cur = []
    if cur:
        out.append(cur)
    res = []
    for k, c in enumerate(out):
        text = util.join_words([{"w": x["w"]} for x in c])
        end = out[k + 1][0]["s"] if k + 1 < len(out) else c[-1]["e"] + 0.4
        res.append({"s": c[0]["s"], "e": min(end, c[-1]["e"] + 0.6), "text": text})
    return res


def _two_lines(text, limit):
    if len(text) <= limit:
        return [text]
    lines = textwrap.wrap(text, width=min(limit, max(10, (len(text) + 1) // 2 + 3)))
    return lines if len(lines) <= 2 else textwrap.wrap(text, width=limit)


def write_ass(path, subs, lowers, style, font_name):
    size = 82 if style.get("size") == "large" else 66
    if style.get("box"):
        sub = f"Style: Sub,{font_name},{size},&H00FFFFFF,&H00FFFFFF,&H99000000,&H99000000,-1,0,0,0,100,100,0,0,3,14,0,2,80,80,430,1"
    else:
        sub = f"Style: Sub,{font_name},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,5,0,2,80,80,430,1"
    name = f"Style: Name,{font_name},42,&H00161414,&H00161414,&H00F8FAFA,&H00F8FAFA,-1,0,0,0,100,100,0,0,3,16,0,1,70,70,700,1"
    lines = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {OUT_W}", f"PlayResY: {OUT_H}", "WrapStyle: 0", "",
             "[V4+ Styles]",
             "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
             "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
             "MarginR, MarginV, Encoding", sub, name, "", "[Events]",
             "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    hl = style.get("highlight", True)
    for c in subs:
        parts = []
        for ln in _two_lines(c["text"], line_limit(style)):
            ln = _ass_escape(ln)
            if hl:
                ln = re.sub(r"(\d+(?:[.,]\d+)*(?:\s?%)?)", r"{\\c&H1A40E8&}\1{\\c&HFFFFFF&}", ln)
            parts.append(ln)
        joined = "\\N".join(parts)
        anim = r"{\fad(60,0)\fscx108\fscy108\t(0,140,\fscx100\fscy100)}"
        lines.append(f"Dialogue: 0,{_ass_time(c['s'])},{_ass_time(c['e'])},Sub,,0,0,0,,{anim}{joined}")
    for lo in lowers:
        txt = _ass_escape(lo["name"]) + (r"\N{\fs30\b0}" + _ass_escape(lo["role"]) if lo.get("role") else "")
        lines.append(f"Dialogue: 1,{_ass_time(lo['s'])},{_ass_time(lo['s'] + 3.2)},Name,,0,0,0,,{{\\fad(250,250)}}{txt}")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def disclaimers_for(ids, claims, cfg):
    d = cfg["disclaimers"]
    types = []
    for c in claims:
        if c["id"] in ids and c.get("disclaimer") and c["disclaimer"] not in types:
            types.append(c["disclaimer"])
    return [("Basis", d["Basis"])] + [(t, d[t]) for t in types if t in d] + ([("KI", d["KI"])] if "KI" in d else [])


def endcard(path, items, cfg):
    bold = util.find_font(cfg, True); regular = util.find_font(cfg, False) or bold
    img = Image.new("RGB", (OUT_W, OUT_H), (20, 20, 22))
    dr = ImageDraw.Draw(img)
    ft = ImageFont.truetype(bold, 64) if bold else ImageFont.load_default()
    fb = ImageFont.truetype(regular, 42) if regular else ImageFont.load_default()
    blocks = [textwrap.wrap(text, 38) for _, text in items]
    height = 110 + sum(len(b) * 58 + 36 for b in blocks)
    y = (OUT_H - height) // 2
    if cfg.get("logo") and os.path.exists(cfg["logo"]) and not cfg["logo"].endswith(".svg"):
        lg = Image.open(cfg["logo"]).convert("RGBA")
        lg.thumbnail((360, 140))
        img.paste(lg, ((OUT_W - lg.width) // 2, max(120, y - lg.height - 80)), lg)
    dr.rectangle([90, y, 104, y + 64], fill=(232, 64, 26))
    dr.text((130, y - 6), "Wichtige Hinweise", font=ft, fill=(250, 250, 248))
    y += 110
    for b in blocks:
        for ln in b:
            dr.text((130, y), ln, font=fb, fill=(225, 225, 228)); y += 58
        y += 36
    img.save(path)
    words = sum(len(t.split()) for _, t in items)
    return round(min(7.0, max(4.0, words / 3.0)), 1)


def render(proj, st, words, claims, cfg):
    info = proj["video_info"]
    W, H = info["width"], info["height"]
    s, e, cw = window(st["claims"], claims, words)
    keep, stats = keep_intervals(s, e, cw, cfg)
    print(f"  Bereinigt: {stats['aehm']} Ähms, {stats['pausen']} Atempausen, −{stats['sek']} s")
    print("  Analysiere Sprecher für den Zuschnitt …")
    layout, _ = reframe.analyze(proj["video"], s, e, force_split=[tuple(x) for x in st.get("force_split", [])])
    m, body_len = mapper(keep)

    # Stücke = Behalten-Intervalle × Layout-Abschnitte
    pieces = []
    for a, b in keep:
        for seg in layout:
            x0, x1 = max(a, seg["t0"]), min(b, seg["t1"])
            if x1 - x0 > 0.04:
                pieces.append((x0, x1, seg))
    clip_dir = st["dir"]
    fillers = set(cfg["fillers"])
    words_out = [{"w": w["w"], "s": m(w["start"]), "e": m(w["end"]), "i": w["i"]}
                 for w in cw if w["w"] and w["w"].lower().strip(",.!?;:") not in fillers]
    subs = cues(words_out, 2 * line_limit(st.get("style", {})))
    lowers, last = [], None
    for seg in layout:
        sp = seg.get("speaker")
        if sp is not None and sp != last and sp < len(cfg["speakers"]) and cfg["speakers"][sp].get("name"):
            lowers.append({"s": m(seg["t0"]), **cfg["speakers"][sp]})
        last = sp if sp is not None else last
    font = util.find_font(cfg, True)
    font_name = ImageFont.truetype(font, 10).getname()[0] if font else "Arial"
    write_ass(os.path.join(clip_dir, "subs.ass"), subs, lowers, st.get("style", {}), font_name)
    items = disclaimers_for(st["claims"], claims, cfg)
    end_len = endcard(os.path.join(clip_dir, "endcard.png"), items, cfg)

    n = len(pieces)
    has_audio = info.get("has_audio", True)
    cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{s:.3f}", "-t", f"{e - s:.3f}", "-i", proj["video"],
           "-loop", "1", "-framerate", str(FPS), "-t", str(end_len), "-i", "endcard.png",
           "-f", "lavfi", "-t", str(end_len), "-i", "anullsrc=r=48000:cl=stereo"]
    if not has_audio:
        cmd += ["-f", "lavfi", "-t", f"{e - s:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    logo = cfg.get("logo")
    use_logo = bool(logo and os.path.exists(logo) and not logo.endswith(".svg"))
    if use_logo:
        cmd += ["-i", os.path.abspath(logo)]
    ain = "3:a" if not has_audio else "0:a"
    g = [f"[0:v]fps={FPS},split={n}" + "".join(f"[vs{i}]" for i in range(n)),
         f"[{ain}]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,asplit={n}" + "".join(f"[as{i}]" for i in range(n))]
    for i, (x0, x1, seg) in enumerate(pieces):
        a, b = x0 - s, x1 - s
        g.append(f"[vs{i}]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS,{_layout_filter(seg, W, H, f'p{i}')},"
                 f"setsar=1,format=yuv420p[v{i}]")
        d = b - a
        g.append(f"[as{i}]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS,afade=t=in:st=0:d=0.01,"
                 f"afade=t=out:st={max(0, d - 0.015):.3f}:d=0.015[a{i}]")
    g.append("".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[cv][ca]")
    fontsdir = os.path.dirname(font).replace("\\", "/") if font else None
    g.append(f"[cv]subtitles=subs.ass" + (f":fontsdir='{fontsdir}'" if fontsdir else "") + "[sv]")
    if use_logo:
        li = 4 if not has_audio else 3
        x = "W-w-60" if st.get("style", {}).get("logo") == "right" else "60"
        g.append(f"[{li}:v]scale=200:-1[lg]")
        g.append(f"[sv][lg]overlay={x}:70[mv]")
    else:
        g.append("[sv]null[mv]")
    fo = max(0.0, body_len - 0.35)
    g.append(f"[mv]fade=t=in:st=0:d=0.25,fade=t=out:st={fo:.3f}:d=0.35[mf]")
    g.append(f"[ca]afade=t=out:st={fo:.3f}:d=0.35[cf]")
    g.append(f"[1:v]scale={OUT_W}:{OUT_H},setsar=1,fps={FPS},format=yuv420p,fade=t=in:st=0:d=0.35[ev]")
    g.append("[2:a]aformat=sample_fmts=fltp:channel_layouts=stereo[ea]")
    g.append("[mf][cf][ev][ea]concat=n=2:v=1:a=1[ov][oa]")
    st["version"] = st.get("version", 0) + 1
    out_name = f"v{st['version']}.mp4"
    cmd += ["-filter_complex", ";".join(g), "-map", "[ov]", "-map", "[oa]", "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "20", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_name]
    print(f"  Rendere {out_name} ({n} Stücke, {body_len:.1f} s + {end_len} s End-Card) …")
    util.run(cmd, cwd=clip_dir)
    return {"file": os.path.join(clip_dir, out_name), "window": [s, e], "keep": keep, "layout": layout,
            "stats": stats, "subs": subs, "words_out": words_out, "disclaimers": items,
            "length": round(body_len, 1), "endcard": end_len}
