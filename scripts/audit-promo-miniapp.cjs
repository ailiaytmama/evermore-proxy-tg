'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const http=require('node:http');
const {createHash}=require('node:crypto');
const {chromium}=require('playwright-core');

const files=Object.fromEntries(['index.html','happ.html','happ-v2.html'].map(p=>[p,fs.readFileSync('docs/app/'+p)]));
const uuid='01234567-89ab-4cde-8f01-23456789abcd';
const token=createHash('sha256').update('evermore-happ-v1:'+uuid).digest('hex');
const se='https://83.141.64.134:9443/sub/'+token;
const de='https://147.45.40.57/sub/'+token;
const unified=de+'#Evermore%20VPN?providerid=synthetic-fixture&fallback-url='+encodeURIComponent(se);
const apk='https://github.com/ailiaytmama/evermore-proxy-tg/releases/download/vpn-v99.0.0/fixture.apk';
const support='https://t.me/fixture_support';
const active={n:'Synthetic test',e:Math.floor(Date.now()/1000)+86400*30,
  l:'vmess://'+uuid+'@83.141.64.134:80?type=ws',sub:de,sub_alt:se,sub_unified:unified,
  a:apk,b:'fixture_bot',s:support,p:179,plans:[179,449],checkout:true,
  devices:{sales:true,used:1,ends:[]},ref:{token:'A'.repeat(22),total:2,paid:1}};
const legacy={...active};delete legacy.sub_unified;
// Use fixture constants only in the isolated local server, never in the
// candidate HTML on disk. Deployment defaults remain blank and fail closed.
const unconfiguredHtml=files['index.html'];
const pinMarker="const TRUSTED_DESTINATIONS = Object.freeze({bot:'EvermoreVPN_bot',support:'',apk:''});";
assert(unconfiguredHtml.toString().includes(pinMarker));
files['index.html']=Buffer.from(unconfiguredHtml.toString().replace(pinMarker,
  'const TRUSTED_DESTINATIONS = Object.freeze('+JSON.stringify({bot:'fixture_bot',support:'fixture_support',apk})+');'));
const ua={
  Android:'Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Mobile Safari/537.36',
  iOS:'Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1',
  Windows:'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36',
  Other:'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36'
};
const osPlatform={Android:'android',iOS:'ios',Windows:'tdesktop',Other:'tdesktop'};
const server=http.createServer((req,res)=>{
  const parsed=new URL(req.url,'http://127.0.0.1');
  let p=parsed.pathname;
  if(p==='/app/'||p==='/app')p='/app/index.html';
  const file=parsed.searchParams.has('unconfigured')&&p==='/app/index.html'?unconfiguredHtml:files[p.split('/').pop()];
  if(p.startsWith('/app/')&&file){res.setHeader('content-type','text/html; charset=utf-8');res.end(file)}
  else{res.statusCode=404;res.end('fixture')}
});
let passed=0,failed=0,issues=0,browser,base;
const check=async(name,fn)=>{
  try{await fn();passed++;console.log('PASS '+name)}
  catch(e){failed++;console.log('FAIL '+name+' '+String(e.message).split('\n')[0])}
};
const issue=async(name,fn)=>{
  try{if(await fn()){issues++;console.log('ISSUE '+name)}else console.log('NOT_REPRODUCED '+name)}
  catch(e){console.log('ISSUE_CHECK_FAILED '+name+' '+String(e.message).split('\n')[0])}
};
const fragment=data=>'#d='+Buffer.from(JSON.stringify(data),'utf8').toString('base64url');
const envelope=value=>'v2-'+Buffer.from(value,'ascii').toString('base64url');

async function app(os='Windows',data=active,view=[390,844],dark=false,telegram=true){
  const ctx=await browser.newContext({viewport:{width:view[0],height:view[1]},userAgent:ua[os],
    reducedMotion:'reduce',colorScheme:dark?'dark':'light',permissions:['clipboard-read','clipboard-write']});
  await ctx.route('**/*',route=>{
    const url=route.request().url();
    if(url.startsWith(base))return route.continue();
    if(url.startsWith('https://telegram.org/js/telegram-web-app.js'))
      return route.fulfill({contentType:'application/javascript',body:'/* isolated Telegram SDK fixture */'});
    return route.abort();
  });
  const errors=[];
  await ctx.addInitScript(({platform,dark,telegram})=>{
    window.__actions=[];
    const send=(kind,value)=>window.__actions.push({kind,value});
    window.open=(url)=>{send('browser',url);return null};
    if(telegram)window.Telegram={WebApp:{
      platform,colorScheme:dark?'dark':'light',ready(){},expand(){},close(){send('close','')},
      openLink(url){send('link',url)},openTelegramLink(url){send('telegram',url)},
      setHeaderColor(){},setBackgroundColor(){},HapticFeedback:{impactOccurred(){},notificationOccurred(){}}
    }};
    const click=HTMLAnchorElement.prototype.click;
    HTMLAnchorElement.prototype.click=function(){
      if(this.href.startsWith('happ:')){send('scheme',this.href);return}
      return click.call(this);
    };
  },{platform:osPlatform[os],dark,telegram});
  const page=await ctx.newPage();
  page.on('pageerror',err=>errors.push(err.message));
  await page.goto(base+'/app/'+fragment(data));
  await page.waitForTimeout(70);
  return {ctx,page,errors,close:()=>ctx.close()};
}
async function withApp(os,data,viewport,fn,dark=false,telegram=true){
  const a=await app(os,data,viewport,dark,telegram);
  try{await fn(a.page,a.errors)}finally{await a.close()}
}
const $=(p,id)=>p.locator('#'+id);
const click=(p,id)=>$(p,id).click({timeout:3000});
const nav=(p,name)=>p.locator('nav [data-v="'+name+'"]').click({timeout:3000});
const t=(p,id)=>$(p,id).innerText();
const actions=p=>p.evaluate(()=>window.__actions);
const lastAction=async p=>(await actions(p)).at(-1);
async function copy(p,id,expected){
  await click(p,id);
  await p.waitForTimeout(50);
  assert.equal(await p.evaluate(()=>navigator.clipboard.readText()),expected);
}
async function ready(p){await p.waitForFunction(()=>!document.getElementById('happ-copy').disabled,{},{timeout:3000})}
async function layout(p,id){
  const m=await $(p,id).evaluate(el=>({width:el.clientWidth,scroll:el.scrollWidth}));
  assert(m.scroll<=m.width+1,'horizontal overflow '+m.scroll+' vs '+m.width);
}
async function launch(p,expected){
  await click(p,'import');
  const a=await lastAction(p);
  assert(a.value.startsWith(base+'/app/happ-v2.html#v2-'),'wrong launch page');
  const u=new URL(a.value);
  assert.equal(u.search,'');
  assert.equal(u.hash.slice(1),envelope(expected));
  assert.equal(Buffer.from(u.hash.slice(4),'base64url').toString('ascii'),expected);
}
async function bootKey(os,data,viewport,dark=false){
  await withApp(os,data,viewport,async(p,errors)=>{
    await ready(p);await nav(p,'key');
    assert.equal(await t(p,'primary-label'),data.sub_unified?'Ключ подписки':'Основной ключ');
  },dark);
}
async function setup(p){await ready(p);await nav(p,'setup');await click(p,'s-main')}
async function remote(p,idx,native=false){
  await ready(p);await nav(p,'setup');await click(p,'s-next');
  await p.locator('#options').getByRole('button').nth(idx).click();
  if(idx===0)await click(p,native?'s-next':'s-main');
  await click(p,'s-next');
}
async function main(){
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  base='http://127.0.0.1:'+server.address().port;
  browser=await chromium.launch({executablePath:process.env.CHROME_BIN||'/usr/bin/google-chrome',headless:true,args:['--no-sandbox']});
  for(const [os,v,dark] of [['Android',[360,740],false],['iOS',[390,844],true],['Windows',[1366,768],false],['Other',[320,568],true]]){
    await check('unified profile '+os+' '+v.join('x'),()=>withApp(os,active,v,async(p,errors)=>{
      await ready(p);await nav(p,'key');await layout(p,'v-key');
      assert.equal(await t(p,'primary-label'),'Ключ подписки');
      assert.equal(await $(p,'happ-backup-copy').isVisible(),false);
      assert(await $(p,'happ-recovery').isVisible());
      assert((await t(p,'preview')).includes(token.slice(0,12)+'…'));
      assert(!(await t(p,'preview')).includes(token));
      await copy(p,'happ-copy',unified);await launch(p,unified);
      assert.deepEqual(errors,[]);
    },dark));
  }
  await check('legacy manual fallback on key page',()=>withApp('Android',legacy,[360,740],async(p,errors)=>{
    await ready(p);await nav(p,'key');await layout(p,'v-key');
    assert(await $(p,'happ-backup-copy').isVisible());
    await copy(p,'happ-copy',de);await copy(p,'happ-backup-copy',se);await launch(p,de);
    assert.deepEqual(errors,[]);
  }));
  for(const os of ['Android','iOS','Windows','Other']){
    await check('local HAPP setup '+os,()=>withApp(os,active,[390,844],async(p,errors)=>{
      await setup(p);
      if(os==='Android')await click(p,'s-main');
      await layout(p,'v-setup');
      await click(p,'s-main');
      assert((await lastAction(p)).value.startsWith('https://'));
      if(os==='Windows'){
        await p.locator('#options').getByText('Windows ARM64').click();
        assert.match((await lastAction(p)).value,/setup-Happ\.arm64\.exe$/);
      }
      if(os==='iOS'){
        await p.locator('#options').getByText('App Store · Другие регионы').click();
        assert.match((await lastAction(p)).value,/apps\.apple\.com\/us\//);
      }
      await click(p,'s-next');
      assert.equal(await t(p,'s-main'),'Добавить в HAPP');
      assert.equal(await t(p,'s-third'),'Поддержка');
      assert(await $(p,'options').getByText('Ошибка?',{exact:true}).isVisible());
      await click(p,'s-main');
      assert.equal(new URL((await lastAction(p)).value).hash.slice(1),envelope(unified));
      await click(p,'s-next');
      assert.equal(await t(p,'s-title'),'Готово!');
      assert.deepEqual(errors,[]);
    }));
  }
  await check('native Android local keeps bot nativekey',()=>withApp('Android',active,[360,740],async(p,errors)=>{
    await setup(p);await click(p,'s-next');await click(p,'s-main');
    assert.equal((await lastAction(p)).value,apk);
    await click(p,'s-next');await click(p,'s-main');
    assert((await actions(p)).some(x=>x.value==='https://t.me/fixture_bot?start=nativekey'));
    assert.equal(await $(p,'s-third').isVisible(),false);
    assert.deepEqual(errors,[]);
  }));
  for(const [idx,os] of ['Android','iOS','Windows','Other'].entries()){
    await check('remote '+os+' HAPP unified copy',()=>withApp('Windows',active,[1366,768],async(p,errors)=>{
      await remote(p,idx);
      assert.equal(await t(p,'s-main'),'Скопировать ссылку');
      await copy(p,'s-main',unified);
      assert.equal(await t(p,'s-third'),'Поддержка');
      await $(p,'options').getByText('Ошибка?',{exact:true}).click();assert.equal(await t(p,'s-title'),'Резервная ссылка');
      await copy(p,'s-main',se);
      await click(p,'s-next');assert.equal(await t(p,'s-title'),'Готово!');
      assert.deepEqual(errors,[]);
    }));
    await check('remote '+os+' HAPP legacy backup copy',()=>withApp('Android',legacy,[320,568],async(p,errors)=>{
      await remote(p,idx);await layout(p,'v-setup');
      await copy(p,'s-main',de);await click(p,'s-third');
      assert.equal(await t(p,'s-title'),'Резервная ссылка');
      await copy(p,'s-main',se);await click(p,'s-next');
      assert.equal(await t(p,'s-title'),'Готово!');
      assert.deepEqual(errors,[]);
    }));
  }
  await check('remote Android native key uses bot route',()=>withApp('Windows',active,[1366,768],async(p,errors)=>{
    await remote(p,0,true);await click(p,'s-main');
    assert((await actions(p)).some(x=>x.value==='https://t.me/fixture_bot?start=nativekey'));
    assert.deepEqual(errors,[]);
  }));
  await check('legacy local manual backup and return',()=>withApp('Windows',legacy,[1366,768],async(p,errors)=>{
    await setup(p);await click(p,'s-next');await click(p,'s-third');
    assert.equal(await t(p,'s-title'),'Резервная ссылка');
    await click(p,'s-main');
    assert.equal(new URL((await lastAction(p)).value).hash.slice(1),envelope(se));
    await click(p,'s-next');assert.equal(await t(p,'s-title'),'Добавьте подписку');
    assert.deepEqual(errors,[]);
  }));
  await check('stale HTTP key upgraded to HTTPS + backup',()=>withApp('Android',{...legacy,sub:'http://83.141.64.134:8880/sub/'+token,sub_alt:de},[390,844],async(p,errors)=>{
    await ready(p);await nav(p,'key');await copy(p,'happ-copy',se);await copy(p,'happ-backup-copy',de);
    assert.deepEqual(errors,[]);
  }));
  const withoutSub={...legacy};delete withoutSub.sub;delete withoutSub.sub_alt;
  await check('cached old UUID payload derives same HTTPS token',()=>withApp('Android',withoutSub,[390,844],async(p,errors)=>{
    await ready(p);await nav(p,'key');await copy(p,'happ-copy',se);await copy(p,'happ-backup-copy',de);
    assert.deepEqual(errors,[]);
  }));
  await check('malformed alternate cannot replace primary token',()=>withApp('Windows',{...active,sub_alt:se.slice(0,-64)+'0'.repeat(64)},[1366,768],async(p,errors)=>{
    await ready(p);await nav(p,'key');assert(await $(p,'happ-backup-copy').isDisabled());await copy(p,'happ-copy',de);
    assert.deepEqual(errors,[]);
  }));
  for(const data of [{...active,sub:''},{...active,sub:'https://example.test/sub/'+token},{}]){
    await check('missing/disabled/untrusted primary stays disabled',()=>withApp('Android',data,[390,844],async(p,errors)=>{
      await nav(p,'key');assert(await $(p,'happ-copy').isDisabled());assert(await $(p,'import').isDisabled());assert(await $(p,'happ-backup-copy').isDisabled());
      assert.deepEqual(errors,[]);
    }));
  }
  await check('device dialog and payment review only (no payment)',()=>withApp('Android',active,[360,740],async(p,errors)=>{
    await click(p,'device-open');assert(await $(p,'device-sheet').isVisible());
    assert.match(await t(p,'device-current'),/1 из 3/);
    await $(p,'device-ticks').getByText('4',{exact:true}).click();
    assert.match(await t(p,'device-buy'),/90 ₽/);
    await click(p,'device-close');
    await p.getByText('Продлить подписку',{exact:false}).first().click();
    assert(await $(p,'checkout').isVisible());await click(p,'order-next');
    assert.match(await t(p,'summary'),/179 ₽/);assert.deepEqual(await actions(p),[]);
    assert.deepEqual(errors,[]);
  }));
  await check('referral view copies synthetic personal invitation',()=>withApp('iOS',active,[390,844],async(p,errors)=>{
    await nav(p,'refs');assert.equal(await t(p,'ref-total'),'2');await copy(p,'ref-copy','https://t.me/fixture_bot?start=ref_'+'A'.repeat(22));
    assert.deepEqual(errors,[]);
  }));
  for(const route of ['happ.html','happ-v2.html']){
    for(const [label,hash,expected] of [
      ['v2 unified',envelope(unified),unified],['v2 primary',envelope(de),de],['legacy raw',se,se],
      ['legacy encoded',encodeURIComponent(unified),unified],['bad token',envelope(de+'?bad=1'),''],
      ['untrusted',envelope('https://example.test/sub/'+token),''],['HTTP',envelope('http://83.141.64.134:8880/sub/'+token),''],
      ['invalid base64','v2-!',''],['open redirect fallback',envelope(de+'#Evermore%20VPN?providerid=fixture&fallback-url='+encodeURIComponent('https://evil.test/sub/'+token)),'']
    ]){
      await check(route+' '+label,async()=>{
        const a=await app('Windows',{},[1366,768]);try{
          await a.page.goto(base+'/app/'+route+'#'+hash);
          assert.equal(new URL(a.page.url()).hash,'');
          assert.equal(await $(a.page,'launch').isVisible(),Boolean(expected));
          assert.equal(await $(a.page,'copy').isVisible(),Boolean(expected));
          if(expected){
            assert.equal(await $(a.page,'launch').getAttribute('href'),'happ://add/'+expected);
            assert((await actions(a.page)).some(x=>x.kind==='scheme'&&x.value==='happ://add/'+expected));
            await copy(a.page,'copy',expected);
          }
          assert.deepEqual(a.errors,[]);
        }finally{await a.close()}
      });
    }
  }
  // Security/UX observations: expected checks are deliberately separate from pass count.
  await check('forged fragment support and APK targets ignored',async()=>{
    let a=await app('Android',{...active,a:'https://untrusted.invalid/fake.apk',s:'https://t.me/untrusted_fixture'},[390,844]);
    try{await nav(a.page,'key');await $(a.page,'v-key').getByRole('button',{name:'Поддержка',exact:true}).click();const supp=(await lastAction(a.page)).value;
      await setup(a.page);await click(a.page,'s-next');await click(a.page,'s-main');
      assert.equal(supp,support);assert.equal((await lastAction(a.page)).value,apk);assert.deepEqual(a.errors,[]);
    }finally{await a.close()}
  });
  await check('forged payment bot replaced by verified fixture bot',async()=>{
    let a=await app('Android',{...active,b:'untrusted_fixture_bot'},[390,844]);
    try{await a.page.getByText('Продлить подписку',{exact:false}).first().click();await click(a.page,'order-next');await click(a.page,'order-next');
      assert((await actions(a.page)).some(x=>x.value==='https://t.me/fixture_bot?start=renew1_179'));
      assert(!(await actions(a.page)).some(x=>String(x.value).includes('untrusted_fixture')));assert.deepEqual(a.errors,[]);
    }finally{await a.close()}
  });
  await check('expired cached payload disables import and explains refresh',async()=>{
    let a=await app('Android',{...active,e:Math.floor(Date.now()/1000)-60},[390,844]);
    try{await nav(a.page,'key');assert(await $(a.page,'import').isDisabled());assert(await $(a.page,'happ-copy').isDisabled());assert.match(await t(a.page,'happ-help'),/Подписка закончилась/);assert.deepEqual(a.errors,[])}finally{await a.close()}
  });
  await check('expired while page open blocks copying immediately',async()=>{
    let a=await app('Android',active,[390,844]);try{await ready(a.page);await nav(a.page,'key');await a.page.evaluate(()=>{D.e=Date.now()/1000-1});await click(a.page,'happ-copy');assert(await $(a.page,'import').isDisabled());assert.match(await t(a.page,'happ-help'),/Подписка закончилась/);assert.deepEqual(await actions(a.page),[])}finally{await a.close()}
  });
  await check('valid JSON null normalized to disabled subscription',async()=>{
    let a=await app('Android',null,[390,844]);try{await nav(a.page,'key');assert(await $(a.page,'import').isDisabled());assert.deepEqual(a.errors,[])}finally{await a.close()}
  });
  await check('one unified tile plus manual error recovery on desktop',async()=>{
    let a=await app('Windows',active,[1366,768]);try{await ready(a.page);await nav(a.page,'key');assert(!(await $(a.page,'happ-backup-copy').isVisible()));
      await click(a.page,'happ-recovery');assert.equal(await t(a.page,'s-title'),'Резервная ссылка');await click(a.page,'s-main');
      assert.equal(new URL((await lastAction(a.page)).value).hash.slice(1),envelope(se));await click(a.page,'s-next');assert(await $(a.page,'v-key').isVisible());
      await setup(a.page);await click(a.page,'s-next');assert.equal(await t(a.page,'s-third'),'Поддержка');await $(a.page,'options').getByText('Ошибка?',{exact:true}).click();assert.equal(await t(a.page,'s-title'),'Резервная ссылка');
      assert.deepEqual(a.errors,[]);
    }finally{await a.close()}
  });
  await issue('launcher URL fragment scrubbed but main app bearer fragment remains in browser history',async()=>{
    let a=await app('Windows',active,[1366,768]);try{return Boolean(new URL(a.page.url()).hash)}finally{await a.close()}
  });
  await check('pinned production bot/help route and APK download hidden',async()=>{
    let a=await app('Android',active,[390,844]);try{
      await a.page.goto(base+'/app/?unconfigured=1'+fragment({...active,a:'https://untrusted.invalid/bad.apk',b:'untrusted_fixture_bot',s:'https://t.me/untrusted'}));
      await ready(a.page);
      await nav(a.page,'key');await $(a.page,'v-key').getByRole('button',{name:'Поддержка',exact:true}).click();assert((await actions(a.page)).some(x=>x.value==='https://t.me/EvermoreVPN_bot?start=help'));
      await setup(a.page);await click(a.page,'s-next');
      assert(!(await $(a.page,'s-main').isVisible()));assert.match(await t(a.page,'s-sub'),/временно недоступно/);
      await click(a.page,'s-next');await click(a.page,'s-main');assert((await actions(a.page)).some(x=>x.value==='https://t.me/EvermoreVPN_bot?start=nativekey'));
      await nav(a.page,'home');await a.page.getByText('Продлить подписку',{exact:false}).first().click();await click(a.page,'order-next');await click(a.page,'order-next');
      assert((await actions(a.page)).some(x=>x.value==='https://t.me/EvermoreVPN_bot?start=renew1_179'));
      assert(!(await actions(a.page)).some(x=>String(x.value).includes('untrusted')));
      assert.deepEqual(a.errors,[]);
    }finally{await a.close()}
  });
  await check('APK constant validator refuses untrusted origins, old or arbitrary asset path',async()=>{
    const src=unconfiguredHtml.toString();
    const start=src.indexOf('function pinnedApk('),end=src.indexOf('if (!D ||',start);
    const validate=new Function(src.slice(start,end)+';return pinnedApk')();
    assert.equal(validate(apk),apk);
    for(const bad of ['https://untrusted.invalid/x.apk','https://github.com/other/repo/releases/download/vpn-v99/x.apk',
      'https://github.com/ailiaytmama/evermore-proxy-tg/releases','https://github.com/ailiaytmama/evermore-proxy-tg/releases/download/vpn-v99/x.apk?x=1',
      'https://github.com/ailiaytmama/evermore-proxy-tg/releases/download/old/x.apk','javascript:alert(1)'])
      assert.equal(validate(bad),'');
  });
  await check('legacy native payload never copies raw VMess key',async()=>{
    const old={...legacy};delete old.devices;
    let a=await app('Android',old,[360,740]);try{
      await setup(a.page);await click(a.page,'s-next');await click(a.page,'s-next');await click(a.page,'s-main');
      assert((await actions(a.page)).some(x=>x.value==='https://t.me/fixture_bot?start=nativekey'));
      assert.deepEqual(a.errors,[]);
    }finally{await a.close()}
  });
  await check('navigation icon labels and zoom-friendly viewport',()=>withApp('Android',active,[320,568],async(p,errors)=>{
    const labels=await p.locator('nav button').evaluateAll(nodes=>nodes.map(el=>el.getAttribute('aria-label')));
    assert(labels.length===5&&labels.every(Boolean));
    const viewport=await p.locator('meta[name=viewport]').getAttribute('content');
    assert(!viewport.includes('user-scalable=no')&&!viewport.includes('maximum-scale=1'));assert.deepEqual(errors,[]);
  }));
  const promoData={...active,promo_enabled:true};
  async function checkoutOpen(p){
    await p.getByText('Продлить подписку',{exact:false}).first().click();
    assert(await $(p,'checkout').isVisible());
  }
  await check('promo-enabled mobile order: normalize only, quote from bot before any payment',()=>withApp('Android',promoData,[320,568],async(p,errors)=>{
    await checkoutOpen(p);
    assert(await $(p,'promo-field').isVisible());await layout(p,'checkout');
    assert(await p.getByLabel('Промокод',{exact:false}).isVisible());
    assert.match(await t(p,'promo-note'),/бот проверит/);
    await $(p,'promo-code').fill(' winter-10 ');
    assert.equal(await $(p,'promo-code').getAttribute('aria-invalid'),'false');
    assert.match(await t(p,'promo-note'),/Формат корректный/);
    assert.deepEqual(await actions(p),[]);
    assert.equal(await t(p,'order-next'),'Продолжить');
    await $(p,'promo-code').press('Enter');
    assert.equal(await $(p,'promo-code').inputValue(),'WINTER-10');assert(await $(p,'promo-code').getAttribute('readonly')!==null);
    assert.equal(await t(p,'summary'),'30 дней · 179 ₽ до скидки');
    assert.match(await t(p,'order-note'),/бот проверит|Бот проверит/);
    assert.match(await t(p,'order-note'),/только после подтверждения/);
    assert.equal(await t(p,'order-next'),'Проверить промокод в боте');
    assert.deepEqual(await actions(p),[]);
    await click(p,'order-next');
    assert((await actions(p)).some(x=>x.value==='https://t.me/fixture_bot?start=renew1_179_promo_WINTER-10'));
    assert.deepEqual(errors,[]);
  }));
  await check('promo retained across plan change/back; ordinary route restored when cleared',()=>withApp('iOS',promoData,[390,844],async(p,errors)=>{
    await checkoutOpen(p);await $(p,'promo-code').fill('a_b-9');
    await $(p,'plans').getByRole('button').nth(1).click();
    assert.equal(await $(p,'promo-code').inputValue(),'a_b-9');
    await click(p,'order-next');assert.equal(await t(p,'summary'),'90 дней · 449 ₽ до скидки');
    assert.equal(await $(p,'promo-code').inputValue(),'A_B-9');
    await click(p,'order-back');assert.equal(await $(p,'promo-code').getAttribute('readonly'),null);
    await $(p,'promo-code').fill('');assert.equal(await t(p,'order-next'),'Продолжить · 449 ₽');
    await click(p,'order-next');assert.equal(await t(p,'summary'),'90 дней · 449 ₽');
    await click(p,'order-next');assert((await actions(p)).some(x=>x.value==='https://t.me/fixture_bot?start=renew3_449'));
    assert(!(await actions(p)).some(x=>String(x.value).includes('_promo_')));assert.deepEqual(errors,[]);
  }));
  await check('valid three-month promo link is exact and bounded',()=>withApp('Windows',promoData,[1366,768],async(p,errors)=>{
    await checkoutOpen(p);await $(p,'plans').getByRole('button').nth(1).click();
    const code='A'.repeat(24);await $(p,'promo-code').fill(code);await click(p,'order-next');await click(p,'order-next');
    const a=(await actions(p)).find(x=>String(x.value).includes('_promo_'));
    const u=new URL(a.value);assert.equal(u.origin,'https://t.me');assert.equal(u.pathname,'/fixture_bot');
    assert.equal(u.searchParams.get('start'),'renew3_449_promo_'+code);assert(u.searchParams.get('start').length<=64);
    assert.deepEqual(errors,[]);
  }));
  await check('invalid promo syntax cannot advance or send a link',()=>withApp('Android',promoData,[320,568],async(p,errors)=>{
    await checkoutOpen(p);
    for(const bad of ['_ABC','-ABC','A B','ТЕСТ','A?B','A&start=BAD','A#B','A'.repeat(25),'ß','😀']){
      await $(p,'promo-code').fill(bad);
      assert(await $(p,'order-next').isDisabled());assert.equal(await $(p,'promo-code').getAttribute('aria-invalid'),'true');
      assert.match(await t(p,'promo-note'),/1 до 24/);assert.deepEqual(await actions(p),[]);
    }
    await $(p,'promo-code').fill('OK');assert(!(await $(p,'order-next').isDisabled()));assert.deepEqual(errors,[]);
  }));
  await check('review-time DOM manipulation cannot bypass promo validation',()=>withApp('Android',promoData,[390,844],async(p,errors)=>{
    await checkoutOpen(p);await $(p,'promo-code').fill('OK');await click(p,'order-next');
    await p.evaluate(()=>{document.getElementById('promo-code').value='X?bad'});
    await click(p,'order-next');assert.deepEqual(await actions(p),[]);assert(await $(p,'checkout').isVisible());
    assert.deepEqual(errors,[]);
  }));
  await check('promo input not retained in URL or local storage and reset on cancel',()=>withApp('Android',promoData,[360,740],async(p,errors)=>{
    await checkoutOpen(p);await $(p,'promo-code').fill('NOTSTORED42');
    assert(!p.url().includes('NOTSTORED42'));assert(!(await p.evaluate(()=>JSON.stringify(localStorage))).includes('NOTSTORED42'));
    await click(p,'checkout-close');await checkoutOpen(p);assert.equal(await $(p,'promo-code').inputValue(),'');
    assert.deepEqual(await actions(p),[]);assert.deepEqual(errors,[]);
  }));
  for(const [name,data] of [
    ['old bot no promo flag',active],['promo disabled',{...promoData,promo_enabled:false}],
    ['payments disabled',{...promoData,checkout:false}],['forever',{...promoData,e:4102444800}],
    ['invalid advertised price',{...promoData,plans:[-1,449]}],
    ['legacy tariff payload',(()=>{const d={...promoData};delete d.plans;return d})()]
  ]){
    await check('promo field hidden: '+name,()=>withApp('Windows',data,[1366,768],async(p,errors)=>{
      await checkoutOpen(p);assert(!(await $(p,'promo-field').isVisible()));
      assert.deepEqual(await actions(p),[]);assert.deepEqual(errors,[]);
    }));
  }
  await check('valid-but-stale advertised price forwarded for authoritative bot revalidation',()=>withApp('Windows',{...promoData,plans:[123,449]},[1366,768],async(p,errors)=>{
    await checkoutOpen(p);await $(p,'promo-code').fill('STALE');await click(p,'order-next');
    assert.equal(await t(p,'summary'),'30 дней · 123 ₽ до скидки');assert.match(await t(p,'order-note'),/итоговую стоимость/);
    await click(p,'order-next');assert((await actions(p)).some(x=>x.value==='https://t.me/fixture_bot?start=renew1_123_promo_STALE'));
    assert.deepEqual(errors,[]);
  }));
  await check('forged bot/amount/discount data never controls destination or local promo total',async()=>{
    let a=await app('Android',promoData,[390,844]);try{
      await a.page.goto(base+'/app/?unconfigured=1'+fragment({...promoData,b:'untrusted_fixture_bot',discount:179,promo_amount:1,promo_percent:100}));
      await checkoutOpen(a.page);await $(a.page,'promo-code').fill('TEST');await click(a.page,'order-next');
      assert.equal(await t(a.page,'summary'),'30 дней · 179 ₽ до скидки');
      await click(a.page,'order-next');
      const outbound=(await actions(a.page)).filter(x=>x.kind!=='close');
      assert(outbound.some(x=>x.value==='https://t.me/EvermoreVPN_bot?start=renew1_179_promo_TEST'));
      assert(!outbound.some(x=>x.value.includes('untrusted')));
      assert.deepEqual(a.errors,[]);
    }finally{await a.close()}
  });
  console.log('AUDIT_BROWSER_RESULTS passed='+passed+' failed='+failed+' observations='+issues);
  if(failed)process.exitCode=1;
}
main().catch(e=>{console.error(e);process.exitCode=1}).finally(async()=>{if(browser)await browser.close();server.close()});
