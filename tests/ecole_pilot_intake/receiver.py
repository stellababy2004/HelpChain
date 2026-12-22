#!/usr/bin/env python3
"""Isolated test-only WSGI request receiver. No integrations or external writes.
Run: python HelpChain-Ecole-Test-Intake.py --self-test request.json
No public listener; never mount in production. SQLite is test-only.
"""
import argparse
import os
import copy
import hashlib
import json
import re
import sys
import unittest
from datetime import datetime
from pathlib import Path

SOURCE = "collection://00000000-0000-0000-0000-000000000000"
FLAGS = ("contact_authorized", "crm_write_authorized", "send_authorized", "calendar_write_authorized")
FIELDS = ("Organization", "Scope", "Type", "Qualification", "Stage", "📧 Email", "📝 Notes", "✅ Next Action")
ENUMS = {
    "role": {"director", "teacher", "board", "other", None},
    "classes": {"1-3", "4-8", "9+", "unknown", None},
    "start": {"one_month", "three_months", "later_or_unknown", None},
    "budget": {"unknown", "to_discuss", "none", None},
    "organisation_type": {"bulgarian_abroad", "school_france", "education_association", "other", None},
}
ID_RE = re.compile(r"HC-ECOLE-TEST-[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\Z|HC-ECOLE-TEST-[0-9a-f]{32}\Z")

class Blocked(ValueError):
    pass

def require(condition, reason):
    if not condition:
        raise Blocked(reason)

def canonical_digest(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()

def validate(p):
    require(isinstance(p, dict), "INVALID_OBJECT")
    require(p.get("schema") == "hc.ecole.pilot-test.v1", "INVALID_SCHEMA")
    require(p.get("synthetic") is True and p.get("source") == "offline_ecole_demo", "NOT_SYNTHETIC")
    rid = p.get("request_id")
    require(isinstance(rid, str) and ID_RE.fullmatch(rid), "INVALID_ID")
    require(p.get("organisation") == "DEMO SCHOOL - SYNTHETIC" and p.get("email") == "school@example.invalid", "REAL_OR_UNEXPECTED_CONTACT")
    require(p.get("status") == "TEST_REVIEW_ONLY" and all(p.get(k) is False for k in FLAGS), "WRITE_OR_CONTACT_NOT_ALLOWED")
    require(p.get("language") in {"bg", "fr"} and p.get("scenario") == "missed_lesson", "INVALID_SCENARIO")
    timestamp = p.get("created_at")
    try:
        require(isinstance(timestamp, str) and datetime.fromisoformat(timestamp.replace("Z", "+00:00")).tzinfo is not None, "INVALID_TIMESTAMP")
    except (ValueError, TypeError):
        raise Blocked("INVALID_TIMESTAMP") from None
    q = p.get("qualification")
    require(isinstance(q, dict) and set(q) == set(ENUMS), "INVALID_QUALIFICATION")
    for k, values in ENUMS.items():
        require(q[k] is None or isinstance(q[k], str), "INVALID_QUALIFICATION_VALUE")
        require(q[k] in values, "INVALID_QUALIFICATION_VALUE")
    prop = p.get("proposal")
    require(isinstance(prop, dict) and prop.get("commercial_terms_confirmed") is False and type(prop.get("indicative_price_eur")) is int and prop["indicative_price_eur"] == 0, "UNCONFIRMED_TERMS_VIOLATION")
    for k in ("scope", "success_metric", "next_decision"):
        require(isinstance(prop.get(k), str) and 0 < len(prop[k]) <= 2000, "INVALID_PROPOSAL")
    c = p.get("crm_preview")
    require(isinstance(c, dict) and c.get("data_source") == SOURCE and c.get("operation") == "DRY_RUN_ONLY", "WRONG_TARGET")
    f = c.get("properties")
    require(isinstance(f, dict) and set(f) == set(FIELDS), "SCHEMA_MISMATCH")
    require(all(isinstance(v, str) for v in f.values()), "INVALID_FIELD_TYPE")
    require(all(f.get(k) == v for k,v in {"Organization":p["organisation"],"📧 Email":p["email"],"Scope":"HelpChain","Type":"School","Qualification":"Potential","Stage":"🔥 New Lead"}.items()),"PROPERTY_CONFLICT")
    require(rid in f["📝 Notes"] and "SYNTHETIC / DO NOT IMPORT" in f["📝 Notes"], "MISSING_MARKER")
    follow = c.get("follow_up")
    require(isinstance(follow, dict) and follow.get("kind") == "review_pilot_request" and follow.get("owner") == "Reviewer" and "date" in follow and follow["date"] is None and follow.get("calendar_event_created") is False, "INVALID_FOLLOW_UP")
    return rid


TEMPLATES = {'bg': {'pilot': 'Един клас, две учебни седмици. Учителят публикува примерни материали; родителят ги намира в класа.', 'metric': 'Сравнение на повторните запитвания за материали и време за една публикация преди и след пробата.', 'now': 'Уточнете подходящ клас и начална дата до един месец.', 'soon': 'Уточнете подходящ клас и начална дата в следващите три месеца.', 'later': 'Уточнете готовността за старт преди планиране.', 'board': 'Потвърдете кой взема решението и одобрява разхода.', 'director': 'Потвърдете обхвата и начина на одобрение с ръководството.', 'noBudget': 'Няма предвиден бюджет; не обещаваме безплатен пилот.', 'unknownBudget': 'Бюджетът остава непотвърден.', 'knownBudget': 'Конкретният бюджет и условията остават за потвърждение.'}, 'fr': {'pilot': 'Une classe pendant deux semaines de cours. L’enseignant publie des supports d’exemple et le parent les retrouve dans la classe.', 'metric': 'Comparer les demandes répétées de supports et le temps de publication avant et après l’essai.', 'now': 'Préciser une classe et une date de démarrage dans un mois.', 'soon': 'Préciser une classe et une date de démarrage dans les trois prochains mois.', 'later': 'Clarifier la disponibilité avant de planifier.', 'board': 'Confirmer la personne décisionnaire et le circuit de validation du budget.', 'director': 'Confirmer le périmètre et le circuit d’approbation avec la direction.', 'noBudget': 'Aucun budget prévu ; aucun pilote gratuit n’est promis.', 'unknownBudget': 'Le budget reste à confirmer.', 'knownBudget': 'Le budget précis et les conditions restent à confirmer.'}}
import hmac
import io
import secrets
import sqlite3
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from http.cookies import SimpleCookie
from contextlib import contextmanager, closing

ROUTE = "/api/ecole/pilot-test"
HOST = "127.0.0.1:8765"
ORIGIN = "http://" + HOST
MAX_BODY = 16384

def exact_validate(p):
    rid = validate(p)
    q = p["qualification"]
    t = TEMPLATES[p["language"]]
    decision = " ".join((t[{"one_month":"now","three_months":"soon"}.get(q["start"],"later")],
                         t["director" if q["role"]=="director" else "board"],
                         t[{"none":"noBudget","to_discuss":"knownBudget"}.get(q["budget"],"unknownBudget")]))
    # Compare against a fully reconstructed demo request: no arbitrary text or extra keys.
    expected = dict(schema="hc.ecole.pilot-test.v1", request_id=rid, synthetic=True,
        source="offline_ecole_demo", created_at=p["created_at"], language=p["language"],
        organisation="DEMO SCHOOL - SYNTHETIC", email="school@example.invalid", scenario="missed_lesson",
        qualification=q, proposal=dict(scope=t["pilot"],success_metric=t["metric"],
            next_decision=decision,indicative_price_eur=0,commercial_terms_confirmed=False),
        crm_preview=dict(data_source=SOURCE,operation="DRY_RUN_ONLY",properties={
            "Organization":"DEMO SCHOOL - SYNTHETIC","Scope":"HelpChain","Type":"School",
            "Qualification":"Potential","Stage":"🔥 New Lead","📧 Email":"school@example.invalid",
            "📝 Notes":rid+" | SYNTHETIC / DO NOT IMPORT | "+decision,
            "✅ Next Action":"Review request and verify organisation, domain, contact and duplicates before any write."},
            follow_up=dict(kind="review_pilot_request",owner="Reviewer",date=None,calendar_event_created=False)),
        status="TEST_REVIEW_ONLY", **{k: False for k in FLAGS})
    require(canonical_digest(p)==canonical_digest(expected),"UNEXPECTED_CONTENT")
    require(re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z",p["created_at"]), "INVALID_TIMESTAMP")
    return "HC-ECOLE-TEST-"+rid.removeprefix("HC-ECOLE-TEST-").replace("-","")

def strict_pairs(pairs):
    result = {}
    for k,v in pairs:
        require(k not in result,"DUPLICATE_JSON_KEY")
        result[k]=v
    return result

def reject_constant(_):
    raise Blocked("INVALID_JSON")

class Receiver:
    """Explicit enablement; test-only DB directory must already exist and be private."""
    def __init__(self, directory=None, *, enabled=False, limit=12, clock=time.time):
        self.enabled=enabled
        self.limit=limit
        self.clock=clock
        self.key=secrets.token_bytes(32)
        self._temporary = None
        if directory is None:
            # Python >=3.13 creates Windows mode-0700 directories with restricted ACLs.
            if os.name == "nt" and sys.version_info < (3, 13):
                raise ValueError("Windows synthetic tests require Python 3.13+")
            self._temporary = tempfile.TemporaryDirectory(prefix="hc-ecole-receipts-")
            directory = self._temporary.name
        elif os.name == "nt":
            raise ValueError("Windows requires receiver-owned temporary directory")
        directory=Path(directory)
        if not directory.is_dir() or directory.is_symlink() or (os.name != "nt" and directory.stat().st_mode & 0o077):
            raise ValueError("private test directory required")
        self.db=directory/"ecole-test-receipts.sqlite3"
        if enabled:
            with self.connect() as c:
                c.execute("CREATE TABLE IF NOT EXISTS receipts (request_id TEXT PRIMARY KEY, digest TEXT NOT NULL, receipt TEXT NOT NULL UNIQUE, status TEXT NOT NULL CHECK(status='TEST_REVIEW_ONLY'))")
                c.execute("CREATE TABLE IF NOT EXISTS rate (bucket INTEGER PRIMARY KEY, count INTEGER NOT NULL)")
    def close(self):
        if self._temporary is not None:
            self._temporary.cleanup()
            self._temporary = None
    @contextmanager
    def connect(self):
        if self.db.is_symlink():
            raise ValueError("symlink rejected")
        with closing(sqlite3.connect(self.db, timeout=5)) as c:
            with c:
                yield c
    def rate(self):
        bucket=int(self.clock())//60
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("DELETE FROM rate WHERE bucket < ?",(bucket-1,))
            c.execute("INSERT INTO rate VALUES (?,1) ON CONFLICT(bucket) DO UPDATE SET count=count+1",(bucket,))
            count=c.execute("SELECT count FROM rate WHERE bucket=?",(bucket,)).fetchone()[0]
        return count<=self.limit
    def issue(self, sid):
        timestamp=str(int(self.clock()))
        return timestamp+"."+hmac.digest(self.key,(sid+"."+timestamp).encode(),"sha256").hex()
    def csrf(self, e):
        cookie=SimpleCookie()
        try:
            cookie.load(e.get("HTTP_COOKIE",""))
            sid=cookie["hc_test_session"].value
            token=e.get("HTTP_X_CSRF_TOKEN","")
            stamp,mac=token.split(".",1)
            if not re.fullmatch(r"[a-f0-9]{64}",sid) or not re.fullmatch(r"\d{1,12}",stamp):
                return False
            if not 0<=self.clock()-int(stamp)<600:
                return False
            expected=hmac.digest(self.key,(sid+"."+stamp).encode(),"sha256").hex()
            return hmac.compare_digest(mac,expected)
        except (ValueError, KeyError, TypeError):
            return False
    def record(self,p):
        rid=exact_validate(p)
        # Normalize both UUID encodings, so they cannot bypass deduplication.
        normalized=dict(p, request_id=rid)
        normalized["crm_preview"]=copy.deepcopy(p["crm_preview"])
        normalized["crm_preview"]["properties"]["📝 Notes"]=normalized["crm_preview"]["properties"]["📝 Notes"].replace(p["request_id"],rid,1)
        digest=canonical_digest(normalized)
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            old=c.execute("SELECT digest,receipt FROM receipts WHERE request_id=?",(rid,)).fetchone()
            if old:
                if old[0]!=digest:
                    return 409, {"error":"ID_CONFLICT"}
                return 200, {"receipt":old[1],"status":"TEST_REVIEW_ONLY","duplicate":True}
            receipt=secrets.token_hex(16)
            c.execute("INSERT INTO receipts VALUES (?,?,?,?)",(rid,digest,receipt,"TEST_REVIEW_ONLY"))
        return 201, {"receipt":receipt,"status":"TEST_REVIEW_ONLY","duplicate":False}
    def dispatch(self,e):
        if not self.enabled or e.get("PATH_INFO") not in {ROUTE,ROUTE+"/csrf"}:
            return 404,{"error":"DISABLED_OR_NOT_FOUND"},[]
        if e.get("HTTP_HOST")!=HOST or e.get("REMOTE_ADDR")!="127.0.0.1":
            return 403,{"error":"ACCESS_DENIED"},[]
        if not self.rate():
            return 429,{"error":"RATE_LIMIT"},[("Retry-After","60")]
        if e["PATH_INFO"]==ROUTE+"/csrf" and e.get("REQUEST_METHOD")=="GET":
            sid=secrets.token_hex(32)
            return 200,{"csrf":self.issue(sid)},[("Set-Cookie","hc_test_session="+sid+"; HttpOnly; SameSite=Strict; Path="+ROUTE+"; Max-Age=600")]
        if e["PATH_INFO"]!=ROUTE or e.get("REQUEST_METHOD")!="POST":
            return 405,{"error":"METHOD_NOT_ALLOWED"},[]
        if e.get("HTTP_ORIGIN")!=ORIGIN or not self.csrf(e):
            return 403,{"error":"ORIGIN_OR_CSRF"},[]
        if e.get("CONTENT_TYPE","").strip().lower() not in {"application/json","application/json; charset=utf-8"}:
            return 415,{"error":"CONTENT_TYPE"},[]
        length=e.get("CONTENT_LENGTH","")
        if not re.fullmatch(r"[0-9]{1,10}",length):
            return 411,{"error":"CONTENT_LENGTH"},[]
        length=int(length)
        if not 0<length<=MAX_BODY:
            return 413,{"error":"BODY_SIZE"},[]
        try:
            raw=e["wsgi.input"].read(length)
            require(len(raw)==length,"TRUNCATED_BODY")
            p=json.loads(raw.decode("utf-8"),object_pairs_hook=strict_pairs,parse_constant=reject_constant)
            status, body=self.record(p)
            return status,body,[]
        except (ValueError,TypeError,KeyError,RecursionError,UnicodeError):
            return 400,{"error":"INVALID_TEST_REQUEST"},[]
    def __call__(self,e,start_response):
        from http import HTTPStatus
        try:
            status,body,headers=self.dispatch(e)
        except (sqlite3.Error,OSError,ValueError):
            status,body,headers=503,{"error":"TEST_STORE_UNAVAILABLE"},[]
        b=json.dumps(body).encode()
        start_response(f"{status} {HTTPStatus(status).phrase}",[("Content-Type","application/json"),("Content-Length",str(len(b))),("Cache-Control","no-store"),("X-Content-Type-Options","nosniff")]+headers)
        return [b]

def self_tests(payload):
    class Tests(unittest.TestCase):
        def setUp(self):
            self.tmp=tempfile.TemporaryDirectory()
            self.addCleanup(self.tmp.cleanup)
            self.p=copy.deepcopy(payload)
            self.app=Receiver(self.tmp.name,enabled=True,limit=100)
        def request(self,app=None,body=None,*,csrf=True,origin=ORIGIN,host=HOST,remote="127.0.0.1",content="application/json",raw=None,length=None):
            app=app or self.app
            token,cookie=self.session(app)
            return self.call(app,ROUTE, "POST", raw if raw is not None else json.dumps(self.p if body is None else body).encode(), host=host,remote=remote,origin=origin,content=content,token=token if csrf else "",cookie=cookie,length=length)
        def call(self,app,path,method,raw=b"",**kw):
            captured={}
            def start(s,h): captured.update(status=int(s.split()[0]),headers=dict(h))
            e={"PATH_INFO":path,"REQUEST_METHOD":method,"HTTP_HOST":kw.get("host",HOST),"REMOTE_ADDR":kw.get("remote","127.0.0.1"),"HTTP_ORIGIN":kw.get("origin",ORIGIN),"CONTENT_TYPE":kw.get("content","application/json"),"CONTENT_LENGTH":str(kw.get("length") if kw.get("length") is not None else len(raw)),"HTTP_COOKIE":kw.get("cookie",""),"HTTP_X_CSRF_TOKEN":kw.get("token",""),"wsgi.input":io.BytesIO(raw)}
            captured["body"]=json.loads(b"".join(app(e,start)))
            return captured
        def session(self,app):
            r=self.call(app,ROUTE+"/csrf","GET")
            if r["status"]!=200: return "",""
            return r["body"]["csrf"],r["headers"]["Set-Cookie"].split(";")[0]
        def count(self):
            with self.app.connect() as c: return c.execute("SELECT count(*) FROM receipts").fetchone()[0]
        def test_valid(self):
            r=self.request();self.assertEqual(r["status"],201);self.assertEqual(self.count(),1)
        def test_disabled_default(self):
            self.assertEqual(self.request(Receiver(self.tmp.name))["status"],404);self.assertEqual(self.count(),0)
        def test_wrong_host(self): self.assertEqual(self.request(host="evil.invalid")["status"],403)
        def test_non_loopback(self): self.assertEqual(self.request(remote="192.0.2.1")["status"],403)
        def test_bad_origin(self): self.assertEqual(self.request(origin="https://evil.invalid")["status"],403)
        def test_missing_csrf(self): self.assertEqual(self.request(csrf=False)["status"],403)
        def test_session_binding(self):
            t,_=self.session(self.app);_,c=self.session(self.app)
            self.assertEqual(self.call(self.app,ROUTE,"POST",json.dumps(self.p).encode(),token=t,cookie=c)["status"],403)
        def test_expired_csrf(self):
            now=[1000];app=Receiver(self.tmp.name,enabled=True,clock=lambda:now[0]);t,c=self.session(app);now[0]+=601
            self.assertEqual(self.call(app,ROUTE,"POST",json.dumps(self.p).encode(),token=t,cookie=c)["status"],403)
        def test_content_type(self): self.assertEqual(self.request(content="text/plain")["status"],415)
        def test_large(self): self.assertEqual(self.request(raw=b"x"*(MAX_BODY+1))["status"],413)
        def test_truncated(self): self.assertEqual(self.request(raw=b"{}",length=32)["status"],400)
        def test_invalid_json(self): self.assertEqual(self.request(raw=b"{")["status"],400)
        def test_duplicate_key(self): self.assertEqual(self.request(raw=b'{"schema":"x","schema":"y"}')["status"],400)
        def test_real_email(self): self.p["email"]="real@example.com";self.assertEqual(self.request()["status"],400)
        def test_no_unknown_fields(self): self.p["proposal"]["name"]="real";self.assertEqual(self.request()["status"],400)
        def test_no_arbitrary_text(self): self.p["proposal"]["scope"]="unexpected";self.assertEqual(self.request()["status"],400)
        def test_flags(self):
            for flag in FLAGS:
                with self.subTest(flag=flag):
                    p=copy.deepcopy(self.p);p[flag]=True;self.assertEqual(self.request(body=p)["status"],400)
            self.assertEqual(self.count(),0)
        def test_restart_replay(self):
            first=self.request();new=Receiver(self.tmp.name,enabled=True)
            second=self.request(new);self.assertEqual(second["status"],200);self.assertEqual(first["body"]["receipt"],second["body"]["receipt"]);self.assertEqual(self.count(),1)
        def test_id_variants(self):
            first=self.request();r=self.p["request_id"];new="HC-ECOLE-TEST-"+r.removeprefix("HC-ECOLE-TEST-").replace("-","")
            self.p["request_id"]=new;self.p["crm_preview"]["properties"]["📝 Notes"]=self.p["crm_preview"]["properties"]["📝 Notes"].replace(r,new)
            second=self.request();self.assertEqual(second["status"],200);self.assertEqual(first["body"]["receipt"],second["body"]["receipt"])
        def test_conflict(self):
            self.request();self.p["qualification"]["classes"]="4-8";self.assertEqual(self.request()["status"],409);self.assertEqual(self.count(),1)
        def test_concurrent(self):
            with ThreadPoolExecutor(max_workers=2) as pool:
                results=list(pool.map(lambda _:self.request(),range(2)))
            self.assertEqual(sorted(r["status"] for r in results),[200,201]);self.assertEqual(self.count(),1)
        def test_rate_limit(self):
            app=Receiver(self.tmp.name,enabled=True,limit=1,clock=lambda:1000)
            self.assertEqual(self.request(app)["status"],429);self.assertEqual(self.count(),0)
        def test_store_failure(self):
            self.app.db=self.app.db.parent/"missing"/"db"
            self.assertEqual(self.request()["status"],503)
        def test_bulgarian_demo(self):
            self.p["language"]="bg";t=TEMPLATES["bg"]
            decision=" ".join((t["now"],t["board"],t["unknownBudget"]))
            self.p["proposal"].update(scope=t["pilot"],success_metric=t["metric"],next_decision=decision)
            self.p["crm_preview"]["properties"]["📝 Notes"]=self.p["request_id"]+" | SYNTHETIC / DO NOT IMPORT | "+decision
            self.assertEqual(self.request()["status"],201)
        def test_no_contact_storage(self):
            self.request()
            with self.app.connect() as c:
                rows=c.execute("SELECT * FROM receipts").fetchall()
            self.assertNotIn("school@example.invalid",str(rows));self.assertNotIn("DEMO SCHOOL",str(rows))
    return unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test",action="store_true",required=True)
    parser.add_argument("request",type=Path)
    args=parser.parse_args()
    require(args.request.stat().st_size<=MAX_BODY,"BODY_SIZE")
    p=json.loads(args.request.read_text(encoding="utf-8"),object_pairs_hook=strict_pairs,parse_constant=reject_constant)
    exact_validate(p)
    return 0 if self_tests(p) else 1

if __name__=="__main__":
    sys.exit(main())
