import os, json, subprocess
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from ai_engine import transcribe_groq_or_gemini, translate_subs_uzbek
from music_engine import generate_studio_sfx

FACE_CASCADE = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
FONT_DIR = "/usr/share/fonts/truetype/montserrat"
FONT_BLACK = f"{FONT_DIR}/Montserrat-Black.ttf"
FONT_BOLD = f"{FONT_DIR}/Montserrat-Bold.ttf"

SUB_STYLES = {
    "scary":   {"primary": "&H00FFFFFF", "active": "&H002D1FFF", "outline": "&H00000000", "size": 66, "bold": 1, "italic": 0, "border": 6, "shadow": 5},
    "tension": {"primary": "&H00FFFFFF", "active": "&H002D1FFF", "outline": "&H00000000", "size": 64, "bold": 1, "italic": 0, "border": 5, "shadow": 4},
    "action":  {"primary": "&H00FFFFFF", "active": "&H0000D4FF", "outline": "&H00000000", "size": 68, "bold": 1, "italic": 1, "border": 6, "shadow": 4},
    "funny":   {"primary": "&H00FFFFFF", "active": "&H006EFF3E", "outline": "&H00000000", "size": 64, "bold": 1, "italic": 0, "border": 5, "shadow": 3},
    "sad":     {"primary": "&H00F2F2F2", "active": "&H00FFAA44", "outline": "&H00101010", "size": 58, "bold": 1, "italic": 0, "border": 4, "shadow": 3},
    "romance": {"primary": "&H00FFFFFF", "active": "&H00B469FF", "outline": "&H00101010", "size": 58, "bold": 1, "italic": 0, "border": 4, "shadow": 3},
}

def get_ram_mb() -> int:
    for p in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            v = open(p).read().strip()
            if v.isdigit() and int(v) < 10**12:
                return max(256, int(v) // (1024 * 1024))
        except Exception: pass
    try:
        for line in open("/proc/meminfo"):
            if line.startswith("MemTotal:"): return int(line.split()[1]) // 1024
    except Exception: pass
    return 512

def probe_video(path: str) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height", "-of", "json", path], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"Video o'qilmadi (ffprobe): {r.stderr[-200:]}")
    d = json.loads(r.stdout)
    dur, w, h, has_audio = float(d["format"].get("duration", 0)), 1920, 1080, False
    for s in d.get("streams", []):
        if s.get("codec_type") == "video" and s.get("width"): w, h = int(s["width"]), int(s["height"])
        if s.get("codec_type") == "audio": has_audio = True
    return {"duration": dur, "width": w, "height": h, "has_audio": has_audio}

def detect_face_center_ratio(video_path: str, start: float, dur: float) -> float:
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened(): return 0.5
    xs = []
    for k in range(4):
        cap.set(cv2.CAP_PROP_POS_MSEC, (start + (k + 0.5) * dur / 4.0) * 1000.0)
        ok, frame = cap.read()
        if not ok or frame is None: continue
        fh, fw = frame.shape[:2]
        small = cv2.resize(frame, (240, max(135, int(240 * fh / fw))))
        del frame
        faces = FACE_CASCADE.detectMultiScale(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), 1.15, 4, minSize=(20, 20))
        if len(faces) > 0:
            fx, _, fww, _ = max(faces, key=lambda f: f[2] * f[3])
            xs.append((fx + fww / 2.0) / small.shape[1])
    cap.release()
    return float(max(0.22, min(0.78, np.median(xs)))) if xs else 0.5

async def transcribe_clip_uzbek(video_path: str, work_dir: str, start: float, length: float) -> list[dict]:
    mp3 = os.path.join(work_dir, "clip_speech.mp3")
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{start:.2f}", "-t", f"{length:.2f}", "-i", video_path,
        "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k", mp3
    ], check=False)
    if not os.path.exists(mp3) or os.path.getsize(mp3) < 1000: return []
    words, lang = await transcribe_groq_or_gemini(mp3)
    try: os.remove(mp3)
    except Exception: pass
    return await translate_subs_uzbek(words, lang) if words else []

def _ass_time(sec: float) -> str:
    sec = max(0.0, sec)
    return f"{int(sec // 3600)}:{int((sec % 3600) // 60):02d}:{sec % 60:05.2f}"

def _clean_ass(txt: str) -> str:
    return str(txt or "").replace("{", "(").replace("}", ")").replace("\n", " ").strip()

def build_ass_file(ass_path: str, subs: list[dict], mood: str, has_channel: bool,
                   hook_title: str, template: str, comment_bait: str, cold_len: float, main_dur: float, total_dur: float):
    st = SUB_STYLES.get(mood, SUB_STYLES["tension"])
    margin_v = 455 if has_channel else 400
    lines = [f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Kara,Montserrat,{st['size']},{st['primary']},{st['active']},{st['outline']},&H96000000,{st['bold']},{st['italic']},0,0,100,100,1,0,1,{st['border']},{st['shadow']},2,70,70,{margin_v},1
Style: Hook,Montserrat,62,&H00FFFFFF,&H0000D4FF,&H00000000,&HB0000000,1,0,0,0,100,100,1,0,1,6,4,8,80,80,250,1
Style: Bait,Montserrat,46,&H0000D4FF,&H00FFFFFF,&H00000000,&HC0000000,1,0,0,0,100,100,0,0,1,5,3,2,80,80,470,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"""]
    if hook_title and template == "full":
        lines.append(f"Dialogue: 2,{_ass_time(0.05)},{_ass_time(5.2)},Hook,,0,0,0,,{{\\fad(120,250)\\t(0,220,\\fscx108\\fscy108)\\t(220,450,\\fscx100\\fscy100)}}{_clean_ass(hook_title).upper()}")
    sub_limit = max(cold_len + 1.0, main_dur - 3.1)
    for item in subs:
        s, e = item["s"] + cold_len, item["e"] + cold_len
        if s >= sub_limit: continue
        e = min(e, sub_limit)
        words = _clean_ass(item["t"]).upper().split()
        if not words: continue
        per_w = max(5, int((e - s) * 100) // len(words))
        k_txt = "".join("{\\kf" + str(per_w) + "}" + w + " " for w in words).strip()
        lines.append(f"Dialogue: 1,{_ass_time(s)},{_ass_time(e)},Kara,,0,0,0,,{k_txt}")
    if comment_bait and total_dur > 5:
        lines.append(f"Dialogue: 2,{_ass_time(max(3.0, total_dur - 2.9))},{_ass_time(total_dur)},Bait,,0,0,0,,{{\\fad(200,150)}}{_clean_ass(comment_bait)}")
    with open(ass_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

def build_overlay_png(png_path: str, template: str, title: str, code: str, channel: str, bottom_txt: str):
    W, H = 1080, 1920
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    try:
        f_title, f_code = ImageFont.truetype(FONT_BLACK, 52), ImageFont.truetype(FONT_BLACK, 48)
        f_bot, f_ch = ImageFont.truetype(FONT_BOLD, 34), ImageFont.truetype(FONT_BOLD, 34)
    except Exception:
        f_title = f_code = f_bot = f_ch = ImageFont.load_default()
    YEL, RED, WHT = (255, 212, 0, 255), (229, 9, 20, 245), (255, 255, 255, 255)
    def brackets(cx, cy, bw, bh):
        L, T = 56, 9
        l, t, r, b = int(cx - bw / 2), int(cy - bh / 2), int(cx + bw / 2), int(cy + bh / 2)
        d.rectangle([l, t, l + L, t + T], fill=YEL); d.rectangle([l, t, l + T, t + L], fill=YEL)
        d.rectangle([r - L, b - T, r, b], fill=YEL); d.rectangle([r - T, b - L, r, b], fill=YEL)
    if title and template in ("classic", "ambient", "cinema"):
        words, lines_t, cur = title.upper()[:52].split(), [], ""
        for w in words:
            cand = (cur + " " + w).strip()
            if d.textlength(cand, font=f_title) < 840: cur = cand
            else:
                if cur: lines_t.append(cur)
                cur = w
        if cur: lines_t.append(cur)
        lines_t = lines_t[:2]
        cy = 310
        brackets(W // 2, cy, max(d.textlength(x, font=f_title) for x in lines_t) + 80, len(lines_t) * 62 + 44)
        for i, ln in enumerate(lines_t):
            d.text((W // 2 - d.textlength(ln, font=f_title) / 2, cy - (len(lines_t) - 1) * 31 + i * 62 - 26), ln, font=f_title, fill=WHT, stroke_width=3, stroke_fill=(0, 0, 0, 220))
    if channel:
        lbl = "@" + channel.lstrip("@")
        tw = d.textlength(lbl, font=f_ch)
        bw, bh, cy = int(tw + 46), 56, 1465
        d.rounded_rectangle([W//2 - bw//2, cy - bh//2, W//2 + bw//2, cy + bh//2], radius=12, fill=RED, outline=WHT, width=3)
        d.text((W//2 - tw/2, cy - 18), lbl, font=f_ch, fill=WHT)
    l1, l2 = f"KINO KODI: {code}", (bottom_txt or "KINO PROFILDAGI BOTDA").upper()[:36]
    w1, w2, cy = d.textlength(l1, font=f_code), d.textlength(l2, font=f_bot), 1605
    brackets(W // 2, cy, max(w1, w2) + 86, 134)
    d.text((W // 2 - w1 / 2, cy - 50), l1, font=f_code, fill=WHT, stroke_width=3, stroke_fill=(0, 0, 0, 230))
    d.text((W // 2 - w2 / 2, cy + 8), l2, font=f_bot, fill=YEL, stroke_width=2, stroke_fill=(0, 0, 0, 230))
    img.save(png_path, "PNG")

def make_cover_jpg(video_path: str, cover_path: str, seek_sec: float, title: str, code: str):
    tmp = cover_path + ".raw.jpg"
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{seek_sec:.2f}", "-i", video_path, "-vframes", "1", "-q:v", "2", tmp], check=False)
    if not os.path.exists(tmp): return
    im = Image.open(tmp).convert("RGBA").resize((1080, 1920))
    grad = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    ImageDraw.Draw(grad).rectangle([0, 1280, 1080, 1920], fill=(0, 0, 0, 170))
    im = Image.alpha_composite(im, grad)
    d = ImageDraw.Draw(im)
    try: f_big, f_cod = ImageFont.truetype(FONT_BLACK, 72), ImageFont.truetype(FONT_BLACK, 64)
    except Exception: f_big = f_cod = ImageFont.load_default()
    txt = (title or "SHOK LAHZA").upper()[:36]
    lines = [txt]
    if d.textlength(txt, font=f_big) > 940:
        w = txt.split(); lines = [" ".join(w[:len(w)//2]), " ".join(w[len(w)//2:])]
    for i, ln in enumerate(lines):
        d.text((540 - d.textlength(ln, font=f_big) / 2, 1360 + i * 82), ln, font=f_big, fill=(255, 255, 255, 255), stroke_width=6, stroke_fill=(0, 0, 0, 255))
    c_txt = f"KOD: {code}"
    cw = d.textlength(c_txt, font=f_cod)
    d.rounded_rectangle([540 - cw/2 - 40, 1555, 540 + cw/2 + 40, 1655], radius=18, fill=(229, 9, 20, 255))
    d.text((540 - cw / 2, 1570), c_txt, font=f_cod, fill=(255, 212, 0, 255))
    im.convert("RGB").save(cover_path, "JPEG", quality=92)
    try: os.remove(tmp)
    except Exception: pass

def render_pro_reel(src_video: str, out_mp4: str, cover_jpg: str, work_dir: str, info: dict, clip_spec: dict, music_info: dict | None, opts: dict):
    ram_mb = get_ram_mb()
    src_w, dur, has_audio = info["width"], info["duration"], info["has_audio"]
    want_4k = opts.get("quality") == "4k" and (src_w >= 2160 or info["height"] >= 2160) and ram_mb >= 850
    OW, OH = (2160, 3840) if want_4k else (1080, 1920)
    CRF = "18" if want_4k else "20"
    ff_threads = "1" if ram_mb < 1500 else "2"

    start = max(0.0, float(clip_spec["start"]))
    end = min(dur, start + max(20.0, float(opts.get("length", 45)) - 4.0))
    main_len = max(12.0, end - start)
    peak = clip_spec.get("peak")
    if peak is None or peak < start + 3 or peak > end - 1.5:
        peak = start + main_len * 0.65
    cold_a = max(0.0, peak - 1.2)
    cold_b = min(dur, cold_a + 2.2)
    cold_len = max(1.0, cold_b - cold_a)

    cx_ratio = detect_face_center_ratio(src_video, start, main_len)
    subs, mood = clip_spec.get("subs") or [], clip_spec.get("mood") or "tension"
    title = clip_spec.get("title") or opts.get("top_text") or ""
    code, channel, bottom = opts.get("code", "278"), opts.get("channel", ""), opts.get("bottom", "KINO PROFILDAGI BOTDA")
    template, comment_bait = opts.get("template", "ambient"), clip_spec.get("comment_bait") or "Davomini ko'rish uchun kodni botga yozing!"
    total_video_dur, end_card_dur = cold_len + main_len, 2.0
    total_dur = total_video_dur + end_card_dur

    ass_path, ov_path, sfx_path = os.path.join(work_dir, "subs.ass"), os.path.join(work_dir, "overlay.png"), os.path.join(work_dir, "sfx.wav")
    build_ass_file(ass_path, subs, mood, bool(channel), title, template, comment_bait, cold_len, total_video_dur, total_dur)
    build_overlay_png(ov_path, template, title, code, channel, bottom)
    generate_studio_sfx(sfx_path, total_dur, [{"t": 0.0, "kind": "boom", "g": 1.0}, {"t": max(0.2, cold_len - 0.3), "kind": "whoosh", "g": 0.9}, {"t": total_video_dur, "kind": "boom", "g": 0.85}])

    low_src = src_w < 1080 or opts.get("enhance", True)
    enh_f = "hqdn3d=1.4:1.4:5:5,unsharp=5:5:0.75:3:3:0.0,eq=contrast=1.06:saturation=1.12:gamma=1.02," if low_src else "eq=contrast=1.03:saturation=1.06,"
    grain_f = "noise=alls=2:allf=t+u"

    if template == "full":
        box_h = OH
        fg_crop = f"crop='min(iw,ih*9/16)':'ih':'clip((iw-ow)*{cx_ratio:.3f},0,iw-ow)':0,scale={OW}:{box_h}:flags=lanczos"
        compose = "[vmain]null[vcomp]"
    elif template == "ambient":
        box_h = int(OH * 0.56) // 2 * 2
        fg_crop = f"crop='min(iw,ih*{OW}/{box_h})':'ih':'clip((iw-ow)*{cx_ratio:.3f},0,iw-ow)':0,scale={OW}:{box_h}:flags=lanczos"
        compose = f"[vmain]split=2[vbg_in][vfg_in];[vbg_in]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,gblur=sigma=8,eq=brightness=-0.18,scale={OW}:{OH}:flags=bilinear[vbg];[vbg][vfg_in]overlay=0:(H-h)/2-20[vcomp]"
    else:
        box_h = (int(OH * 0.45) if template == "cinema" else int(OH * 0.58)) // 2 * 2
        fg_crop = f"crop='min(iw,ih*{OW}/{box_h})':'ih':'clip((iw-ow)*{cx_ratio:.3f},0,iw-ow)':0,scale={OW}:{box_h}:flags=lanczos"
        compose = f"[vmain]pad={OW}:{OH}:0:(oh-ih)/2-20:black[vcomp]"

    cold_zoom = f"scale=trunc(iw*1.12/2)*2:trunc(ih*1.12/2)*2,crop={OW}:{box_h}:'(iw-ow)/2':'(ih-oh)/2'"
    dyn_zoom = f"scale=trunc(iw*1.04/2)*2:trunc(ih*1.04/2)*2,crop={OW}:{box_h}:'(iw-ow)/2+sin(t*1.2)*8':'(ih-oh)/2+cos(t*0.9)*6'"
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-threads", ff_threads,
        "-ss", f"{cold_a:.3f}", "-t", f"{cold_len:.3f}", "-i", src_video,
        "-ss", f"{start:.3f}", "-t", f"{main_len:.3f}", "-i", src_video,
        "-loop", "1", "-t", f"{total_dur:.3f}", "-i", ov_path,
        "-i", sfx_path,
    ]
    mus_idx = None
    if music_info and os.path.exists(music_info["path"]):
        m_start = max(0.0, min(music_info["peak"], max(0.0, music_info["dur"] - total_dur)))
        cmd += ["-ss", f"{m_start:.3f}", "-t", f"{total_dur + 0.5:.3f}", "-i", music_info["path"]]
        mus_idx = 4

    prog_h = 8 if OW == 1080 else 16
    fc = [
        f"[0:v]fps=30,{fg_crop},{cold_zoom},fade=t=out:st={max(0.1, cold_len-0.15):.2f}:d=0.15:color=white,setsar=1[vcold]",
        f"[1:v]fps=30,{fg_crop},{dyn_zoom},fade=t=in:st=0:d=0.18:color=white,setsar=1[vbody]",
        f"[vcold][vbody]concat=n=2:v=1:a=0,{enh_f}{grain_f}[vmain]",
        compose,
        f"[vcomp]tpad=stop_mode=clone:stop_duration={end_card_dur}[vpad];[2:v]scale={OW}:{OH}[ov];[vpad][ov]overlay=0:0:shortest=1[vov];[vov]ass=subs.ass:fontsdir={FONT_DIR}[vsub];color=c=0xff1f2d:s={OW}x{prog_h}:r=30[pbar];[vsub][pbar]overlay=x='-W*(1-min(1,t/{total_dur:.2f}))':y={OH-prog_h}:shortest=1[vout]"
    ]

    a_mix = []
    if has_audio:
        fc.append(f"[0:a]aformat=sample_rates=44100:channel_layouts=stereo,afade=t=in:d=0.05,afade=t=out:st={max(0.05, cold_len-0.08):.2f}:d=0.08[acold];[1:a]aformat=sample_rates=44100:channel_layouts=stereo,afade=t=in:d=0.1,afade=t=out:st={max(0.1, main_len-0.3):.2f}:d=0.3[abody];[acold][abody]concat=n=2:v=0:a=1,apad=whole_dur={total_dur:.2f}[aspeech]")
        if mus_idx is not None:
            fc.append("[aspeech]asplit=2[asp_mix][asp_sc]")
            fc.append(f"[{mus_idx}:a]aformat=sample_rates=44100:channel_layouts=stereo,volume=0.55,afade=t=in:d=0.4,afade=t=out:st={max(0.5, total_dur-1.5):.2f}:d=1.5,apad=whole_dur={total_dur:.2f}[mus_raw];[mus_raw][asp_sc]sidechaincompress=threshold=0.04:ratio=5:attack=40:release=350[mus_duck]")
            a_mix.extend(["[asp_mix]", "[mus_duck]"])
        else:
            a_mix.append("[aspeech]")
    elif mus_idx is not None:
        fc.append(f"[{mus_idx}:a]aformat=sample_rates=44100:channel_layouts=stereo,volume=0.8,afade=t=in:d=0.4,afade=t=out:st={max(0.5, total_dur-1.5):.2f}:d=1.5,apad=whole_dur={total_dur:.2f}[mus_only]")
        a_mix.append("[mus_only]")

    fc.append(f"[3:a]aformat=sample_rates=44100:channel_layouts=stereo,volume=0.85,apad=whole_dur={total_dur:.2f}[asfx]")
    a_mix.append("[asfx]")
    if len(a_mix) > 1:
        fc.append(f"{''.join(a_mix)}amix=inputs={len(a_mix)}:duration=longest:normalize=0,atrim=0:{total_dur:.2f},alimiter=limit=0.95,loudnorm=I=-14:TP=-1.5:LRA=11[aout]")
    else:
        fc.append(f"{a_mix[0]}atrim=0:{total_dur:.2f},loudnorm=I=-14:TP=-1.5:LRA=11[aout]")

    cmd += ["-filter_complex", ";".join(fc), "-map", "[vout]", "-map", "[aout]", "-c:v", "libx264", "-preset", "veryfast", "-crf", CRF, "-profile:v", "high", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-map_metadata", "-1", out_mp4]
    res = subprocess.run(cmd, cwd=work_dir, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg xato: {res.stderr[-350:]}")
    make_cover_jpg(src_video, cover_jpg, peak, title, code)
