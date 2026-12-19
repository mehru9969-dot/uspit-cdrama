from fastapi import FastAPI, UploadFile, File, HTTPException, Form
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pathlib import Path
from datetime import datetime, timedelta
import uuid, json, subprocess, shutil, re

app = FastAPI()
UPLOAD_DIR = Path("uploads"); VOICE_DIR = Path("voices")
UPLOAD_DIR.mkdir(exist_ok=True); VOICE_DIR.mkdir(exist_ok=True)
META_FILE = UPLOAD_DIR / "movies.json"
USERS_FILE = Path("users.json")
PAYMENTS_FILE = Path("payments.json")
MESSAGES_FILE = Path("messages.json")
ALLOWED = {".mp4", ".avi", ".mov", ".mkv", ".webm"}
PLAN_MONTHLY = 4500; PLAN_YEARLY = 50000

def load_json(f, default=None):
    if f.exists():
        try: return json.loads(f.read_text(encoding="utf-8"))
        except Exception: return default if default is not None else []
    return default if default is not None else []
def save_json(f, data):
    f.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

def luhn_valid(card: str):
    digits = [int(d) for d in card if d.isdigit()]
    if len(digits) < 13 or len(digits) > 19: return False
    s = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9: d -= 9
        s += d
    return s % 10 == 0

def is_plan_active(user):
    if not user or not user.get("plan") or user.get("plan") == "Free": return False
    exp = user.get("plan_expiry")
    if not exp: return False
    try: return datetime.fromisoformat(exp) > datetime.now()
    except Exception: return False

def has_audio_stream(path: Path):
    ffprobe = shutil.which("ffprobe")
    if not ffprobe: return True
    try:
        out = subprocess.run([ffprobe, "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(path)], capture_output=True, text=True, timeout=60)
        return bool(out.stdout.strip())
    except Exception: return False

def fix_video_and_extract_audio(src: Path, dst_v: Path, dst_a: Path):
    ff = shutil.which("ffmpeg")
    if not ff: shutil.copy2(src, dst_v); return False, "FFmpeg missing"
    if not has_audio_stream(src): shutil.copy2(src, dst_v); return False, "No audio track"
    try:
        subprocess.run([ff, "-y", "-i", str(src), "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(dst_v)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=900)
        subprocess.run([ff, "-y", "-i", str(src), "-vn", "-c:a", "aac", "-b:a", "128k", str(dst_a)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=900)
        ok = dst_a.exists() and dst_a.stat().st_size > 1000
        return ok, ("Audio extracted" if ok else "Audio extract failed")
    except Exception as e:
        shutil.copy2(src, dst_v); return False, f"Error: {e}"

app.mount("/static", StaticFiles(directory="static"), name="static")
app.mount("/uploads", StaticFiles(directory="uploads"), name="uploads")
app.mount("/voices", StaticFiles(directory="voices"), name="voices")

@app.get("/")
async def home(): return FileResponse("static/login.html")
@app.get("/dashboard")
async def dashboard(): return FileResponse("static/index.html")
@app.get("/contact")
async def contact_page(): return FileResponse("static/messages.html")
@app.get("/messages")
async def messages_page(): return FileResponse("static/messages.html")
@app.get("/api/movies")
async def get_movies(): return load_json(META_FILE)
@app.get("/api/users")
async def get_users(): return load_json(USERS_FILE)
@app.get("/api/admin/users")
async def admin_users(): return {"users": load_json(USERS_FILE)}
@app.get("/api/admin/payments")
async def admin_payments(): return {"payments": load_json(PAYMENTS_FILE)}
@app.get("/api/messages")
async def get_messages(): return {"messages": load_json(MESSAGES_FILE)}

@app.get("/api/check-user/{email}")
async def check_user(email: str):
    email = email.strip().lower()
    users = load_json(USERS_FILE)
    u = next((x for x in users if x["email"].lower() == email), None)
    if not u:
        if email in ("admin@ass.com", "user@movie.com"):
            return {"status": "ok", "exists": True, "deleted": False}
        return {"status": "deleted", "exists": False, "deleted": True}
    if u.get("deleted"):
        return {"status": "deleted", "exists": False, "deleted": True}
    return {"status": "ok", "exists": True, "deleted": False}

@app.post("/api/signup")
async def signup(name: str = Form(...), email: str = Form(...), phone: str = Form(""), password: str = Form(...), plan: str = Form("Basic")):
    email = email.strip().lower()
    if email in ("admin@ass.com", "user@movie.com"): raise HTTPException(400, "This email is reserved")
    users = load_json(USERS_FILE)
    existing = next((u for u in users if u["email"].lower() == email), None)
    if existing:
        if existing.get("deleted"): raise HTTPException(400, "This ID is expired/suspended. Contact Admin to re-approve.")
        raise HTTPException(400, "Email already registered")
    users.append({"name": name.strip(), "email": email, "phone": phone.strip(), "password": password, "plan": "Free", "plan_expiry": None, "created": str(uuid.uuid4())[:8], "deleted": False})
    save_json(USERS_FILE, users)
    return {"status": "ok", "email": email}

@app.post("/api/login")
async def login(email: str = Form(...), password: str = Form(...)):
    email = email.strip().lower(); password = password.strip()
    if email == "admin@ass.com" and password == "123456":
        return {"status": "ok", "email": email, "name": "Admin", "role": "admin", "plan": "Admin", "plan_active": True}
    if email == "user@movie.com" and password == "123456":
        return {"status": "ok", "email": email, "name": "Normal User", "role": "user", "plan": "Free", "plan_active": False}
    users = load_json(USERS_FILE)
    for u in users:
        if u["email"].lower() == email and u.get("deleted"):
            raise HTTPException(403, "Your ID has been expired or suspended. Please contact Admin. After contact, Admin can re-approve your account.")
    for u in users:
        if u["email"].lower() == email and u["password"] == password:
            return {"status": "ok", "email": u["email"], "name": u["name"], "role": "user", "plan": u.get("plan", "Free"), "plan_active": is_plan_active(u)}
    raise HTTPException(400, "Invalid ID or password")

@app.post("/api/admin/delete-user")
async def admin_delete_user(email: str = Form(...)):
    email = email.strip().lower()
    users = load_json(USERS_FILE)
    target = next((u for u in users if u["email"].lower() == email), None)
    if not target: raise HTTPException(404, "User not found")
    target["deleted"] = True
    save_json(USERS_FILE, users)
    return {"status": "ok", "deleted": email}

@app.post("/api/admin/reapprove-user")
async def admin_reapprove_user(email: str = Form(...)):
    email = email.strip().lower()
    users = load_json(USERS_FILE)
    target = next((u for u in users if u["email"].lower() == email), None)
    if not target: raise HTTPException(404, "User not found")
    target["deleted"] = False
    save_json(USERS_FILE, users)
    return {"status": "ok", "reapproved": email}

@app.post("/api/messages/send")
async def send_message(name: str = Form(...), email: str = Form(...), message: str = Form(...)):
    email = email.strip().lower()
    if not name.strip() or not email or not message.strip(): raise HTTPException(400, "Name, email and message are required")
    msgs = load_json(MESSAGES_FILE)
    msgs.insert(0, {"id": uuid.uuid4().hex[:10], "name": name.strip(), "email": email, "message": message.strip(), "reply": "", "status": "open", "date": datetime.now().isoformat()})
    save_json(MESSAGES_FILE, msgs)
    return {"status": "ok"}

@app.post("/api/messages/reply")
async def reply_message(id: str = Form(...), reply: str = Form(...)):
    msgs = load_json(MESSAGES_FILE)
    m = next((x for x in msgs if x.get("id") == id), None)
    if not m: raise HTTPException(404, "Message not found")
    m["reply"] = reply.strip(); m["status"] = "answered"; m["reply_date"] = datetime.now().isoformat()
    save_json(MESSAGES_FILE, msgs)
    return {"status": "ok"}

@app.get("/api/messages/{email}")
async def messages_for_email(email: str):
    email = email.strip().lower()
    msgs = load_json(MESSAGES_FILE)
    return {"messages": [m for m in msgs if m["email"].lower() == email]}

@app.post("/api/subscribe")
async def subscribe(email: str = Form(...), plan: str = Form(...), card_number: str = Form(...), card_name: str = Form(...), expiry: str = Form(...), cvv: str = Form(...)):
    email = email.strip().lower()
    if plan not in ("Monthly", "Yearly"): raise HTTPException(400, "Plan must be Monthly or Yearly")
    clean_card = re.sub(r"\s+", "", card_number)
    if not luhn_valid(clean_card): raise HTTPException(400, "Invalid card number (verification failed)")
    if not re.match(r"^(0[1-9]|1[0-2])/\d{2}$", expiry.strip()): raise HTTPException(400, "Expiry must be MM/YY")
    if not re.match(r"^\d{3,4}$", cvv.strip()): raise HTTPException(400, "Invalid CVV")
    if len(card_name.strip()) < 3: raise HTTPException(400, "Card holder name required")
    users = load_json(USERS_FILE)
    target = next((u for u in users if u["email"].lower() == email), None)
    if not target: raise HTTPException(404, "User not found")
    if target.get("deleted"): raise HTTPException(403, "This ID is expired/suspended. Contact Admin.")
    price = PLAN_MONTHLY if plan == "Monthly" else PLAN_YEARLY
    days = 30 if plan == "Monthly" else 365
    payments = load_json(PAYMENTS_FILE)
    payments.insert(0, {"id": uuid.uuid4().hex[:10], "email": email, "name": target.get("name", ""), "plan": plan, "amount": price, "card_last4": clean_card[-4:], "card_brand": "VISA" if clean_card.startswith("4") else ("MASTERCARD" if clean_card.startswith("5") else "CARD"), "status": "approved", "date": datetime.now().isoformat()})
    save_json(PAYMENTS_FILE, payments)
    target["plan"] = plan
    target["plan_expiry"] = (datetime.now() + timedelta(days=days)).isoformat()
    save_json(USERS_FILE, users)
    return {"status": "ok", "plan": plan, "price": price, "expiry": target["plan_expiry"], "card_last4": clean_card[-4:]}

@app.post("/api/admin/set-plan")
async def admin_set_plan(email: str = Form(...), plan: str = Form(...)):
    email = email.strip().lower()
    users = load_json(USERS_FILE)
    target = next((u for u in users if u["email"].lower() == email), None)
    if not target: raise HTTPException(404, "User not found")
    if plan == "Free": target["plan"] = "Free"; target["plan_expiry"] = None
    else:
        days = 30 if plan == "Monthly" else 365
        target["plan"] = plan; target["plan_expiry"] = (datetime.now() + timedelta(days=days)).isoformat()
    save_json(USERS_FILE, users)
    return {"status": "ok"}

@app.post("/upload")
async def upload(file: UploadFile = File(...), title: str = Form(""), genre: str = Form("Chinese Drama"), rating: str = Form("8.5"), uploader: str = Form("unknown")):
    uploader = uploader.strip().lower()
    if uploader != "admin@ass.com":
        u = next((x for x in load_json(USERS_FILE) if x["email"].lower() == uploader), None)
        if not u: raise HTTPException(403, "User not found")
        if u.get("deleted"): raise HTTPException(403, "Your ID is expired/suspended. Contact Admin.")
        if not is_plan_active(u): raise HTTPException(403, "Please subscribe first: Monthly Rs.4500 or Yearly Rs.50000")
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED: raise HTTPException(400, "Only video files allowed")
    combined_text = ((title or "") + " " + (genre or "") + " " + (file.filename or "")).lower()
    if not any(k in combined_text for k in ["chinese", "china", "hindi dubbed", "hindi dub", "cdrama", "c-drama", "dubbed"]):
        raise HTTPException(400, "Only Chinese Drama (Hindi Dubbed) videos are allowed.")
    temp_id = uuid.uuid4().hex
    temp_path = UPLOAD_DIR / f"temp_{temp_id}{ext}"
    final_name = f"{temp_id}.mp4"; final_path = UPLOAD_DIR / final_name
    voice_name = f"{temp_id}.m4a"; voice_path = VOICE_DIR / voice_name
    size = 0
    with temp_path.open("wb") as f:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk: break
            size += len(chunk); f.write(chunk)
    await file.close()
    if size == 0: temp_path.unlink(missing_ok=True); raise HTTPException(400, "Empty file")
    voice_ok, voice_msg = fix_video_and_extract_audio(temp_path, final_path, voice_path)
    temp_path.unlink(missing_ok=True)
    final_size = final_path.stat().st_size if final_path.exists() else size
    voice_kb = round(voice_path.stat().st_size / 1024, 1) if voice_path.exists() else 0
    movies = load_json(META_FILE)
    movies.insert(0, {"id": final_name, "title": title.strip() or Path(file.filename).stem, "genre": (genre.strip() or "Chinese Drama") + " • Hindi Dubbed", "rating": rating.strip() or "8.5", "uploader": uploader, "url": f"/uploads/{final_name}", "voice_url": f"/voices/{voice_name}" if voice_ok else "", "voice_ok": voice_ok, "voice_size_kb": voice_kb, "original": file.filename, "size_mb": round(final_size / 1024 / 1024, 2)})
    save_json(META_FILE, movies)
    return {"status": "ok", "saved": final_name, "original": file.filename, "size_mb": round(final_size / 1024 / 1024, 2), "voice_ok": voice_ok, "voice_kb": voice_kb}

@app.delete("/api/movies/{movie_id}")
async def delete_movie(movie_id: str):
    movies = load_json(META_FILE)
    if not next((m for m in movies if m.get("id") == movie_id), None): raise HTTPException(404, "Movie not found")
    (UPLOAD_DIR / movie_id).unlink(missing_ok=True)
    (VOICE_DIR / (movie_id.rsplit(".",1)[0] + ".m4a")).unlink(missing_ok=True)
    save_json(META_FILE, [m for m in movies if m.get("id") != movie_id])
    return {"status": "deleted", "id": movie_id}
