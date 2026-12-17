const {chromium}=require('playwright'), assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 try {
 const p=await browser.newPage({viewport:{width:1250,height:840}});
 let network=0;
 p.on('request',r=>{if(/^https?:/.test(r.url()))network++});
 await p.goto(require('node:url').pathToFileURL(process.cwd()+'/docs/demo.html').href);
 const cases=['Source found','Withheld from review','No eligible match','Multiple matches'];
 for(const [i,x] of cases.entries()){
 await p.locator('#cases button').nth(i).click();
 assert.equal(await p.locator('#result b').innerText(),x);
 if(!i)await p.screenshot({path:'docs/preview.png',fullPage:true});
 }
 await p.click('#custom'); await p.fill('#input','<img src=x onerror=alert()>\n?Wait until tomorrow\nI will check on Monday.');
 await p.fill('#quote','Wait until tomorrow');assert.equal(await p.locator('#result b').innerText(),cases[1]);
 await p.fill('#quote','check on Monday');assert.equal(await p.locator('#result b').innerText(),cases[0]);
 assert.equal(await p.locator('img').count(),0);
 await p.setViewportSize({width:375,height:812});
 assert(await p.evaluate(()=>document.documentElement.scrollWidth<=375));
 assert.equal(network,0);console.log('PASS 4 presets, paste, disputed quote, injection text, narrow layout, no network');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
