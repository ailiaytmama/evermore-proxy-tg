'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {webcrypto}=require('node:crypto');
const app=fs.readFileSync('docs/app/index.html','utf8');
const start=app.indexOf('const validPrice='),end=app.indexOf("$('order-back').onclick=",start);
assert(start>=0&&end>start,'missing checkout helpers');
const code=app.slice(start,end);
function element(){
  return {hidden:false,value:'',textContent:'',disabled:false,children:[],
    style:{},listeners:{},classList:{toggle(){}},setAttribute(){},addEventListener(k,fn){this.listeners[k]=fn},
    replaceChildren(...children){this.children=children;},
    set innerHTML(value){this.html=value;this.children=[element(),element(),element()]},
    get innerHTML(){return this.html||''},
    get firstChild(){return this.children[0]},get lastChild(){return this.children.at(-1)}};
}
function fixture(responses,initData='signed.fixture'){
  const dom=new Map(),requests=[],opened=[],D={plans:[179,449],e:0};
  const $=id=>{if(!dom.has(id))dom.set(id,element());return dom.get(id)};
  const document={createElement:()=>element()};
  const tg={initData,openLink:url=>opened.push(url)};
  const fetch=async(url,args)=>{
    const payload=JSON.parse(args.body);requests.push({url,args,payload});
    assert.equal(url,'https://83.141.64.134:9443/checkout/v1');
    assert.equal(args.credentials,'omit');assert.equal(args.redirect,'error');
    return {json:async()=>responses.shift()};
  };
  const helper=new Function('D','$','document','tg','fetch','crypto','deviceText','deviceLimit','haptic','checkout','toast','render','liveDeviceLimit',code+';return {pay,normalizePromo,paymentURL}')(
    D,$,document,tg,fetch,webcrypto,n=>n+' устройства',()=>3,()=>{}, {showModal(){}},()=>{},()=>{},null);
  return {...helper,$,requests,opened,D};
}
const url='https://yoomoney.ru/checkout/payments/v2/contract?orderId=fixture';
const catalog={status:'catalog',plans:[19,49],ready:true,promo:true,expires:0,devices:true,device_limit:3,device_price:9,device_used:0};
(async()=>{
  const f=fixture([catalog,{status:'payment',amount:19,url}]);
  for(const [raw,valid,value] of [['',true,''],['  summer-10 ',true,'SUMMER-10'],['a_b-99',true,'A_B-99'],['_ABC',false,''],['АВC',false,''],['ß',false,''],['A B',false,''],['A'.repeat(25),false,'']])
    assert.deepEqual(f.normalizePromo(raw),{valid,code:value});
  for(const bad of ['http://yoomoney.ru/checkout/x','https://yoomoney.ru.evil.invalid/checkout/x','https://yoomoney.ru@evil.invalid/checkout/x','https://yoomoney.ru/other'])
    assert.equal(f.paymentURL(bad),'');
  await f.pay();
  assert.equal(f.requests.length,1);assert.equal(f.requests[0].payload.action,'catalog');
  assert.equal(f.$('plans').children[0].firstChild.textContent,'1 неделя');
  assert.equal(f.$('plans').children[0].lastChild.textContent,'19 ₽');
  assert.equal(f.$('plans').children[1].lastChild.textContent,'49 ₽');
  assert.match(f.$('plans').children[1].children[1].innerHTML,/<s>79 ₽<\/s>/);
  await f.$('order-next').onclick();
  const req=f.requests[1].payload;
  assert.equal(req.action,'create');assert.equal(req.plan,'w');assert.equal(req.expected,19);assert.match(req.nonce,/^[a-f0-9]{32}$/);
  assert.equal(req.initData,'signed.fixture');assert.equal(f.opened[0],url);
  assert.equal(f.$('order-next').textContent,'Открыть оплату');
  await f.$('order-next').onclick();assert.equal(f.requests.length,2);assert.equal(f.opened.length,2);
  const p=fixture([catalog,{status:'quote',quote:'a'.repeat(32),days:30,base:49,amount:39},{status:'payment',amount:39,url}]);
  await p.pay();p.$('plans').children[1].onclick();p.$('promo-code').value='ABC';
  // Simulate the input event with the actual listener; fixture captures it below.
  p.$('promo-code').value='ABC';p.$('promo-code').listeners.input();
  await p.$('order-next').onclick();
  assert.equal(p.requests[1].payload.action,'quote');assert.equal(p.requests[1].payload.code,'ABC');
  assert.equal(p.opened.length,0);assert.equal(p.$('order-next').textContent,'Оплатить 39 ₽');
  await p.$('order-next').onclick();assert.equal(p.requests[2].payload.action,'confirm');assert.equal(p.opened[0],url);
  const free=fixture([catalog,{status:'quote',quote:'w'+'a'.repeat(32),days:7,base:19,amount:0},{status:'free',expires:1800000000}]);
  await free.pay();free.$('promo-code').value='FREE';free.$('promo-code').listeners.input();
  await free.$('order-next').onclick();assert.equal(free.$('order-next').textContent,'Активировать бесплатно');
  await free.$('order-next').onclick();assert.equal(free.opened.length,0);assert.equal(free.D.e,1800000000);
  const unauth=fixture([], '');await unauth.pay();assert.equal(unauth.requests.length,0);assert.equal(unauth.$('order-next').disabled,true);
  const bad=fixture([catalog,{status:'payment',amount:19,url:'https://evil.invalid/checkout'}]);await bad.pay();await bad.$('order-next').onclick();assert.equal(bad.opened.length,0);
  assert(!code.includes('botAction('));assert(!code.includes('openTelegramLink'));
  assert(app.includes("webCheckout('device',{target,expected,nonce:deviceNonce})"));
  assert(app.includes('deviceAddonPrice()'));
  console.log('PASS authenticated direct checkout UI: stale payload, 19/49, reference, promo quote/confirm/free, provider URL allowlist, retry without new invoice, no chat redirect');
})().catch(err=>{console.error(err);process.exit(1)});
