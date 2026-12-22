"""One-shot disposable Flask + existing browser acceptance, no production startup."""
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from flask import Flask
from werkzeug.serving import make_server, WSGIRequestHandler
from receiver import Receiver, ORIGIN, ROUTE
from flask_test_app import create_test_app, register_test_intake

class QuietHandler(WSGIRequestHandler):
    def log(self, *args):
        pass

def main():
    receiver=Receiver(enabled=True,limit=100)
    server=None
    worker=None
    try:
        # A non-testing Flask app must never have the synthetic endpoint.
        default=Flask("disabled", static_folder=None)
        assert not register_test_intake(default,receiver)
        assert default.test_client().get(ROUTE+"/csrf",base_url=ORIGIN).status_code==404
        disabled=create_test_app(receiver)
        assert disabled.test_client().get(ROUTE+"/csrf",base_url=ORIGIN).status_code==404
        app=create_test_app(receiver,enabled=True)
        client=app.test_client()
        assert client.get(ROUTE+"/csrf",base_url="http://evil.invalid").status_code==403
        assert client.post(ROUTE,base_url=ORIGIN,json={}).status_code==403
        app.config["ECOLE_SYNTHETIC_TEST_INTAKE"]=False
        assert client.get(ROUTE+"/csrf",base_url=ORIGIN).status_code==404
        app.config["ECOLE_SYNTHETIC_TEST_INTAKE"]=True
        app.testing=False
        assert client.get(ROUTE+"/csrf",base_url=ORIGIN).status_code==404
        app.testing=True
        print("6/6 Flask isolation and access tests PASS",flush=True)
        server=make_server("127.0.0.1",8765,app,request_handler=QuietHandler)
        worker=Thread(target=server.serve_forever,daemon=True)
        worker.start()
        with TemporaryDirectory(prefix="hc-ecole-downloads-") as directory:
            env=dict(os.environ,TEST_FIXTURE_DIR=directory)
            subprocess.run(["node",str(Path(__file__).with_name("flask_browser_acceptance.cjs"))],env=env,check=True,timeout=120)
            with receiver.connect() as c:
                rows=c.execute("SELECT request_id,digest,receipt,status FROM receipts").fetchall()
            assert len(rows)==2 and all(r[3]=="TEST_REVIEW_ONLY" for r in rows),rows
            print("READBACK PASS: exactly two synthetic receipts; zero external CRM writes or emails (no integrations)",flush=True)
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
        if worker is not None:
            worker.join(timeout=5)
        receiver.close()

if __name__=="__main__":
    main()
