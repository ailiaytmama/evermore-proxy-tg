// Minimal DOM harness for offline button flows. Run with Node 20+.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const html=fs.readFileSync(__dirname+'/../../docs/app/spin.html','utf8');
const source=html.split('<script>')[1].split('</script>')[0];
const elements={};
const gradient={addColorStop(){}};
const context=new Proxy({}, {get:()=>()=>gradient});
function element(id){
 const el={style:{},setAttribute(){},getContext:()=>context,querySelectorAll:()=>[],
  append(b){elements[b.id]=b},validity:{valid:true},get valueAsNumber(){return Number(this.value)},
  showModal(){this.open=true},close(){this.open=false}};
 if(id)elements[id]=el;
 return el;
}
for(const m of html.matchAll(/id="([a-z]+)"/g))element(m[1]);
const storage=new Map();
const scope={document:{getElementById:id=>elements[id],createElement:()=>element(),querySelectorAll:()=>[]},
 location:{origin:'null'},window:{addEventListener(){}},navigator:{},
 localStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)},
 crypto:require('node:crypto').webcrypto};
vm.runInNewContext(source,scope);
const click=id=>elements[id].onclick();
(async()=>{
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal(elements.balance.textContent,'0 ₽');
 click('month');
 assert.equal(elements.amount.value,49);
 await click('accept');
 assert.equal(elements.balance.textContent,'49 ₽');
 click('month');
 assert.equal(elements.accept.textContent,'Купить за 49 ₽');
 await click('accept');
 assert.equal(elements.balance.textContent,'0 ₽');
 click('fund');elements.amount.value=29;
 await click('accept');click('week');await click('accept');
 assert.equal(elements.balance.textContent,'10 ₽');
 click('risk');assert.match(elements.note.textContent,/60%/);
 click('roll');assert.match(elements.content.innerHTML,/60%/);
 await click('accept');assert.equal(elements.balance.textContent,'5 ₽');
 click('normal');click('roll');await click('accept');
 assert.equal(elements.balance.textContent,'0 ₽');
 const s=JSON.parse([...storage.values()][0]);
 assert.equal(s.history.length,6);
 assert.ok(s.expiry>=Math.floor(Date.now()/1000)+38*86400-2);
 console.log('PASS offline plan purchase, top-up, both spins, expiry and history');
})().catch(err=>{console.error(err);process.exitCode=1});
