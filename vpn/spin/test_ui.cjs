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
 const el={replaceChildren(){},style:{setProperty(k,v){this[k]=v}},classList:{
  add(k){this[k]=true},remove(k){this[k]=false},toggle(k,v){this[k]=v}
 },setAttribute(){},getContext:()=>context,querySelectorAll:()=>[],
  append(b){elements[b.id]=b},validity:{valid:true},get valueAsNumber(){return Number(this.value)},
  showModal(){this.open=true},close(){this.open=false}};
 if(id)elements[id]=el;
 return el;
}
for(const m of html.matchAll(/id="([a-z]+)"/g))element(m[1]);
const storage=new Map();
const scope={document:{getElementById:id=>elements[id],createElement:()=>element(),querySelectorAll:()=>[]},
 location:{origin:'null'},window:{addEventListener(){},scrollTo(){}},navigator:{},
 localStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)},
 crypto:require('node:crypto').webcrypto};
vm.runInNewContext(source,scope);
const click=id=>elements[id].onclick();
(async()=>{
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal(elements.balance.textContent,'0 ₽');
 click('account');
 assert.equal(elements.screen.classList.checkout,true);
 click('month');
 assert.equal(elements.amount.value,49);
 await click('accept');
 assert.equal(elements.balance.textContent,'49 ₽');
 assert.equal(elements.accept.textContent,'Оплатить с баланса · 49 ₽');
 await click('accept');
 assert.equal(elements.balance.textContent,'0 ₽');
 click('fund');elements.amount.value=29;
 await click('accept');click('week');await click('accept');
 assert.equal(elements.balance.textContent,'10 ₽');
 click('back');
 assert.equal(elements.screen.classList.checkout,false);
 click('risk');assert.match(elements.note.textContent,/60%/);
 // One press starts a spin. A second press before completion is ignored.
 const spin=click('roll');
 assert.equal(elements.sheet.open,false);
 assert.equal(elements.stage.classList.lit,true);
 assert.equal(elements.roll.disabled,true);
 click('roll');
 await spin;
 assert.equal(elements.sheet.open,false);
 assert.equal(elements.balance.textContent,'5 ₽');
 assert.match(elements.status.textContent,/−5 ₽/);
 click('normal');await click('roll');
 assert.equal(elements.balance.textContent,'0 ₽');
 const s=JSON.parse([...storage.values()][0]);
 assert.equal(s.history.length,6);
 assert.ok(s.expiry>=Math.floor(Date.now()/1000)+38*86400-2);
 click('roll');
 assert.equal(elements.amount.value,10);
 assert.equal(elements.balance.textContent,'0 ₽');
 click('close');
 // Check every winner and both sides of each sector boundary.
 for(const [mode,expected] of [['normal',[1,3,5,7,14,30]],['risk',[0,1,7,14,30]]]){
   click(mode);
   const prizes=Array.from(vm.runInContext('layout.map(pair=>pair[0])',scope));
   assert.deepEqual([...prizes].sort((a,b)=>a-b),expected);
   const step=180/prizes.length;
   for(const [i,d] of prizes.entries()){
     await scope.spinTo(d);
     const angle=parseFloat(elements.wheel.style.transform.slice(7));
     assert.equal(angle,90-(i+.5)*step);
     assert.equal(elements.stage.style['--light'],vm.runInContext('lights['+d+']',scope));
     assert.equal(parseFloat(elements.stage.style['--start']),-step/2);
     for(const turns of [-360,0,180,1080]){
       const border=90-i*step+turns;
       assert.equal(scope.position(border-.01),d);
       assert.equal(scope.position(border+.01),prizes[(i+prizes.length-1)%prizes.length]);
     }
   }
 }
 // Exercise actual animation frames and delayed response handling.
 let clock=0,canceled=false;
 scope.performance={now:()=>clock};
 scope.matchMedia=()=>({matches:false});
 scope.requestAnimationFrame=cb=>{const token={};setImmediate(()=>{if(!token.canceled)cb(clock+=16)});return token};
 scope.cancelAnimationFrame=token=>{token.canceled=true;canceled=true};
 const stop=scope.startSpin();
 await new Promise(resolve=>setImmediate(resolve));
 stop();assert.ok(canceled);
 await scope.spinTo(14);
 assert.equal(elements.stage.style['--light'],vm.runInContext('lights[14]',scope));
 assert.ok(clock>=4800&&clock<=6650);
 for(const d of [7,14,30])assert.match(scope.resultText(d),/Поздравляем/);
 for(const d of [1,3])assert.match(scope.resultText(d),/В следующий раз повезёт/);
 assert.doesNotMatch(scope.resultText(5),/Поздравляем/);
 assert.match(scope.resultText(0),/0 дней/);
 let pieces=0;
 scope.window.matchMedia=()=>({matches:false});
 scope.document.createElement=()=>({style:{},animate(frames){
   assert.match(frames[2].transform,/110vh/); pieces++;return {};
 }});
 scope.celebrate();assert.equal(pieces,88);
 scope.window.matchMedia=()=>({matches:true});
 scope.celebrate();assert.equal(pieces,88);
 console.log('PASS wallet checkout, immediate spin, double tap, result, sector colors, animation');
})().catch(err=>{console.error(err);process.exitCode=1});
