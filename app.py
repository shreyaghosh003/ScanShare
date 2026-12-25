"""ScanShare: capability-authenticated, self-hosted QR file transfer.
Adapted from PrintFlow's FastAPI, SQLite, QR and WebSocket architecture.
One Uvicorn process/worker is required.
"""
from __future__ import annotations
import asyncio, contextlib, hashlib, json, os, re, secrets, sqlite3, time
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.graphics import renderSVG

BASE=Path(__file__).resolve().parent
DATA=Path(os.getenv("SCANSHARE_DATA", BASE/"data")).resolve()
DATA.mkdir(parents=True,exist_ok=True)
FILES=DATA/"files"; FILES.mkdir(exist_ok=True)
DB=DATA/"scanshare.db"
ORIGIN=os.getenv("SCANSHARE_PUBLIC_URL","http://localhost:8000").rstrip("/")
url=urlsplit(ORIGIN)
if url.scheme not in {"http","https"} or not url.netloc or url.path or url.query or url.fragment or url.username:
    raise RuntimeError("SCANSHARE_PUBLIC_URL must be an HTTP(S) origin")
MAX_FILE=100*1024*1024; MAX_TOTAL=250*1024*1024; MAX_FILES=20; DIRECT_MAX=64*1024*1024
MAX_STORAGE=5*1024**3; MAX_ROOMS=200; MAX_QUEUE=30
RETENTION=max(1,int(os.getenv("SCANSHARE_RETENTION_HOURS","24")))*3600
ICE=json.loads(os.getenv("SCANSHARE_ICE_SERVERS","[]"))
if not isinstance(ICE,list): raise RuntimeError("SCANSHARE_ICE_SERVERS must be a JSON array")
UPLOADS=asyncio.Semaphore(4)
UPLOADING=set(); UPLOAD_PROGRESS={}
RATE={}
ACTIVE=("waiting","approved","transferring")
TERMINAL=("completed","rejected","cancelled","expired")
# Download tickets intentionally short-lived and only issued after receiver authentication.
TICKETS={}; PEERS={}; SIGNAL_LIMIT=65536

def now(): return time.time()
def token(): return secrets.token_urlsafe(32)
def ident(): return secrets.token_hex(16)
def digest(s): return hashlib.sha256(s.encode()).hexdigest()
def fail(code,msg): raise HTTPException(code,msg)
def limit(request,action,maximum):
    # Coarse per-client throttling (in-memory, single worker); not a substitute for edge protection.
    ip=request.client.host if request.client else "unknown"
    k=(ip,action); t=now()
    entry=RATE.get(k,(t,0))
    if t-entry[0]>=60: entry=(t,0)
    if entry[1]>=maximum: fail(429,"Too many requests; wait a minute.")
    RATE[k]=(entry[0],entry[1]+1)
    if len(RATE)>5000:
        for old,v in list(RATE.items()):
            if t-v[0]>=60: RATE.pop(old,None)

def safe_name(s):
    s=s.replace("\\","/").split("/")[-1].strip()
    s="".join(c for c in s if ord(c)>=32 and ord(c)!=127)
    return s[:180] or "file"
def clean_label(s):
    s=s.strip()
    if not s or any(ord(c)<32 for c in s): fail(400,"Enter a valid name.")
    return s

@contextlib.contextmanager
def db():
    c=sqlite3.connect(DB,timeout=10); c.row_factory=sqlite3.Row; c.execute("PRAGMA foreign_keys=ON")
    try:
        with c: yield c
    finally: c.close()

def init():
    with db() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript("""
        CREATE TABLE IF NOT EXISTS rooms(id TEXT PRIMARY KEY, slug TEXT UNIQUE NOT NULL, owner TEXT NOT NULL,
          name TEXT NOT NULL, mode TEXT NOT NULL, expires REAL, open INTEGER NOT NULL DEFAULT 1, created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, room TEXT NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
          sender TEXT NOT NULL, secret TEXT NOT NULL, state TEXT NOT NULL, method TEXT, direct_allowed INTEGER NOT NULL DEFAULT 0,
          created REAL NOT NULL, updated REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY, job TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
          position INTEGER NOT NULL, name TEXT NOT NULL, size INTEGER NOT NULL, uploaded INTEGER NOT NULL DEFAULT 0, sha256 TEXT);
        """)
        # A reboot cannot preserve an in-flight direct connection: allow relay retry.
        c.execute("UPDATE jobs SET state='approved', method=NULL, updated=? WHERE state='transferring'",(now(),))
        known={r[0] for r in c.execute("SELECT id FROM files WHERE uploaded=1")}
    for p in FILES.iterdir():
        if p.is_file() and p.name not in known: p.unlink(missing_ok=True)

def cleanup():
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("UPDATE jobs SET state='expired',updated=? WHERE state IN ('waiting','approved','transferring') AND updated<?",(now(),now()-3600))
        ids=[r[0] for r in c.execute("SELECT id FROM jobs WHERE state IN ('completed','rejected','cancelled','expired') AND updated<?",(now()-RETENTION,))]
        # Rejected/cancelled/expired files are removed immediately, but preserve history until retention ends.
        discarded=[r[0] for r in c.execute("SELECT files.id FROM files JOIN jobs ON jobs.id=files.job WHERE jobs.state IN ('rejected','cancelled','expired') AND uploaded=1")]
        for f in discarded:
            try: (FILES/f).unlink(missing_ok=True)
            except OSError: continue
            c.execute("UPDATE files SET uploaded=0,sha256=NULL WHERE id=?",(f,))
        for jid in ids:
            blocked=False
            for f in c.execute("SELECT id FROM files WHERE job=?",(jid,)):
                try: (FILES/f[0]).unlink(missing_ok=True)
                except OSError: blocked=True
            if not blocked: c.execute("DELETE FROM jobs WHERE id=?",(jid,))
        c.execute("DELETE FROM rooms WHERE mode='temporary' AND expires<? AND NOT EXISTS(SELECT 1 FROM jobs WHERE room=rooms.id)",(now()-RETENTION,))
    for t,entry in list(TICKETS.items()):
        if entry[1]<now(): TICKETS.pop(t,None)

async def cleanup_loop():
    while True:
        await asyncio.to_thread(cleanup)
        await asyncio.sleep(30)

@contextlib.asynccontextmanager
async def lifespan(app):
    init(); task=asyncio.create_task(cleanup_loop())
    try: yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError): await task

app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
class BodyLimit:
    def __init__(self,app): self.app=app
    async def __call__(self,scope,receive,send):
        if scope["type"]!="http": return await self.app(scope,receive,send)
        cap=MAX_FILE if scope.get("method")=="PUT" and scope.get("path","").startswith("/api/jobs/") else 128*1024
        try:
            length=int(dict(scope["headers"]).get(b"content-length",b"0"))
            if length<0 or length>cap: return await JSONResponse({"detail":"Request too large"},413)(scope,receive,send)
        except ValueError: return await JSONResponse({"detail":"Invalid length"},400)(scope,receive,send)
        total=0
        async def limited():
            nonlocal total
            m=await receive(); total+=len(m.get("body",b""))
            if total>cap: raise HTTPException(413,"Request too large")
            return m
        await self.app(scope,limited,send)
app.add_middleware(BodyLimit)
@app.middleware("http")
async def security(request,call_next):
    # Host and Origin are not authentication. Bearer tokens are always required for private actions.
    if request.method in {"POST","PUT","DELETE","PATCH"}:
        origin=request.headers.get("origin")
        if origin and origin not in {ORIGIN,str(request.base_url).rstrip("/")}:
            return JSONResponse({"detail":"Origin not allowed"},403)
    res=await call_next(request)
    res.headers.update({"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","Referrer-Policy":"no-referrer",
        "X-Frame-Options":"DENY","Content-Security-Policy":"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob: data:; connect-src 'self' ws: wss:; worker-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'"})
    return res

def bearer(req):
    h=req.headers.get("authorization","")
    if not h.startswith("Bearer ") or len(h)>180: fail(401,"Access key required.")
    return h[7:]
def check(received,stored):
    if not secrets.compare_digest(digest(received),stored): fail(403,"Access denied.")
def owner(c,rid,key):
    r=c.execute("SELECT * FROM rooms WHERE id=?",(rid,)).fetchone()
    if not r: fail(404,"Receiver not found.")
    check(key,r["owner"]); return r
def sender(c,jid,key):
    j=c.execute("SELECT * FROM jobs WHERE id=?",(jid,)).fetchone()
    if not j: fail(404,"Transfer not found or expired.")
    check(key,j["secret"]); return j
def room_live(r): return bool(r["open"]) and (r["expires"] is None or r["expires"]>now())
def job_view(c,j):
    d={k:j[k] for k in ("id","room","sender","state","method","direct_allowed","created","updated")}
    d["files"]=[dict(f) for f in c.execute("SELECT id,name,size,uploaded,sha256 FROM files WHERE job=? ORDER BY position",(j["id"],))]
    d["total"]=sum(f["size"] for f in d["files"]); d["received"]=sum(f["size"] if f["uploaded"] else UPLOAD_PROGRESS.get(f["id"],0) for f in d["files"]); return d
def room_view(r):
    return {**{k:r[k] for k in ("id","name","mode","expires","slug")},"open":room_live(r),"url":ORIGIN+"/send/"+r["slug"]}
def snapshot(rid,key):
    with db() as c:
        r=owner(c,rid,key)
        return {"room":room_view(r),"jobs":[job_view(c,j) for j in c.execute("SELECT * FROM jobs WHERE room=? ORDER BY created DESC",(rid,))]}
def send_snapshot(jid,key):
    with db() as c: return job_view(c,sender(c,jid,key))

class RoomInput(BaseModel):
    name:str=Field(min_length=1,max_length=80)
    mode:Literal["permanent","temporary"]="permanent"
    minutes:int=Field(default=60,ge=5,le=1440)
class Meta(BaseModel):
    name:str=Field(min_length=1,max_length=500)
    size:int=Field(ge=0,le=MAX_FILE)
class Offer(BaseModel):
    name:str=Field(min_length=1,max_length=80)
    files:list[Meta]=Field(min_length=1,max_length=MAX_FILES)
class Decision(BaseModel):
    accept:bool
    direct:bool=False
class Begin(BaseModel): method:Literal["relay","direct"]
class Completion(BaseModel): hashes:dict[str,str]
class RoomControl(BaseModel): action:Literal["pause","resume","rotate","delete"]

@app.get("/")
@app.get("/send/{slug}")
def index(slug:str=""): return FileResponse(BASE/"static/index.html")
@app.get("/manifest.webmanifest")
def manifest(): return FileResponse(BASE/"static/manifest.webmanifest",media_type="application/manifest+json")
@app.get("/sw.js")
def sw(): return FileResponse(BASE/"static/sw.js",media_type="application/javascript")
@app.get("/api/config")
def config(): return {"max_file":MAX_FILE,"max_total":MAX_TOTAL,"max_files":MAX_FILES,"direct_max":DIRECT_MAX,"retention_hours":RETENTION//3600,"ice":ICE,"origin":ORIGIN}

@app.post("/api/rooms")
def create_room(body:RoomInput,request:Request):
    limit(request,"room",10)
    name=clean_label(body.name); rid=ident(); slug=secrets.token_urlsafe(18); key=token()
    expiry=now()+body.minutes*60 if body.mode=="temporary" else None
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        if c.execute("SELECT COUNT(*) FROM rooms").fetchone()[0]>=MAX_ROOMS: fail(503,"Receiver limit reached.")
        c.execute("INSERT INTO rooms VALUES (?,?,?,?,?,?,1,?)",(rid,slug,digest(key),name,body.mode,expiry,now()))
        r=c.execute("SELECT * FROM rooms WHERE id=?",(rid,)).fetchone()
    return {"room":room_view(r),"key":key}

@app.get("/api/rooms/{rid}")
def get_room(rid:str,request:Request): return snapshot(rid,bearer(request))

@app.post("/api/rooms/{rid}/control")
def room_control(rid:str,body:RoomControl,request:Request):
    with db() as c:
        c.execute("BEGIN IMMEDIATE"); r=owner(c,rid,bearer(request))
        if body.action=="delete":
            if c.execute("SELECT 1 FROM jobs WHERE room=? AND state IN ('waiting','approved','transferring')",(rid,)).fetchone(): fail(409,"Resolve incoming requests before deleting.")
            for f in c.execute("SELECT files.id FROM files JOIN jobs ON files.job=jobs.id WHERE jobs.room=?",(rid,)): (FILES/f[0]).unlink(missing_ok=True)
            c.execute("DELETE FROM rooms WHERE id=?",(rid,)); return {"deleted":True}
        if body.action=="rotate": c.execute("UPDATE rooms SET slug=? WHERE id=?",(secrets.token_urlsafe(18),rid))
        else: c.execute("UPDATE rooms SET open=? WHERE id=?",(int(body.action=="resume"),rid))
        return room_view(c.execute("SELECT * FROM rooms WHERE id=?",(rid,)).fetchone())

@app.get("/api/rooms/{rid}/qr")
def qr(rid:str,request:Request):
    with db() as c: r=owner(c,rid,bearer(request)); link=room_view(r)["url"]
    q=QrCodeWidget(link,barBorder=4)
    x1,y1,x2,y2=q.getBounds(); d=Drawing(400,400,transform=[400/(x2-x1),0,0,400/(y2-y1),0,0]); d.add(q)
    return Response(renderSVG.drawToString(d),media_type="image/svg+xml")

@app.get("/api/invite/{slug}")
def invite(slug:str):
    with db() as c:
        r=c.execute("SELECT * FROM rooms WHERE slug=?",(slug,)).fetchone()
        if not r or not room_live(r): fail(404,"This receiving link is paused, invalid or expired.")
        return {"name":r["name"],"mode":r["mode"],"expires":r["expires"]}

@app.post("/api/invite/{slug}/offer")
def offer(slug:str,body:Offer,request:Request):
    limit(request,"offer",40)
    total=sum(f.size for f in body.files)
    if total>MAX_TOTAL: fail(413,"Total size exceeds 250 MiB.")
    name=clean_label(body.name); jid=ident(); key=token(); ts=now()
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        r=c.execute("SELECT * FROM rooms WHERE slug=?",(slug,)).fetchone()
        if not r or not room_live(r): fail(404,"Receiver unavailable.")
        if c.execute("SELECT COUNT(*) FROM jobs WHERE room=? AND state IN ('waiting','approved','transferring')",(r["id"],)).fetchone()[0]>=MAX_QUEUE: fail(429,"Receiver queue is full.")
        reserved=c.execute("SELECT COALESCE(SUM(files.size),0) FROM files JOIN jobs ON files.job=jobs.id WHERE jobs.state IN ('waiting','approved','transferring') OR (jobs.state='completed' AND jobs.method='relay')").fetchone()[0]
        if c.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]>=5000: fail(503,"Transfer history limit reached; wait for retention cleanup.")
        if reserved+total>MAX_STORAGE: fail(503,"Server storage reservation limit reached.")
        c.execute("INSERT INTO jobs VALUES (?,?,?,?, 'waiting', NULL,0,?,?)",(jid,r["id"],name,digest(key),ts,ts))
        c.executemany("INSERT INTO files(id,job,position,name,size) VALUES (?,?,?,?,?)",[(ident(),jid,i,safe_name(f.name),f.size) for i,f in enumerate(body.files)])
        return {"key":key,"job":job_view(c,c.execute("SELECT * FROM jobs WHERE id=?",(jid,)).fetchone())}

@app.get("/api/jobs/{jid}")
def get_job(jid:str,request:Request): return send_snapshot(jid,bearer(request))

@app.post("/api/rooms/{rid}/jobs/{jid}/decision")
def decide(rid:str,jid:str,body:Decision,request:Request):
    with db() as c:
        c.execute("BEGIN IMMEDIATE"); owner(c,rid,bearer(request))
        j=c.execute("SELECT * FROM jobs WHERE id=? AND room=?",(jid,rid)).fetchone()
        if not j: fail(404,"Request not found.")
        if j["state"]!="waiting": fail(409,"Request already decided.")
        c.execute("UPDATE jobs SET state=?,direct_allowed=?,updated=? WHERE id=?",("approved" if body.accept else "rejected",int(body.direct and body.accept),now(),jid))
        return {"state":"approved" if body.accept else "rejected"}

@app.post("/api/jobs/{jid}/begin")
def begin(jid:str,body:Begin,request:Request):
    with db() as c:
        c.execute("BEGIN IMMEDIATE"); j=sender(c,jid,bearer(request))
        if j["state"] not in {"approved","transferring"}: fail(409,"Receiver approval required or request already closed.")
        if body.method=="direct":
            size=c.execute("SELECT SUM(size) FROM files WHERE job=?",(jid,)).fetchone()[0]
            if not j["direct_allowed"] or size>DIRECT_MAX or j["method"]=="relay": fail(409,"Direct transfer unavailable; use relay.")
        c.execute("UPDATE jobs SET state='transferring',method=?,updated=? WHERE id=?",(body.method,now(),jid))
        return {"method":body.method}

@app.put("/api/jobs/{jid}/files/{fid}")
async def upload(jid:str,fid:str,request:Request):
    key=bearer(request)
    with db() as c:
        j=sender(c,jid,key); f=c.execute("SELECT * FROM files WHERE id=? AND job=?",(fid,jid)).fetchone()
        if not f: fail(404,"File not found.")
        if j["state"]!="transferring" or j["method"]!="relay": fail(409,"This transfer is not approved for relay.")
    if f["uploaded"]: return {"sha256":f["sha256"],"size":f["size"]}
    if fid in UPLOADING or UPLOADS.locked(): fail(429,"Upload busy. Retry.")
    UPLOADING.add(fid); temp=FILES/(fid+"."+ident()+".part")
    try:
        async with UPLOADS:
            h=hashlib.sha256(); count=0
            with temp.open("wb") as out:
                async for chunk in request.stream():
                    count+=len(chunk)
                    if count>f["size"]: fail(413,"File exceeds declared size.")
                    h.update(chunk); out.write(chunk); UPLOAD_PROGRESS[fid]=count
            if count!=f["size"]: fail(400,"File size mismatch.")
            with db() as c:
                c.execute("BEGIN IMMEDIATE"); j=sender(c,jid,key)
                if j["state"]!="transferring" or j["method"]!="relay": fail(409,"Transfer cancelled.")
                temp.replace(FILES/fid)
                c.execute("UPDATE files SET uploaded=1,sha256=? WHERE id=?",(h.hexdigest(),fid))
                remaining=c.execute("SELECT COUNT(*) FROM files WHERE job=? AND uploaded=0",(jid,)).fetchone()[0]
                c.execute("UPDATE jobs SET state=?,updated=? WHERE id=?",("transferring" if remaining else "completed",now(),jid))
            return {"sha256":h.hexdigest(),"size":count}
    finally:
        UPLOADING.discard(fid); UPLOAD_PROGRESS.pop(fid,None); temp.unlink(missing_ok=True)

@app.post("/api/rooms/{rid}/jobs/{jid}/direct-complete")
def direct_complete(rid:str,jid:str,body:Completion,request:Request):
    with db() as c:
        c.execute("BEGIN IMMEDIATE"); owner(c,rid,bearer(request))
        j=c.execute("SELECT * FROM jobs WHERE id=? AND room=?",(jid,rid)).fetchone()
        if not j or j["state"]!="transferring" or j["method"]!="direct": fail(409,"Direct transfer no longer active.")
        fs=[r[0] for r in c.execute("SELECT id FROM files WHERE job=?",(jid,))]
        if set(body.hashes)!=set(fs) or any(not re.fullmatch("[0-9a-f]{64}",v) for v in body.hashes.values()): fail(400,"Missing verified files.")
        c.executemany("UPDATE files SET sha256=? WHERE id=?",[(v,k) for k,v in body.hashes.items()])
        c.execute("UPDATE jobs SET state='completed',updated=? WHERE id=?",(now(),jid))
        return {"state":"completed"}

def cancel_job(c,j):
    if j["state"] not in ACTIVE: fail(409,"Transfer already closed.")
    c.execute("UPDATE jobs SET state='cancelled',updated=? WHERE id=?",(now(),j["id"]))
@app.post("/api/jobs/{jid}/cancel")
def cancel_sender(jid:str,request:Request):
    with db() as c:
        c.execute("BEGIN IMMEDIATE"); cancel_job(c,sender(c,jid,bearer(request)))
    return {"state":"cancelled"}
@app.post("/api/rooms/{rid}/jobs/{jid}/cancel")
def cancel_receiver(rid:str,jid:str,request:Request):
    with db() as c:
        c.execute("BEGIN IMMEDIATE"); owner(c,rid,bearer(request)); j=c.execute("SELECT * FROM jobs WHERE id=? AND room=?",(jid,rid)).fetchone()
        if not j: fail(404,"Transfer not found.")
        cancel_job(c,j)
    return {"state":"cancelled"}

def relay_file(c,rid,jid,fid,key):
    owner(c,rid,key)
    f=c.execute("SELECT files.* FROM files JOIN jobs ON files.job=jobs.id WHERE files.id=? AND jobs.id=? AND jobs.room=? AND jobs.state='completed' AND jobs.method='relay' AND files.uploaded=1",(fid,jid,rid)).fetchone()
    if not f or not (FILES/fid).is_file(): fail(404,"File unavailable.")
    return f
@app.post("/api/rooms/{rid}/jobs/{jid}/files/{fid}/ticket")
def ticket(rid:str,jid:str,fid:str,request:Request):
    with db() as c: relay_file(c,rid,jid,fid,bearer(request))
    if len(TICKETS)>10000: fail(429,"Try again shortly.")
    t=token(); TICKETS[t]=(fid,now()+90,rid,jid)
    return {"url":"/download/"+t}
@app.get("/download/{t}")
def download(t:str):
    entry=TICKETS.get(t)
    if not entry or entry[1]<now(): fail(404,"Download link expired.")
    fid,_,rid,jid=entry
    with db() as c:
        f=c.execute("SELECT files.* FROM files JOIN jobs ON files.job=jobs.id WHERE files.id=? AND jobs.id=? AND jobs.room=? AND jobs.state='completed' AND jobs.method='relay' AND uploaded=1",(fid,jid,rid)).fetchone()
        if not f or not (FILES/fid).is_file(): fail(404,"File unavailable.")
        return FileResponse(FILES/fid,filename=f["name"],media_type="application/octet-stream")
@app.get("/api/rooms/{rid}/jobs/{jid}/files/{fid}/preview")
def preview(rid:str,jid:str,fid:str,request:Request):
    with db() as c: f=relay_file(c,rid,jid,fid,bearer(request))
    ext=Path(f["name"]).suffix.lower()
    images={".png":"image/png",".jpg":"image/jpeg",".jpeg":"image/jpeg",".webp":"image/webp",".gif":"image/gif"}
    if ext in images and f["size"]<=15*1024*1024: return FileResponse(FILES/fid,media_type=images[ext])
    if ext in {".txt",".csv",".md",".json",".log",".xml"}:
        with (FILES/fid).open("rb") as fp: return {"text":fp.read(65536).decode("utf-8",errors="replace"),"truncated":f["size"]>65536}
    fail(415,"Preview is available for common images and text. Download other files to view them.")

# Each authenticated WebSocket handles change notifications and optional WebRTC signalling.
# Every signal is scoped to an approved direct job; other rooms cannot receive it.
async def notify_peer(role,obj,message):
    peer=PEERS.get((role,obj))
    if peer:
        try: await peer.send_json(message)
        except Exception: pass
@app.websocket("/ws/{role}/{obj}")
async def ws_endpoint(ws:WebSocket,role:str,obj:str):
    if role not in {"receiver","sender"}: await ws.close(code=1008); return
    await ws.accept(); key=None
    try:
        raw=await asyncio.wait_for(ws.receive_text(),5)
        if len(raw)>180: await ws.close(code=1008); return
        key=raw
        snap=snapshot(obj,key) if role=="receiver" else send_snapshot(obj,key)
        old=PEERS.get((role,obj))
        if old and old is not ws:
            with contextlib.suppress(Exception): await old.close(code=4001)
        PEERS[(role,obj)]=ws
        previous=None
        while True:
            snap=snapshot(obj,key) if role=="receiver" else send_snapshot(obj,key)
            serial=json.dumps(snap,sort_keys=True)
            if serial!=previous:
                await ws.send_json({"type":"snapshot","data":snap}); previous=serial
            try: raw=await asyncio.wait_for(ws.receive_text(),.65)
            except asyncio.TimeoutError: continue
            if len(raw)>SIGNAL_LIMIT: continue
            try: msg=json.loads(raw)
            except (ValueError,TypeError): continue
            if not isinstance(msg,dict) or msg.get("type") not in {"offer","answer","abort"}: continue
            jid=obj if role=="sender" else msg.get("job")
            if not isinstance(jid,str): continue
            with db() as c:
                j=c.execute("SELECT * FROM jobs WHERE id=?",(jid,)).fetchone()
                if not j or j["state"]!="transferring" or j["method"]!="direct": continue
                if role=="receiver" and j["room"]!=obj: continue
                if role=="sender" and msg["type"]=="answer" or role=="receiver" and msg["type"]=="offer": continue
            await notify_peer("receiver" if role=="sender" else "sender",j["room"] if role=="sender" else jid,{"type":msg["type"],"job":jid,"sdp":msg.get("sdp")})
    except (HTTPException,WebSocketDisconnect,asyncio.TimeoutError,RuntimeError):
        pass
    finally:
        if PEERS.get((role,obj)) is ws: PEERS.pop((role,obj),None)
        with contextlib.suppress(Exception): await ws.close()

app.mount("/static",StaticFiles(directory=BASE/"static"),name="static")
