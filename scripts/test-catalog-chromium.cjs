const {chromium}=require('playwright-core');
const fs=require('node:fs'),assert=require('node:assert/strict');
const html=fs.readFileSync('docs/app/index.html','utf8');
const origin='https://miniapp.test',endpoint='https://83.141.64.134:9443/checkout/v1';
const exp=Math.floor(Date.now()/1000)+86400*30;
const catalog={status:'catalog',plans:[19,49],ready:true,promo:true,expires:exp,devices:true,device_limit:3,device_price:9,device_used:1};
const delay=ms=>new Promise(r=>setTimeout(r,ms));
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_BIN||'/usr/bin/google-chrome',headless:true,args:['--no-sandbox','--disable-background-networking']});
 for(const mode of ['normal','no-abort','slow','http401','no-session','close-during-catalog']){
  const ctx=await browser.newContext({viewport:{width:380,height:690},isMobile:true,hasTouch:true,reducedMotion:'reduce'}),p=await ctx.newPage(),errs=[],calls=[];
  p.setDefaultTimeout(5000);
  p.on('pageerror',e=>errs.push(e.message));
  await p.addInitScript(mode=>{if(mode==='no-abort')window.AbortController=undefined;const real=window.setTimeout.bind(window);window.setTimeout=(fn,n,...a)=>real(fn,n===12000?500:n===28000?800:n,...a);},mode);
  await ctx.route('**/*',async r=>{
   const url=r.request().url();
   if(url===origin+'/')return r.fulfill({status:200,contentType:'text/html; charset=utf-8',body:html});
   if(url==='https://telegram.org/js/telegram-web-app.js')return r.fulfill({contentType:'application/javascript',body:'window.Telegram={WebApp:{ready(){},expand(){},colorScheme:"dark",platform:"tdesktop",initData:'+JSON.stringify(mode==='no-session'?'':'synthetic-fixture')+',initDataUnsafe:{user:{first_name:"Fixture"}},setHeaderColor(){},setBackgroundColor(){},HapticFeedback:{impactOccurred(){},notificationOccurred(){}},openLink(){throw Error("unexpected payment")},openTelegramLink(){throw Error("unexpected redirect")}}}'});
   if(url===endpoint){const headers={'Access-Control-Allow-Origin':origin,'Access-Control-Allow-Methods':'POST, OPTIONS','Access-Control-Allow-Headers':'Content-Type'};
    if(r.request().method()==='OPTIONS')return r.fulfill({status:204,headers});
    const b=r.request().postDataJSON();calls.push(b.action);assert.equal(b.action,'catalog');assert.equal(b.initData,'synthetic-fixture');
    if(mode==='slow'||mode==='close-during-catalog')await delay(1000);
    try{return await r.fulfill({status:mode==='http401'?401:200,headers,json:mode==='http401'?{status:'error',message:'Сессия истекла'}:catalog})}catch(e){if(mode!=='slow'&&mode!=='close-during-catalog')throw e;}
   }
   return r.abort('blockedbyclient');
  });
  await p.goto(origin+'/#d='+Buffer.from(JSON.stringify({e:0,p:19,n:'Fixture'})).toString('base64url'));
  await p.waitForFunction(()=>document.querySelector('#refresh-status').textContent!=='Обновляем статус…');
  if(['normal','no-abort'].includes(mode))assert.match(await p.locator('#state').innerText(),/активна/);
  await p.locator('button[onclick="pay()"]').click();
  if(mode==='close-during-catalog'){await p.locator('#checkout-close').click();assert(!await p.locator('#checkout').isVisible())}
  else{
   await p.waitForFunction(()=>document.querySelector('#order-next').textContent!=='Подождите…');
   if(['normal','no-abort'].includes(mode)){assert.equal(await p.locator('#order-next').innerText(),'Оплатить 19 ₽');assert.match(await p.locator('#plans').innerText(),/49 ₽/)}
   else{assert.equal(await p.locator('#order-next').innerText(),'Повторить загрузку тарифов');assert(!await p.locator('#order-next').isDisabled());assert.doesNotMatch(await p.locator('#order-note').innerText(),/Проверяем актуальные тарифы/)}
  }
  assert.deepEqual(errs,[]);assert(calls.every(x=>x==='catalog'));if(mode==='no-session')assert.equal(calls.length,0);
  console.log('PASS',mode);await ctx.close()
 }
 await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});
