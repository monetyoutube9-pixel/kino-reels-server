import os, subprocess, hashlib, random, wave
import numpy as np
import httpx

CACHE_DIR = "/app/music_cache"
LIB_DIR = "/app/music_lib"
os.makedirs(CACHE_DIR, exist_ok=True)
os.makedirs(LIB_DIR, exist_ok=True)

MOOD_QUERIES = {
    "scary": ["dark horror ambient suspense no copyright", "creepy cinematic tension background music"],
    "action": ["epic phonk aggressive workout no copyright", "intense action movie trailer drums royalty free"],
    "sad": ["sad emotional piano violin no copyright", "heartbreak cinematic instrumental background music"],
    "romance": ["romantic emotional guitar piano no copyright", "love story soft cinematic music royalty free"],
    "funny": ["upbeat comedic quirky background music no copyright", "funny meme background instrumental"],
    "tension": ["dark thriller suspense pulse no copyright", "dramatic buildup cinematic tension music"],
}

def analyze_audio_beats(audio_path: str) -> tuple[float, float, list[float]]:
    raw_path = audio_path + ".pcm"
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", audio_path, "-vn", "-ac", "1", "-ar", "11025", "-f", "s16le", raw_path], check=True)
    pcm = np.fromfile(raw_path, dtype=np.int16).astype(np.float32) / 32768.0
    try: os.remove(raw_path)
    except Exception: pass
    sr = 11025
    dur = len(pcm) / sr
    if dur < 5: return dur, 0.0, []
    hop = 256
    n = len(pcm) // hop
    e = np.sqrt(np.mean(pcm[:n * hop].reshape(n, hop) ** 2, axis=1))
    sec_n, hps = int(dur), sr / hop
    es = np.array([np.mean(e[int(s*hps):min(n, int((s+1)*hps))]) for s in range(sec_n)])
    win = min(20, max(5, sec_n // 2))
    best_s = int(np.argmax(np.convolve(es, np.ones(win), mode="valid"))) if sec_n > win else 0
    fl = np.maximum(0.0, np.diff(e, prepend=e[0]))
    thresh = np.convolve(fl, np.ones(43) / 43.0, mode="same") * 1.55 + 1e-4
    beats, last_t = [], -1.0
    for i in range(1, n - 1):
        t = i * hop / sr
        if fl[i] > thresh[i] and fl[i] >= fl[i-1] and fl[i] >= fl[i+1] and t - last_t > 0.35:
            beats.append(round(t, 2)); last_t = t
    return dur, float(best_s), beats

async def search_internet_music(mood: str, query: str) -> str | None:
    mood = mood if mood in MOOD_QUERIES else "tension"
    search_q = (query or "").strip() or random.choice(MOOD_QUERIES[mood])
    key_hash = hashlib.md5(f"{mood}:{search_q}".encode()).hexdigest()[:12]
    cached = os.path.join(CACHE_DIR, f"{key_hash}.mp3")
    if os.path.exists(cached) and os.path.getsize(cached) > 50_000:
        return cached

    jam_id = os.getenv("JAMENDO_CLIENT_ID", "").strip()
    if jam_id:
        try:
            tag_map = {"scary": "dark", "action": "epic", "sad": "sad", "romance": "romantic", "funny": "happy", "tension": "dramatic"}
            async with httpx.AsyncClient(timeout=20.0) as client:
                r = await client.get("https://api.jamendo.com/v3.0/tracks/", params={"client_id": jam_id, "format": "json", "limit": 5, "tags": tag_map.get(mood, "cinematic"), "order": "popularity_total", "audioformat": "mp32"})
                results = r.json().get("results") or []
                if results:
                    dl = await client.get(random.choice(results[:3])["audio"])
                    if dl.status_code == 200 and len(dl.content) > 50_000:
                        with open(cached, "wb") as f: f.write(dl.content)
                        return cached
        except Exception: pass

    fs_key = os.getenv("FREESOUND_API_KEY", "").strip()
    if fs_key:
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                r = await client.get("https://freesound.org/apiv2/search/text/", params={"query": f"{search_q} music", "filter": "duration:[30 TO 240]", "fields": "id,name,previews", "sort": "rating_desc", "token": fs_key})
                results = r.json().get("results") or []
                if results:
                    mp3_url = (random.choice(results[:3]).get("previews") or {}).get("preview-hq-mp3")
                    if mp3_url:
                        dl = await client.get(mp3_url)
                        if dl.status_code == 200 and len(dl.content) > 50_000:
                            with open(cached, "wb") as f: f.write(dl.content)
                            return cached
        except Exception: pass

    try:
        subprocess.run([
            "yt-dlp", "-x", "--audio-format", "mp3", "--audio-quality", "128K",
            "--match-filter", "duration > 35 & duration < 300", "--max-downloads", "1", "--no-playlist", "-q",
            "-o", os.path.join(CACHE_DIR, f"{key_hash}.%(ext)s"), f"ytsearch3:{search_q} no copyright music"
        ], timeout=45)
        if os.path.exists(cached) and os.path.getsize(cached) > 50_000:
            return cached
    except Exception: pass
    return None

async def resolve_music(mode: str, mood: str, query: str, lib_list: list[dict], own_path: str | None) -> dict | None:
    if mode == "own" and own_path and os.path.exists(own_path):
        dur, peak, beats = analyze_audio_beats(own_path)
        return {"path": own_path, "dur": dur, "peak": peak, "beats": beats, "title": "O'z musiqangiz"}
    cands = [m for m in (lib_list or []) if m.get("mood") == mood and os.path.exists(os.path.join(LIB_DIR, f"{m['id']}.mp3"))]
    if cands and random.random() < 0.7:
        pick = random.choice(cands)
        lp = os.path.join(LIB_DIR, f"{pick['id']}.mp3")
        dur, peak, beats = analyze_audio_beats(lp)
        return {"path": lp, "dur": dur, "peak": float(pick["peak"] if pick.get("peak") is not None else peak), "beats": beats, "title": pick.get("title", "Kutubxona")}
    net_path = await search_internet_music(mood, query)
    if net_path:
        dur, peak, beats = analyze_audio_beats(net_path)
        return {"path": net_path, "dur": dur, "peak": peak, "beats": beats, "title": f"Trend ({mood})"}
    any_lib = [m for m in (lib_list or []) if os.path.exists(os.path.join(LIB_DIR, f"{m['id']}.mp3"))]
    if any_lib:
        pick = random.choice(any_lib)
        lp = os.path.join(LIB_DIR, f"{pick['id']}.mp3")
        dur, peak, beats = analyze_audio_beats(lp)
        return {"path": lp, "dur": dur, "peak": peak, "beats": beats, "title": pick.get("title", "Musiqa")}
    return None

def generate_studio_sfx(out_wav: str, total_dur: float, events: list[dict]):
    sr = 44100
    n = max(sr, int(np.ceil(total_dur * sr)))
    buf = np.zeros(n, dtype=np.float32)
    rng = np.random.default_rng(42)
    for ev in events:
        s0, kind, gain = max(0, int(ev["t"] * sr)), ev["kind"], ev.get("g", 1.0)
        if kind == "boom":
            ln = min(int(1.1 * sr), n - s0)
            if ln <= 0: continue
            t = np.arange(ln) / sr
            phase = np.cumsum(2.0 * np.pi * (34.0 + 110.0 * np.exp(-t * 10.0)) / sr)
            punch = np.tanh(np.sin(phase) * np.exp(-t * 3.8) * np.minimum(1.0, t / 0.005) * 1.8) * 0.75
            cr = np.zeros(ln, dtype=np.float32)
            cr_n = min(int(0.04 * sr), ln)
            cr[:cr_n] = rng.normal(0, 0.35, cr_n) * np.exp(-np.arange(cr_n) / (0.01 * sr))
            buf[s0:s0+ln] += (punch + cr) * gain * 0.85
        elif kind == "whoosh":
            ln = min(int(0.55 * sr), n - s0)
            if ln <= 0: continue
            env = np.sin(np.pi * np.linspace(0, 1, ln)) ** 1.7
            noise = rng.normal(0, 1, ln).astype(np.float32)
            out, val = np.zeros(ln, dtype=np.float32), 0.0
            for i in range(ln):
                val += (0.02 + 0.32 * env[i]) * (noise[i] - val); out[i] = val
            buf[s0:s0+ln] += out * env * gain * 1.4
    pcm = (np.clip(buf, -0.98, 0.98) * 32767.0).astype(np.int16)
    with wave.open(out_wav, "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr); wf.writeframes(pcm.tobytes())
