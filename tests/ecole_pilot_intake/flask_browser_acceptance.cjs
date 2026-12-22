const puppeteer=require('puppeteer');
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const path=require('node:path');
const root='http://127.0.0.1:8765';
(async()=>{
 const browser=await puppeteer.launch({executablePath:process.env.CHROMIUM_PATH,headless:true,args:['--disable-background-networking','--disable-sync','--no-first-run','--disable-component-update','--disable-default-apps','--no-default-browser-check']});
 let passed=0;
 try{
  for(const lang of ['fr','bg']){
   const context=await browser.createBrowserContext();
   const page=await context.newPage();
   const external=[];
   await page.setRequestInterception(true);
   page.on('request',req=>{
      if(!req.url().startsWith(root+'/')&&!req.url().startsWith('blob:')){external.push(req.url());void req.abort()}
      else void req.continue()
   });
   await page.setViewport(lang==='bg'?{width:390,height:844}:{width:1280,height:900});
   await page.goto(root+'/');
   await page.click('#'+lang);
   await page.click('#start');
   await page.select('#class','1');
   await page.click('#publish');
   await page.click('#parent');
   await page.click('#open');
   await page.click('#summary');
   for(let i=0;i<5;i++)await page.select('#answer'+i,i===0?'3':'0');
   assert.equal(await page.$eval('#prepareRequest',e=>e.disabled),true);
   await page.click('#consent');
   await page.click('#prepareRequest');
   const dir=path.join(process.env.TEST_FIXTURE_DIR,lang);
   await fs.mkdir(dir);
   const cdp=await page.createCDPSession();
   await cdp.send('Page.setDownloadBehavior',{behavior:'allow',downloadPath:dir});
   await page.click('#exportRequest');
   let fixture;
   const until=Date.now()+10000;
   while(Date.now()<until){
      const files=await fs.readdir(dir);
      const file=files.find(f=>f.endsWith('.json'));
      if(file){fixture=JSON.parse(await fs.readFile(path.join(dir,file),'utf8'));break}
      await new Promise(r=>setTimeout(r,100));
   }
   assert(fixture,'JSON download missing');
   assert.equal(fixture.email,'school@example.invalid');
   assert.equal(fixture.crm_preview.data_source,'collection://00000000-0000-0000-0000-000000000000');
   assert.equal(fixture.proposal.indicative_price_eur,0);
   const responsePromise=()=>page.waitForResponse(r=>r.request().method()==='POST'&&r.url().endsWith('/pilot-test'));
   const firstWait=responsePromise();await page.click('#sendTest');
   const first=await firstWait;assert.equal(first.status(),201);
   const receipt=await first.json();
   await page.waitForFunction(()=>document.querySelector('#receipt').textContent.includes('RECEIVED'));
   const secondWait=responsePromise();await page.click('#sendTest');
   const second=await secondWait;assert.equal(second.status(),200);
   assert.equal((await second.json()).receipt,receipt.receipt);
   await page.waitForFunction(()=>document.querySelector('#receipt').textContent.includes('REPLAY'));
   const negative=await page.evaluate(async p=>{
      const token=(await (await fetch('/api/ecole/pilot-test/csrf')).json()).csrf;
      return (await fetch('/api/ecole/pilot-test',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':token},body:JSON.stringify({...p,email:'real@example.com'})})).status
   },fixture);
   assert.equal(negative,400);
   const csrf=await page.evaluate(async p=>(await fetch('/api/ecole/pilot-test',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(p)})).status,fixture);
   assert.equal(csrf,403);
   assert.deepEqual(external,[]);
   console.log(lang.toUpperCase()+': PASS actual browser, JSON download, Flask receipt, replay, invalid contact and missing CSRF blocked; page external requests 0');
   passed++;
   await context.close();
  }
 }finally{await browser.close()}
 console.log(passed+'/2 browser flows PASS');
})().catch(err=>{console.error(err);process.exitCode=1});
