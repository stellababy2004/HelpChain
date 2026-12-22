"""Run without canonical app, external services, or DB."""
import importlib.util
import os
from pathlib import Path
from unittest.mock import patch
from flask import Flask, Blueprint

path=Path(__file__).resolve().parents[1]/"backend/helpchain_backend/src/routes/ecole_demo_preview.py"
spec=importlib.util.spec_from_file_location("ecole_preview",path)
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
app=Flask(__name__);bp=Blueprint("main",__name__);module.register_demo_preview(bp);app.register_blueprint(bp)
stage="https://helpchain-ecole-staging.onrender.com"
prod="https://ecole.helpchain.live"
route="/demo-ecole-preview"
def test_guards():
    with app.test_client() as client:
        with patch.dict(os.environ,{},clear=True): assert client.get(route,base_url=stage).status_code==404
        with patch.dict(os.environ,{"HC_ECOLE_STAGING":"1","HC_ECOLE_DEMO_PREVIEW":"true"},clear=True):
            assert client.get(route,base_url=prod).status_code==404
            assert client.get(route,base_url=stage.replace("https:","http:")).status_code==404
            assert client.post(route,base_url=stage).status_code==405
            assert client.get(route+"/unknown.js",base_url=stage).status_code==404
            res=client.get(route,base_url=stage)
            assert res.status_code==200 and res.headers["X-Robots-Tag"]=="noindex, nofollow"
            assert b"connect-src 'none'" in res.data and b'src="/demo-ecole-preview/demo.js"' in res.data
            assert b"script-src 'self'" in res.data and b"<script>" not in res.data
            assert client.get(route+"/demo.js",base_url=stage).status_code==200
if __name__=="__main__":
    test_guards();print("PASS: staged preview GET only; disabled by default; exact host and HTTPS; no network from demo")