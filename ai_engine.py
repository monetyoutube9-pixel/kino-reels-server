import os, json, time, asyncio, base64, re
import httpx

MODELS = ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash"]

class GeminiPool:
    def __init__(self):
        self.keys = []
        for name in ["GEMINI_API_KEY", "GEMINI_API_KEY_2", "GEMINI_API_KEY_3",
                     "GEMINI_API_KEY_4", "GEMINI_API_KEY_5", "GEMINI_API_KEY_6"]:
            v = os.getenv(name, "").strip()
            if v:
                self.keys.append(v)
        self.cooldowns = {}
        self.idx = 0

    def _next_keys(self):
        now = time.time()
        avail = [k for k in self.keys if self.cooldowns.get(k, 0) <= now]
        if not avail:
            avail = sorted(self.keys, key=lambda k: self.cooldowns.get(k, 0))
        if not avail:
            return []
        start = self.idx % len(avail)
        self.idx += 1
        return avail[start:] + avail[:start]

    async def call_json(self, parts: list, temperature: float = 0.25) -> dict | None:
        keys = self._next_keys()
        if not keys:
            return None
        payload = {
            "contents": [{"parts": parts}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": temperature},
        }
        async with httpx.AsyncClient(timeout=120.0) as client:
            for model in MODELS:
                for key in keys:
                    if self.cooldowns.get(key, 0) > time.time():
                        continue
                    try:
                        r = await client.post(
                            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                            headers={"x-goog-api-key": key, "content-type": "application/json"},
                            json=payload,
                        )
                    except Exception:
                        await asyncio.sleep(1.5)
                        continue
                    if r.status_code == 200:
                        data = r.json()
                        cands = data.get("candidates") or []
                        if not cands:
                            continue
                        p_list = (cands[0].get("content") or {}).get("parts") or []
                        text = "".join(p.get("text", "") for p in p_list if not p.get("thought"))
                        m = re.search(r"\{[\s\S]*\}", text)
                        if m:
                            try:
                                return json.loads(m.group(0))
                            except Exception:
                                pass
                        return None
                    if r.status_code in (429, 403):
                        msg = r.text.lower()
                        wait = 3600 if ("perday" in msg or "daily" in msg or "quota" in msg) else 65
                        self.cooldowns[key] = time.time() + wait
                        continue
                    if r.status_code in (400, 404):
                        break
                    if r.status_code >= 500:
                        await asyncio.sleep(2)
                        continue
        return None

POOL = GeminiPool()

async def transcribe_groq_or_gemini(audio_path: str) -> tuple[list[dict], str]:
    """0 MB RAM sarflaydi: avval tekin Groq Whisper API, bo'lmasa Gemini Audio."""
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if groq_key and os.path.exists(audio_path):
        try:
            async with httpx.AsyncClient(timeout=60.0) as c:
                with open(audio_path, "rb") as f:
                    r = await c.post(
                        "https://api.groq.com/openai/v1/audio/transcriptions",
                        headers={"Authorization": f"Bearer {groq_key}"},
                        data={"model": "whisper-large-v3-turbo", "response_format": "verbose_json", "timestamp_granularities[]": "word"},
                        files={"file": (os.path.basename(audio_path), f, "audio/mpeg")},
                    )
                if r.status_code == 200:
                    j = r.json()
                    lang = j.get("language", "unknown")
                    words = []
                    for w in (j.get("words") or []):
                        txt = (w.get("word") or "").strip()
                        if txt:
                            words.append({"s": float(w["start"]), "e": float(w["end"]), "w": txt})
                    if words:
                        return words, lang
                    # Agar word timestamp bo'lmasa segmentlardan olamiz
                    for seg in (j.get("segments") or []):
                        t = (seg.get("text") or "").strip()
                        if not t: continue
                        ws = t.split()
                        dur = max(0.3, float(seg["end"]) - float(seg["start"])) / len(ws)
                        for idx, w in enumerate(ws):
                            words.append({"s": float(seg["start"]) + idx * dur, "e": float(seg["start"]) + (idx + 1) * dur, "w": w})
                    if words:
                        return words, lang
        except Exception:
            pass

    # Zaxira: Gemini Audio orqali subtitr olish
    if os.path.exists(audio_path) and os.path.getsize(audio_path) < 10 * 1024 * 1024:
        with open(audio_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        res = await POOL.call_json([
            {"inline_data": {"mime_type": "audio/mpeg", "data": b64}},
            {"text": 'Transcribe spoken dialogue with timestamps in UZBEK LATIN. Return ONLY JSON: {"subs": [{"s": 0.0, "e": 1.5, "t": "max 4 words"}]}'}
        ], 0.15)
        if res and isinstance(res.get("subs"), list):
            words = []
            for item in res["subs"]:
                t = str(item.get("t", "")).strip()
                if not t: continue
                ws = t.split()
                s, e = float(item.get("s", 0)), float(item.get("e", 1))
                step = max(0.15, (e - s) / max(1, len(ws)))
                for i, w in enumerate(ws):
                    words.append({"s": s + i * step, "e": s + (i + 1) * step, "w": w})
            return words, "uz"
    return [], "unknown"

async def scan_movie_chunk(video_bytes: bytes, chunk_start: float, chunk_len: float) -> dict | None:
    b64 = base64.b64encode(video_bytes).decode("ascii")
    prompt = f"""You are a viral Instagram Reels film editor. This is a {int(chunk_len)}-second part of a movie (1 fps, time 0 = start).
Find the BEST moments for viral Reels (Uzbek audience). Return ONLY JSON:
{{
 "moments": up to 5 gripping SELF-CONTAINED scenes [{{"s": start_sec, "e": end_sec, "score": 1-10, "mood": "scary"|"action"|"sad"|"romance"|"funny"|"tension", "why": "5 words"}}],
 "ads": inserted promos/betting/QR/logos/trailers [{{"s": start_sec, "e": end_sec}}],
 "credits_start": number or null
}}
Score 9-10 ONLY for shocking twists, fights, scary peaks, emotional breakdowns, hilarious moments. Skip walking, black screens, credits, ALL ads."""
    res = await POOL.call_json([{"inline_data": {"mime_type": "video/mp4", "data": b64}}, {"text": prompt}], 0.25)
    if not res: return None
    res["_offset"], res["_len"] = chunk_start, chunk_len
    return res

async def analyze_clip_details(video_bytes: bytes, clip_len: int) -> dict | None:
    b64 = base64.b64encode(video_bytes).decode("ascii")
    prompt = f"""You are an elite viral Instagram Reels editor for an Uzbek audience.
Watch this {clip_len}-second movie clip (time 0 = clip start). Return ONLY JSON:
{{
 "is_ad": true if ANY part is an inserted ad, betting, Telegram/Instagram promo, QR code, or end credits, else false,
 "score": integer 1-10,
 "hook_start": number (0 to {max(1, clip_len - 30)}), best second to start so first 2s hook immediately,
 "peak": number (0 to {clip_len}), the single most shocking 2-second instant for the 5-sec MEGA HOOK cold open,
 "mood": one of "scary","action","sad","romance","funny","tension",
 "music_query": 2-3 English search keywords for trending background music matching this scene (e.g. "dark phonk", "sad piano"),
 "titles": [3 DIFFERENT viral curiosity-gap hook titles in UZBEK LATIN, 3-6 words each (1: question, 2: shock/emotion, 3: secret/twist), NO emojis, NO hashtags, NO spoilers],
 "emoji": single fitting emoji,
 "comment_bait": 1 short engaging question in UZBEK LATIN to make viewers comment (max 8 words)
}}"""
    return await POOL.call_json([{"inline_data": {"mime_type": "video/mp4", "data": b64}}, {"text": prompt}], 0.35)

async def translate_subs_uzbek(words_list: list[dict], detected_lang: str) -> list[dict]:
    if not words_list: return []
    chunks = []
    for i in range(0, len(words_list), 3):
        grp = words_list[i:i+3]
        chunks.append({"id": len(chunks), "s": round(grp[0]["s"], 2), "e": round(grp[-1]["e"], 2), "t": " ".join(w["w"] for w in grp)})
    prompt = f"""Translate/fix these movie subtitle lines into natural, punchy UZBEK LATIN script for Instagram Reels.
Source language: {detected_lang}.
Keep EXACTLY the same "id", "s", "e" values. Only update "t" (max 4 short words, natural Uzbek Latin with o', g', sh, ch).
Input: {json.dumps(chunks, ensure_ascii=False)}
Return ONLY JSON: {{"subs": [{{"id": 0, "s": 0.0, "e": 1.2, "t": "..."}}]}}"""
    res = await POOL.call_json([{"text": prompt}], 0.15)
    by_id = {}
    if res and isinstance(res.get("subs"), list):
        for item in res["subs"]:
            try: by_id[int(item["id"])] = str(item["t"]).strip()
            except Exception: pass
    return [{"s": c["s"], "e": c["e"], "t": by_id.get(c["id"]) or c["t"]} for c in chunks]

async def analyze_music_ai(audio_bytes: bytes, mime: str) -> dict | None:
    b64 = base64.b64encode(audio_bytes).decode("ascii")
    prompt = """Listen to this track. Return ONLY JSON:
{"mood": one of "scary","action","sad","romance","funny","tension", "confidence": 0-1, "bpm": integer, "peak": number (seconds where drop/chorus starts), "energy": 1-10, "desc": max 6 words in Uzbek Latin}"""
    return await POOL.call_json([{"inline_data": {"mime_type": mime, "data": b64}}, {"text": prompt}], 0.2)
