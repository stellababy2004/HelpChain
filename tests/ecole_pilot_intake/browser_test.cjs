// Test only: requires existing Playwright + Chromium, no install or external services.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',headless:true,args:['--disable-dev-shm-usage']});
 let passed=0;
 try{
  for(const lang of ['fr','bg']){
   const context=await browser.newContext({acceptDownloads:true});
   const page=await context.newPage();
   const external=[];
   await page.route('**/*',route=>{
      if(!route.request().url().startsWith('http://127.0.0.1:8765/')&&!route.request().url().startsWith('blob:')){external.push(route.request().url());return route.abort()}
      return route.continue()
   });
   await page.goto('http://127.0.0.1:8765/');
   await page.locator('#'+lang).click();
   await page.locator('#start').click();
   await page.locator('#class').selectOption('1');
   await page.locator('#publish').click();
   await page.locator('#parent').click();
   await page.locator('#open').click();
   await page.locator('#summary').click();
   for(let i=0;i<5;i++)await page.locator('#answer'+i).selectOption(i===0?'3':'0');
   assert.equal(await page.locator('#prepareRequest').isDisabled(),true);
   await page.locator('#consent').check();
   await page.locator('#prepareRequest').click();
   const downloadPromise=page.waitForEvent('download');
   await page.locator('#exportRequest').click();
   const download=await downloadPromise;
   const fixture=JSON.parse(await fs.readFile(await download.path(),'utf8'));
   assert.equal(fixture.email,'school@example.invalid');
   assert.equal(fixture.crm_preview.data_source,'collection://00000000-0000-0000-0000-000000000000');
   assert.equal(fixture.proposal.indicative_price_eur,0);
   const one=page.waitForResponse(r=>r.request().method()==='POST'&&r.url().endsWith('/pilot-test'));
   await page.locator('#sendTest').click();
   const first=await one;assert.equal(first.status(),201);
   const receipt=await first.json();
   await page.waitForFunction(()=>document.querySelector('#receipt').textContent.includes('RECEIVED'));
   const two=page.waitForResponse(r=>r.request().method()==='POST'&&r.url().endsWith('/pilot-test'));
   await page.locator('#sendTest').click();
   const second=await two;assert.equal(second.status(),200);
   assert.equal((await second.json()).receipt,receipt.receipt);
   await page.waitForFunction(()=>document.querySelector('#receipt').textContent.includes('REPLAY'));
   const reject=await page.evaluate(async p=>{
      const token=(await (await fetch('/api/ecole/pilot-test/csrf')).json()).csrf;
      return (await fetch('/api/ecole/pilot-test',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':token},body:JSON.stringify({...p,email:'real@example.com'})})).status
   },fixture);
   assert.equal(reject,400);
   assert.deepEqual(external,[]);
   console.log(lang.toUpperCase()+': PASS actual browser → downloaded JSON → HTTP receipt → replay → reject real address; zero external requests');
   passed++;
   await context.close();
  }
 }finally{await browser.close()}
 console.log(passed+'/2 browser flows PASS');
})().catch(err=>{console.error(err);process.exitCode=1});
