// Generate the exact demo payload by invoking its own JS prepare(), then exercise HTTP.
const vm=require('node:vm');
const fs=require('node:fs/promises');
const assert=require('node:assert/strict');
const crypto=require('node:crypto');
const root='http://127.0.0.1:8765';
(async()=>{
 const html=await fs.readFile(__dirname+'/demo.html','utf8');
 const js=html.match(/<script>([\s\S]*?)<\/script>/)[1];
 // Run pure functions preceding DOM event registration; this is not browser testing.
 const context=vm.createContext({crypto:crypto.webcrypto});
 vm.runInContext(js.slice(0,js.indexOf('const el=id=>')),context);
 const request=async(p)=>{
    const session=await fetch(root+'/api/ecole/pilot-test/csrf');
    assert.equal(session.status,200);
    const cookie=session.headers.get('set-cookie').split(';')[0];
    const token=(await session.json()).csrf;
    return fetch(root+'/api/ecole/pilot-test',{method:'POST',headers:{origin:root,cookie,'X-CSRF-Token':token,'Content-Type':'application/json'},body:JSON.stringify(p)});
 };
 for(const lang of ['fr','bg']){
    const fixture=vm.runInContext(`lang="${lang}";state=initial();state.step=3;state.opened=true;state.published=true;state.consent=true;state.answers=["3","0","0","0","0"];JSON.stringify(prepare(state))`,context);
    const p=JSON.parse(fixture);
    await fs.writeFile(process.env.TEST_FIXTURE_DIR+'/'+lang+'.json',fixture);
    const one=await request(p);assert.equal(one.status,201);const receipt=await one.json();
    const two=await request(p);assert.equal(two.status,200);assert.equal((await two.json()).receipt,receipt.receipt);
    const conflict=await request({...p,qualification:{...p.qualification,classes:'4-8'}});assert.equal(conflict.status,409);
    const bad=await request({...p,email:'real@example.com'});assert.equal(bad.status,400);
    console.log(lang.toUpperCase()+': PASS demo payload → actual HTTP receiver → same receipt on replay → conflict + real address rejected');
 }
 console.log('2/2 HTTP flows PASS (not browser)');
})().catch(err=>{console.error(err);process.exitCode=1});
