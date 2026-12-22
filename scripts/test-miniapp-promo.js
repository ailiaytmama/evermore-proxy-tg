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
