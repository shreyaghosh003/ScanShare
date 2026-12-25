import tempfile,os,sys,unittest,hashlib,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
temp=tempfile.TemporaryDirectory()
os.environ["SCANSHARE_DATA"]=temp.name
os.environ["SCANSHARE_PUBLIC_URL"]="http://testserver"
import app
from fastapi.testclient import TestClient

def hdr(key): return {"Authorization":"Bearer "+key}
class TestScanShare(unittest.TestCase):
    def test_workflow(self):
        with TestClient(app.app) as c:
            self.assertEqual(c.get("/").status_code,200)
            self.assertEqual(c.get("/manifest.webmanifest").status_code,200)
            self.assertEqual(c.get("/static/app.js").status_code,200)
            d=c.post("/api/rooms",json={"name":"Sourav's laptop","mode":"permanent"}).json()
            r=d["room"]; rid=r["id"]; slug=r["slug"]; auth=hdr(d["key"])
            other=c.post("/api/rooms",json={"name":"Second receiver","mode":"temporary","minutes":5}).json()
            oa=hdr(other["key"])
            self.assertEqual(c.get(f"/api/rooms/{rid}").status_code,401)
            self.assertEqual(c.get(f"/api/rooms/{rid}",headers=oa).status_code,403)
            self.assertIn("<svg",c.get(f"/api/rooms/{rid}/qr",headers=auth).text)
            self.assertEqual(c.get(f"/api/invite/{slug}").json()["name"],r["name"])
            self.assertNotIn("key",c.get(f"/api/invite/{slug}").json())
            self.assertEqual(c.get("/send/"+slug).status_code,200)
            self.assertEqual(c.post("/api/rooms",headers={"Origin":"https://evil.invalid"},json={"name":"evil"}).status_code,403)
            original=b"\x00\x01\xff arbitrary original bytes\x00"
            uploaded=[original,b"hello, ScanShare!",b""]
            with c.websocket_connect(f"/ws/receiver/{rid}") as ws:
                ws.send_text(d["key"]); self.assertEqual(ws.receive_json()["data"]["jobs"],[])
                off=c.post(f"/api/invite/{slug}/offer",json={"name":"Mobile sender","files":[{"name":"photo.unknown","size":len(original)},{"name":"notes.txt","size":len(uploaded[1])},{"name":"empty.dat","size":0}]}).json()
                j=off["job"];jid=j["id"];sa=hdr(off["key"]);fs=j["files"];fid=fs[0]["id"]
                self.assertEqual(ws.receive_json()["data"]["jobs"][0]["id"],jid)
                self.assertEqual(c.get(f"/api/jobs/{jid}",headers=oa).status_code,403)
                self.assertEqual(c.put(f"/api/jobs/{jid}/files/{fid}",headers=sa,content=original).status_code,409)
                self.assertEqual(c.post(f"/api/jobs/{jid}/begin",headers=sa,json={"method":"relay"}).status_code,409)
                self.assertEqual(c.post(f"/api/rooms/{rid}/jobs/{jid}/decision",headers=oa,json={"accept":True}).status_code,403)
                self.assertEqual(c.post(f"/api/rooms/{rid}/jobs/{jid}/decision",headers=auth,json={"accept":True}).status_code,200)
                self.assertEqual(c.post(f"/api/jobs/{jid}/begin",headers=sa,json={"method":"direct"}).status_code,409)
                self.assertEqual(c.post(f"/api/jobs/{jid}/begin",headers=sa,json={"method":"relay"}).status_code,200)
                self.assertEqual(c.put(f"/api/jobs/{jid}/files/{fid}",headers=sa,content=b"wrong").status_code,400)
                self.assertEqual(c.put(f"/api/jobs/{jid}/files/{fid}",headers=oa,content=original).status_code,403)
                for f,data in zip(fs,uploaded):
                    ret=c.put(f"/api/jobs/{jid}/files/{f['id']}",headers=sa,content=data)
                    self.assertEqual(ret.status_code,200,ret.text)
                    self.assertEqual(ret.json()["sha256"],hashlib.sha256(data).hexdigest())
                self.assertEqual(c.get(f"/api/jobs/{jid}",headers=sa).json()["state"],"completed")
                for f,data in zip(fs,uploaded):
                    path=f"/api/rooms/{rid}/jobs/{jid}/files/{f['id']}/ticket"
                    self.assertEqual(c.post(path,headers=oa,json={}).status_code,403)
                    url=c.post(path,headers=auth,json={}).json()["url"]
                    ret=c.get(url);self.assertEqual(ret.content,data);self.assertIn("attachment",ret.headers["content-disposition"])
                self.assertEqual(c.get(f"/api/rooms/{rid}/jobs/{jid}/files/{fs[1]['id']}/preview",headers=auth).json()["text"],"hello, ScanShare!")
            # Decline and pause/rotate, temporary expiration.
            off2=c.post(f"/api/invite/{slug}/offer",json={"name":"Second sender","files":[{"name":"file","size":1}]}).json()
            self.assertEqual(c.post(f"/api/rooms/{rid}/jobs/{off2['job']['id']}/decision",headers=auth,json={"accept":False}).status_code,200)
            self.assertEqual(c.post(f"/api/rooms/{rid}/control",headers=auth,json={"action":"pause"}).status_code,200)
            self.assertEqual(c.get(f"/api/invite/{slug}").status_code,404)
            self.assertEqual(c.post(f"/api/rooms/{rid}/control",headers=auth,json={"action":"resume"}).status_code,200)
            newslug=c.post(f"/api/rooms/{rid}/control",headers=auth,json={"action":"rotate"}).json()["slug"]
            self.assertNotEqual(newslug,slug); self.assertEqual(c.get(f"/api/invite/{slug}").status_code,404)
            with app.db() as conn:conn.execute("UPDATE rooms SET expires=0 WHERE id=?",(other["room"]["id"],))
            self.assertEqual(c.get("/api/invite/"+other["room"]["slug"]).status_code,404)
            # Direct signalling via authenticated WebSockets, not a physical browser data-channel test.
            off3=c.post(f"/api/invite/{newslug}/offer",json={"name":"Direct sender","files":[{"name":"d.bin","size":1}]}).json()
            j3=off3["job"]; j3id=j3["id"]; a3=hdr(off3["key"]);f3=j3["files"][0]["id"]
            self.assertEqual(c.post(f"/api/rooms/{rid}/jobs/{j3id}/decision",headers=auth,json={"accept":True,"direct":True}).status_code,200)
            self.assertEqual(c.post(f"/api/jobs/{j3id}/begin",headers=a3,json={"method":"direct"}).status_code,200)
            with c.websocket_connect(f"/ws/receiver/{rid}") as rw,c.websocket_connect(f"/ws/sender/{j3id}") as sw:
                rw.send_text(d["key"]);rw.receive_json();sw.send_text(off3["key"]);sw.receive_json()
                sw.send_json({"type":"offer","job":j3id,"sdp":"test-offer"})
                self.assertEqual(rw.receive_json()["sdp"],"test-offer")
                rw.send_json({"type":"answer","job":j3id,"sdp":"test-answer"})
                self.assertEqual(sw.receive_json()["sdp"],"test-answer")
            # Fall back to relay; direct completion cannot overwrite it.
            self.assertEqual(c.post(f"/api/jobs/{j3id}/begin",headers=a3,json={"method":"relay"}).status_code,200)
            self.assertEqual(c.post(f"/api/rooms/{rid}/jobs/{j3id}/direct-complete",headers=auth,json={"hashes":{f3:"0"*64}}).status_code,409)
            self.assertEqual(c.put(f"/api/jobs/{j3id}/files/{f3}",headers=a3,content=b"x").status_code,200)
            # Authenticated direct completion metadata and receiver-only local download behavior.
            od=c.post(f"/api/invite/{newslug}/offer",json={"name":"Verified direct","files":[{"name":"local.bin","size":1}]}).json()
            dj=od["job"]["id"]; df=od["job"]["files"][0]["id"]; da=hdr(od["key"])
            c.post(f"/api/rooms/{rid}/jobs/{dj}/decision",headers=auth,json={"accept":True,"direct":True})
            c.post(f"/api/jobs/{dj}/begin",headers=da,json={"method":"direct"})
            self.assertEqual(c.post(f"/api/rooms/{rid}/jobs/{dj}/direct-complete",headers=auth,json={"hashes":{}}).status_code,400)
            self.assertEqual(c.post(f"/api/rooms/{rid}/jobs/{dj}/direct-complete",headers=oa,json={"hashes":{df:"a"*64}}).status_code,403)
            self.assertEqual(c.post(f"/api/rooms/{rid}/jobs/{dj}/direct-complete",headers=auth,json={"hashes":{df:"a"*64}}).status_code,200)
            self.assertEqual(c.post(f"/api/rooms/{rid}/jobs/{dj}/files/{df}/ticket",headers=auth,json={}).status_code,404)
            # Cancel path.
            off4=c.post(f"/api/invite/{newslug}/offer",json={"name":"Cancel","files":[{"name":"x","size":0}]}).json()
            self.assertEqual(c.post(f"/api/jobs/{off4['job']['id']}/cancel",headers=hdr(off4["key"]),json={}).status_code,200)
        with TestClient(app.app) as c:
            self.assertEqual(c.get(f"/api/rooms/{rid}",headers=auth).json()["room"]["slug"],newslug)
            self.assertEqual(c.get(f"/api/jobs/{jid}",headers=sa).json()["state"],"completed")
            with app.db() as conn:conn.execute("UPDATE jobs SET updated=0")
            app.cleanup()
            self.assertEqual(c.get(f"/api/rooms/{rid}",headers=auth).json()["jobs"],[])
            self.assertEqual(list(app.FILES.iterdir()),[])
if __name__=="__main__": unittest.main()
