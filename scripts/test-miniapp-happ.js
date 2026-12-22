'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {webcrypto,createHash}=require('node:crypto');
const vm=require('node:vm');

const app=fs.readFileSync('docs/app/index.html','utf8');
const launcher=fs.readFileSync('docs/app/happ.html','utf8');
const start=app.indexOf('const HAPP_ORIGINS');
const end=app.indexOf("let subscription = '', alternateSubscription");
assert(start>=0&&end>start,'subscription helpers');
const helpers=new Function('crypto',app.slice(start,end)+'\nreturn {subscriptionParts,getSubscription,getAlternateSubscription}')(webcrypto);

async function main(){
  const uuid='01234567-89ab-4cde-8f01-23456789abcd';
  const l='vmess://'+uuid+'@83.141.64.134:80?type=ws';
  const token=createHash('sha256').update('evermore-happ-v1:'+uuid).digest('hex');
  const se='https://83.141.64.134:9443/sub/'+token;
  const de='https://147.45.40.57/sub/'+token;
  const http='http://83.141.64.134:8880/sub/'+token;
  const cases=[
    [{l,sub:de,sub_alt:se},de,se],
    [{l,sub:se},se,de],
    [{l,sub:de},de,se],
    [{l,sub:http},se,de],
    [{l},se,de],
    [{l,sub:de,sub_alt:se.slice(0,-64)+'0'.repeat(64)},de,''],
    [{l,sub:de,sub_alt:http},de,''],
    [{l,sub:''},'',''],
    [{l,sub:'https://example.org/sub/'+token},'',''],
    [{l,sub:'https://147.45.40.57.example.org/sub/'+token},'',''],
    [{l,sub:de+'?track=1'},'',''],
    [{l:'vmess://'+uuid+'@192.0.2.1:80',sub:de},'','']
  ];
  for(const [data,primary,backup] of cases){
    const value=await helpers.getSubscription(data);
    assert.equal(value,primary);
    assert.equal(helpers.getAlternateSubscription(data,value),backup);
  }

  const script=launcher.slice(launcher.indexOf('<script>')+8,launcher.indexOf('</script>'));
  for(const [url,allowed] of [[de,true],[se,true],[http,false],
    ['https://example.org/sub/'+token,false],[de+'?x=1',false],[de.slice(0,-1),false]]){
    const launch={hidden:true,clicked:false,click(){this.clicked=true}};
    const nodes={launch,copy:{hidden:true},info:{}};
    const windowState={location:{hash:'#'+url,pathname:'/app/happ.html'},history:{replaceState(){}},
      document:{querySelector:id=>nodes[id.slice(1)]}};
    vm.runInNewContext(script,windowState);
    assert.equal(launch.clicked,allowed);
    if(allowed)assert.equal(launch.href,'happ://add/'+url);
  }
  assert(!app.includes('Произошла ошибка?'));
  assert(!app.includes('backup-preview'));
  const elements=Object.fromEntries(['v-setup','options','restart','s-title','s-sub','s-icon','s-arc','s-main','s-next','s-third','s-secondary'].map(id=>[id,{style:{},replaceChildren(...children){this.children=children}}]));
  const stages=app.slice(app.indexOf('function screenStep('),app.indexOf('function confetti('));
  const backup=app.slice(app.indexOf('function showBackup('),app.indexOf("document.querySelectorAll('.contact')"));
  const events=[];
  const context={...helpers,subscription:de,alternateSubscription:se,readySubscription:Promise.resolve(de),
    HAPP_ORIGINS:['https://83.141.64.134:9443','https://147.45.40.57'],
    $:id=>elements[id],document:{querySelectorAll:()=>[],createElement:()=>({style:{}})},
    ICON:{key:'key',dl:'dl',ok:'ok'},go:v=>events.push(v),support:()=>events.push('support'),
    addHapp:()=>events.push('primary'),addBackupHapp:()=>events.push('backup'),copyAndroidKey:()=>events.push('native'),
    copySubscription:()=>events.push('copy'),confetti:()=>{},toast:()=>{},stores:{Android:['Google Play','https://example.org']},openExternal:()=>{}};
  vm.createContext(context);
  vm.runInContext(stages+'\n'+backup,context);
  context.install('Android',false,false);
  assert.equal(elements.options.children.length,0);
  assert.equal(elements['s-third'].style.display,'none');
  elements['s-next'].onclick();
  assert.equal(elements['s-main'].textContent,'Добавить в HAPP');
  assert.equal(elements['s-next'].textContent,'Готово');
  assert.equal(elements['s-third'].textContent,'Ошибка?');
  assert.equal(elements['s-third'].className,'btn danger');
  assert.equal(elements.options.children.length,0);
  elements['s-third'].onclick();
  assert.equal(elements['s-title'].textContent,'Резервная ссылка');
  assert.match(elements['s-sub'].textContent,/Швецию/);
  assert.deepEqual(events,['setup']); // no import until explicit button press
  elements['s-main'].onclick();
  elements['s-third'].onclick();
  assert.deepEqual(events,['setup','backup','support']);
  elements['s-next'].onclick();
  assert.equal(elements['s-next'].textContent,'Готово');
  elements['s-main'].onclick();
  assert.equal(events.at(-1),'primary');
  context.alternateSubscription=de;
  context.showBackup();
  assert.match(elements['s-sub'].textContent,/Германию/);
  context.connect(true);
  assert.equal(elements['s-third'].style.display,'none');
  context.alternateSubscription='';
  await context.showBackup();
  assert.equal(elements['s-title'].textContent,'Ссылка недоступна');
  assert.equal(elements['s-main'].textContent,'Поддержка');
  assert.equal(elements['s-third'].style.display,'none');
  assert(app.includes("page.hash=url;"));
  console.log('PASS primary/backup HTTPS links: shared token, cached fragments, disabled and invalid links, launcher');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
