'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const app=fs.readFileSync('docs/app/index.html','utf8');
const start=app.indexOf('const validPrice='),end=app.indexOf('const rates=',start);
assert(start>=0&&end>start,'missing promo helper functions');
const {normalizePromo,promoRenewAction}=new Function(app.slice(start,end)+';return {normalizePromo,promoRenewAction}')();
const cases=[
  ['',true,''],['  ',true,''],['  summer-10 ',true,'SUMMER-10'],
  ['a_b-99',true,'A_B-99'],['0',true,'0'],['A'.repeat(24),true,'A'.repeat(24)],
  ['_ABC',false,''],['-ABC',false,''],['A B',false,''],['A'.repeat(25),false,''],
  ['A?B',false,''],['A&B',false,''],['A#B',false,''],['A%20B',false,''],
  ['АВC',false,''],['ß',false,''],['A\nB',false,''],['😀',false,''],[null,false,'']
];
for(const [raw,valid,code] of cases)assert.deepEqual(normalizePromo(raw),{valid,code});
assert.equal(promoRenewAction(1,179,'SUMMER-10'),'renew1_179_promo_SUMMER-10');
assert.equal(promoRenewAction(3,449,'A_B-99'),'renew3_449_promo_A_B-99');
const longest=promoRenewAction(3,999999999,'A'.repeat(24));
assert(longest.length<=64&&/^[A-Za-z0-9_-]+$/.test(longest));
for(const [months,price,code] of [[2,179,'A'],[1,0,'A'],[1,-1,'A'],[1,'179','A'],[1,179,'a'],[1,179,'A?B'],[1,179,'_A'],[1,179,'A'.repeat(25)],[1,1e9,'A'],[1,179,'']])
  assert.equal(promoRenewAction(months,price,code),'');
assert(app.includes("D.promo_enabled===true"));
assert(app.includes("Цена")||app.includes("цена"));
assert(app.includes("до скидки"));
assert(app.includes("Счёт будет создан только после подтверждения."));
console.log('PASS promo format '+cases.length+' cases, 3 valid payloads, 10 rejected payloads, server quote disclosure');

assert.equal(promoRenewAction('w',19,'SUMMER-10'),'reneww_19_promo_SUMMER-10');
assert.equal(promoRenewAction(1,49,'SUMMER-10'),'renew1_49_promo_SUMMER-10');
const betaCode=app.slice(app.indexOf('const rates='),app.indexOf("$('order-back').onclick="));
function fixture(data) {
  function element() {
    return {hidden:false,value:'',textContent:'',disabled:false,children:[],
      style:{},classList:{toggle(){}},setAttribute(){},addEventListener(){},
      replaceChildren(...children){this.children=children;},
      set innerHTML(value){this.html=value;this.children=[element(),element(),element()]},
      get innerHTML(){return this.html||''},
      get firstChild(){return this.children[0]},get lastChild(){return this.children.at(-1)}};
  }
  const dom=new Map(), actions=[];
  const $=id=>{if(!dom.has(id))dom.set(id,element());return dom.get(id)};
  const document={createElement:()=>element()};
  new Function('D','$','document','validPrice','normalizePromo','promoRenewAction','deviceText','deviceLimit','haptic','checkout','botAction','toast',betaCode+';showOrder(false);')(
    data,$,document,n=>Number.isSafeInteger(n)&&n>0,normalizePromo,promoRenewAction,n=>n+' устройства',()=>3,()=>{}, {close(){}},a=>actions.push(a),()=>{});
  return {$,actions};
}
const beta=fixture({tariff_version:2,plans:[19,49],b:'fixture',checkout:true,promo_enabled:true});
const week=beta.$('plans').children[0],month=beta.$('plans').children[1];
assert.equal(week.firstChild.textContent,'1 неделя');
assert.equal(week.lastChild.textContent,'19 ₽');
assert.equal(month.firstChild.textContent,'1 месяц');assert.equal(month.lastChild.textContent,'49 ₽');
assert.match(month.children[1].innerHTML,/<s>79 ₽<\/s>/);
beta.$('order-next').onclick();assert.match(beta.$('summary').textContent,/7 дней · 19 ₽/);
beta.$('order-next').onclick();assert.deepEqual(beta.actions,['reneww_19']);
month.onclick();beta.$('promo-code').value='ABC';beta.$('order-next').onclick();
assert.match(beta.$('summary').textContent,/30 дней · 49 ₽/);
beta.$('order-next').onclick();assert.equal(beta.actions.at(-1),'renew1_49_promo_ABC');
const old=fixture({plans:[179,449],b:'fixture',checkout:true});
assert.equal(old.$('order-next').textContent,'Выбрать тариф в боте');
console.log('PASS beta week/month checkout labels, durations, links, reference 79, old payload compatibility');

const addOnSource=app.slice(app.indexOf("function deviceAddonPrice()"),app.indexOf("function deviceLimit()"));
assert.equal(new Function('D',addOnSource+';return deviceAddonPrice()')({devices:{price:9}}),9);
assert.equal(new Function('D',addOnSource+';return deviceAddonPrice()')({devices:{}}),90);
assert(app.includes("delta*deviceAddonPrice()"));
assert(app.includes("Повтор категории — 9 ₽ за 30 дней"));
console.log('PASS device add-on 9 RUB and old payload compatibility');
