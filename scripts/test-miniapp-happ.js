'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {webcrypto,createHash}=require('node:crypto');
const vm=require('node:vm');

const app=fs.readFileSync('docs/app/index.html','utf8');
const launcher=fs.readFileSync('docs/app/happ.html','utf8');
const launcherV2=fs.readFileSync('docs/app/happ-v2.html','utf8');
assert.equal(launcherV2,launcher); // old and cache-busted entry points have equal validation
const envelope=value=>'v2-'+Buffer.from(value,'ascii').toString('base64url');
const start=app.indexOf('const HAPP_ORIGINS');
const end=app.indexOf("let subscription = '', alternateSubscription");
assert(start>=0&&end>start,'subscription helpers');
const helpers=new Function('crypto',app.slice(start,end)+'\nreturn {subscriptionParts,getSubscription,getAlternateSubscription,unifiedSubscriptionParts,getUnifiedSubscription,validHappLink,subscriptionExpired,EXPIRED_SUBSCRIPTION,INACTIVE_SUBSCRIPTION}')(webcrypto);

async function main(){
  const uuid='01234567-89ab-4cde-8f01-23456789abcd';
  const l='vmess://'+uuid+'@83.141.64.134:80?type=ws';
  const token=createHash('sha256').update('evermore-happ-v1:'+uuid).digest('hex');
  const se='https://83.141.64.134:9443/sub/'+token;
  const de='https://147.45.40.57/sub/'+token;
  const http='http://83.141.64.134:8880/sub/'+token;
  const combined=de+'#Evermore%20VPN?providerid=fixture-provider&fallback-url='+encodeURIComponent(se);
  const badCombined=de+'#Evermore%20VPN?providerid=fixture-provider&fallback-url='+encodeURIComponent('https://example.org/sub/'+token);
  const wrongToken=de+'#Evermore%20VPN?providerid=fixture-provider&fallback-url='+encodeURIComponent(se.slice(0,-64)+'0'.repeat(64));
  assert.deepEqual(helpers.unifiedSubscriptionParts(combined),{main:de,backup:se,provider:'fixture-provider'});
  assert.equal(helpers.getUnifiedSubscription({sub_unified:combined},de,se),combined);
  assert.equal(helpers.getUnifiedSubscription({sub_unified:combined},se,de),'');
  assert.equal(helpers.getUnifiedSubscription({sub_unified:badCombined},de,se),'');
  assert.equal(helpers.getUnifiedSubscription({sub_unified:wrongToken},de,se),'');
  const wrapper=new URL('https://example.org/app/happ.html');wrapper.hash=combined;
  assert.equal(wrapper.hash.slice(1),combined);
  const cases=[
    [{l,sub:de,sub_alt:se},de,se],
    [{l,sub:se},se,de],
    [{l,sub:de},de,se],
    [{l,sub:http},se,de],
    [{l},se,de],
    [{l,sub:de,sub_alt:se.slice(0,-64)+'0'.repeat(64)},de,''],
    [{l,sub:de,sub_alt:http},de,''],
    [{l,sub:''},'',''],
    [{l,sub:de,sub_alt:se,e:0},'',''],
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
  for(const [fragment,expected] of [[de,de],[se,se],[combined,combined],
    [envelope(combined),combined],[envelope(de),de],[encodeURIComponent(combined),combined],
    [badCombined,''],[wrongToken,''],[http,''],[envelope(badCombined),''],[envelope(wrongToken),''],
    [envelope('https://example.org/sub/'+token),''],['v2-!',''],['v2-a',''],['',''],
    ['https://example.org/sub/'+token,''],[de+'?x=1',''],[de.slice(0,-1),'']]){
    const launch={hidden:true,clicked:false,click(){this.clicked=true}};
    const nodes={launch,copy:{hidden:true},info:{}};
    const replaced=[];
    const windowState={atob,btoa,location:{hash:'#'+fragment,pathname:'/app/happ-v2.html'},history:{replaceState(...x){replaced.push(x)}},
      document:{querySelector:id=>nodes[id.slice(1)]}};
    vm.runInNewContext(script,windowState);
    assert.equal(launch.clicked,Boolean(expected));
    assert.equal(launch.hidden,!expected);
    assert.equal(nodes.copy.hidden,!expected);
    assert.equal(replaced[0][2],'/app/happ-v2.html');
    if(expected)assert.equal(launch.href,'happ://add/'+expected);
  }
  assert(!app.includes('Произошла ошибка?'));
  assert(!app.includes('id="happ-error"'));
  assert.match(app,/class="subscription-copy" id="happ-copy"/);
  assert.match(app,/class="subscription-copy" id="happ-backup-copy"/);
  assert.match(app,/\.subscription-copy span\{[^}]*text-overflow:ellipsis/);
  assert.match(app,/\.subscription-copy svg\{[^}]*flex:none/);
  function node(){return {style:{},children:[],replaceChildren(...children){this.children=children},append(...children){this.children.push(...children)},setAttribute(){},querySelector(){return {cloneNode:()=>node()}}}}
  const elements=Object.fromEntries(['v-setup','options','restart','s-title','s-sub','s-icon','s-arc','s-main','s-next','s-third','s-secondary','happ-copy','happ-backup-copy','preview','backup-preview','import','happ-help','primary-label','backup-label','subscription-intro','happ-recovery'].map(id=>[id,node()]));
  const stages=app.slice(app.indexOf('function screenStep('),app.indexOf('function confetti('));
  const backup=app.slice(app.indexOf('function showBackup('),app.indexOf("document.querySelectorAll('.contact')"));
  const copyBackup=app.slice(app.indexOf('function copyBackupSubscription('),app.indexOf('function copyAndroidKey('));
  const profile=app.slice(app.indexOf('function shortSubscriptionPreview('),app.indexOf('const readySubscription ='));
  const events=[],copied=[];
  const context={...helpers,subscription:de,alternateSubscription:se,unifiedSubscription:'',readySubscription:Promise.resolve(de),
    HAPP_ORIGINS:['https://83.141.64.134:9443','https://147.45.40.57'],
    $:id=>elements[id],document:{querySelectorAll:()=>[],createElement:node},
    ICON:{key:'key',dl:'dl',ok:'ok'},go:v=>events.push(v),support:()=>events.push('support'),
    addHapp:()=>events.push('primary'),addBackupHapp:()=>events.push('backup'),copyAndroidKey:()=>events.push('native'),
    copySubscription:()=>events.push('copy'),confetti:()=>{},toast:()=>{},D:{a:'https://example.org/app.apk',devices:1},
    stores:Object.fromEntries(['Android','iOS','Windows','Другие'].map(os=>[os,[os,'https://example.org']])),
    writeValue:(value,message)=>copied.push({value,message}),openExternal:()=>{}};
  vm.createContext(context);
  vm.runInContext(stages+'\n'+backup+'\n'+copyBackup+'\n'+profile,context);
  context.renderSubscriptionLinks(de,se);
  assert.equal(elements.preview.textContent,'https://147.45.40.57/sub/'+token.slice(0,12)+'…');
  assert.equal(elements['backup-preview'].textContent,'https://83.141.64.134:9443/sub/'+token.slice(0,12)+'…');
  assert.equal(elements['happ-copy'].disabled,false);
  assert.equal(elements['happ-backup-copy'].disabled,false);
  context.copyBackupSubscription();
  assert.equal(copied.pop().value,se); // full URL copied, only preview shortened
  context.renderSubscriptionLinks(de,'');
  assert.equal(elements['happ-backup-copy'].disabled,true);
  context.renderSubscriptionLinks('','');
  assert.equal(elements['happ-copy'].disabled,true);
  assert.equal(elements['import'].disabled,true);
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
  context.alternateSubscription=se;
  // Follow the real other-device wizard: Android HAPP, iOS, Windows, other OS.
  for(const [index,os] of ['Android','iOS','Windows','Другие'].entries()){
    context.otherDevice();
    elements.options.children[index].onclick();
    if(os==='Android') elements['s-main'].onclick();
    elements['s-next'].onclick();
    assert.equal(elements['s-main'].textContent,'Скопировать ссылку');
    assert.equal(elements['s-third'].textContent,'Ошибка?');
    assert.equal(elements['s-third'].className,'btn danger');
    const before=events.length, count=copied.length;
    elements['s-third'].onclick();
    assert.equal(elements['s-title'].textContent,'Резервная ссылка');
    assert.match(elements['s-sub'].textContent,/своё устройство/);
    assert.equal(copied.length,count);
    assert.deepEqual(events.slice(before),['setup']);
    elements['s-main'].onclick();
    assert.equal(copied.at(-1).value,se);
    assert.equal(copied.length,count+1);
    elements['s-third'].onclick();
    assert.equal(events.at(-1),'support');
    assert.equal(elements['s-main'].textContent,'Скопировать резервный ключ');
    assert.equal(elements['s-next'].textContent,'Готово');
    elements['s-next'].onclick();
    assert.equal(elements['s-title'].textContent,'Готово!');
    assert.equal(elements['s-next'].textContent,'Поддержка');
  }
  context.otherDevice();
  elements.options.children[0].onclick();
  elements['s-next'].onclick(); // Evermore native Android
  elements['s-next'].onclick();
  assert.equal(elements['s-main'].textContent,'Получить ключ в боте');
  elements['s-third'].onclick();
  assert.match(elements['s-sub'].textContent,/только в HAPP/);
  elements['s-main'].onclick();
  assert.equal(copied.at(-1).value,se);
  assert.equal(elements['s-next'].textContent,'Готово');
  elements['s-next'].onclick();
  assert.equal(elements['s-title'].textContent,'Готово!');
  context.unifiedSubscription=combined;
  context.renderSubscriptionLinks(de,se,combined);
  assert.equal(elements['happ-backup-copy'].hidden,true);
  assert.equal(elements['happ-recovery'].hidden,false);
  assert.equal(elements['backup-label'].hidden,true);
  assert.equal(elements['primary-label'].textContent,'Ключ подписки');
  context.connect(false);
  assert.equal(elements['s-third'].textContent,'Поддержка');
  assert.equal(elements['s-third'].className,'btn ghost');
  assert.equal(elements.options.children[0].textContent,'Ошибка?');
  assert.equal(elements.options.children[0].className,'inline');
  for(const [index,os] of ['Android','iOS','Windows','Другие'].entries()){
    context.otherDevice();
    elements.options.children[index].onclick();
    if(os==='Android') elements['s-main'].onclick();
    elements['s-next'].onclick();
    assert.equal(elements['s-third'].textContent,'Поддержка');
    assert.equal(elements['s-third'].className,'btn ghost');
    assert.equal(elements.options.children[0].textContent,'Ошибка?');
  }
  const copyMain=app.slice(app.indexOf('function copySubscription('),app.indexOf('function copyBackupSubscription('));
  const openFns=app.slice(app.indexOf('function openHappSubscription('),app.indexOf('const stores='));
  context.URL=URL;context.btoa=btoa;context.location={href:'https://example.org/app/'};
  const launches=[];context.openExternal=url=>launches.push(url);
  vm.runInContext(copyMain+'\n'+openFns,context);
  context.copySubscription();
  assert.equal(copied.at(-1).value,combined);
  context.addHapp();
  const launched=new URL(launches.at(-1));
  assert.equal(launched.pathname,'/app/happ-v2.html');
  assert.equal(launched.hash.slice(1),envelope(combined));
  assert.match(launched.hash,/^#v2-[A-Za-z0-9_-]+$/);
  assert.equal(launched.search,'');
  // A second URL parse as used by desktop external launch must not alter the envelope.
  assert.equal(new URL(launched.href).hash,launched.hash);
  context.renderSubscriptionLinks(de,se,badCombined);
  assert.equal(elements['happ-backup-copy'].hidden,false);
  context.unifiedSubscription='';
  context.alternateSubscription='';
  await context.showBackup();
  assert.equal(elements['s-title'].textContent,'Ссылка недоступна');
  assert.equal(elements['s-main'].textContent,'Поддержка');
  assert.equal(elements['s-third'].style.display,'none');
  assert(app.includes("page.hash='v2-'"));
  console.log('PASS primary/backup HTTPS links: shared token, cached fragments, disabled and invalid links, launcher');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
