import os, uuid, time, shutil, asyncio, subprocess, hmac, hashlib, json
from fastapi import FastAPI, UploadFile, File, Request, HTTPException
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
import httpx

from ai_engine import scan_movie_chunk, analyze_clip_details, analyze_music_ai
from editor_engine import probe_video, transcribe_clip_uzbek, render_pro_reel, get_ram_mb
from music_engine import resolve_music, analyze_audio_beats, LIB_DIR
from tg_sender import send_reel_to_telegram

app = FastAPI(title="Kino Reels AI 2.0 Server")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

DATA_DIR = "/app/data"
UPLOADS_DIR = os.path.join(DATA_DIR, "uploads")
OUTPUTS_DIR = os.path.join(DATA_DIR, "outputs")
JOBS_DIR = os.path.join(DATA_DIR, "jobs")
os.makedirs(UPLOADS_DIR, exist_ok=True); os.makedirs(OUTPUTS_DIR, exist_ok=True)
os.makedirs(JOBS_DIR, exist_ok=True)

WORKER_SECRET = os.getenv("WORKER_SECRET", "change-me-secret")
PUBLIC_URL = os.getenv("PUBLIC_URL", "").rstrip("/")
JOBS: dict[str, dict] = {}
JOB_QUEUE: asyncio.Queue = asyncio.Queue()

def save_job(j: dict):
    try:
        with open(os.path.join(JOBS_DIR, f"{j['job_id']}.json"), "w") as f:
            f.write(json.dumps({k: v for k, v in j.items() if k not in ("opts", "_event")}))
    except Exception as e:
        print(f"[JOB] save_job xato: {e}", flush=True)

def verify_sig(uid: str, ts: str, sig: str) -> bool:
    if not sig or not ts: return False
    try:
        if abs(time.time() - int(ts)) > 86400: return False
    except Exception: return False
    return hmac.compare_digest(hmac.new(WORKER_SECRET.encode(), f"{uid}:{ts}".encode(), hashlib.sha256).hexdigest(), sig)

@app.on_event("startup")
async def startup_event():
    asyncio.create_task(queue_worker()); asyncio.create_task(cleanup_loop())

async def cleanup_loop():
    while True:
        await asyncio.sleep(1800)
        now = time.time()
        for folder, ttl in [(UPLOADS_DIR, 3600), (OUTPUTS_DIR, 3 * 86400)]:
            try:
                for name in os.listdir(folder):
                    p = os.path.join(folder, name)
                    if now - os.path.getmtime(p) > ttl:
                        shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else os.remove(p)
            except Exception: pass

@app.get("/health")
def health():
    return {"ok": True, "queued": JOB_QUEUE.qsize(), "ram_mb": get_ram_mb()}

@app.post("/music/upload")
async def music_upload(request: Request, file: UploadFile = File(...), mid: str = "", mime: str = "audio/mpeg"):
    if not hmac.compare_digest(request.headers.get("x-worker-secret", ""), WORKER_SECRET): raise HTTPException(403)
    mid = mid or uuid.uuid4().hex[:12]
    p = os.path.join(LIB_DIR, f"{mid}.mp3")
    raw = await file.read()
    with open(p, "wb") as f: f.write(raw)
    dur, peak, _ = analyze_audio_beats(p)
    ai = await analyze_music_ai(raw[:8 * 1024 * 1024], mime) if len(raw) <= 8 * 1024 * 1024 else None
    return {"ok": True, "id": mid, "dur": int(dur), "peak": ai.get("peak") if (ai and ai.get("peak") is not None) else peak, "mood": (ai or {}).get("mood"), "conf": (ai or {}).get("confidence", 0), "bpm": (ai or {}).get("bpm", 0), "energy": (ai or {}).get("energy", 0), "desc": (ai or {}).get("desc", "")}

@app.get("/music/file/{mid}.mp3")
def music_serve(mid: str):
    p = os.path.join(LIB_DIR, f"{os.path.basename(mid)}.mp3")
    if not os.path.exists(p): raise HTTPException(404)
    return FileResponse(p, media_type="audio/mpeg")

@app.delete("/music/delete/{mid}")
async def music_delete(mid: str, request: Request):
    if not hmac.compare_digest(request.headers.get("x-worker-secret", ""), WORKER_SECRET): raise HTTPException(403)
    p = os.path.join(LIB_DIR, f"{os.path.basename(mid)}.mp3")
    if os.path.exists(p): os.remove(p)
    return {"ok": True}

@app.post("/upload/init")
async def upload_init(request: Request):
    b = await request.json()
    if not verify_sig(str(b.get("uid", "")), str(b.get("ts", "")), str(b.get("sig", ""))): raise HTTPException(401)
    up_id = uuid.uuid4().hex[:16]
    open(os.path.join(UPLOADS_DIR, f"{up_id}{os.path.splitext(b.get('filename', 'movie.mp4'))[1][:8] or '.mp4'}"), "wb").close()
    return {"ok": True, "upload_id": up_id}

@app.post("/upload/chunk")
async def upload_chunk(upload_id: str, index: int, uid: str, ts: str, sig: str, chunk: UploadFile = File(...)):
    if not verify_sig(uid, ts, sig): raise HTTPException(401)
    matches = [f for f in os.listdir(UPLOADS_DIR) if f.startswith(upload_id)]
    if not matches: raise HTTPException(404)
    with open(os.path.join(UPLOADS_DIR, matches[0]), "ab") as f: f.write(await chunk.read())
    return {"ok": True}

@app.post("/upload/music")
async def upload_own_music(uid: str, ts: str, sig: str, file: UploadFile = File(...)):
    if not verify_sig(uid, ts, sig): raise HTTPException(401)
    p = os.path.join(UPLOADS_DIR, f"ownmus_{uuid.uuid4().hex[:12]}.mp3")
    with open(p, "wb") as f: f.write(await file.read())
    return {"ok": True, "music_path": p}

@app.post("/jobs/start")
async def jobs_start(request: Request):
    b = await request.json()
    uid = str(b.get("uid", ""))
    if not verify_sig(uid, str(b.get("ts", "")), str(b.get("sig", ""))): raise HTTPException(401)
    job_id = str(b.get("job_id") or uuid.uuid4().hex[:12])
    JOBS[job_id] = {"job_id": job_id, "uid": int(uid), "status": "queued", "step": "Navbatda...", "progress": 2, "title_choices": [], "chosen_titles": None, "results": [], "error": None, "opts": b, "_event": asyncio.Event()}
    save_job(JOBS[job_id])
    await JOB_QUEUE.put(job_id)
    return {"ok": True, "job_id": job_id}

@app.post("/jobs/{job_id}/titles")
async def confirm_titles(job_id: str, request: Request):
    j = JOBS.get(job_id)
    if not j: raise HTTPException(404)
    j["chosen_titles"] = (await request.json()).get("titles") or []
    j["_event"].set()
    return {"ok": True}

@app.get("/jobs/{job_id}")
def job_status(job_id: str):
    j = JOBS.get(job_id)
    if not j:
        p = os.path.join(JOBS_DIR, f"{os.path.basename(job_id)}.json")
        if os.path.exists(p):
            try:
                with open(p) as f: return json.loads(f.read())
            except Exception: pass
        raise HTTPException(404)
    return {k: v for k, v in j.items() if k not in ("opts", "_event")}

@app.get("/files/{job_id}/{filename}")
def serve_output(job_id: str, filename: str):
    p = os.path.join(OUTPUTS_DIR, job_id, os.path.basename(filename))
    if not os.path.exists(p): raise HTTPException(404)
    return FileResponse(p, media_type="image/jpeg" if p.endswith(".jpg") else "video/mp4")

async def download_source_url(url: str, dest: str):
    proc = await asyncio.create_subprocess_exec("yt-dlp", "-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best", "--merge-output-format", "mp4", "--no-playlist", "-o", dest, url, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    await proc.communicate()
    if proc.returncode != 0 or not os.path.exists(dest):
        async with httpx.AsyncClient(timeout=300.0, follow_redirects=True) as c:
            async with c.stream("GET", url) as r:
                r.raise_for_status()
                with open(dest, "wb") as f:
                    async for ch in r.aiter_bytes(1024 * 1024): f.write(ch)

async def queue_worker():
    while True:
        job_id = await JOB_QUEUE.get()
        try: await process_job(job_id)
        except Exception as e:
            if job_id in JOBS:
                JOBS[job_id]["status"], JOBS[job_id]["error"] = "error", str(e)[:300]
                print(f"[JOB {job_id}] XATO: {str(e)[:300]}", flush=True)
                save_job(JOBS[job_id])
        finally: JOB_QUEUE.task_done()

async def process_job(job_id: str):
    job = JOBS[job_id]
    opts, uid, worker_origin = job["opts"], int(job["opts"]["uid"]), job["opts"]["worker_origin"].rstrip("/")
    work_dir = os.path.join(OUTPUTS_DIR, job_id)
    os.makedirs(work_dir, exist_ok=True)
    src_path, cleanup_src = None, False
    def upd(step: str, prog: int, st="running"):
        job["status"], job["step"], job["progress"] = st, step, prog
        print(f"[JOB {job_id}] {step}", flush=True)
        save_job(job)
    try:
        if opts.get("upload_id"):
            matches = [f for f in os.listdir(UPLOADS_DIR) if f.startswith(opts["upload_id"])]
            if not matches: raise RuntimeError("Yuklangan kino topilmadi")
            src_path, cleanup_src = os.path.join(UPLOADS_DIR, matches[0]), True
        elif opts.get("source_url"):
            upd("🌐 Kino linkdan yuklanmoqda...", 8)
            src_path, cleanup_src = os.path.join(work_dir, "source.mp4"), True
            await download_source_url(opts["source_url"], src_path)
        else:
            raise RuntimeError("Kino berilmadi")

        upd("🔍 Kino tahlil qilinmoqda...", 14)
        info = probe_video(src_path)
        dur = info["duration"]
        if dur < 10: raise RuntimeError("Video juda qisqa")
        want, clip_len = max(1, min(15, int(opts.get("count", 3)))), int(opts.get("length", 45))

        upd("🤖 AI kinoni tomosha qilmoqda...", 22)
        chunk_sec = 600.0
        scan_sem = asyncio.Semaphore(2)

        async def scan_one(a: float, ln: float, i: int):
            async with scan_sem:
                sc = os.path.join(work_dir, f"scan_{i}.mp4")
                await asyncio.to_thread(subprocess.run, ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-skip_frame:v", "nokey", "-ss", f"{a:.1f}", "-t", f"{ln:.1f}", "-i", src_path, "-vf", "scale=-2:144,fps=1", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "36", "-c:a", "aac", "-b:a", "24k", "-ac", "1", "-ar", "16000", sc], check=False)
                if not (os.path.exists(sc) and os.path.getsize(sc) > 1000): return None
                with open(sc, "rb") as f: b = f.read()
                try: os.remove(sc)
                except Exception: pass
                return await scan_movie_chunk(b, a, ln)

        scan_tasks = []
        for i in range(min(15, max(1, int((dur + chunk_sec - 1) // chunk_sec)))):
            a, ln = i * chunk_sec, min(chunk_sec, dur - i * chunk_sec)
            if ln < 8: continue
            scan_tasks.append(scan_one(a, ln, i))

        moments, ads, credits = [], [], dur
        for sr in await asyncio.gather(*scan_tasks, return_exceptions=True):
            if not isinstance(sr, dict): continue
            off = sr["_offset"]
            for ad in (sr.get("ads") or []):
                if ad.get("e", 0) > ad.get("s", 0): ads.append((off + float(ad["s"]), off + float(ad["e"])))
            if sr.get("credits_start") is not None and off + float(sr["credits_start"]) > dur * 0.65:
                credits = min(credits, off + float(sr["credits_start"]))
            for m in (sr.get("moments") or []):
                s, e = off + float(m.get("s", 0)), off + float(m.get("e", 0))
                if e - s >= 8 and float(m.get("score", 0)) >= 4:
                    moments.append({"s": s, "e": e, "score": float(m["score"]), "mood": m.get("mood", "tension")})

        moments.sort(key=lambda x: x["score"], reverse=True)
        cands, win_len = [], clip_len + 12
        for m in moments:
            s = max(0.0, min(dur - win_len, m["s"] - 4))
            e = min(dur, s + win_len)
            if e > credits - 5 or any(s < ae and e > sa for sa, ae in ads) or any(abs(c["s"] - s) < clip_len for c in cands): continue
            cands.append({"s": s, "e": e, "mood": m["mood"]})
            if len(cands) >= want + 2: break
        if not cands:
            step = max(clip_len, (dur * 0.8) / want)
            for i in range(want):
                s = min(dur - clip_len - 1, dur * 0.08 + i * step)
                if s >= 0: cands.append({"s": s, "e": min(dur, s + win_len), "mood": "tension"})

        upd("✍️ Subtitr (Groq Whisper) va 3 xil sarlavha tayyorlanmoqda...", 40)
        final_clips = []
        for idx, c in enumerate(cands):
            if len(final_clips) >= want: break
            ln = c["e"] - c["s"]
            p_mp4 = os.path.join(work_dir, f"cand_{idx}.mp4")
            await asyncio.to_thread(subprocess.run, ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{c['s']:.2f}", "-t", f"{ln:.2f}", "-i", src_path, "-vf", "scale=-2:240,fps=1", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "32", "-c:a", "aac", "-b:a", "48k", "-ac", "1", "-ar", "22050", p_mp4], check=False)
            det = None
            if os.path.exists(p_mp4):
                with open(p_mp4, "rb") as f: det = await analyze_clip_details(f.read(), int(ln))
                try: os.remove(p_mp4)
                except Exception: pass
            if det and det.get("is_ad"): continue
            real_s = c["s"] + max(0.0, min(10.0, float((det or {}).get("hook_start", 0))))
            subs = await transcribe_clip_uzbek(src_path, work_dir, real_s, min(float(clip_len), dur - real_s))
            titles = (det or {}).get("titles") or [opts.get("top_text") or "KINO NOMINI BILMOQCHIMISIZ?"]
            final_clips.append({"start": real_s, "peak": c["s"] + float((det or {}).get("peak", clip_len * 0.6)), "mood": (det or {}).get("mood") or c["mood"], "music_query": (det or {}).get("music_query") or "", "title": titles[0], "titles": titles[:3], "emoji": (det or {}).get("emoji") or "🎬", "comment_bait": (det or {}).get("comment_bait") or "", "subs": subs})

        if not final_clips: raise RuntimeError("Mos sahna topilmadi")

        if any(len(c["titles"]) > 1 for c in final_clips):
            job["title_choices"] = [{"index": i, "start": c["start"], "titles": c["titles"], "emoji": c["emoji"]} for i, c in enumerate(final_clips)]
            upd("✍️ Sarlavhani tanlang (25 s ichida avto davom etadi)...", 48, st="awaiting_title")
            try:
                await asyncio.wait_for(job["_event"].wait(), timeout=25.0)
                if job["chosen_titles"]:
                    for i, t in enumerate(job["chosen_titles"]):
                        if i < len(final_clips) and t: final_clips[i]["title"] = str(t)[:55]
            except asyncio.TimeoutError: pass

        lib_list = []
        try:
            async with httpx.AsyncClient(timeout=15.0) as hc:
                mr = await hc.get(f"{worker_origin}/internal/music", headers={"x-worker-secret": WORKER_SECRET})
                if mr.status_code == 200: lib_list = mr.json().get("list") or []
        except Exception: pass

        base_url, code, to_ig = PUBLIC_URL or opts.get("server_url", "").rstrip("/"), opts.get("code", "278"), bool(opts.get("to_ig", False))
        want_4k = opts.get("quality") == "4k" and (info["width"] >= 2160 or info["height"] >= 2160) and get_ram_mb() >= 850
        OW, OH = (2160, 3840) if want_4k else (1080, 1920)

        for i, clip in enumerate(final_clips):
            upd(f"🎬 Reels {i+1}/{len(final_clips)} Pro Montaj qilinmoqda...", 52 + int(42 * i / len(final_clips)))
            mus = await resolve_music(opts.get("music_mode", "auto"), clip["mood"], clip["music_query"], lib_list, opts.get("own_music_path"))
            fname, cname = f"reels_{code}_{i+1:02d}.mp4", f"cover_{code}_{i+1:02d}.jpg"
            out_mp4, cover_jpg = os.path.join(work_dir, fname), os.path.join(work_dir, cname)
            await asyncio.to_thread(render_pro_reel, src_path, out_mp4, cover_jpg, work_dir, info, clip, mus, opts)
            out_info = probe_video(out_mp4)
            v_url, c_url = f"{base_url}/files/{job_id}/{fname}", f"{base_url}/files/{job_id}/{cname}"
            caption = f"{clip['title']} {clip['emoji']}\n\n{clip['comment_bait']}\n🎬 Kino kodi: {code}\n🍿 To'liq kino — profildagi botda\n\n#kino #film #reels #uzbekkino #kinokodi"
            upd(f"📤 Reels {i+1}/{len(final_clips)} Telegram'ga yuborilmoqda...", 55 + int(44 * (i + 0.8) / len(final_clips)))
            sent, how = await send_reel_to_telegram(uid, out_mp4, cover_jpg, caption, int(out_info["duration"]), OW, OH)
            try:
                async with httpx.AsyncClient(timeout=20.0) as hc:
                    await hc.post(f"{worker_origin}/internal/reel-ready", headers={"x-worker-secret": WORKER_SECRET}, json={"uid": uid, "code": code, "to_ig": to_ig, "ig_caption": f"🎬 Kino kodi: {code}\n{clip['comment_bait']}", "video_url": v_url, "cover_url": c_url})
            except Exception: pass
            print(f"[JOB {job_id}] Reels {i+1} tayyor (yuborildi={sent})", flush=True)
            job["results"].append({"index": i + 1, "title": clip["title"], "video_url": v_url, "cover_url": c_url, "sent": sent, "how": how, "music": mus["title"] if mus else "Kinoning o'z ovozi"})

        upd(f"✅ Tayyor! {len(final_clips)} ta Reels chatga yuborildi", 100, st="done")
    finally:
        if cleanup_src and src_path and os.path.exists(src_path):
            try: os.remove(src_path)
            except Exception: pass
        if opts.get("own_music_path") and os.path.exists(opts["own_music_path"]):
            try: os.remove(opts["own_music_path"])
            except Exception: pass
