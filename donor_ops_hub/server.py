"""Local, same-origin HTTP API. Start with python3 donor_ops_hub/server.py."""
import argparse
import json
import secrets
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import store

SESSIONS={}
ATTEMPTS={}
STATIC=Path(__file__).parent/"web"


class Handler(BaseHTTPRequestHandler):
    def log_message(self,fmt,*args):
        # No request body, cookie, household identifiers, or CSV contents in access logs.
        pass

    def respond(self,status,data,content_type="application/json",cookie=None):
        payload=json.dumps(data).encode() if content_type=="application/json" else data.encode() if isinstance(data,str) else data
        self.send_response(status)
        self.send_header("Content-Type",content_type)
        self.send_header("Content-Length",str(len(payload)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'")
        if cookie:self.send_header("Set-Cookie",cookie)
        self.end_headers(); self.wfile.write(payload)

    def user(self):
        cookie=SimpleCookie(self.headers.get("Cookie","")); token=cookie.get("pbs_session")
        session=SESSIONS.get(token.value) if token else None
        if not session or session["expires"]<time.time(): raise PermissionError("Please sign in.")
        if self.command=="POST" and not secrets.compare_digest(self.headers.get("X-CSRF-Token",""),session["csrf"]): raise PermissionError("Session verification failed. Reload the app.")
        return session

    def do_GET(self): self.dispatch()
    def do_POST(self): self.dispatch()

    def dispatch(self):
        db=store.connect()
        try:
            path=urlparse(self.path).path
            if path in {"/","/classic","/app.js","/style.css","/analytics.js","/analytics.css","/donation-value.js","/workspace.js","/workspace.css","/giving360.js","/giving360.css"}:
                file=STATIC/("giving360.html" if path=="/" else "index.html" if path=="/classic" else path[1:])
                return self.respond(200,file.read_bytes(),{".html":"text/html; charset=utf-8",".js":"text/javascript",".css":"text/css"}[file.suffix])
            if path=="/health":return self.respond(200,{"status":"ok","mode":"synthetic"})
            data={}
            if self.command=="POST":
                size=int(self.headers.get("Content-Length","0"))
                if size>8_000_000: raise ValueError("Import exceeds 8 MB.")
                data=json.loads(self.rfile.read(size) or b"{}")
                if not isinstance(data,dict):raise ValueError("Use a JSON object.")
            if path=="/api/login" and self.command=="POST":
                attempts=ATTEMPTS.get(self.client_address[0],[])
                attempts=[t for t in attempts if t>time.time()-60]
                if len(attempts)>=10: return self.respond(429,{"error":"Too many attempts. Wait one minute."})
                attempts.append(time.time()); ATTEMPTS[self.client_address[0]]=attempts
                user=store.authenticate(db,data.get("id",""),data.get("password",""))
                if not user: return self.respond(401,{"error":"Incorrect username or password."})
                token=secrets.token_urlsafe(32); csrf=secrets.token_urlsafe(24)
                SESSIONS[token]={"user":user,"csrf":csrf,"expires":time.time()+8*3600}
                with db:store.audit(db,user["id"],"login")
                return self.respond(200,{"user":user,"csrf":csrf},cookie=f"pbs_session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800")
            session=self.user(); user=session["user"]
            if path=="/api/me":return self.respond(200,{"user":user,"csrf":session["csrf"]})
            if path=="/api/giving360" and self.command in {"GET","POST"}:
                from giving360 import dashboard
                return self.respond(200,dashboard(db,user,data.get("filters")))
            if path=="/api/giving360/export" and self.command=="POST":
                from giving360 import export_review
                with db:result=export_review(db,user,data.get("filters"),data.get("search",""))
                return self.respond(200,result)
            if path=="/api/assistant/status" and self.command=="GET":
                from assistant import status
                return self.respond(200,status())
            if path=="/api/assistant" and self.command=="POST":
                from assistant import answer
                return self.respond(200,answer(db,user,data))
            if path=="/api/workspace":
                from workspace import dashboard
                return self.respond(200,dashboard(db,user))
            if path=="/api/households":return self.respond(200,store.list_households(db,user))
            if path.startswith("/api/household/"):
                return self.respond(200,store.detail(db,user,path.rsplit("/",1)[1]))
            if path=="/api/staff":return self.respond(200,[dict(r) for r in db.execute("SELECT id,name,role FROM users")])
            if path=="/api/runs":return self.respond(200,[dict(r) for r in db.execute("SELECT * FROM runs ORDER BY created DESC")])
            if path=="/api/audit":
                store.require(user,{"administrator","manager","analyst"})
                return self.respond(200,[dict(r) for r in db.execute("SELECT * FROM audits ORDER BY id DESC LIMIT 200")])
            if path=="/api/settings" and self.command=="GET":return self.respond(200,store.settings(db))
            if path=="/api/measurement":return self.respond(200,store.measurement(db,user))
            if path=="/api/pilot" and self.command=="GET":return self.respond(200,store.pilot_summary(db,user))
            if path=="/api/giving-growth":
                return self.respond(200,{'available':False,'archived':True,
                    'review_capacity':1000,'current_endpoint':'/api/donation-value'})
            if path=="/api/analytics":
                from analytics import dashboard
                return self.respond(200,dashboard(db,user))
            if path=="/api/donation-value":
                from donation_value_bridge import analysis
                return self.respond(200,analysis(db,user))
            if path=="/api/export" and self.command=="POST":
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    result=store.export_list(db,user)
                return self.respond(200,{"csv":result})
            if self.command!="POST":return self.respond(404,{"error":"Not found"})
            with db:
                db.execute("BEGIN IMMEDIATE")
                result={"saved":True}
                if path=="/api/update":store.update_household(db,user,data["household"],data["fields"])
                elif path=="/api/activity":store.activity(db,user,data["household"],data["kind"],data.get("note",""),person=data.get('person'))
                elif path=="/api/import":result=store.import_csv(db,user,data["kind"],data["csv"])
                elif path=="/api/snapshot":
                    store.require(user,{"administrator","manager"})
                    if store.settings(db).get('review_capacity_status')=='chosen':
                        from donation_value_bridge import stage
                        result=stage(db,user['id'])
                    else:result=store.snapshot(db,user["id"])
                elif path=="/api/experiment":result=store.create_experiment(db,user,data["queue"],float(data["fraction"]))
                elif path=="/api/pilot/start":result=store.start_pilot(db,user)
                elif path=="/api/settings":
                    store.require(user,{"administrator"})
                    for key,value in data.items():
                        if key not in {"contact_days","donation_days","major_gift"} or not 1<=int(value)<=10000:raise ValueError("Invalid setting.")
                        db.execute("UPDATE settings SET value=? WHERE key=?",(str(int(value)),key))
                    store.audit(db,user["id"],"settings",detail=data)
                elif path=="/api/logout":
                    cookie=SimpleCookie(self.headers.get("Cookie","")); SESSIONS.pop(cookie["pbs_session"].value,None)
                else:return self.respond(404,{"error":"Not found"})
            return self.respond(200,result)
        except PermissionError as error:self.respond(403,{"error":str(error)})
        except (ValueError,KeyError,TypeError) as error:self.respond(400,{"error":str(error)})
        except Exception:
            self.respond(500,{"error":"The operation failed. No transaction committed. Check the local database or input contract."})
        finally:db.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--port",type=int,default=8510);args=parser.parse_args()
    db=store.connect();store.initialize(db);db.close()
    if not store.DB.exists():raise SystemExit("Run seed.py first")
    print(f"PBS Giving 360: http://127.0.0.1:{args.port} (synthetic data only)",flush=True)
    ThreadingHTTPServer(("127.0.0.1",args.port),Handler).serve_forever()
