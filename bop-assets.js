// Shared by the loader, Cup saves, diagnostic exports and analysis UI.
const COMBAT_REV='11.0.0';
/* Arena dialogs and accessible option picker. */
(()=>{'use strict';let active=null;const theme=document.createElement('link');
theme.rel='stylesheet';theme.href='bop-ui/glacier/arena.css';document.head.append(theme);
for(const file of ['cinema','podium','live']){
 const script=document.createElement('script');
 script.async=false;
 script.src='bop-ui/glacier/'+file+'.js';
 document.head.append(script);
}
const make=(tag,text,cls)=>{let e=document.createElement(tag);if(text){e.textContent=text;}if(cls){e.className=cls;}return e;};let root;
function close(value){if(!active){return;}const a=active;active=null;root.hidden=true;root.replaceChildren();a.restore?.focus?.();a.resolve(value);}
function show(title,message,options,selected,okLabel,decorate){if(active){return Promise.resolve(null);}return new Promise(resolve=>{if(!root){root=make('div');root.id='bop-dialog';root.hidden=true;document.body.append(root);root.addEventListener('click',e=>{if(e.target===root){close(null);}});}const restore=document.activeElement;active={resolve,restore};const c=make('section',null,'bop-dialog-card');c.setAttribute('role','dialog');c.setAttribute('aria-modal','true');c.setAttribute('aria-labelledby','bop-dialog-title');const h=make('h2',title);h.id='bop-dialog-title';c.append(make('small','BATTLE OF POWER / ARENA'),h);if(message){c.append(make('p',message));}if(options){
 const list=make('div',null,decorate?'universe-list':'option-list');
 if(/(^| )arena$/i.test(title))list.classList.add('arena-gallery');
 c.append(list);
 if(list.classList.contains('arena-gallery'))window.BOPLive?.filterArenas(list);
 for(const o of options){const b=make('button',o.label,'bop-option');b.type='button';b.disabled=o.disabled;b.setAttribute('aria-selected',String(o.value===selected));b.onclick=()=>close(o.value);decorate?.(b,o.value);
 if(list.classList.contains('arena-gallery')){
  window.BOPLive?.thumbnail(b,o.label);
  window.BOPMaps?.decorate(b,o.label);
 }
 list.append(b);}}const actions=make('div',null,'bop-dialog-actions');const no=make('button','Cancel');no.type='button';no.dataset.dialogCancel='1';no.onclick=()=>close(null);actions.append(no);if(!options){const yes=make('button',okLabel||'Confirm','primary');yes.type='button';yes.dataset.dialogConfirm='1';yes.onclick=()=>close(true);actions.append(yes);}c.append(actions);root.replaceChildren(c);root.hidden=false;(c.querySelector('[aria-selected=true]')||no).focus();});}
window.BOPConfirm=(message,title='Confirm action',okLabel='Confirm')=>show(title,message,null,null,okLabel).then(v=>v===true);
window.BOPOptionPicker=(s,label,decorate)=>{
 if(s.classList.contains('bop-option-model')||s.multiple)return;
 s.classList.add('bop-option-model');
 const b=make('button',null,'bop-option-trigger');
 b.type='button';
 const title=label||s.getAttribute('aria-label')||'Choose option';
 b.setAttribute('aria-label',title);b.setAttribute('aria-haspopup','dialog');
 const sync=()=>{
  const text=s.selectedOptions[0]?.textContent||'Choose option';
  b.replaceChildren(make('span',text));
  b.setAttribute('aria-description',text);b.disabled=s.disabled;
  decorate?.(b,s.value);
 };
 s.after(b);s.bopSyncOption=sync;s.addEventListener('change',sync);
 b.onclick=async()=>{
  const options=Array.from(s.options,o=>({value:o.value,label:o.textContent,disabled:o.disabled}));
  const v=await show(title,'',options,s.value,null,decorate);
  if(v===null)return;
  if(v&&v!=='0'&&/(^| )arena$/i.test(title)&&window.BOPMaps?.enabled){
   const label=options.find(o=>o.value===v)?.label;
   if(!await BOPMaps.choose(label)){
    if(b.isConnected)b.click();
    return;
   }
  }
  if(v!==s.value){s.value=v;s.dispatchEvent(new Event('change',{bubbles:true}));}
 };
 sync();queueMicrotask(sync);
 new MutationObserver(sync).observe(s,{attributes:true,childList:true,subtree:true});
};
window.BOPModalOpen=()=>!!active;
document.addEventListener('keydown',e=>{if(!active){return;}if(e.key==='Escape'){e.preventDefault();e.stopImmediatePropagation();close(null);}else if(e.key==='Tab'){const items=[...root.querySelectorAll('button:not(:disabled)')],i=items.indexOf(document.activeElement);if(items.length&&(i<0||(!e.shiftKey&&i===items.length-1)||(e.shiftKey&&i===0))){e.preventDefault();items[e.shiftKey?items.length-1:0].focus();}}else {e.stopImmediatePropagation();}},true);
})();
/* Battle of Power 2.2: shared launcher/game asset store and diagnostics. */
(()=>{'use strict';
const base=new URL('./',document.currentScript.src), cacheName='battle-of-power-assets-v1:'+base.pathname;
const active=new Map(), downloads=new Map(), persisted=new Set(), errors=[], samples=[];
const warm=new Map();let warmBytes=0,warmTimer;const warmLimit=32*1024*1024;
function discardWarm(u){const b=warm.get(u);if(b){warmBytes-=b.byteLength;warm.delete(u);}}
function rememberWarm(u,b){if(b.byteLength>warmLimit){return;}discardWarm(u);while(warmBytes+b.byteLength>warmLimit&&warm.size){discardWarm(warm.keys().next().value);}warm.set(u,b);warmBytes+=b.byteLength;clearTimeout(warmTimer);warmTimer=setTimeout(()=>{warm.clear();warmBytes=0;},20000);}
function takeWarm(u){const b=warm.get(u);discardWarm(u);return b;}

const counters={network:0,disk:0,requests:0,hits:0,decoded:0,decodeMs:0,failures:0,warm:0};
let manifestPromise,cachePromise,worker,workerId=0,workerJobs=new Map(),cacheWarning='',lastError='',started=false,frameStats={},wasmMemory=null;
const mib=n=>(n/1048576).toFixed(1)+' MiB', el=(t,s)=>{const e=document.createElement(t);if(s){e.textContent=s;}return e;};
const url=e=>new URL('asset-blobs/'+e.sha+'.bin',base).href;
// Preserve same-origin content keys so pre-migration offline assets stay reusable.
const assetHost='https://battle-of-power-assets.rhaanking.workers.dev';
let remoteBlobs=new Map();
const motionName=/^[a-z0-9_-]+-motion-[0-9]+-([a-f0-9]{16})\.webp$/;
function configureMotion(map,pages,valid){
 for(const [file,page] of Object.entries(pages||{})){
  const match=motionName.exec(file);
  if(!match||!valid(page?.sha)||!page.sha.startsWith(match[1])||
     !Number.isSafeInteger(page.bytes)||page.bytes<=0||page.bytes>16*1024*1024||
     (map.has(page.sha)&&map.get(page.sha).bytes!==page.bytes))throw new Error('Invalid motion sheet '+file);
  map.set(page.sha,{bytes:page.bytes,parts:[page]});
 }
}
function configureRemote(m){
 const map=new Map(),r=m.remoteAssets;if(r===undefined){remoteBlobs=map;return;}
 if(r.schema!==1||r.base!==assetHost||!r.blobs||typeof r.blobs!=='object'||Array.isArray(r.blobs))throw new Error('Invalid remote asset manifest');
 const valid=h=>typeof h==='string'&&/^[a-f0-9]{64}$/.test(h);
 const sizes=new Map(m.entries.filter(e=>!e.ranges).map(e=>[e.sha,e.bytes]));
 for(const [h,e] of Object.entries(r.blobs)){
  if(!valid(h)||!e||!Number.isSafeInteger(e.bytes)||e.bytes<=0||sizes.get(h)!==e.bytes||!Array.isArray(e.parts)||!e.parts.length)throw new Error('Invalid remote asset '+h);
  let total=0;for(const p of e.parts){if(!valid(p.sha)||!Number.isSafeInteger(p.bytes)||p.bytes<=0||p.bytes>16*1024*1024){throw new Error('Invalid remote asset chunk');}total+=p.bytes;}
  if(total!==e.bytes){throw new Error('Remote chunk sizes do not match');}map.set(h,e);
 }
 configureMotion(map,r.motion,valid);
 remoteBlobs=map;
}
function remoteFor(u){const name=new URL(u).pathname.split('/').pop();return remoteBlobs.get(name?.replace(/\.bin$/,''));}
// Loopback CI keeps the established local corruption/retry smoke tests unchanged.
const localAssetTest=['127.0.0.1','localhost','[::1]'].includes(base.hostname);
async function transferRemote(e,path,attempt,completed,controller){
 const all=e.parts.length===1?null:completed.buffer;let off=0;
 for(const part of e.parts){
  if(all&&completed.offset>off){off+=part.bytes;continue;}
  const timer=setTimeout(()=>controller.abort(),20000);
  try{counters.requests++;const res=await fetch(assetHost+'/assets/'+part.sha+'.bin',{mode:'cors',credentials:'omit',signal:controller.signal,cache:attempt?'reload':'default'});clearTimeout(timer);const b=await body(res,part.bytes,path,'network',controller,off,e.bytes);if(!all){return b;}await checkDigest(b,part.sha);all.set(b,off);off+=b.length;completed.offset=off;update(path,'Downloading character resources',off,e.bytes,'network');}
  finally{clearTimeout(timer);}
 }return all;
}

function report(path,e){lastError=path+': '+String(e?.message||e);errors.push(lastError);if(errors.length>30){errors.shift();}counters.failures++;console.warn('[BOP]',lastError);}
function cache(){cachePromise??=(async()=>{try{return await caches.open(cacheName);}catch(e){cacheWarning='Storage unavailable: '+e.message;return null;}})();return cachePromise;}
function update(path,text,loaded=0,total=0,source='network'){const old=active.get(path),now=performance.now();active.set(path,{since:old?.since||now,progressAt:!old||loaded>old.loaded?now:old.progressAt,text,loaded,total,source});}
function done(path){active.delete(path);}
function phase(path,text){const a=active.get(path);update(path,text,a?.loaded||0,a?.total||0,a?.source||'local');}
function manifest(){manifestPromise??=(async()=>{const r=await fetch(new URL('bop-manifest.json',base),{cache:'no-cache'});if(!r.ok){throw new Error('Asset index HTTP '+r.status);}const m=await r.json();if(window.BOPVersion&&m.buildId!==BOPVersion.installed.id){throw new Error('Game build mismatch. Use Refresh version.');}if(m.version!==2||!Array.isArray(m.entries)||!m.engine||!Array.isArray(m.groups)){throw new Error('Wrong game release. Reload the launcher.');}const seen=new Set();for(const e of m.entries){if(!/^[a-f0-9]{64}$/.test(e.sha)||typeof e.path!=='string'||e.path.startsWith('/')||e.path.includes('\\')||e.path.split('/').includes('..')||seen.has(e.path.toLowerCase())||!Number.isSafeInteger(e.bytes)||e.bytes<0||!Number.isSafeInteger(e.raw)||e.raw<0||![0,8].includes(e.method)){throw new Error('Invalid entry '+e.path);}seen.add(e.path.toLowerCase());}validateRanges(m);configureRemote(m);return m;})().catch(e=>{manifestPromise=null;throw e;});return manifestPromise;}
// IDB is a fallback for browsers that reject Cache Storage writes. Do not mirror successful writes.
let dbPromise;function database(){dbPromise??=new Promise(resolve=>{try{const r=indexedDB.open('bop-persistent:'+base.pathname,1);r.onupgradeneeded=()=>{const db=r.result;if(!db.objectStoreNames.contains('files')){db.createObjectStore('files');}if(!db.objectStoreNames.contains('modules')){db.createObjectStore('modules');}};r.onsuccess=()=>resolve(r.result);r.onerror=r.onblocked=()=>resolve(null);}catch{resolve(null);}});return dbPromise;}
async function dbOp(store,mode,fn){const db=await database();if(!db){return null;}return new Promise(resolve=>{let result=null;try{const t=db.transaction(store,mode),r=fn(t.objectStore(store));if(r){r.onsuccess=()=>result=r.result??true;}t.oncomplete=()=>resolve(result);t.onerror=t.onabort=()=>resolve(null);}catch{resolve(null);}});}
const idbGet=(k)=>dbOp('files','readonly',s=>s.get(k)),idbPut=(k,v)=>dbOp('files','readwrite',s=>s.put(v,k)),idbDelete=(k)=>dbOp('files','readwrite',s=>s.delete(k));
async function evict(e){const u=url(e);persisted.delete(u);discardWarm(u);bypassCore.add(e.sha);const c=await cache();if(c){await c.delete(u).catch(()=>{});}await idbDelete(u);}
// Two concurrent large transfers across all calls, not one per character.
let running=0,background=0;const queue=[];
function slot(fn,priority=1,key=''){return new Promise((resolve,reject)=>{const q={fn,resolve,reject,priority,key};queue.push(q);pump();});}
function promote(key){const q=queue.find(x=>x.key===key);if(q){q.priority=1;pump();}}
function pump(){while(running<3&&queue.length){let i=queue.findIndex(x=>x.priority);if(i<0){if(background>=1||running>0){break;}i=0;}const q=queue.splice(i,1)[0],bg=!q.priority;running++;if(bg){background++;}void Promise.resolve().then(q.fn).then(q.resolve,q.reject).finally(()=>{running--;if(bg){background--;}pump();});}}
async function body(response,size,path,source,controller,baseOffset=0,total=size){if(!response.ok){throw new Error('HTTP '+response.status+' — '+(response.url||path));}const result=new Uint8Array(size);let off=0,timer,lastProgress=0;const reset=()=>{if(controller){clearTimeout(timer);timer=setTimeout(()=>controller.abort(),45000);}};try{if(!response.body){reset();const b=new Uint8Array(await response.arrayBuffer());if(b.length!==size){throw new Error('Incorrect length');}result.set(b);off=b.length;}else{const reader=response.body.getReader();try{for(;;){reset();const {done:end,value}=await reader.read();if(end){break;}if(off+value.length>size){throw new Error('Asset too large');}result.set(value,off);off+=value.length;const now=performance.now();if(off===size||now-lastProgress>=100){update(path,source==='disk'?'Reading saved asset':'Downloading',baseOffset+off,total,source);lastProgress=now;}}}catch(e){try{await reader.cancel();}catch{}throw e;}}if(off!==size){throw new Error('Incomplete asset '+off+'/'+size);}return result;}finally{clearTimeout(timer);counters[source]+=off;}}
async function stored(u,size,path,expected=null){
 if(expected&&!globalThis.crypto?.subtle)throw new Error('Secure asset verification unavailable');
 const c=await cache();
 if(c){
  try{
   const hit=await c.match(u);
   if(hit){
    update(path,'Reading saved asset',0,size,'disk');
    const bytes=await body(hit,size,path,'disk');
    await checkDigest(bytes,expected);
    counters.hits++;persisted.add(u);return bytes;
   }
  }catch{
   // Leave the independent database fallback intact.
   await c.delete(u).catch(()=>{});cacheWarning='Invalid cached entry removed';
  }
 }
 const blob=await idbGet(u);
 if(blob instanceof Blob){
  try{
   if(blob.size!==size)throw new Error('Incorrect length');
   const bytes=new Uint8Array(await blob.arrayBuffer());
   await checkDigest(bytes,expected);
   counters.disk+=bytes.length;counters.hits++;persisted.add(u);return bytes;
  }catch{await idbDelete(u);cacheWarning='Invalid database entry removed';}
 }
 persisted.delete(u);discardWarm(u);return null;
}
async function save(u,bytes,mime){const c=await cache();if(c){try{await c.put(u,new Response(bytes,{headers:{'Content-Type':mime}}));persisted.add(u);return true;}catch(e){cacheWarning='Cache Storage write rejected ('+e.message+'). Trying device database.';}}
 const ok=await idbPut(u,new Blob([bytes],{type:mime}));if(ok!==null){persisted.add(u);return true;}cacheWarning='Device could not save this asset; future visits may need it again.';return false;}
async function checkDigest(bytes,expected){if(!expected){return;} if(!globalThis.crypto?.subtle){throw new Error('Secure asset verification unavailable');}const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');if(hash!==expected){throw new Error('Asset SHA-256 mismatch');}}
async function removeSaved(u){persisted.delete(u);discardWarm(u);const c=await cache();if(c){await c.delete(u).catch(()=>{});}await idbDelete(u);}
async function download(u,size,path,mime='application/octet-stream',existing=true,expected=null,{signal,requireSave=false}={}){
 const remote=remoteFor(u);if(remote){if(remote.bytes!==size){throw new Error('Remote asset size mismatch');}expected=new URL(u).pathname.split('/').pop().replace(/\.bin$/,'');}
 if(existing){const b=await stored(u,size,path,expected);if(b)return b;}
 if(size===0){return new Uint8Array();}let last;const completed=remote&&!localAssetTest&&remote.parts.length>1?{buffer:new Uint8Array(size),offset:0}:null;
 for(let attempt=0;attempt<3;attempt++){
  signal?.throwIfAborted();
  const controller=new AbortController(),abort=()=>controller.abort(),timer=setTimeout(abort,20000);
  signal?.addEventListener('abort',abort,{once:true});
  try{update(path,attempt?'Retrying connection':'Loading resources',completed?.offset||0,size);
   let bytes;if(remote&&!localAssetTest){clearTimeout(timer);bytes=await transferRemote(remote,path,attempt,completed,controller);}else{counters.requests++;const res=await fetch(u,{signal:controller.signal,cache:attempt?'reload':'default'});clearTimeout(timer);bytes=await body(res,size,path,'network',controller);}try{await checkDigest(bytes,expected);}catch(err){if(completed){completed.offset=0;}throw err;}
   signal?.throwIfAborted();
   phase(path,'Saving resources');
   const saved=await storageWait(save(u,bytes,mime),signal);
   if(requireSave&&!saved)throw new DOMException('Device storage write failed verification','StorageError');
   return bytes;
  }catch(e){
   if(controller.signal.aborted&&signal&&!signal.aborted)throw new Error('Connection timed out');
   if(signal&&(signal.aborted||['StorageError','TimeoutError'].includes(e.name)))throw e;
   last=e;
  }finally{clearTimeout(timer);signal?.removeEventListener('abort',abort);}
 }
 throw last;
}
// Motion pages are optional. Keep verified bytes playable if persistence is
// unavailable. Loopback builds restore the original WebPs for browser tests.
async function motionSheet(file,signal){
 if(localAssetTest||!motionName.test(file))return null;
 const page=(await manifest()).remoteAssets?.motion?.[file];
 if(!page)return null;
 const path='bop-ui/cels/'+file;
 try{
  const bytes=await download(url(page),page.bytes,path,'image/webp',true,page.sha,{signal});
  return new Blob([bytes],{type:'image/webp'});
 }finally{done(path);}
}
// Immutable content names prevent a stale engine build from matching a new manifest.
function shared(u,size,path,mime,priority=1,expected=null){if(downloads.has(u)){if(priority){promote(u);}return downloads.get(u);}if(priority&&!expected){const b=takeWarm(u);if(b){counters.hits++;counters.warm+=b.byteLength;return Promise.resolve(b);}}const p=slot(()=>download(u,size,path,mime,true,expected),priority,u).finally(()=>downloads.delete(u));downloads.set(u,p);return p;}
const bypassCore=new Set();let corePackPromise,coreMembers;async function coreRead(e,path,priority){const m=await manifest(),pack=m.corepack;if(!pack){return null;}coreMembers??=new Map(pack.members.map(x=>[x.sha,x]));const member=coreMembers.get(e.sha);if(!member){return null;}
 // Check the old content cache first, so updates don't force already saved files to be fetched again.
 if(!corePackPromise){const old=await stored(url(e),e.bytes,path);if(old)return old;}
 if(!corePackPromise){const key=new URL('asset-blobs/'+pack.sha+'.bin',base).href;corePackPromise=shared(key,pack.bytes,'Game menu',undefined,priority).then(async raw=>{if(globalThis.crypto?.subtle){const h=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',raw)),x=>x.toString(16).padStart(2,'0')).join('');if(h!==pack.sha){const c=await cache();if(c){await c.delete(key);}await idbDelete(key);throw new Error('Invalid core bundle checksum');}}return raw;}).catch(err=>{corePackPromise=null;throw err;}).finally(()=>done('Game menu'));}
 try{const raw=await corePackPromise;if(member.offset+member.bytes>raw.length||member.bytes!==e.bytes){throw new Error('Invalid menu bundle index');}const bytes=raw.slice(member.offset,member.offset+member.bytes);return bytes;}catch{return null;}}
// Small fighter script bundles are loaded lazily and shared across all member reads.
// Keep at most four resident packs (at most 4 MiB); on disk, stable hashes survive releases.
const scriptResident=new Map(),scriptInflight=new Map(),scriptIndex=new Map();let scriptManifest;
function indexScripts(m){if(scriptManifest===m){return;}scriptManifest=m;scriptIndex.clear();for(const [id,pack] of Object.entries(m.scriptpacks||{})){if(!/^[a-f0-9]{64}$/.test(pack.sha)||!Number.isSafeInteger(pack.bytes)||pack.bytes<1||pack.bytes>1048576||!Array.isArray(pack.members)){continue;}for(const x of pack.members){if(/^[a-f0-9]{64}$/.test(x.sha)&&Number.isSafeInteger(x.offset)&&Number.isSafeInteger(x.bytes)&&x.offset>=0&&x.bytes>0&&x.offset+x.bytes<=pack.bytes){scriptIndex.set(id+':'+x.sha,{pack,member:x});}}}}
async function scriptBundle(pack,priority=1){const key=pack.sha;if(scriptResident.has(key)){const b=scriptResident.get(key);scriptResident.delete(key);scriptResident.set(key,b);return b;}if(scriptInflight.has(key)){return scriptInflight.get(key);}const u=new URL('asset-blobs/'+key+'.bin',base).href,label='Fighter scripts: '+key.slice(0,8);const p=(async()=>{try{const b=await shared(u,pack.bytes,label,undefined,priority);if(!globalThis.crypto?.subtle){throw new Error('Bundle integrity check unavailable');}const h=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',b)),x=>x.toString(16).padStart(2,'0')).join('');if(h!==key){const c=await cache();if(c){await c.delete(u).catch(()=>{});}await idbDelete(u);throw new Error('Invalid fighter script bundle');}scriptResident.set(key,b);while(scriptResident.size>4){scriptResident.delete(scriptResident.keys().next().value);}return b;}finally{done(label);}})().finally(()=>scriptInflight.delete(key));scriptInflight.set(key,p);return p;}
// Keep installation and gameplay on the same per-fighter bundle index.
// A shared digest can still be needed individually by a different fighter.
function scriptSource(e){
 if(e.bytes>524288||bypassCore.has(e.sha))return null;
 const id=e.path.toLowerCase().match(/^chars\/([^/]+)\//)?.[1];
 const hit=id&&scriptIndex.get(id+':'+e.sha);
 return hit?.member.bytes===e.bytes?hit:null;
}
async function scriptRead(m,e,path,priority){
 indexScripts(m);
 const hit=scriptSource(e);
 if(!hit)return null;
 try{
  if(!scriptResident.has(hit.pack.sha)&&!scriptInflight.has(hit.pack.sha)){
   const old=await stored(url(e),e.bytes,path);
   if(old)return old;
  }
  const b=await scriptBundle(hit.pack,priority);
  return b.slice(hit.member.offset,hit.member.offset+hit.member.bytes);
 }catch{
  // Fall back to the individually published file when the bundle is unavailable.
  return null;
 }
}
async function read(e,path,priority=1){
 if(e.ranges)throw new Error('Range archive requires readDecoded: '+e.path);
 if(!e.bytes)return new Uint8Array();
 const m=await manifest(),name=e.path.toLowerCase();
 if(!bypassCore.has(e.sha)&&m.corepack&&e.bytes<=65536&&
    (/^stages\/.*\.def$/.test(name)||/^(data|font|external)\//.test(name)||/^chars\/.*\.(def|act)$/.test(name))){
  const b=await coreRead(e,path,priority);
  if(b)return b;
 }
 if(name.startsWith('chars/')&&e.bytes<=524288){
  const b=await scriptRead(m,e,path,priority);
  if(b)return b;
 }
 return shared(url(e),e.bytes,path,undefined,priority);
}
// Large archives are virtual files backed by independently verified raw ranges.
// Old whole-file caches are still recognized by their original compressed SHA.
let rangeMap=new Map(),rangeManifest=null;const rangeInflight=new Map(),legacyMiss=new Set();
let legacyMemo=null,legacyTimer,legacyTail=Promise.resolve();
function validateRanges(m){
 const map=new Map(m.entries.map(e=>[e.path,e]));
 for(const e of m.entries){if(!e.ranges)continue;
  if(!Array.isArray(e.ranges)||!e.ranges.length||!/^[a-f0-9]{64}$/.test(e.rawSha))throw new Error('Invalid archive ranges '+e.path);
  let off=0,sum=0;for(let i=0;i<e.ranges.length;i++){const r=e.ranges[i],p=map.get(r.path);
   if(!p||p.ranges||p.parent!==e.path||p.path!==e.path+'.bopblock/'+String(i).padStart(6,'0')||p.offset!==off||r.offset!==off||r.raw!==p.raw||r.sha!==p.sha||r.bytes!==p.bytes||p.raw<=0||p.raw>2097152||i<e.ranges.length-1&&p.raw!==2097152)throw new Error('Invalid archive block '+e.path);
   off+=p.raw;sum+=p.bytes;
  }if(off!==e.raw||sum!==e.rangeBytes)throw new Error('Archive range size mismatch '+e.path);
 }rangeMap=map;rangeManifest=m;
}
function canReuse(e){if(persisted.has(url(e))){return true;}if(e.parent){const parent=rangeMap.get(e.parent);if(parent&&persisted.has(url(parent))){return true;}}return !!e.ranges&&e.ranges.every(p=>persisted.has(url(p)));}
function clearLegacy(){legacyMemo=null;clearTimeout(legacyTimer);}
async function legacyArchive(e,path,take=false){
 if(legacyMemo?.sha===e.sha){const b=legacyMemo.bytes;if(take){clearLegacy();}return b;}
 if(legacyMiss.has(e.sha))return null;
 // Serialize the legacy decode to avoid holding several large archives in JS.
 const task=legacyTail.catch(()=>{}).then(async()=>{
  if(legacyMemo?.sha===e.sha){const b=legacyMemo.bytes;if(take){clearLegacy();}return b;}
  if(legacyMiss.has(e.sha))return null;
  clearLegacy();try{const raw=await stored(url(e),e.bytes,path);if(!raw){legacyMiss.add(e.sha);return null;}
   await checkDigest(raw,e.sha);const b=await decode(e,raw);await checkDigest(b,e.rawSha);
   if(!take&&b.byteLength<=64*1024*1024){legacyMemo={sha:e.sha,bytes:b};legacyTimer=setTimeout(clearLegacy,15000);}return b;
  }catch{await removeSaved(url(e));legacyMiss.add(e.sha);return null;}
 });legacyTail=task.then(()=>{},()=>{});return task;
}
async function getPiece(p,path,priority=1){
 // Verify the compressed piece before caching, then verify its decoded length and CRC.
 const label=path+' · '+p.path.split('/').pop();
 try{return await shared(url(p),p.bytes,label,undefined,priority,p.sha);}finally{done(label);}
}
// Overlap network and native parsing for confirmed large SFFs. Menu
// misses must stay single-block reads. Decode up to two verified pieces
// per stream, across at most two streams, including in-flight transfers.
const ahead=new Map();
async function decodedPiece(e,path){
 const packed=await getPiece(e,path);
 return decode(e,packed);
}
function battlePiece(parent,e,path){
 const pending=ahead.get(e.path);
 ahead.delete(e.path);
 const current=pending||decodedPiece(e,path);
 const name=parent.path.toLowerCase();
 const loading=[...nativeLoads.keys()].some(p=>('/'+p.toLowerCase()).endsWith('/'+name));
 if(loading&&!document.hidden&&!constrained()&&!offlineRunning)queueUpcoming(parent,e,path);
 return current;
}
function queueUpcoming(parent,e,path){
 const index=e.offset/2097152;
 for(const next of parent.ranges.slice(index+1,index+3)){
  if(ahead.size>=4||ahead.has(next.path)||next.sha===e.sha)continue;
  const request=decodedPiece(rangeMap.get(next.path),path);
  ahead.set(next.path,request);
  request.catch(()=>{if(ahead.get(next.path)===request)ahead.delete(next.path);});
 }
}
async function readDecoded(e,path=e.path){
 const m=await manifest();if(rangeManifest!==m)validateRanges(m);
 if(!e.ranges){
  if(e.parent){const parent=rangeMap.get(e.parent);let old=null;
   if(parent&&parent.raw<=64*1024*1024&&!persisted.has(url(e)))old=await legacyArchive(parent,path);
   if(old){const b=old.slice(e.offset,e.offset+e.raw);return b;}
   const streaming=parent?.raw>16*1024*1024&&/\.sff$/i.test(parent.path);
   if(streaming)return battlePiece(parent,e,path);
   return decode(e,await getPiece(e,path,1));
  }
  const raw=await read(e,path);phase(path,'Decoding saved resources');try{return await decode(e,raw);}catch{await evict(e);return decode(e,await read(e,path));}
 }
 if(rangeInflight.has(e.sha))return rangeInflight.get(e.sha);
 const task=(async()=>{
  const legacy=await legacyArchive(e,path,true);if(legacy)return legacy;
  // Allocate the original file once; only two compressed/decompressed blocks
  // are in flight for this archive. The global network scheduler limits all transfers.
  const out=new Uint8Array(e.raw);let next=0,complete=0;
  update(path,'Preparing battle resources',0,e.rangeBytes,'local');
  async function runner(){for(;;){const i=next++;if(i>=e.ranges.length){return;}const r=e.ranges[i],p=rangeMap.get(r.path),raw=await getPiece(p,path);const b=await decode(p,raw);out.set(b,r.offset);complete+=p.bytes;update(path,'Preparing battle resources',complete,e.rangeBytes,'local');}}
  // Wait for both workers even on failure, so no orphan writes/requests survive retry.
  const workers=constrained()?2:Math.min(3,e.ranges.length);const results=await Promise.allSettled(Array.from({length:workers},runner));const bad=results.find(x=>x.status==='rejected');if(bad)throw bad.reason;
  await checkDigest(out,e.rawSha);return out;
 })().finally(()=>{rangeInflight.delete(e.sha);done(path);});rangeInflight.set(e.sha,task);return task;
}
// Background preparation is restricted to confirmed primary DEF assets. No
// speculative full-character download on hover, menu or a slow/metered link.
const fighterGroups=new Map();let groupIndex=null;
const selectedWork=new Set(),recentSelections=new Map();let selectionSerial=0,prewarmTail=Promise.resolve();
function constrained(){const n=navigator.connection;return !!(navigator.onLine===false||n?.saveData||['slow-2g','2g','3g'].includes(n?.effectiveType)||(Number.isFinite(n?.downlink)&&n.downlink>0&&n.downlink<=2));}
async function savedPresent(e){const u=url(e);if(persisted.has(u)){return true;}const c=await cache();if(c){try{const r=await c.match(u);if(r){return true;}}catch{}}const b=await idbGet(u);return b instanceof Blob&&b.size===e.bytes;}
async function prepareArchive(e,still,budget){
 if(!still()||budget.left<=0)return;
 if(e.ranges){if(await savedPresent(e)){return;}for(const r of e.ranges){if(!still()||budget.left<=0){return;}const p=rangeMap.get(r.path);if(!await savedPresent(p)){if(p.bytes>budget.left){return;}budget.left-=p.bytes;await getPiece(p,'Next fighter: '+e.path,0);}}}
 else if(e.bytes<=budget.left&&!await savedPresent(e)){budget.left-=e.bytes;const label='Next fighter: '+e.path;try{await shared(url(e),e.bytes,label,undefined,0,e.sha);}finally{done(label);}}
}
// Prioritize a confirmed fighter's animation definitions and program.
// Both use the same cache and request scheduler as the engine. Never fetch
// special-move data on demand during a live frame.
async function prepareProgram(m,g,still,budget){
 const program=m.scriptpacks?.[g.id];
 if(program&&program.bytes<=budget.left&&still()){
  budget.left-=program.bytes;
  await scriptBundle(program,0);
 }
 for(const path of g.animations||[]){
  const e=rangeMap.get(path);
  if(!still()||!e||e.bytes>budget.left)continue;
  budget.left-=e.bytes;
  const label='Next fighter: '+path;
  try{
   const bytes=await shared(url(e),e.bytes,label,undefined,0,e.sha);
   if(still())rememberWarm(url(e),bytes);
  }finally{done(label);}
 }
}
async function selected(name){try{
 if(constrained()||document.hidden)return;
 const m=await manifest(),path=String(name).replace(/\\/g,'/').toLowerCase().replace(/^\/?ikemen\//,'');
 const stage=(m.stageDeps||{})[path]||(m.stageDeps||{})['stages/'+path];
 if(groupIndex!==m){
  fighterGroups.clear();
  for(const group of m.groups)if(group.kind==='fighter')fighterGroups.set(group.id.toLowerCase(),group);
  groupIndex=m;
 }
 const id=/(?:^|\/)chars\/([^/]+)\//.exec(path)?.[1]||path.split('/')[0];
 const g=fighterGroups.get(id);
 if(!g&&!stage){return;}const key=g?'fighter:'+g.id:'stage:'+path;const ticket=++selectionSerial;recentSelections.delete(key);recentSelections.set(key,ticket);while(recentSelections.size>3){recentSelections.delete(recentSelections.keys().next().value);}if(selectedWork.has(key)){return;}selectedWork.add(key);
 const list=(g?g.primary||[]:stage).map(p=>rangeMap.get(p)).filter(e=>e&&/\.(snd|sff)$/i.test(e.path)).sort((a,b)=>Number(!a.path.toLowerCase().endsWith('.sff'))-Number(!b.path.toLowerCase().endsWith('.sff')));
 const still=()=>recentSelections.has(key)&&!document.hidden&&!constrained()&&!offlineRunning;
 prewarmTail=prewarmTail.catch(()=>{}).then(async()=>{try{const budget={left:(display.tier==='low'?2:4)*1024*1024};
 if(g)await prepareProgram(m,g,still,budget);
 for(const e of list){if(!still()||budget.left<=0){break;}await prepareArchive(e,still,budget);}}catch(e){console.warn('Battle prefetch deferred:',e.message);}finally{selectedWork.delete(key);}});
 }catch(e){console.warn('Battle selection hint deferred:',e.message);}}
// Entire offline roster is opt-in, never performed on first startup or menu.
let offlineRunning=false,offlineController;
function cancelOffline(){offlineController?.abort();}
// Cache Storage and IndexedDB do not take an AbortSignal. Stop waiting for a
// stalled operation without discarding any content-addressed writes in flight.
async function interruptible(work,signal,limit=0){
 if(!signal)return work;
 let abort,timer;
 const interrupted=new Promise((_,reject)=>{
  abort=()=>reject(signal.reason);
  if(signal.aborted)abort();
  else signal.addEventListener('abort',abort,{once:true});
  if(limit)timer=setTimeout(()=>reject(new DOMException('Timed out waiting for game files','TimeoutError')),limit);
 });
 try{return await Promise.race([work,interrupted]);}
 finally{
  clearTimeout(timer);
  signal.removeEventListener('abort',abort);
 }
}
function storageWait(work,signal){return interruptible(work,signal,20000);}
// Background warming can use savedPresent's hints. An explicit offline check
// must re-open physical storage, including after another tab evicts an asset.
async function verifiedSaved(e){
 const u=url(e),label='Verifying offline storage';
 try{return !!await stored(u,e.bytes,label,e.sha);}
 finally{done(label);}
}
// Plan physical transfers once per manifest. Virtual archive parents and
// bundled script members must never be fetched again as individual files.
let installIndex;
function addResource(files,e){
 if(e.ranges||!e.bytes)return;
 const file=scriptSource(e)?.pack||e;
 files.set(file.sha,file);
}
async function fighterFiles(){
 const m=await manifest();
 if(installIndex?.manifest===m)return installIndex.groups;
 indexScripts(m);
 const groups=new Map();
 for(const g of m.groups){
  if(g.kind!=='fighter')continue;
  const files=new Map(),pack=m.scriptpacks?.[g.id];
  if(pack)files.set(pack.sha,pack);
  for(const path of g.paths){
   const e=rangeMap.get(path);
   if(!e)throw new Error('Missing fighter resource '+path);
   addResource(files,e);
  }
  if(files.size)groups.set(g.id,[...files.values()]);
 }
 installIndex={manifest:m,groups};
 return groups;
}
// Stage definitions are small and ship with menu metadata. Install the
// selected stage's physical artwork only, deduplicating shared materials.
function addArenaResource(files,ref){
 if(/\.def$/i.test(ref))return;
 const entry=rangeMap.get(ref);
 if(!entry)throw new Error('Missing arena resource '+ref);
 if(!entry.ranges){
  addResource(files,entry);
  return;
 }
 for(const part of entry.ranges)addResource(files,rangeMap.get(part.path));
}
async function arenaFiles(){
 const m=await manifest(),groups=new Map();
 for(const [path,refs] of Object.entries(m.stageDeps||{})){
  const key=/^stages\/(bop-\d+|stage0-720)\.def$/i.exec(path)?.[1];
  if(!key)continue;
  const files=new Map();
  for(const ref of refs)addArenaResource(files,ref);
  if(files.size)groups.set(key,[...files.values()]);
 }
 return groups;
}
async function arenaArt(key){
 const files=(await arenaFiles()).get(key)||[];
 const entry=files.find(file=>file.path.startsWith('stages/portrait/'));
 if(!entry)return null;
 const label='Arena scenery';
 try{
  const raw=await stored(url(entry),entry.bytes,label,entry.sha);
  return raw?new Blob([await decode(entry,raw)],{type:'image/webp'}):null;
 }finally{done(label);}
}
async function installedGroups(source){
 const groups=await source(),c=await cache();
 const keys=c?.keys?await c.keys().catch(()=>[]):[];
 const saved=new Set(keys.map(r=>r.url));
 for(const k of await dbOp('files','readonly',s=>s.getAllKeys())||[])saved.add(k);
 return new Set([...groups].filter(([,files])=>files.every(e=>saved.has(url(e)))).map(([key])=>key));
}
const installedFighters=()=>installedGroups(fighterFiles);
const installedArenas=()=>installedGroups(arenaFiles);
const fighterPlan=(...args)=>groupPlan(fighterFiles,'fighter',...args);
const arenaPlan=(...args)=>groupPlan(arenaFiles,'arena',...args);
async function groupPlan(source,kind,keys,cancelled,signal){
 const groups=await interruptible(source(),signal,30000),files=new Map();
 for(const key of keys){
  const entries=groups.get(key);
  if(!entries)throw new Error('Unknown '+kind+' '+key);
  for(const e of entries)files.set(e.sha,e);
 }
 const missing=[];let total=0;
 for(const e of files.values()){
  if(cancelled?.())break;
  if(!await storageWait(verifiedSaved(e),signal)){missing.push(e);total+=e.bytes;}
 }
 return {missing,total,files:files.size,[kind]:true};
}
async function offlinePlan(onProgress){
 const m=await manifest(),unique=new Map();
 indexScripts(m);
 for(const e of m.entries){
  addResource(unique,e);
 }
 // Explicit whole-game saves must also satisfy per-fighter installation checks.
 for(const pack of Object.values(m.scriptpacks||{}))unique.set(pack.sha,pack);
 const en=m.engine;
 unique.set(en.gzipSha,{sha:en.gzipSha,bytes:en.gzipBytes,path:'Fighting engine'});
 const missing=[];let total=0,checked=0;
 // Keep verification sequential to bound peak memory on mobile.
 for(const e of unique.values()){
  if(!await verifiedSaved(e)){missing.push(e);total+=e.bytes;}
  onProgress?.(++checked,unique.size);
 }
 return {missing,total,files:unique.size};
}
// Join an engine request if one already exists. A new install owns its own
// fetch so cancelling it never poisons the engine's shared promise on retry.
function installFile(e,label,priority,signal){
 const u=url(e);
 if(downloads.has(u)){
  if(priority)promote(u);
  return interruptible(downloads.get(u),signal);
 }
 // The plan already checked local storage. Do not read every missing file twice.
 return interruptible(slot(()=>{
  signal.throwIfAborted();
  return interruptible(download(u,e.bytes,label,undefined,false,e.sha,{signal,requireSave:true}),signal);
 },priority,u),signal);
}
async function saveOffline(plan,onProgress,cancelled=()=>false,controller=new AbortController()){
 if(offlineRunning)throw new Error('Offline download already running');
 offlineRunning=true;offlineController=controller;recentSelections.clear();
 const {signal}=controller;
 let saved=0,files=0,next=0,failure;
 const partial=plan.fighter||plan.arena;
 const count=partial&&!constrained()?2:1;
 const labels=Array.from({length:count},(_,i)=>'Offline installation '+i);
 // Show streamed bytes even on slow connections, but count a file as saved
 // only after reading it back and verifying its digest.
 const progress=partial&&setInterval(()=>{
  const pending=labels.reduce((sum,label)=>sum+(active.get(label)?.loaded||0),0);
  onProgress(saved,plan.total,files,plan.missing.length,pending);
 },250);
 async function transfer(label){
  while(next<plan.missing.length){
   if(signal.aborted||cancelled()||failure)break;
   const e=plan.missing[next++];
   try{
    await installFile(e,label,partial?1:0,signal);
    if(!await storageWait(verifiedSaved(e),signal))throw new Error('Device storage write failed verification');
    saved+=e.bytes;files++;onProgress(saved,plan.total,files,plan.missing.length);
   }catch(e){if(!signal.aborted){failure=e;controller.abort();}}
   finally{done(label);}
  }
 }
 try{
  // Drain both workers before releasing the single installation lock.
  await Promise.all(labels.map(transfer));
  if(failure)throw failure;
  return {saved,files,cancelled:signal.aborted||cancelled()};
 }finally{clearInterval(progress);offlineController=null;offlineRunning=false;}
}
const nativeLoads=new Map();function nativePhase(name,begin){const p=String(name).replace(/\\/g,'/');if(!/(^|\/)(chars|stages)\//i.test(p)){return;}if(begin){const intro=document.getElementById('bop-load');if(started&&intro&&document.getElementById('bop-tools')?.hidden){intro.hidden=false;}const prev=nativeLoads.get(p);nativeLoads.set(p,{since:prev?.since||performance.now(),count:(prev?.count||0)+1});}else{const prev=nativeLoads.get(p);if(prev&&prev.count>1){prev.count--;}else {nativeLoads.delete(p);}if(!nativeLoads.size){ahead.clear();const intro=document.getElementById('bop-load');if(intro){intro.hidden=true;}}}}
let decodeBusy=false;const decodeQueue=[];
function pumpDecode(){
 if(decodeBusy||!decodeQueue.length)return;
 const j=decodeQueue.shift();
 decodeBusy=true;
 void decodeOne(j.e,j.raw).catch(()=>decodeLocal(j.e,j.raw)).then(j.resolve,j.reject).finally(()=>{decodeBusy=false;pumpDecode();});}
function decode(e,raw){if(e.raw<=32768){return decodeOne(e,raw);}return new Promise((resolve,reject)=>{decodeQueue.push({e,raw,resolve,reject});pumpDecode();});}
async function decodeOne(e,raw){const start=performance.now();try{
 if(e.raw<=32768||typeof Worker==='undefined')return await decodeLocal(e,raw);
 if(!worker){try{worker=new Worker(new URL('bop-worker.js',base));worker.onmessage=({data:m})=>{const j=workerJobs.get(m.id);if(!j){return;}workerJobs.delete(m.id);clearTimeout(j.timer);m.error?j.reject(new Error(m.error)):j.resolve(new Uint8Array(m.buffer));};worker.onerror=()=>{for(const j of workerJobs.values()){clearTimeout(j.timer);j.reject(new Error('Asset worker failed'));}workerJobs.clear();worker.terminate();worker=null;};}catch{return await decodeLocal(e,raw);}}
 const id=++workerId, copy=raw.slice();return await new Promise((resolve,reject)=>{const timer=setTimeout(()=>{workerJobs.delete(id);reject(new Error('Asset decode timed out'));worker?.terminate();worker=null;},90000);workerJobs.set(id,{resolve,reject,timer});try{worker.postMessage({id,buffer:copy.buffer,method:e.method,size:e.raw,crc:e.crc},[copy.buffer]);}catch(err){workerJobs.delete(id);clearTimeout(timer);reject(err);}});
 }finally{counters.decodeMs+=performance.now()-start;counters.decoded++;}}
// A ZIP raw-deflate stream can be wrapped in a gzip envelope. The browser's
// native decompressor then validates CRC32 and length in the same pass.
async function inflateChecked(e,raw){const footer=new Uint8Array(8),view=new DataView(footer.buffer);view.setUint32(0,e.crc,true);view.setUint32(4,e.raw,true);const header=new Uint8Array([31,139,8,0,0,0,0,0,0,255]);return new Uint8Array(await new Response(new Blob([header,raw,footer]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer());}
const crcTable=Uint32Array.from({length:256},(_,i)=>{let c=i;for(let j=0;j<8;j++){c=c&1?0xedb88320^(c>>>1):c>>>1;}return c>>>0;});
async function decodeLocal(e,raw){let b;if(e.method===8){try{b=await inflateChecked(e,raw);if(b.length!==e.raw){throw new Error('Invalid decoded length');}return b;}catch{b=new Uint8Array(await new Response(new Blob([raw]).stream().pipeThrough(new DecompressionStream('deflate-raw'))).arrayBuffer());}}else if(e.method===0){b=raw.slice();}else {throw new Error('Unsupported compression');}
 if(b.length!==e.raw){throw new Error('Invalid decoded length');}let crc=0xffffffff;for(const byte of b){crc=crcTable[(crc^byte)&255]^(crc>>>8);}if(((crc^0xffffffff)>>>0)!==e.crc){throw new Error('CRC mismatch');}return b;}
function bootRecovery(){if(document.documentElement.dataset.bopLauncher!==undefined||document.getElementById('bop-recover')){return;}const link=el('a','Repair startup');link.id='bop-recover';link.href=new URL('../recover.html',base).href;link.style.cssText='position:fixed;z-index:99999;top:12vh;left:50%;transform:translateX(-50%);background:#92d7ff;color:#0e2846;border-radius:8px;padding:12px 20px;font:600 14px system-ui;text-decoration:none';document.body?.append(link);}
async function engine(){const {engine:e}=await manifest(),path='Fighting engine';try{
 if(!/^[a-f0-9]{64}$/.test(e.gzipSha)||!Number.isSafeInteger(e.gzipBytes)||e.gzipBytes<=0||!/^[a-f0-9]{64}$/.test(e.sha))throw new Error('Invalid engine manifest');
 const u=new URL('asset-blobs/'+e.gzipSha+'.bin',base).href;
 const bytes=await shared(u,e.gzipBytes,path,'application/octet-stream',1,e.gzipSha);
 phase(path,'Preparing game engine');return new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip')),{headers:{'Content-Type':'application/wasm'}});
 }catch(e){report(path,e);bootRecovery();throw e;}finally{done(path);}}
let compiledPromise;function warmEngine(){if(!compiledPromise){compiledPromise=(async()=>{const {engine:e}=await manifest();const key='wasm-verified:'+e.sha;const cached=await dbOp('modules','readonly',s=>s.get(key));if(cached instanceof WebAssembly.Module){counters.hits++;return cached;}const response=await engine();let mod;if(typeof WebAssembly.compileStreaming==='function'){try{mod=await WebAssembly.compileStreaming(response);}catch{mod=await WebAssembly.compile(await (await engine()).arrayBuffer());}}else{mod=await WebAssembly.compile(await response.arrayBuffer());}await dbOp('modules','readwrite',s=>s.put(mod,key));return mod;})();compiledPromise.catch(()=>{compiledPromise=null;});}return compiledPromise;}
async function instantiate(imports){try{const module=await warmEngine();return {module,instance:await WebAssembly.instantiate(module,imports)};}catch(err){report('Engine compilation',err);bootRecovery();throw err;}}
// Exact render-state suppression, scoped to the engine canvas/context.
// Never reorder draws or cache mutable uniform values. Deletion and context loss
// invalidate the relevant state. A browser that refuses wrapping uses native GL.
const gpuStats={installed:false,skipped:0,forwarded:0,resets:0,textureCreates:0,textureDeletes:0};
function installGpuStateCache(canvas){
 if(!canvas||new URLSearchParams(location.search).get('glcache')==='0')return;
 const get=canvas.getContext, seen=new WeakSet();if(typeof get!=='function')return;
 function wrap(gl){
  if(!gl||seen.has(gl)){return gl;}seen.add(gl);
  const methods=['createTexture','activeTexture','bindTexture','useProgram','deleteTexture','deleteProgram','linkProgram'];
  if(methods.some(n=>typeof gl[n]!=='function'))return gl;
  const old=new Map(methods.map(n=>[n,Object.getOwnPropertyDescriptor(gl,n)]));
  const original=Object.fromEntries(methods.map(n=>[n,gl[n].bind(gl)]));
  let unit=null,programKnown=false,program=null;const bindings=new Map();let textureTargets=new WeakMap(),linkedPrograms=new WeakSet(),lost=false;
  const reset=()=>{unit=null;programKnown=false;program=null;bindings.clear();textureTargets=new WeakMap();linkedPrograms=new WeakSet();gpuStats.resets++;};
  const pass=(n,args)=>{gpuStats.forwarded++;return original[n](...args);};
  const skip=()=>{gpuStats.skipped++;};
  let maxUnits=0;try{maxUnits=gl.getParameter(gl.MAX_COMBINED_TEXTURE_IMAGE_UNITS)||0;}catch{}
  const targets=new Set([gl.TEXTURE_2D,gl.TEXTURE_CUBE_MAP,gl.TEXTURE_3D,gl.TEXTURE_2D_ARRAY].filter(Number.isFinite));
  const wrappers={
   createTexture(){const v=pass('createTexture',[]);if(v&&typeof v==='object'){textureTargets.set(v,0);gpuStats.textureCreates++;}return v;},
   activeTexture(v){if(lost||!Number.isInteger(v)||v<gl.TEXTURE0||v>=gl.TEXTURE0+maxUnits){unit=null;return pass('activeTexture',[v]);}if(unit===v){return skip();}const r=pass('activeTexture',[v]);unit=v;return r;},
   bindTexture(t,v){if(lost||unit===null||!targets.has(t)){bindings.clear();return pass('bindTexture',[t,v]);}const key=unit+':'+t;const known=v===null||typeof v==='object'&&v!==null&&textureTargets.has(v)&&(textureTargets.get(v)===0||textureTargets.get(v)===t);if(known&&bindings.has(key)&&bindings.get(key)===v){return skip();}const r=pass('bindTexture',[t,v]);if(known){bindings.set(key,v);if(v!==null){textureTargets.set(v,t);}}else {bindings.delete(key);}return r;},
   useProgram(v){if(!lost&&programKnown&&program===v){return skip();}const r=pass('useProgram',[v]);programKnown=!lost&&v===null;if(!lost&&v&&typeof v==='object'){try{if(!linkedPrograms.has(v)&&gl.isProgram(v)&&gl.getProgramParameter(v,gl.LINK_STATUS)){linkedPrograms.add(v);}programKnown=linkedPrograms.has(v);}catch{programKnown=false;}}program=v;return r;},
   deleteTexture(v){if(v&&typeof v==='object'&&textureTargets.has(v)){textureTargets.delete(v);gpuStats.textureDeletes++;}for(const [k,t] of bindings){if(t===v){bindings.delete(k);}}return pass('deleteTexture',[v]);},
   deleteProgram(v){if(v&&typeof v==='object'){linkedPrograms.delete(v);}programKnown=false;program=null;return pass('deleteProgram',[v]);},
   linkProgram(v){if(v&&typeof v==='object'){linkedPrograms.delete(v);}programKnown=false;return pass('linkProgram',[v]);}
  };
  try{for(const n of methods)Object.defineProperty(gl,n,{configurable:true,writable:true,value:wrappers[n]});}
  catch{for(const n of methods){try{if(old.get(n)){Object.defineProperty(gl,n,old.get(n));}else {delete gl[n];}}catch{}}return gl;}
  canvas.addEventListener('webglcontextlost',()=>{lost=true;reset();});canvas.addEventListener('webglcontextrestored',()=>{lost=false;reset();});gpuStats.installed=true;return gl;
 }
 try{Object.defineProperty(canvas,'getContext',{configurable:true,writable:true,value:function(type,...args){const gl=get.call(this,type,...args);return type==='webgl2'?wrap(gl):gl;}});}catch{}
}
// Choose resolution before WebGL initializes. Adjust only display cadence
// in a match, so changes never recreate a canvas or alter touch coordinates.
function displayProfile(mode,device,screenWidth){
 const memory=Number(device.deviceMemory),cores=Number(device.hardwareConcurrency);
 const small=memory>0&&memory<=4||cores>0&&cores<=4;
 const large=memory>=8&&cores>=8&&screenWidth>=1280;
 const choice=['low','balanced','high'].includes(mode)?mode:'auto';
 let tier=choice;
 if(choice==='auto')tier=small?'low':large?'high':'balanced';
 const [width,height]=({low:[864,486],balanced:[960,540],high:[1280,720]})[tier];
 const pacing=choice==='auto'?(small?'economy':'auto'):'native';
 return {choice,tier,width,height,pacing};
}
let savedRender='auto';
try{savedRender=localStorage.getItem('bop-render')||savedRender;}catch{}
const mode=new URLSearchParams(location.search).get('render')||savedRender;
const display=displayProfile(mode,globalThis.navigator||{},Math.max(globalThis.screen?.width||0,globalThis.screen?.height||0));
// A live resolution change would recreate render targets. Apply evidence
// from sustained missed deadlines at the next normal startup instead.
if(display.choice==='auto'&&display.pacing==='auto'){
 try{
  const pressure=Number(localStorage.getItem('bop-render-pressure'));
  if(pressure>=2){
   const reduced=displayProfile(display.tier==='high'?'balanced':'low',{},0);
   Object.assign(display,{tier:reduced.tier,width:reduced.width,height:reduced.height});
  }
 }catch{}
}
let lastDisplayStats=null;
function displayStats(payload){
 const [ticks,omitted,culled,late,hits,uploads,atlasUploads]=payload.split(',').map(Number);
 lastDisplayStats={ticks,omitted,culled,late,hits,uploads,atlasUploads};
 if(display.pacing!=='auto'||ticks<600||!Number.isFinite(ticks))return;
 try{
  const key='bop-render-pressure';
  const score=Number(localStorage.getItem(key))||0;
  const delta=omitted>ticks/4||late>ticks/10?1:-1;
  localStorage.setItem(key,String(Math.max(0,Math.min(4,score+delta))));
 }catch{}
}
function bufferBudget(){
 const high=(wasmMemory?.buffer?.byteLength||0)>=768*1024**2;
 const mib=high?24:display.tier==='low'?32:display.tier==='balanced'?48:64;
 return mib*1024**2;
}

function ready(instance){started=true;wasmMemory=instance?.exports?.mem||instance?.exports?.memory||null;}
function diagnostics(){return {release:COMBAT_REV,started,display:{...display,stats:lastDisplayStats},blocksAhead:ahead.size,gpuState:{...gpuStats},bufferBudget:bufferBudget(),counters:{...counters},frameStats,nativeLoads:[...nativeLoads.keys()],canvas:document.getElementById('ikemen-canvas')?{width:document.getElementById('ikemen-canvas').width,height:document.getElementById('ikemen-canvas').height}:null,engineFps:Number.isFinite(globalThis.__ikemenFPS)?Math.round(globalThis.__ikemenFPS):null,wasmAllocatedBytes:wasmMemory?.buffer?.byteLength||null,fs:globalThis.__fsLazyStats||null,vfs:globalThis.__bopVfsStats?.()||null,cacheWarning,lastError,errors:[...errors],active:[...active.entries()],engineLog:(window.__ikemenBootLog||[]).slice(-60),userAgent:navigator.userAgent};}
window.addEventListener('pointerdown',()=>{navigator.storage?.persist?.().catch(()=>{});},{once:true});
function releaseBattleTransient(){ahead.clear();recentSelections.clear();clearLegacy();warm.clear();warmBytes=0;clearTimeout(warmTimer);scriptResident.clear();try{globalThis.__bopTrimVfs?.(Math.min(bufferBudget(),12*1024**2));}catch{}}
window.BOPAssets={motionSheet,displayProfile,displayStats,display,releaseBattleTransient,manifest,read,decode,readDecoded,canReuse,engine,warmEngine,instantiate,selected,nativePhase,phase,done,report,evict,ready,diagnostics,active,mib,bufferBudget,installGpuStateCache,installedFighters,fighterPlan,installedArenas,arenaPlan,arenaArt,offlinePlan,saveOffline,cancelOffline};
window.addEventListener('error',e=>{if(e.message)report('Browser',e.message);});window.addEventListener('unhandledrejection',e=>report('Runtime',e.reason));
if(document.documentElement.dataset.bopLauncher!==undefined)return;
document.addEventListener('visibilitychange',()=>{if(document.hidden){clearLegacy();recentSelections.clear();warm.clear();warmBytes=0;clearTimeout(warmTimer);scriptResident.clear();globalThis.__bopTrimVfs?.();}});
const renderPreset=display.choice,targetCanvas=document.getElementById('ikemen-canvas');
installGpuStateCache(targetCanvas);
if(targetCanvas){targetCanvas.width=display.width;targetCanvas.height=display.height;}
// Measure browser animation callback timing, not game simulation FPS.
let prev=0,windowStart=performance.now(),frameAggregate=null;function resetFrameAggregate(){frameAggregate={count:0,sumMs:0,maxMs:0,over50ms:0,buckets:Array(201).fill(0)};prev=0; samples.length=0;windowStart=performance.now();frameStats={};}function finishFrameAggregate(){const a=frameAggregate;frameAggregate=null;if(!a||!a.count){return null;}let n=0,p95=200;for(let i=0;i<a.buckets.length;i++){n+=a.buckets[i];if(n>=Math.ceil(a.count*.95)){p95=i;break;}}return {count:a.count,meanMs:a.sumMs/a.count,p95UpperMs:p95===200?null:p95,maxMs:a.maxMs,over50ms:a.over50ms};}window.addEventListener('bop-match-start',resetFrameAggregate);window.addEventListener('bop-match-finish',e=>{e.detail.frameTiming=finishFrameAggregate();});function frame(t){if(document.hidden){prev=0;samples.length=0;windowStart=t;}else if(prev){const dt=t-prev;samples.push(dt);if(frameAggregate){const a=frameAggregate;a.count++;a.sumMs+=dt;a.maxMs=Math.max(a.maxMs,dt);if(dt>50){a.over50ms++;}a.buckets[Math.min(200,Math.ceil(dt))]++;}if(t-windowStart>=2000){const a=samples.slice().sort((x,y)=>x-y),sum=a.reduce((s,v)=>s+v,0);frameStats={browserCallbacksPerSecond:Math.round(1000*a.length/sum),p95Ms:+(a[Math.floor((a.length-1)*.95)]||0).toFixed(1),over50ms:a.filter(v=>v>50).length};samples.length=0;windowStart=t;}}
 prev=document.hidden?0:t;
 requestAnimationFrame(frame);}requestAnimationFrame(frame);
const canvas=document.getElementById('ikemen-canvas');canvas?.addEventListener('webglcontextlost',()=>report('Graphics','WebGL context lost. Restart the game from launcher.'));
const style=el('style');style.textContent=`#bop-load,#bop-tools,#bop-toggle,#bop-hud{font:12px/1.4 system-ui;color:#f7f3e9;position:fixed;z-index:120;box-sizing:border-box}#bop-load{pointer-events:none;top:50%;left:50%;transform:translate(-50%,-50%);width:min(86vw,440px);background:linear-gradient(112deg,#111b2cf7,#090c13fa 48%,#302017f7);border-top:1px solid #b58c54;border-bottom:1px solid #b58c54;border-radius:2px;padding:22px 24px;text-align:center;overflow:hidden}#bop-load strong{display:block;font-size:clamp(18px,3.2vw,26px);letter-spacing:.14em;font-weight:700}#bop-load .bop-kicker{font-size:9px;letter-spacing:.24em;color:#d6b37d;margin:0 0 9px}#bop-load .bop-rule{height:2px;margin:12px 0;background:#bb9154;transform-origin:left;animation:bop-enter .6s ease-out both}@keyframes bop-enter{from{transform:scaleX(0);opacity:0}to{transform:scaleX(1);opacity:1}}@media(prefers-reduced-motion:reduce){#bop-load .bop-rule{animation:none}}#bop-load small{display:block;overflow-wrap:anywhere;color:#bac4d1;margin-top:5px}#bop-load progress{width:100%;accent-color:#dcb36e}#bop-toggle{top:calc(env(safe-area-inset-top,0px) + 50px);right:10px;left:auto;transform:none;background:#161b25d9;border:1px solid #73674c;border-radius:20px;padding:6px 12px}#bop-tools{top:38px;left:50%;transform:translateX(-50%);width:min(92vw,430px);max-height:80dvh;overflow:auto;background:#111521fa;border:1px solid #625335;border-radius:12px;padding:14px}#bop-tools button,#bop-tools a{font:inherit;color:#fff;background:#292f3c;border:1px solid #545d6c;padding:8px;margin:3px;border-radius:6px;display:inline-block}#bop-tools p{overflow-wrap:anywhere}#bop-hud{left:4px;top:4px;pointer-events:none;background:#000b;padding:3px 6px;border-radius:5px} [id^=bop-][hidden],#bop-tools [hidden]{display:none!important}`;document.head.append(style);
const loading=el('div'),head=el('strong'),detail=el('small'),meter=el('progress'),amount=el('small');loading.id='bop-load';loading.hidden=true;meter.max=1;const kicker=el('small','BATTLE OF POWER · MATCH INTRODUCTION');kicker.className='bop-kicker';const rule=el('div');rule.className='bop-rule';loading.append(kicker,head,rule,detail,meter,amount);head.textContent='ENTER THE ARENA';detail.textContent='Preparing the fight';const toggle=el('button','⚙');toggle.setAttribute('aria-label','Settings');toggle.id='bop-toggle';toggle.hidden=true;const panel=el('section');panel.id='bop-tools';panel.hidden=true;const hud=el('div');hud.id='bop-hud';hud.hidden=true;const stat=el('p'),msg=el('p','Engine FPS is reported separately from browser frame timing when the native engine exposes it. Assets are saved automatically. Browser storage limits apply.');panel.append(el('strong','Settings'),stat,msg);const isDev=new URLSearchParams(location.search).get('dev')==='1';stat.hidden=!isDev;msg.textContent='Game resources are managed automatically.';const btn=(s,fn)=>{const b=el('button',s);b.onclick=fn;if(!isDev&&['Toggle frame monitor','Copy diagnostics','Release idle file buffers','Keep saved resources'].includes(s)){b.hidden=true;}panel.append(b);};btn('Toggle frame monitor',()=>hud.hidden=!hud.hidden);btn('Copy diagnostics',async()=>{const d=diagnostics();try{d.storage=await navigator.storage?.estimate?.();await navigator.clipboard.writeText(JSON.stringify(d,null,2));msg.textContent='Diagnostics copied.';}catch{msg.textContent=JSON.stringify(d);}});btn('Release idle file buffers',()=>{const n=globalThis.__bopTrimVfs?.(0)||0;msg.textContent='Released '+mib(n)+' of closed read-only file buffers (not Go textures).';});let installEvent=null;const install=el('button','Install app');install.onclick=async()=>{if(installEvent){try{await installEvent.prompt();}finally{installEvent=null;}}else {msg.textContent='Android: browser menu → Install app. iPhone: Safari → Share → Add to Home Screen → Open as Web App.';}};panel.append(install);window.addEventListener('beforeinstallprompt',e=>{e.preventDefault();installEvent=e;});const versionInfo=el('p','Build information unavailable');versionInfo.style.cssText='border-top:1px solid #ccdfef;padding-top:10px;color:#215e94';panel.append(versionInfo);const versionBtn=el('button','Refresh version');versionBtn.onclick=async()=>{if(window.BOPVersion){await BOPVersion.refresh();}else {msg.textContent='Version checker unavailable. Open the game from the main URL.';}};panel.append(versionBtn);window.BOPVersion?.subscribe(s=>{versionInfo.textContent=`Installed: ${s.label} · ${s.installed.title}\nLatest: ${s.latestLabel}\n${s.status}${s.installed.commit?' · Commit '+s.installed.commit.slice(0,8):''}${s.installed.builtAt?' · Built '+s.installed.builtAt.slice(0,16).replace('T',' ')+' UTC':''}`;versionInfo.style.whiteSpace='pre-line';versionBtn.disabled=s.busy;});btn('Keep saved resources',async()=>{try{msg.textContent=await navigator.storage?.persist?.()?'Persistent storage granted.':'Storage remains browser-managed.';}catch(e){msg.textContent=e.message;}});
// Registration and verified activation are managed by the version startup gate.
const quality=el('select');for(const [v,n] of [['auto','Automatic · '+display.height+'p'],['low','Performance · 486p'],['balanced','Balanced · 540p'],['high','Original · 720p']]){const o=el('option',n);o.value=v;quality.append(o);}quality.value=renderPreset||'balanced';quality.setAttribute('aria-label','Rendering quality');quality.onchange=async()=>{if(await BOPConfirm('Restart game to apply graphics setting?','Graphics settings','Restart')){const u=new URL(location.href);u.searchParams.set('render',quality.value);try{localStorage.setItem('bop-render',quality.value);}catch{}location.href=u.href;}else {quality.value=renderPreset||'balanced';quality.bopSyncOption?.();}};panel.append(quality);BOPOptionPicker(quality,'Rendering quality');
const offlineButton=el('button','Save game for offline use');const stopOffline=el('button','Stop after current file');stopOffline.hidden=true;
offlineButton.onclick=async()=>{offlineButton.disabled=true;msg.textContent='Checking saved game resources…';try{const plan=await offlinePlan((n,total)=>{msg.textContent='Checking saved game resources… '+n+'/'+total;});if(!plan.missing.length){msg.textContent='All indexed game assets are saved on this device.';return;}const est=await navigator.storage?.estimate?.();if(est&&est.quota-est.usage<plan.total){msg.textContent='Not enough available browser storage for '+mib(plan.total)+'.';return;}if(!await BOPConfirm('Optional download: '+mib(plan.total)+' of missing game resources. Continue on Wi-Fi? Normal play does not require this.')){msg.textContent='Download cancelled.';return;}stopOffline.hidden=false;const r=await saveOffline(plan,(n,t,f,all)=>{msg.textContent='Saved '+mib(n)+' / '+mib(t)+' · '+f+'/'+all+' files';});msg.textContent=r.cancelled?'Paused. Saved files will be reused next time.':'Game assets saved. Offline availability still depends on browser storage and the installed game shell.';}catch(e){msg.textContent=e.message;}finally{stopOffline.hidden=true;offlineButton.disabled=false;window.dispatchEvent(new Event('bop-offline-saved'));}};stopOffline.onclick=()=>{cancelOffline();};panel.append(offlineButton,stopOffline);
btn('Close',()=>panel.hidden=true);const link=el('a','Restart game');link.href='./';link.onclick=async e=>{e.preventDefault();if(await BOPConfirm('End this game session and restart?','Restart game','Restart')){location.href=link.href;}};if(isDev){panel.append(link);}const credits=el('a','Credits');credits.href='https://github.com/Nawaf-AlHussain/FightingGameEngine-Fiiight';credits.target='_blank';credits.rel='noopener';panel.append(credits);toggle.onclick=()=>panel.hidden=!panel.hidden;document.body.append(loading,toggle,panel,hud);
// Display actual work, including cache reads, decompression and native sprite parsing.
// No full-screen blocking overlay and no artificial loading delay.
let lastLoadText='';
function toolsLabel(){
 if(lastError&&isDev)return '⚙ !';
 const build=window.BOPVersion?.installed;
 if(!build)return '⚙';
 const run=build.run?' · #'+build.run:'';
 return '⚙ V'+build.version+run;
}
function loadProgress(visible){
 const parent=visible.find(([,item])=>item.text==='Preparing battle resources'&&item.source==='local');
 if(!parent)return visible[0]?.[1];
 const result={...parent[1],aggregate:true};
 for(const [path,item] of active){
  if(!path.startsWith(parent[0]+' · '))continue;
  result.loaded=Math.min(result.total,result.loaded+item.loaded);
  if(item.source==='network')result.source='network';
 }
 return result;
}
function loadDescription(item){
 if(!item)return 'Preparing sprites and textures';
 if(item.source==='network')return 'Downloading missing battle resources';
 return item.text||'Preparing saved resources';
}
function showLoading(item){
 const text=loadDescription(item);
 if(text!==lastLoadText){
  head.textContent='ENTER THE ARENA';
  detail.textContent=text;
  lastLoadText=text;
 }
 if(item?.total>0&&item.loaded<item.total){
  meter.value=item.loaded/item.total;
  const source=item.source==='network'?'Network':'Local';
  amount.textContent=(item.aggregate?'Ready':source)+' · '+mib(item.loaded)+' / '+mib(item.total);
 }else{
  meter.removeAttribute('value');
  amount.textContent='Preparing the fight…';
 }
}
function updateDiagnostics(){
 if(hud.hidden&&(!isDev||panel.hidden))return;
 const d=diagnostics(),f=frameStats;
 hud.textContent=`Game ${d.engineFps??'–'} FPS · Browser ${f.browserCallbacksPerSecond??'–'} Hz · p95 ${f.p95Ms??'–'}ms`;
 if(!isDev||panel.hidden)return;
 const memory=d.wasmAllocatedBytes?mib(d.wasmAllocatedBytes):'not exposed';
 const retained=d.vfs?mib(d.vfs.bytes):'n/a';
 stat.textContent=`Network ${mib(counters.network)} · Saved reads ${mib(counters.disk)} · ${counters.hits} hits · ${hud.textContent} · WASM allocated ${memory} · VFS retained ${retained}${lastError?' · '+lastError:''}`;
}
setInterval(()=>{
 if(document.hidden)return;
 toggle.hidden=!started;
 const label=toolsLabel();
 if(toggle.textContent!==label)toggle.textContent=label;
 const now=performance.now();
 const visible=[...active].filter(([p,a])=>now-a.since>200&&!p.startsWith('Next fighter:')&&(/(^|\/)(chars|stages)\//i.test(p)||p==='Fighting engine'));
 loading.hidden=!started||!panel.hidden||(!visible.length&&!nativeLoads.size);
 if(loading.hidden)lastLoadText='';
 else showLoading(loadProgress(visible));
 updateDiagnostics();
},200);
})();
/* Battle of Power Cup — native results, connected knockout tree. */
(()=>{'use strict';
let panel,content,priorTouch='',command='',roster=new Map(),chosen=new Set(),history=[],rounds=[],total=0,seeds=[],tree=[],current=null,hold=false;
const node=(tag,txt,cls)=>{const e=document.createElement(tag);if(txt!==undefined){e.textContent=txt;}if(cls){e.className=cls;}return e;};
function button(txt,fn,cls){const b=node('button',txt,cls||'');b.type='button';b.onclick=fn;return b;}
// V2.9.6 battle presentation, transition curtain and stall diagnostics.
let curtain, recovery, rotate, landscapeLocked=false, lastBeat=0, lastTick=NaN, lastProgress=0, battleVisible=false, lastRoundState=-1, battleArmedAt=0, firstHeartbeat=false,lastResourceProgress=0;
const CUP_SAVE='bop-cup-checkpoint-v420', FLIGHT_SAVE='bop-flight-v610', FLIGHT_ACTIVE='bop-flight-active-v610';
let checkpoint=null,resumePending=null,replayingCheckpoint=null,cupRules=null,flight=null,flightLog=[],lastFlightWrite=0,flightStorageWarning='',lastCinematicAt=0,flightArchiveDirty=false;
const safeRequested=new URLSearchParams(location.search).get('combatSafe')==='1';let safeNext=safeRequested;
window.BOP33SafeMode=false;
try{checkpoint=JSON.parse(localStorage.getItem(CUP_SAVE)||'null');const d=JSON.parse(localStorage.getItem(FLIGHT_SAVE)||'null');if(Array.isArray(d?.attempts)){flightLog=d.attempts.slice(-24);}const previous=JSON.parse(localStorage.getItem(FLIGHT_ACTIVE)||'null')||d?.active;if(previous){flightLog.push({...previous,status:'unclosed-after-restart',ended:Date.now()});flightLog=flightLog.slice(-24);flightArchiveDirty=true;}}catch{}
function persistCheckpoint(){try{if(checkpoint)localStorage.setItem(CUP_SAVE,JSON.stringify(checkpoint));else localStorage.removeItem(CUP_SAVE);}catch{flightStorageWarning='Device storage unavailable. Recovery may not survive a reload.';}}
function clearCheckpoint(){checkpoint=null;resumePending=null;persistCheckpoint();}
function validCheckpoint(cp){return !!cp&&['4.2.0','4.2.1','4.2.2','4.2.3','5.0.0','6.0.0','6.1.0','7.0.0','7.1.0','7.2.0','7.3.0','7.4.0','7.4.1','7.5.0','7.5.1','7.6.0','7.7.0','7.8.0','8.0.0','9.0.0','9.0.1','10.0.0',COMBAT_REV].includes(cp.version)&&Array.isArray(cp.seeds)&&cp.seeds.length>=2&&cp.seeds.length<=roster.size&&new Set(cp.seeds).size===cp.seeds.length&&cp.seeds.every(id=>Number.isInteger(id)&&roster.has(id)&&cp.keys?.[id]===(portraitKeys.get(id)||name(id)))&&[1,2,3].includes(cp.wins)&&Number.isInteger(cp.seconds)&&cp.seconds>=30&&cp.seconds<=240&&Array.isArray(cp.results)&&cp.results.length<cp.seeds.length&&cp.results.every(r=>Array.isArray(r)&&r.length===6&&r.every(Number.isInteger));}
// A retired fighter shifts the numeric indices that follow it. Replay
// results only when every participant still has a unique stable key.
function remapCup(cp){
 if(!cp||validCheckpoint(cp)||!Array.isArray(cp.seeds)||!Array.isArray(cp.results))return cp;
 const byKey=new Map(),ids=new Map();
 for(const id of roster.keys()){
  const key=portraitKeys.get(id)||name(id);
  byKey.set(key,byKey.has(key)?null:id);
 }
 for(const old of cp.seeds){
  const id=byKey.get(cp.keys?.[old]);
  if(!Number.isInteger(old)||!Number.isInteger(id))return cp;
  ids.set(old,id);
 }
 if(!cp.results.every(r=>Array.isArray(r)&&r.length===6&&r.slice(1,4).every(id=>ids.has(id))))return cp;
 if(cp.current&&(!ids.has(cp.current.a)||!ids.has(cp.current.b)))return cp;
 const restored={...cp,seeds:cp.seeds.map(id=>ids.get(id)),
  keys:Object.fromEntries([...ids].map(([old,id])=>[id,cp.keys[old]])),
  results:cp.results.map(([round,a,b,w,count,total])=>[round,ids.get(a),ids.get(b),ids.get(w),count,total]),
  current:cp.current?{...cp.current,a:ids.get(cp.current.a),b:ids.get(cp.current.b)}:null};
 return validCheckpoint(restored)?restored:cp;
}
// WASM linear memory does not shrink. Recycle only after a verified decisive Cup result.
const CUP_RECYCLE='bop-cup-memory-recycle-v1';
function memoryResumeToken(){try{return JSON.parse(sessionStorage.getItem(CUP_RECYCLE)||'null');}catch{return null;}}
function recycleCupMemory(){
 if(!validCheckpoint(checkpoint)||checkpoint.current||!checkpoint.results.length||(window.BOPAssets?.diagnostics()?.wasmAllocatedBytes||0)<1280*1024*1024)return false;
 try{
  persistCheckpoint();const saved=JSON.parse(localStorage.getItem(CUP_SAVE)||'null');
  if(JSON.stringify(saved)!==JSON.stringify(checkpoint))return false;
  sessionStorage.setItem(CUP_RECYCLE,JSON.stringify({at:saved.at,count:saved.results.length}));
  cover('Releasing game memory · tournament saved');location.reload();return true;
 }catch{return false;}
}
function arenaSuffix(id,roundStages){
 if((id===0||homeStages.some(stage=>stage.id===id))&&Array.isArray(roundStages)&&roundStages.length&&roundStages.length<=10&&
    roundStages.every(n=>n===0||homeStages.some(stage=>stage.id===n))){
  return '|arena='+[id,...roundStages].join(',');
 }
 return id && homeStages.some(stage=>stage.id===id)?'|arena='+id:'';
}
async function restoreCup(cp){
 if(preview&&!await prepareArenas([cp.stage||0,...(cp.roundStages||[])]))return;
 resumePending=structuredClone(cp);
 cupRules={wins:cp.wins,seconds:cp.seconds,stage:cp.stage||0,roundStages:cp.roundStages};
 extraMode='cup';
 command=`start|${cp.wins}|${cp.seconds}|8|manual|${cp.seeds.join(',')}`+arenaSuffix(cp.stage,cp.roundStages);
 cover('Restoring saved tournament');
 hide();
}
function resumeRecycledCup(){
 const token=memoryResumeToken();if(!token)return;
 try{sessionStorage.removeItem(CUP_RECYCLE);}catch{return;}
 if(!validCheckpoint(checkpoint)||token.at!==checkpoint.at||token.count!==checkpoint.results.length)return;
 restoreCup(checkpoint).catch(error=>{
  console.warn('Automatic Cup resume failed',error);
  content.prepend(node('p','Could not restore the tournament. Use Resume saved Cup to retry.','cup-muted'));
 });
}
function startCheckpoint(payload){const ids=payload.split(',').map(Number);if(ids.length<2||!ids.every(id=>roster.has(id))){return;}const rules=cupRules||{wins:1,seconds:240};if(replayingCheckpoint&&validCheckpoint(replayingCheckpoint)&&ids.join(',')===replayingCheckpoint.seeds.join(',')){checkpoint=replayingCheckpoint;replayingCheckpoint=null;persistCheckpoint();return;}replayingCheckpoint=null;checkpoint={version:COMBAT_REV,at:Date.now(),seeds:ids,keys:Object.fromEntries(ids.map(id=>[id,portraitKeys.get(id)||name(id)])),wins:rules.wins,seconds:rules.seconds,stage:rules.stage||0,roundStages:rules.roundStages,results:[],current:null};persistCheckpoint();}
function addCheckpointResult(x){if(!checkpoint){return;}const index=x[4]-1;if(!Number.isInteger(index)||index<0||index>=checkpoint.seeds.length-1){return;}const old=checkpoint.results[index];if(old&&old.join(',')===x.slice(0,6).join(',')){return;}checkpoint.results.splice(index,checkpoint.results.length-index,x.slice(0,6));checkpoint.current=null;persistCheckpoint();}
function persistFlight(force=false){if(!force&&performance.now()-lastFlightWrite<4000){return;}lastFlightWrite=performance.now();try{if(flightArchiveDirty){let payload=JSON.stringify({version:COMBAT_REV,schema:5,attempts:flightLog.slice(-24)});while(payload.length>950000&&flightLog.length>1){flightLog.shift();payload=JSON.stringify({version:COMBAT_REV,schema:5,attempts:flightLog});}localStorage.setItem(FLIGHT_SAVE,payload);flightArchiveDirty=false;}
 if(flight){localStorage.setItem(FLIGHT_ACTIVE,JSON.stringify(flight));}else {localStorage.removeItem(FLIGHT_ACTIVE);}}catch{flightStorageWarning='Device storage unavailable. Diagnostics may be lost after reload.';}}
function flightStart(meta={}){if(flight){flightFinish('unclosed');}window.dispatchEvent(new Event('bop-match-start'));flight={schema:5,build:flightBuild(),summary:{samples:0,states:[{},{}],stateRuns:[null,null],longestStateMs:[0,0],helperPeak:[0,0],memoryStart:null,memoryPeak:null,memoryEnd:null,gpuStart:null,gpuEnd:null,events:{}},snapshots:[],started:Date.now(),mode:competitionActive?extraMode:homeMode,match:current?.slice()||null,labels:current?[name(current[1]),name(current[2])]:[findHomeFighter(homeA)?.label,findHomeFighter(homeB)?.label],attempt:checkpoint?.current?.attempt||1,safe:!!window.BOP33SafeMode,events:[],last:{},...meta};persistFlight(true);}
function flightBuild(){const b=window.BOPVersion?.installed;return {commit:b?.commit||null,id:b?.id||null,run:b?.run||null,builtAt:b?.builtAt||null};}
function flightSample(f){const q=f.summary;if(!q){return;}const at=Date.now()-f.started;q.samples++;for(let i=0;i<2;i++){const k=i+1,st=f.last.State?.[k];if(Number.isFinite(st)){const prior=q.stateRuns[i];if(!prior||prior.state!==st){q.stateRuns[i]={state:st,at};}else {q.longestStateMs[i]=Math.max(q.longestStateMs[i],at-prior.at);}const m=q.states[i];if(Object.hasOwn(m,st)||Object.keys(m).length<128){m[st]=(m[st]||0)+1;}}q.helperPeak[i]=Math.max(q.helperPeak[i],Number(f.last.Helpers?.[k])||0);}if(q.samples===1||q.samples%5===0){const d=window.BOPAssets?.diagnostics?.();const m=d?.wasmAllocatedBytes;if(Number.isFinite(m)){q.memoryStart??=m;q.memoryPeak=Math.max(q.memoryPeak??0,m);q.memoryEnd=m;}if(d?.gpuState){q.gpuStart??=d.gpuState;q.gpuEnd=d.gpuState;}}}
function flightEvent(kind,side,value,label=''){if(!flight){return;}const v=Number(value);if(kind.startsWith('flight')){if(kind==='flightPause'&&flight.last.State){flight.snapshots.push({at:Date.now()-flight.started,...JSON.parse(JSON.stringify(flight.last))});flightSample(flight);if(flight.snapshots.length>90){flight.snapshots.splice(15,1);}}const key=kind.slice(6);if(!flight.last[key]){flight.last[key]={};}flight.last[key][side]=v;return;}if(flight.summary){const counts=flight.summary.events;if(Object.hasOwn(counts,kind)||Object.keys(counts).length<128){counts[kind]=(counts[kind]||0)+1;}}flight.events.push([Date.now()-flight.started,kind,side,Number.isFinite(v)?v:0,String(label).slice(0,120)]);if(flight.events.length>180){flight.events.splice(30,flight.events.length-180);}}
function flightFinish(status){if(!flight){return;}flight.status=status;flight.ended=Date.now();flight.lastBeat=lastTick;flight.roundState=lastRoundState;try{flight.diagnostics=window.BOPAssets?.diagnostics?.();}catch{}if(flight.summary){window.dispatchEvent(new CustomEvent('bop-match-finish',{detail:flight.summary}));const d=flight.diagnostics,m=d?.wasmAllocatedBytes;if(Number.isFinite(m)){flight.summary.memoryEnd=m;flight.summary.memoryPeak=Math.max(flight.summary.memoryPeak??0,m);}if(d?.gpuState){flight.summary.gpuEnd=d.gpuState;}}if(status!=='completed'){flight.telemetry=extraTelemetry||null;}flightLog.push(flight);flightLog=flightLog.slice(-24);flightArchiveDirty=true;flight=null;persistFlight(true);if(['completed','draw','interrupted','engine-close'].includes(status)){window.BOPAssets?.releaseBattleTransient?.();}}
function flightDownload(){const a=document.createElement('a'),url=URL.createObjectURL(new Blob([JSON.stringify({version:COMBAT_REV,checkpoint,attempts:flightLog,active:flight,warning:flightStorageWarning},null,2)],{type:'application/json'}));a.href=url;a.download='bop-flight-v610.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
window.addEventListener('pagehide',()=>{persistCheckpoint();persistFlight(true);});
window.addEventListener('error',e=>{if(flight){flightEvent('browserError',0,0,e.message||'error');persistFlight(true);}});
window.addEventListener('unhandledrejection',e=>{if(flight){flightEvent('promiseError',0,0,String(e.reason||'error'));persistFlight(true);}});
setInterval(()=>{if(flight||flightArchiveDirty)persistFlight();},4000);
function cover(message){
 if(!curtain){curtain=node('div',undefined,'bop-transition');curtain.id='bop-transition';curtain.setAttribute('role','status');curtain.append(node('small','BATTLE OF POWER / ARENA'),node('strong'),node('i'));document.body.append(curtain);}
 curtain.querySelector('strong').textContent=message;curtain.hidden=false;
}
function uncover(){if(curtain)curtain.hidden=true;}
const presentationCSS=node('style');presentationCSS.textContent=`
#bop-transition{position:fixed;inset:0;z-index:2147482999;background:radial-gradient(ellipse at top right,#23364c,#0b1018 65%);display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px;color:#f6d39a;font:800 18px system-ui;text-align:center;padding:20px}#bop-transition small{font-size:10px;letter-spacing:.22em}#bop-transition strong{font-size:clamp(20px,5vw,32px)}#bop-transition i{width:96px;height:2px;background:#e9bd77}#bop-load:not([hidden]){z-index:2147483000}#bop-transition[hidden],#bop-battle-recovery[hidden],#bop-battle-rotate[hidden]{display:none!important}
#stage #ikemen-canvas{width:min(100vw,calc(100dvh * 16 / 9));height:min(100dvh,calc(100vw * 9 / 16));object-fit:contain}
body:has(#bop-match-menu:not([hidden])) :is(#touch-controls,#touchControls,#touch-pad,#virtual-gamepad,#bop-toggle){display:none!important}
#bop-battle-recovery{position:fixed;z-index:2147482998;top:50%;left:50%;transform:translate(-50%,-50%);width:min(90vw,440px);max-height:90dvh;overflow:auto;background:#142032;border:1px solid #d9ad68;border-radius:12px;padding:18px;color:#f4f4f6;font:14px system-ui;box-shadow:0 10px 70px #000a}#bop-battle-recovery p{color:#c6d1df}#bop-battle-recovery button{margin:5px 5px 0 0;background:#26394f;border:1px solid #70839d;color:white;border-radius:6px;padding:10px;touch-action:manipulation}
`;document.head.append(presentationCSS);
let battleExitButton=null,battleExitPending=false,battleExitSent=false,battleExitTimer=0,matchMode='',touchPad=null;
const touchPointers=new Map();window.BOP422TouchMask=0;let skipTapUntil=0;
window.BOP423IntroTap=()=>{const pressed=skipTapUntil>performance.now();skipTapUntil=0;return pressed;};
function releaseTouch(){touchPointers.clear();window.BOP422TouchMask=0;skipTapUntil=0;touchPad?.querySelectorAll('.pressed').forEach(e=>e.classList.remove('pressed'));}
function syncTouch(){
 const mask=window.BOP422TouchMask=[...touchPointers.values()].reduce((a,b)=>a|b,0);
 touchPad?.querySelectorAll('.bop-dpad span').forEach((el,i)=>el.classList.toggle('pressed',!!(mask&[1,4,0,8,2][i])));
}
function makeTouchPad(){const p=node('div');p.id='bop-touch-pad';p.hidden=true;const style=node('style');style.textContent=`#bop-touch-pad[hidden]{display:none!important}#bop-touch-pad{position:fixed;inset:0;pointer-events:none;z-index:2147482996;--pad:min(36vw,158px)}#bop-touch-pad button,#bop-touch-pad .bop-dpad{touch-action:none;user-select:none;-webkit-user-select:none;pointer-events:auto;color:#efedf1;background:#14151dc0;border:1px solid #85879465;font:750 15px system-ui;box-shadow:0 2px 12px #0007}#bop-touch-pad .bop-dpad{position:absolute;bottom:calc(max(16px,env(safe-area-inset-bottom)) + 34px);left:12px;width:var(--pad);height:var(--pad);border-radius:50%;display:grid;grid-template:repeat(3,1fr)/repeat(3,1fr);place-items:center;font-size:22px}#bop-touch-pad .bop-actions{position:absolute;right:12px;bottom:calc(max(16px,env(safe-area-inset-bottom)) + 34px);display:grid;grid-template-columns:repeat(3,min(13vw,54px));gap:4px;transform:rotate(-12deg)}#bop-touch-pad button{border-radius:50%;aspect-ratio:1;transform:rotate(12deg)}#bop-touch-pad button.pressed{background:#80c8ff;color:#121923}#bop-touch-pad .bop-start{position:absolute;top:calc(env(safe-area-inset-top,0px) + 22px);left:50%;transform:translateX(-50%);aspect-ratio:auto;border-radius:22px;padding:10px 20px;font-size:12px}@media(orientation:landscape){#bop-touch-pad{--pad:min(25vh,130px)}#bop-touch-pad .bop-actions{grid-template-columns:repeat(3,min(12vh,48px))}}`;document.head.append(style);
const d=node('div',undefined,'bop-dpad');d.setAttribute('aria-label','Movement pad');for(const [txt,row,col] of [['▲',1,2],['◀︎',2,1],['○',2,2],['▶︎',2,3],['▼',3,2]]){const a=node('span',txt);a.style.gridArea=`${row}/${col}`;d.append(a);}const pos=e=>{const r=d.getBoundingClientRect(),x=(e.clientX-r.left-r.width/2)/(r.width/2),y=(e.clientY-r.top-r.height/2)/(r.height/2);return (y<-.2?1:0)|(y>.2?2:0)|(x<-.2?4:0)|(x>.2?8:0);};const release=e=>{touchPointers.delete(e.pointerId);syncTouch();};d.onpointerdown=e=>{e.preventDefault();d.setPointerCapture(e.pointerId);touchPointers.set(e.pointerId,pos(e));syncTouch();};d.onpointermove=e=>{if(touchPointers.has(e.pointerId)){e.preventDefault();touchPointers.set(e.pointerId,pos(e));syncTouch();}};d.onpointerup=d.onpointercancel=d.onlostpointercapture=release;p.append(d);const cluster=node('div',undefined,'bop-actions');const key=(label,bit,cls='')=>{const b=button(label,()=>{},cls);b.setAttribute('aria-label',label);b.onpointerdown=e=>{e.preventDefault();b.setPointerCapture(e.pointerId);touchPointers.set(e.pointerId,1<<bit);if(bit>=4&&bit<=10){skipTapUntil=performance.now()+500;}b.classList.add('pressed');syncTouch();};b.onpointerup=b.onpointercancel=b.onlostpointercapture=e=>{release(e);b.classList.remove('pressed');};return b;};for(const [label,bit] of [['X',7],['Y',8],['Z',9],['A',4],['B',5],['C',6]]){cluster.append(key(label,bit));}p.append(cluster,key('START',10,'bop-start'));document.body.append(p);return p;}
let controlsToggle,hideSpectatorControls=false,matchMenu,matchDrawer;
function closeMatchMenu(){
 if(matchDrawer?.open)matchDrawer.close();
 matchMenu?.setAttribute('aria-expanded','false');
}
function makeMatchMenu(){
 matchDrawer=node('dialog');
 matchDrawer.id='bop-match-drawer';
 matchDrawer.setAttribute('aria-label','Match menu');
 matchMenu=button('',()=>{
  if(!battleVisible||battleExitPending||window.BOPModalOpen?.())return;
  releaseTouch();
  matchDrawer.showModal();
  matchMenu.setAttribute('aria-expanded','true');
 });
 matchMenu.id='bop-match-menu';
 matchMenu.setAttribute('aria-label','Match menu');
 matchMenu.setAttribute('aria-controls',matchDrawer.id);
 matchMenu.setAttribute('aria-haspopup','dialog');
 matchMenu.setAttribute('aria-expanded','false');
 matchMenu.append(modeSymbol('sliders'));
 const header=node('header'),close=button('×',closeMatchMenu);
 close.setAttribute('aria-label','Close match menu');
 header.append(node('strong','Match menu'),close);
 controlsToggle=button('',()=>{
  hideSpectatorControls=!hideSpectatorControls;
  updateTouch();
 });
 controlsToggle.id='bop-controls-toggle';
 controlsToggle.setAttribute('aria-controls','bop-touch-pad');
 rotate=button('Landscape view',async()=>{
  try{
   if(landscapeLocked){unlockBattle();return;}
   if(!document.fullscreenElement&&document.documentElement.requestFullscreen)await document.documentElement.requestFullscreen();
   if(!screen.orientation?.lock)throw new Error('unsupported');
   await screen.orientation.lock('landscape');
   landscapeLocked=true;
   rotate.textContent='Unlock orientation';
   if(!battleVisible)unlockBattle();
  }catch{rotate.textContent='Rotate phone for larger view';}
 });
 rotate.id='bop-battle-rotate';
 battleExitButton=button('Exit match',requestBattleExit);
 battleExitButton.id='bop-battle-exit';
 battleExitButton.setAttribute('aria-label','Exit current match');
 matchDrawer.append(header,controlsToggle,rotate);
 const settings=document.getElementById('bop-toggle');
 if(settings)matchDrawer.append(button('Settings',()=>settings.click()));
 matchDrawer.append(battleExitButton);
 window.addEventListener('keydown',e=>{
  if(matchDrawer.open&&e.key==='Escape'){
   e.preventDefault();e.stopImmediatePropagation();closeMatchMenu();
  }
 },true);
 matchDrawer.addEventListener('cancel',e=>{e.preventDefault();closeMatchMenu();});
 matchDrawer.addEventListener('click',e=>{
  const rect=matchDrawer.getBoundingClientRect();
  if(e.target.closest('button')||e.clientX<rect.left||e.clientY>rect.bottom)closeMatchMenu();
 },true);
 document.body.append(matchMenu,matchDrawer);
}
function updateTouch(){
 const playing=battleVisible&&!battleExitPending;
 const watching=playing&&(competitionActive||matchMode==='watch');
 if(matchMenu)matchMenu.hidden=!playing;
 if(controlsToggle){
  controlsToggle.hidden=!watching;
  controlsToggle.textContent=hideSpectatorControls?'Show controls':'Hide controls';
  controlsToggle.setAttribute('aria-expanded',String(!hideSpectatorControls));
 }
 const visible=playing&&!(watching&&hideSpectatorControls);
 if(visible&&!touchPad)touchPad=makeTouchPad();
 if(touchPad)touchPad.hidden=!visible;
 if(!visible)releaseTouch();
}
window.addEventListener('blur',releaseTouch);document.addEventListener('visibilitychange',releaseTouch);document.addEventListener('pointerdown',e=>{if(window.BOPModalOpen?.())releaseTouch();},true);
async function requestBattleExit(){if(!battleVisible||battleExitPending){return;}releaseTouch();if(!await BOPConfirm(competitionActive?'Leave this match? You can retry it or end the competition.':'Exit this match and return to the arena?','Exit match','Exit match')){return;}if(!battleVisible||battleExitPending){return;}battleExitPending=true;battleExitSent=false;flightEvent('userExitRequested',0,0);persistFlight(true);battleExitButton.textContent='Exiting…';battleExitButton.disabled=true;updateTouch();cover('Returning to arena');clearTimeout(battleExitTimer);battleExitTimer=setTimeout(()=>{if(!battleExitPending){return;}flightFinish('interrupted');persistCheckpoint();location.reload();},4500);}
function battleControls(on){const was=battleVisible;battleVisible=on;
 if(!on)window.BOPLive?.end();
 if(on&&!was){
  window.BOPLive?.begin({
   final:competitionActive&&extraMode==='cup'&&current?.[0]===tree.length,
   fighters:homeRoster.map(f=>({...f,accent:(universeMarks.get(f.universe)||allMark)[0]})),
   effects:directorFX, catalog:loadAbilityCatalog,
   audio:()=>directorSound?directorAudio:null,
   watching:competitionActive||matchMode==='watch'
  });
  battleArmedAt=performance.now();firstHeartbeat=false;lastBeat=lastProgress=lastResourceProgress=battleArmedAt;lastTick=Number.NaN;lastRoundState=-1;
 }
 if(!on){
  clearTimeout(battleExitTimer);battleExitPending=false;battleExitSent=false;matchMode='';updateTouch();closeMatchMenu();
 if(was){const tools=document.getElementById('bop-tools');if(tools)tools.hidden=true;}
 if(battleExitButton){battleExitButton.disabled=false;battleExitButton.textContent='Exit match';}
 battleArmedAt=0;lastResourceProgress=0;firstHeartbeat=false;lastBeat=0;lastTick=NaN;lastProgress=0;lastRoundState=-1;if(recovery){recovery.hidden=true;}return;}
 if(!matchMenu)makeMatchMenu();
 updateTouch();
}
function unlockBattle(){if(landscapeLocked){try{screen.orientation?.unlock?.();}catch{}landscapeLocked=false;if(rotate)rotate.textContent='Landscape view';}}
function battleHeartbeat(state,tick){if(!battleVisible&&panel&&!panel.hidden){return;}const now=performance.now();if(!battleVisible){battleControls(true);}if(!firstHeartbeat){firstHeartbeat=true;if(!flight){flightStart();}flightEvent('firstHeartbeat',0,tick);}lastBeat=now;if(flight){flight.last.tick=tick;flight.last.roundState=state;flight.last.heartbeatAt=Date.now();if(flight.lastRecordedTick!==tick&&(!Number.isFinite(flight.lastRecordedTick)||Math.abs(tick-flight.lastRecordedTick)>=90)){flightEvent('heartbeat',state,tick);flight.lastRecordedTick=tick;}}if(tick!==lastTick||state!==lastRoundState){lastProgress=now;lastTick=tick;lastRoundState=state;}if(recovery&&!recovery.hidden&&['heartbeat','startup'].includes(recovery.dataset.reason)){recovery.hidden=true;}}
function rescue(reason,detail){if(!battleVisible){return;}closeMatchMenu();uncover();if(!recovery){recovery=node('section');recovery.id='bop-battle-recovery';recovery.setAttribute('role','dialog');document.body.append(recovery);}if(!recovery.hidden&&recovery.dataset.reason===reason&&recovery.childNodes.length){return;}recovery.dataset.reason=reason;flightEvent('watchdog',0,0,reason);persistFlight(true);const canResume=!!checkpoint&&competitionActive&&extraMode==='cup';recovery.replaceChildren(node('strong','Battle needs attention'),node('p',detail),node('p',canResume?'Your completed Cup results are saved. Restart, open Competitions, and choose Resume saved Cup. The unfinished match will replay.':'Completed results are retained. The current non-Cup competition may need to restart.'),button('Wait / continue',()=>{recovery.hidden=true;lastBeat=lastProgress=battleArmedAt=performance.now();}),button('Export flight recorder',flightDownload),button('Restart in safe mode',async()=>{if(!await BOPConfirm('Restart with lower rendering quality and conservative native AI for the next match?')){return;}flightFinish('safe-restart');persistCheckpoint();const u=new URL(location.href);u.searchParams.set('render','low');u.searchParams.set('glcache','0');u.searchParams.set('combatSafe','1');location.replace(u.href);}));recovery.hidden=false;}
setInterval(()=>{if(!battleVisible||document.hidden||panel&&!panel.hidden){return;}const now=performance.now(),loading=document.getElementById('bop-load'),isLoading=loading&&!loading.hidden;const foreground=[...(window.BOPAssets?.active||[])].filter(([p,a])=>a.source==='network'&&!p.startsWith('Next fighter:')&&(/(^|\/)(chars|stages)\//i.test(p)||p==='Fighting engine'));for(const [,a] of foreground){lastResourceProgress=Math.max(lastResourceProgress,a.progressAt||0);}if(!firstHeartbeat){const recent=foreground.length>0&&now-lastResourceProgress<50000;if(recent){if(recovery&&!recovery.hidden&&recovery.dataset.reason==='startup'){recovery.hidden=true;}return;}if(now-Math.max(battleArmedAt,lastResourceProgress)>(isLoading?150000:35000)){rescue('startup','No native battle heartbeat or resource progress received. The matchup may have stalled before the first frame.');}return;}if(now-lastBeat>(isLoading?150000:20000)){rescue('heartbeat','The engine has not produced a battle heartbeat.');}else if(lastRoundState===2&&now-lastProgress>35000){rescue('progress','Battle time has not changed for 35 seconds. This may be a native pause or stalled character state.');}else if(lastRoundState!==2&&now-lastProgress>60000){rescue('transition','The round transition has not progressed for 60 seconds.');}},2000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&battleVisible)lastBeat=lastProgress=battleArmedAt=performance.now();});
document.getElementById('ikemen-canvas')?.addEventListener('webglcontextlost',()=>rescue('graphics','The graphics context was lost. Restart in safe mode to reduce graphics memory usage.'));

function name(id){return id===null||id===undefined?'To be decided':roster.get(Number(id))||('Fighter '+id);}

const portraitKeys=new Map();
function portrait(key,label){const safe=String(key||'').toLowerCase();const fallback=()=>node('div',String(label||'?').split(/\s+/).map(x=>x[0]).slice(0,2).join('').toUpperCase()||'?','arena-portrait fallback');if(!/^[a-z0-9_-]+$/.test(safe)){return fallback();}const img=node('img',undefined,'arena-portrait');img.alt='';img.decoding='async';img.loading='lazy';img.src='bop-ui/'+safe+'.webp';img.onerror=()=>{img.replaceWith(fallback());};return img;}
// Each universe has an original emblem and an accent in the same soft colour range.
// Keys and paths are static. Roster names are always inserted as text.
const universeMarks=new Map([
 ['Baki', ['#ed383f','M8 25V11l4-1 1 7V7l4-1 1 10V5h5v11l1-9 5 1v9l3-5 4 3-6 13-5 7H14Z','#631633']],
 ['Ben 10',['#8bdb22','M4 20a16 16 0 1 0 32 0 16 16 0 1 0-32 0M10 10h20L20 20l10 10H10l10-10Z','#127653']],
 ['Bleach',['#008ad7','M20 2 35 9l-3 15-7 11-5 3-5-3-7-11L5 9Zm-11 9 4 9 6 1-2-5Zm22 0-8 5-2 5 6-1ZM16 25l4 9 4-9Z','#ff5030']],
 ['Crossover',['#8076ff','M6 3l24 24 4-4 3 3-5 5 5 5-2 2-6-5-4 4-3-3 4-4L3 8Zm28 0 3 5-23 22 4 4-3 3-4-4-6 5-2-2 5-5-5-5 3-3 4 4Z','#00cbbc']],
 ['DC',['#2661da','M1 8h10l8 5v14l-8 5H1Zm6 6v12h3l3-2v-8l-3-2ZM38 9v6l-7-2-4 4v6l4 4 7-2v6l-9 2-8-7V14l8-7Z','#09196b']],
 ['Demon Slayer',['#0bb498','M5 5h10v10H5Zm20 0h10v10H25ZM15 15h10v10H15ZM5 25h10v10H5Zm20 0h10v10H25Z','#182d46']],
 ['Dragon Ball',['#ff9515','M20 1 25 13l14 1-11 9 4 14-12-8-12 8 4-14-11-9 14-1Z','#e43210']],
 ['Fullmetal Alchemist',['#d92b46','M17 3h6v6h9v5h-9v23h-6V14H8V9h9ZM5 14l10 5v6l-7-4Zm30 0-10 5v6l7-4Z','#192e4a']],
 ['God of War',['#c12e31','M2 35v-6h6C-4 15 7 3 20 3s24 12 12 26h6v6H24v-7C37 14 25 9 20 9S3 14 16 28v7Z','#e3ba54']],
 ['Journey to the West',['#f1bb37','M3 30l25-1c15-3 10-16 3-16-5-14-20-9-20 1C-1 11-2 25 9 25h12v-4H10c-7-2-1-7 5-2-2-14 15-12 12-1 9-3 10 9 0 8Z','#b1420f']],
 ['Jujutsu Kaisen',['#7543e4','M1 20Q20-5 39 20 20 45 1 20Zm9 0a10 10 0 1 0 20 0 10 10 0 1 0-20 0m5 0a5 5 0 1 0 10 0 5 5 0 1 0-10 0','#e84899']],
 ['King of Fighters',['#f85832','M4 30h32v5H4ZM1 9l11 9 8-14 8 14 11-9-4 18H5Z','#272c9c']],
 ['Marvel',['#f53040','M3 33V7h8l9 14 9-14h8v26h-7V19L20 34 10 19v14Z','#790024']],
 ['Naruto',['#ff6815','M3 31C12 23 4 8 21 7L36 2l-5 9c10 19-14 31-22 20Zm8-4c12 10 26-4 17-14-7-6-17 1-13 8 1 5 10 4 8-1l-4 1c-1-5 7-6 8-1 1 9-9 11-16 7Z','#693ccf']],
 ['One Piece',['#0099d8','M18 2h4v12h10v4H22v13c5-1 8-4 9-8l-5 1 8-9 5 12-4-2c-1 7-8 11-15 13C13 36 6 32 5 25l-4 2 5-12 8 9-5-1c1 4 4 7 9 8V18H8v-4h10Z','#f0bf25']],
 ['One Punch Man',['#e9bb14','M21 2 13 18 2 20l10 6-3 11 13-8 10 4-2-9 9-9-13 1Z','#c92732']],
 ['Solo Leveling',['#5747fb','M20 1 27 17 38 8l-7 20-11 11L9 28 2 8l11 9Zm0 13-4 10 4 7 4-7Z','#00c8ee']],
 ['Sonic',['#0566ff','M4 26h10C5 14 18 4 34 8L23 2c-14 2-18 5-20 10h8L2 19h7Zm12 3Q34 28 37 13 39 30 21 37Z','#08bbee']],
 ['Street Fighter',['#ed4117','M22 2h13L23 15h12L9 39l8-18H6ZM3 7h12l-4 5H1Z','#ffca25']]
]);
const allMark=['#78c8ff','M3 3h15v15H3Zm19 0h15v15H22ZM3 22h15v15H3Zm19 0h15v15H22Z'];
const titleLogos=new Set(['Baki','Ben 10','Bleach','DC','Demon Slayer','Dragon Ball','Fullmetal Alchemist',
 'Jujutsu Kaisen','Marvel','Naruto','One Piece','One Punch Man','Solo Leveling']);
function universeColors(el,group){
 const [accent,,secondary]=universeMarks.get(group)||allMark;
 el.style.setProperty('--accent',accent);
 el.style.setProperty('--secondary',secondary||'#1661b9');
}
function markUniverse(el,group){
 const [,path]=universeMarks.get(group)||allMark;
 universeColors(el,group);
 const badge=node('span',undefined,'universe-mark');
 badge.setAttribute('aria-hidden','true');
 badge.innerHTML='<svg viewBox="0 0 40 40" fill="currentColor" fill-rule="evenodd"><path d="'+path+'"/></svg>';
 if(titleLogos.has(group)){
  const logo=node('img');
  logo.alt='';
  logo.src='bop-ui/glacier/logos/'+group.toLowerCase().replaceAll(' ','-')+'.webp';
  logo.onerror=()=>{badge.classList.remove('series-logo');logo.remove();};
  badge.classList.add('series-logo');
  badge.append(logo);
 }else if(group)badge.classList.add('original-crest');
 el.prepend(badge);
}
function universeFilter(groups){
 const s=node('select');
 s.setAttribute('aria-label','Filter by universe');
 s.append(new Option('All universes',''));
 for(const group of [...new Set(groups)].sort((a,b)=>a.localeCompare(b,'en'))){
  s.append(new Option(group,group));
 }
 return s;
}
function fillFighterCard(card,art,label,group){card.dataset.universe=group;universeColors(card,group);const info=node('div',undefined,'arena-info');info.append(node('strong',label),node('small',group));const check=node('span','✓','arena-check');check.setAttribute('aria-hidden','true');card.append(art,info,check);return check;}
// Append small batches as the viewport approaches the end. Searching
// always covers the entire roster, including cards not mounted yet.
let rosterObserver;
function rosterList(rows,grid,draw,refresh,universe){
 rosterObserver?.disconnect();
 const bar=node('div',undefined,'cup-row roster-search'),search=node('input'),status=node('span',undefined,'cup-muted');
 search.type='search';search.placeholder=universe?'Search':'Search fighters or universe';search.setAttribute('aria-label','Search fighters');search.style.minWidth='0';search.style.flex='1';
 status.setAttribute('aria-live','polite');
 let matches=[],shown=0;
 const batchSize=48;
 const observer=typeof IntersectionObserver==='function'?new IntersectionObserver(entries=>{
  if(!grid.isConnected||rosterObserver!==observer)return;
  if(entries.some(e=>e.isIntersecting&&e.target===grid.lastElementChild))append();
 },{rootMargin:'500px'}):null;
 rosterObserver=observer;
 function append(){
  observer?.disconnect();
  const end=observer?Math.min(shown+batchSize,matches.length):matches.length;
  draw(matches.slice(shown,end));
  shown=end;
  refresh();
  paintLocks();
  if(shown<matches.length&&grid.lastElementChild)observer.observe(grid.lastElementChild);
 }
 function render(){
  const q=search.value.trim().toLowerCase();
  matches=rows.filter(r=>(!universe?.value||r.universe===universe.value)&&(!q||r.search.toLowerCase().includes(q)));
  shown=0;
  grid.replaceChildren();
  draw([],true);
  if(universe)status.classList.toggle('no-results',rows.length>0&&!matches.length);
  status.textContent=matches.length?matches.length+' fighters':'No matching fighters';
  const viewport=grid.parentElement;
  const scrollable=viewport?.classList.contains('select-scroll');
  if(scrollable)viewport.scrollTop=0;
  else if(viewport?.parentElement?.scrollTop>grid.offsetTop-bar.offsetHeight){
   // A sticky competition search can be used several screens into the roster.
   const lineup=viewport.querySelector('.lineup-banner');
   viewport.parentElement.scrollTop=Math.max(0,grid.offsetTop-bar.offsetHeight-(lineup?.offsetHeight||0));
  }
  append();
  // Fill a tall viewport or restore a deep scroll position in finite batches.
  if(!observer||!viewport)return;
  const target=(scrollable?homeScroll:0)+viewport.clientHeight;
  for(let offset=shown;offset<matches.length;offset+=batchSize){
   if(grid.scrollHeight>=target)break;
   append();
  }
 }
 search.oninput=render;bar.append(search,status);
 if(universe){universe.onchange=render;bar.prepend(modeSymbol('search'));bar.append(universe);BOPOptionPicker(universe,'Filter by universe',markUniverse);}
 return {bar,render};
}
function portraitFor(id){const label=name(id);return portrait(portraitKeys.get(Number(id))||label.toLowerCase().replace(/[^a-z0-9_-]/g,''),label);}
function teamArt(ids){const art=node('div',undefined,'arena-team-art'+(ids.length>1?' duo':''));for(const id of ids){if(id!==null&&id!==undefined){art.append(portraitFor(id));}}return art;}
function portraitForName(label){for(const [id,n] of roster){if(n===label){const a=portraitFor(id);a.classList.add('arena-stat-art');return a;}}const a=node('div',String(label).slice(0,2).toUpperCase(),'arena-portrait fallback arena-stat-art');return a;}
function metric(percent){const bar=node('div',undefined,'arena-metric'),fill=node('i');fill.style.width=Math.max(0,Math.min(100,percent))+'%';bar.append(fill);return bar;}
function mount(){if(panel){return;}const css=node('style');css.textContent=`
#bop-cup-ui .roster-search input{background:#101e31;color:#fff;border:1px solid #536a84;border-radius:7px;font:14px system-ui;padding:8px 10px}
#bop-cup-ui .roster-search input::placeholder{color:#b2c3d9}
#bop-cup-ui .arena-fighter{content-visibility:auto;contain-intrinsic-size:120px 140px}
#bop-cup-ui .arena-fighter .download-lock{display:none}
#bop-cup-ui .needs-download .download-lock{display:grid;place-items:center;position:absolute;top:6px;left:6px;width:26px;height:26px;border:1px solid #f3cb82;border-radius:50%;background:#091321e8;color:#ffda91;pointer-events:none}
.download-lock:before,.download-lock:after{content:"";position:absolute}
.download-lock:before{width:7px;height:8px;border:2px solid;border-radius:6px 6px 0 0;top:5px;animation:lock-pulse 2.8s ease-in-out infinite}
.download-lock:after{width:14px;height:10px;background:currentColor;top:12px;border-radius:2px}
@keyframes lock-pulse{50%{transform:translateY(-2px)}}
@media(prefers-reduced-motion:reduce){.download-lock:before{animation:none}}
.download-dialog progress{display:block;width:100%;margin:18px 0}

#bop-cup-ui{position:fixed;inset:0;z-index:2147483000;background:radial-gradient(ellipse at 85% 0%,#243246 0,transparent 55%),#0b1018;color:#f4f4f6;font:14px system-ui,sans-serif;overflow:auto;overscroll-behavior:contain;touch-action:pan-x pan-y;padding:clamp(12px,3vw,30px);box-sizing:border-box;--gold:#edbd78;--muted:#9baabe;--line:#35455b}
#bop-cup-ui *{box-sizing:border-box}#bop-cup-ui[hidden],#bop-cup-ui [hidden]{display:none!important}#bop-cup-ui .cup-shell{max-width:1200px;margin:auto}#bop-cup-ui h1{font-size:clamp(24px,5vw,42px);line-height:1.08;margin:10px 0;letter-spacing:-.045em}#bop-cup-ui h2{font-size:18px;margin:20px 0 8px}#bop-cup-ui p{color:var(--muted);margin:8px 0 14px;line-height:1.45}#bop-cup-ui .cup-kicker{color:var(--gold);font-size:10px;font-weight:750;letter-spacing:.22em}#bop-cup-ui button,#bop-cup-ui select,#bop-cup-ui input[type=number]{color:#f5f5f7;background:#182230;border:1px solid #435369;border-radius:7px;padding:11px 13px;font:inherit;touch-action:manipulation}#bop-cup-ui button.primary{background:var(--gold);color:#111720;border-color:var(--gold);font-weight:750}#bop-cup-ui button:disabled{opacity:.4}#bop-cup-ui .cup-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(144px,1fr));gap:8px;margin:12px 0 20px}#bop-cup-ui .cup-fighter{display:flex;align-items:center;gap:9px;padding:14px 11px;border:1px solid #33445b;border-radius:8px;background:#141e2c;min-width:0;cursor:pointer}#bop-cup-ui .cup-fighter:has(input:checked){border-color:var(--gold);background:#322b27}#bop-cup-ui input[type=checkbox]{width:19px;height:19px;accent-color:var(--gold);flex-shrink:0}#bop-cup-ui .cup-row{display:flex;align-items:center;flex-wrap:wrap;gap:9px;margin:10px 0}#bop-cup-ui .cup-row label{display:flex;flex-direction:column;gap:5px;color:var(--muted);font-size:12px;flex:1;min-width:110px}#bop-cup-ui .cup-muted{color:var(--muted);font-size:12px}#bop-cup-ui .cup-gold{color:var(--gold);font-weight:700}#bop-cup-ui .cup-progress{height:4px;background:#253244;border-radius:4px;overflow:hidden;margin:10px 0 17px}#bop-cup-ui .cup-progress>div{height:100%;background:var(--gold)}
#bop-cup-ui .cup-matchup{display:grid;grid-template-columns:minmax(0,1fr) 34px minmax(0,1fr);align-items:center;gap:9px;border:1px solid #44536a;border-radius:10px;padding:12px;background:linear-gradient(105deg,#172c43,#131b28 50%,#3a2628);margin:12px 0}#bop-cup-ui .cup-side{min-width:0;font-size:clamp(15px,3.5vw,23px);font-weight:750;overflow-wrap:anywhere}#bop-cup-ui .cup-side:last-child{text-align:right}#bop-cup-ui .cup-side small{display:block;font-size:10px;color:#aabbd0;letter-spacing:.12em;margin-bottom:5px}#bop-cup-ui .cup-vs{color:var(--gold);font-style:italic;font-weight:900;text-align:center;font-size:19px}
#bop-cup-ui .cup-bracket-scroll{overflow:auto;max-height:min(64dvh,720px);border:1px solid #35435a;border-radius:9px;background:#0c131e;touch-action:pan-x pan-y;overscroll-behavior:contain;scrollbar-color:#6a788b #172230;position:relative}#bop-cup-ui .cup-board{position:relative;min-width:100%;isolation:isolate}#bop-cup-ui .cup-line{position:absolute;background:#455974;pointer-events:none;z-index:0}#bop-cup-ui .cup-line.won{background:#bb9051}#bop-cup-ui .cup-coltitle{position:absolute;color:#c4cfdf;font-size:10px;font-weight:750;letter-spacing:.1em;text-transform:uppercase;padding:0 2px}#bop-cup-ui .cup-tile{position:absolute;background:#141e2c;border:1px solid #384a61;border-radius:7px;overflow:hidden;z-index:1;box-shadow:0 5px 12px #0003}#bop-cup-ui .cup-tile.active{border-color:var(--gold);box-shadow:0 0 0 1px #edbd7866,0 0 20px #edbd7819}#bop-cup-ui .cup-tile.done{border-color:#776445}#bop-cup-ui .cup-tile-head{height:20px;display:flex;align-items:center;justify-content:space-between;background:#202d3f;color:#b3c0d1;padding:0 7px;font-size:9px;font-weight:700;letter-spacing:.05em}#bop-cup-ui .cup-tile.active .cup-tile-head{background:#4a3c29;color:#f6d494}#bop-cup-ui .cup-slot{height:29px;padding:0 7px;display:flex;align-items:center;justify-content:space-between;gap:4px;font-size:12px;border-top:1px solid #27364a}#bop-cup-ui .cup-slot span:first-child{min-width:0;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}#bop-cup-ui .cup-slot.win{background:#3b3326;color:#f4cc8a;font-weight:750}#bop-cup-ui .cup-slot.lost{color:#77869b}#bop-cup-ui .cup-slot.pending{color:#708096;font-style:italic}#bop-cup-ui .cup-mark{font-size:9px;font-weight:800;letter-spacing:.04em;flex-shrink:0}#bop-cup-ui .cup-champion{padding:23px 15px;text-align:center;background:radial-gradient(ellipse at top,#574329,#19202a 70%);border:1px solid #b58b4e;border-radius:10px;margin:12px 0}#bop-cup-ui .cup-trophy{font-size:43px;line-height:1.1}#bop-cup-ui .cup-champion strong{display:block;color:#ffdb98;font-size:clamp(24px,6vw,40px);overflow-wrap:anywhere}#bop-cup-ui .cup-toolbar{display:flex;gap:8px;align-items:center;justify-content:space-between;flex-wrap:wrap;margin:10px 0}#bop-cup-ui .cup-toolbar button{font-size:11px;padding:7px 9px}#bop-cup-ui .cup-actions{display:flex;justify-content:flex-end;gap:10px;flex-wrap:wrap;margin-top:15px}
@media(max-width:520px){#bop-cup-ui .cup-bracket-scroll{max-height:64dvh}#bop-cup-ui .cup-fighter{padding:12px 8px}#bop-cup-ui button.primary{flex:1}#bop-cup-ui .cup-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
/* Arena Interface — live DOM only while a competition screen is open. */
#bop-cup-ui{--gold:#ffca71;--muted:#a4b4cb;--line:#35435e;background:linear-gradient(110deg,#070c18f5 0%,#0b1424eb 48%,#101526e8 100%),url('bop-ui/arena.webp') center/cover fixed;color:#f4f7ff;padding:clamp(12px,2.4vw,32px);font:14px system-ui,sans-serif;scrollbar-color:#576983 #0c1422}
#bop-cup-ui .cup-shell{max-width:1280px;position:relative;min-height:100%;padding-bottom:12px}
#bop-cup-ui .cup-kicker{color:#ffc66e;font-size:10px;font-weight:850;letter-spacing:.23em;text-transform:uppercase}
#bop-cup-ui h1{font-size:clamp(26px,5vw,50px);font-style:italic;text-transform:uppercase;letter-spacing:-.055em;line-height:.98;margin:10px 0 8px;font-weight:950;text-shadow:0 3px 24px #0008}
#bop-cup-ui h2{font-size:15px;text-transform:uppercase;letter-spacing:.12em;font-weight:850;margin:22px 0 10px;color:#d9e6f9}
#bop-cup-ui p{font-size:13px;line-height:1.45;margin:7px 0 12px}
#bop-cup-ui .arena-top{display:flex;justify-content:space-between;gap:12px;align-items:center;border-bottom:1px solid #65718b55;padding:0 0 10px}
#bop-cup-ui .arena-live{display:flex;align-items:center;gap:6px;color:#cad8ef;font-size:10px;letter-spacing:.12em;font-weight:800;white-space:nowrap}
#bop-cup-ui .arena-live:before{content:'';width:7px;height:7px;background:#ffca71;box-shadow:0 0 12px #ffba57;border-radius:50%}
#bop-cup-ui button,#bop-cup-ui select,#bop-cup-ui input[type=number]{border:1px solid #546581;background:#172336;color:#f3f6fc;border-radius:5px;font-weight:650;min-height:40px;transition:background .16s,border-color .16s,transform .16s}
#bop-cup-ui button:focus-visible,#bop-cup-ui label:focus-within,#bop-cup-ui summary:focus-visible{outline:2px solid #fff;outline-offset:2px}
#bop-cup-ui button:not(:disabled):active{transform:scale(.97)}
#bop-cup-ui button.primary{background:linear-gradient(115deg,#ffda91,#ffad4e);color:#16101a;border:0;border-radius:4px;font-weight:900;text-transform:uppercase;letter-spacing:.045em;box-shadow:0 4px 20px #ff9d3a30;padding:12px 22px}
#bop-cup-ui button.primary:disabled{box-shadow:none;opacity:.42}
#bop-cup-ui .arena-modes{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:9px;margin:12px 0 8px}
#bop-cup-ui .arena-roster{display:grid;grid-template-columns:repeat(auto-fill,minmax(110px,1fr));gap:8px;margin:10px 0 16px}
#bop-cup-ui .arena-fighter{position:relative;overflow:hidden;isolation:isolate;cursor:pointer;transition:border-color .15s,box-shadow .15s,transform .15s}
#bop-cup-ui .arena-info strong{display:block;font-weight:900;font-size:clamp(11px,1.6vw,15px);text-transform:uppercase;line-height:1.05;overflow-wrap:anywhere}
#bop-cup-ui .arena-fighter input{position:absolute;opacity:0;width:1px;height:1px}
#bop-cup-ui .arena-fighter .arena-check{position:absolute;right:7px;top:7px;width:21px;height:21px;border:1px solid #a8b8ce;background:#0d1729c9;border-radius:4px;display:grid;place-items:center;color:transparent;font-weight:950;font-size:13px}
#bop-cup-ui .arena-fighter:active{transform:scale(.97)}
#bop-cup-ui .arena-portrait{display:block;object-fit:contain;width:100%;height:100%;color:#7e91ac;text-align:center;font-weight:900;font-style:italic;line-height:1.1}
#bop-cup-ui .arena-portrait.fallback{display:grid;place-items:center;background:linear-gradient(140deg,#253b54,#141c2d);font-size:28px;letter-spacing:-.07em}
#bop-cup-ui .arena-controlbar{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin:10px 0}
#bop-cup-ui .arena-controlbar .cup-row{margin:0;gap:6px}
#bop-cup-ui .arena-controlbar button{padding:7px 10px;min-height:34px;font-size:12px}
#bop-cup-ui .arena-controlbar input{width:55px;padding:7px;min-height:34px}
#bop-cup-ui .arena-count{font-weight:800;color:#ffd48d;margin:0!important;letter-spacing:.025em}
#bop-cup-ui .arena-options{border:1px solid #455674;background:#0c1627b8;border-radius:6px;padding:12px;margin:8px 0 14px}
#bop-cup-ui .arena-options summary{cursor:pointer;color:#d6e3f7;font-size:12px;font-weight:800;text-transform:uppercase;letter-spacing:.1em}
#bop-cup-ui .arena-options .cup-row{margin:10px 0 0}
#bop-cup-ui .arena-footer{position:sticky;bottom:0;z-index:4;display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:10px 0 max(8px,env(safe-area-inset-bottom));background:linear-gradient(0deg,#080e1a 75%,#080e1ae8 100%);border-top:1px solid #65718b55}
#bop-cup-ui .arena-footer .primary{margin-left:auto;flex:1;max-width:370px}
#bop-cup-ui .cup-matchup{isolation:isolate;position:relative;overflow:hidden;grid-template-columns:minmax(0,1fr) 60px minmax(0,1fr);gap:0;padding:0;border:1px solid #63718b;background:linear-gradient(90deg,#122744db,#090f1ad9 50%,#452326de),url('bop-ui/versus.webp') center/cover;min-height:clamp(145px,28vw,300px);border-radius:7px;margin:16px 0}
#bop-cup-ui .cup-side{position:relative;display:flex;flex-direction:column;justify-content:flex-end;min-height:clamp(145px,28vw,300px);padding:13px;overflow:hidden;isolation:isolate}
#bop-cup-ui .cup-side:after{content:'';position:absolute;inset:0;background:linear-gradient(0deg,#080e19 1%,#080e19bd 19%,transparent 70%);z-index:-1}
#bop-cup-ui .arena-team-art{position:absolute;inset:0;display:flex;justify-content:center;z-index:-2;overflow:hidden}
#bop-cup-ui .arena-team-art .arena-portrait{width:100%;max-width:100%;height:100%;object-fit:contain;object-position:center top;filter:drop-shadow(0 4px 14px #000b)}
#bop-cup-ui .arena-team-art.duo .arena-portrait{width:50%}
#bop-cup-ui .cup-side small{color:#b9cde7;font-weight:800;font-size:10px;letter-spacing:.14em}
#bop-cup-ui .cup-side span{font-size:clamp(17px,3.4vw,37px);font-weight:950;font-style:italic;text-transform:uppercase;line-height:1.02;text-shadow:0 3px 8px #000}
#bop-cup-ui .cup-vs{font-size:clamp(25px,5vw,50px);font-weight:950;text-shadow:0 3px 18px #ff9d4b91;transform:skew(-8deg);z-index:1}
#bop-cup-ui .cup-champion{position:relative;isolation:isolate;overflow:hidden;min-height:210px;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;background:radial-gradient(ellipse at top,#9a6e34,#111a2b 70%);border-radius:6px}
#bop-cup-ui .cup-champion .arena-team-art{inset:0 20% 0;opacity:.8}
#bop-cup-ui .cup-champion:after{content:'';position:absolute;inset:0;background:linear-gradient(0deg,#111a2b 2%,#111a2bc2 24%,transparent 70%);z-index:-1}
#bop-cup-ui .cup-champion strong{font-weight:950;text-transform:uppercase;font-style:italic;text-shadow:0 3px 8px #000}
#bop-cup-ui .cup-slot .arena-portrait{width:24px;height:25px;flex:0 0 24px;object-fit:cover;border-radius:2px}
#bop-cup-ui .cup-slot .arena-portrait.fallback{font-size:10px}
#bop-cup-ui .cup-slot .arena-slot-name{flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#bop-cup-ui .cup-progress{height:6px;background:#28354c;border-radius:2px}#bop-cup-ui .cup-progress>div{background:linear-gradient(90deg,#f49e45,#ffe0a4);transition:width .2s}
#bop-cup-ui .cup-bracket-scroll{background:#0b1322d9;border-color:#4a5d79}
#bop-cup-ui .cup-tile.active{box-shadow:0 0 16px #ffc66b55;border-color:#ffce7d}
#bop-cup-ui .arena-stat-art{width:47px;height:54px;flex:0 0 47px;object-fit:contain}
#bop-cup-ui .arena-metric{height:5px;background:#27384e;border-radius:2px;overflow:hidden;margin-top:8px}#bop-cup-ui .arena-metric>i{display:block;height:100%;background:linear-gradient(90deg,#e6a34e,#ffe1a6)}
@media(max-width:650px){#bop-cup-ui .arena-modes{grid-template-columns:repeat(2,minmax(0,1fr))}#bop-cup-ui .arena-mode{min-height:100px}#bop-cup-ui .arena-roster{grid-template-columns:repeat(3,minmax(0,1fr))}#bop-cup-ui .arena-fighter{min-height:110px}#bop-cup-ui .arena-footer .primary{max-width:none;flex-basis:100%;order:5}#bop-cup-ui .cup-matchup{grid-template-columns:minmax(0,1fr) 38px minmax(0,1fr)}}
@media(max-height:450px) and (min-width:651px){#bop-cup-ui{padding:10px 18px}#bop-cup-ui .arena-mode{min-height:90px}#bop-cup-ui .arena-roster{grid-template-columns:repeat(6,minmax(0,1fr))}#bop-cup-ui .arena-fighter{min-height:96px;aspect-ratio:1.02}#bop-cup-ui .arena-footer{padding:7px 0}#bop-cup-ui h1{font-size:30px}}
@media(prefers-reduced-motion:reduce){#bop-cup-ui *{transition:none!important;animation:none!important}}
/* Full-viewport Arena home, matching the competition design. No combat canvas scaling. */
#bop-cup-ui.arena-home{padding:max(12px,env(safe-area-inset-top)) max(12px,env(safe-area-inset-right)) max(12px,env(safe-area-inset-bottom)) max(12px,env(safe-area-inset-left))}
#bop-cup-ui.arena-home .cup-shell{width:100%;max-width:1440px;margin:auto;min-height:100%;display:flex;flex-direction:column}
#bop-cup-ui .home-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;flex:1;align-content:stretch}
#bop-cup-ui .home-grid .home-tile{position:relative;isolation:isolate;overflow:hidden;min-height:clamp(112px,17vh,210px);padding:15px;text-align:left;display:flex;flex-direction:column;justify-content:flex-end;align-items:flex-start;gap:4px;background:linear-gradient(135deg,#132c46,#141d2c 70%);border:1px solid #586b84;border-radius:8px;cursor:pointer;--tile-accent:#91d2ff}
#bop-cup-ui .home-grid .home-tile[data-mode=options]{background:linear-gradient(135deg,#29364c,#172130);--tile-accent:#b0c6e7}
#bop-cup-ui .home-grid .home-tile:before{content:'';position:absolute;inset:0;background:linear-gradient(0deg,#080e1bea,transparent 92%),repeating-linear-gradient(130deg,transparent 0 14px,#ffffff08 15px 16px);z-index:-1}#bop-cup-ui .home-grid .home-tile:after{content:'';position:absolute;left:0;top:0;bottom:0;width:3px;background:var(--tile-accent);opacity:.9}
#bop-cup-ui .home-symbol{position:absolute;width:48%;height:85%;right:-4%;top:-5%;display:grid;place-items:center;color:var(--tile-accent);z-index:-2;opacity:.68;filter:drop-shadow(0 0 12px currentColor);transform:rotate(-9deg)}#bop-cup-ui .home-symbol svg{width:100%;height:100%;max-height:165px}
#bop-cup-ui .home-grid .home-tile strong{font-weight:950;font-style:italic;letter-spacing:-.04em;font-size:clamp(20px,3.5vw,34px);line-height:.97;text-transform:uppercase;max-width:95%;text-shadow:0 2px 10px #000}#bop-cup-ui .home-grid .home-tile small{color:#c1cfe3;font-size:clamp(10px,1.7vw,14px);line-height:1.25;max-width:90%}
#bop-tools.bop-full-tools{position:fixed;inset:0;transform:none;width:100%;max-height:none;overflow:auto;z-index:2147483100;background:linear-gradient(120deg,#0c1525,#192538);border:0;border-radius:0;padding:clamp(16px,4vw,40px);font:16px/1.5 system-ui;touch-action:pan-y}#bop-tools.bop-full-tools>strong{display:block;font-size:clamp(25px,5vw,45px);font-style:italic;text-transform:uppercase;margin-bottom:16px}#bop-tools.bop-full-tools button,#bop-tools.bop-full-tools select{min-height:46px;font-size:15px;max-width:100%;padding:12px;margin:5px;border:1px solid #627894;border-radius:6px;background:#22334b;color:#fff}
@media(max-width:650px){#bop-cup-ui .home-grid .home-tile[data-mode=options]:last-child{grid-column:1/-1;min-height:90px}}
@media(min-width:651px){#bop-cup-ui .home-grid{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media(max-height:480px){#bop-cup-ui .home-grid .home-tile{min-height:88px;padding:10px}#bop-cup-ui .home-grid .home-tile strong{font-size:20px}}
#bop-cup-ui .bop-test-banner{display:flex;align-items:center;justify-content:center;gap:clamp(8px,3vw,32px);padding:0 8px;flex:0 0 clamp(42px,7vh,66px);color:white;font:700 clamp(11px,2.8vw,16px)/1.2 system-ui;background:radial-gradient(circle at 85% 180%,#fad58f 0 34px,#ec7851 35px 41px,transparent 42px),linear-gradient(100deg,#09162d,#342471 70%,#6c3482);pointer-events:none}
#bop-cup-ui .bop-test-banner[data-theme=sea]{background:repeating-radial-gradient(ellipse at 91% 140%,transparent 0 14px,#70eeee30 15px 16px),linear-gradient(100deg,#062333,#086866)}
#bop-cup-ui .bop-test-banner small{font:700 9px system-ui;letter-spacing:1px;border:1px solid #ffffff85;border-radius:4px;padding:3px 5px;white-space:nowrap}
#bop-cup-ui .bop-test-banner span{border-radius:6px;padding:4px;background:#07142680}
/* Launcher and quick picker layout. */
#bop-cup-ui:is(.glacier-home,.arena-select){
 --display:BopDisplay,Impact,sans-serif;
 --ink:#121d2c;--sky:#80c8ff;--muted:#53647a;--line:#d6e0eb;
 --edge:clamp(10px,2.2vw,36px);
 background:#eff2f6;color:var(--ink);color-scheme:light;
 padding:env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left);
}
#bop-cup-ui:is(.glacier-home,.arena-select) .cup-shell{width:100%;height:100%;max-width:1800px;padding:0}
#bop-cup-ui:is(.glacier-home,.arena-select) h1{margin:0;font-size:clamp(17px,2.4vw,34px);text-shadow:none}
#bop-cup-ui:is(.glacier-home,.arena-select) button{
 display:flex;align-items:center;justify-content:center;min-width:0;min-height:44px;
 padding:0;gap:.45em;background:transparent;color:var(--ink);box-shadow:none;border:0;cursor:pointer
}
#bop-cup-ui:is(.glacier-home,.arena-select) :focus-visible{outline:3px solid #0363b5;outline-offset:-3px}
#bop-cup-ui:is(.glacier-home,.arena-select) .home-symbol{
 position:static;transform:none;width:1.55em;height:1.55em;filter:none;opacity:1;color:inherit;z-index:auto;flex:none
}
#bop-cup-ui.glacier-home .cup-shell{
 min-height:260px;isolation:isolate;overflow:hidden;
 background:radial-gradient(#aed7f577 1px,transparent 1.5px) 0 0/7px 7px,linear-gradient(#fff 50%,#eef7ff)
}
#bop-cup-ui .home-header{
 position:absolute;top:var(--edge);right:var(--edge);z-index:1;display:flex;gap:8px
}
#bop-cup-ui.glacier-home .home-header button,#bop-cup-ui.arena-select .picker-back{
 width:44px;flex:none;border-radius:50%;background:#fffffff0;border:1px solid #cde1f2;
 box-shadow:0 3px 12px #133c5e22
}
#bop-cup-ui .home-hero{
 flex:auto;position:relative;isolation:isolate;display:grid;justify-items:center;align-items:end
}
#bop-cup-ui .home-hero:before{
 content:'';position:absolute;inset:0;z-index:-1;background:white url('bop-ui/glacier/cover.webp') center 40%/cover no-repeat;
 mask-image:linear-gradient(black 68%,transparent)
}
#bop-cup-ui.glacier-home h1{
 position:absolute;bottom:4%;text-align:center;color:#0e243d;
 font:clamp(34px,min(5vw,8vh),100px)/.81 var(--display);letter-spacing:-.035em;
 transform:rotate(-6deg) skewX(-6deg) scaleX(1.15);filter:drop-shadow(0 .06em 0 white) drop-shadow(0 .075em .035em #142e516b);
 -webkit-text-stroke:.13em white;paint-order:stroke fill
}
#bop-cup-ui.glacier-home h1 strong{
 display:block;font:1.56em/.86 var(--display);letter-spacing:-.04em;
 background:linear-gradient(#a2ecff,#56c8ff 45%,#249ef5 46%,#1379e8 100%);
 background-clip:text;color:transparent;-webkit-text-stroke:.085em #0c2746;paint-order:stroke fill
}
#bop-cup-ui.glacier-home h1:after{
 content:'';display:block;width:114%;height:.36em;margin-left:-5%;background:#159df4;
 clip-path:polygon(0 100%,22% 10%,99% 0,55% 50%,45% 95%,48% 55%)
}
#bop-cup-ui .mode-dock{
 display:grid;grid-template-columns:1.13fr 1fr 1fr 1.25fr;gap:5px;position:relative;align-self:center;
 width:min(94%,1380px);padding:clamp(6px,.65vw,11px);border-radius:26px;
 background:#fffffff7;border:1px solid #fff;box-shadow:0 9px 30px #1d4f7d30,0 0 0 1px #9dbcd477
}
#bop-cup-ui.glacier-home .mode-dock button{
 font:clamp(19px,2.4vw,38px)/1 var(--display);height:clamp(51px,8.6vh,96px);border-radius:18px;gap:.34em;
 background:linear-gradient(105deg,#f4f9fe,#eaf2fa);box-shadow:inset 0 -3px #dce7f1;letter-spacing:.01em
}
#bop-cup-ui.glacier-home .mode-dock strong{font:inherit;text-transform:uppercase}
#bop-cup-ui.glacier-home .mode-dock .home-symbol{width:1.1em;height:1.1em;color:#174367}
#bop-cup-ui.glacier-home .mode-dock button:first-child,#bop-cup-ui.arena-select .select-footer .primary{
 color:#082846;background:linear-gradient(116deg,transparent 60%,#ffffff30 60% 66%,transparent 66% 68%,#ffffff28 68% 70%,transparent 70%),
 linear-gradient(110deg,#a7e6ff,#6dc3ff 70%,#54b8ff);box-shadow:inset 0 -3px #3a9fe0,0 3px 9px #209de736
}
#bop-cup-ui.glacier-home .mode-dock button:first-child:after,#bop-cup-ui.arena-select .select-footer .primary:after{
 content:'';width:.84em;height:.65em;background:currentColor;
 clip-path:polygon(0 40%,66% 40%,46% 0,66% 0,100% 50%,66% 100%,46% 100%,66% 60%,0 60%)
}
#bop-cup-ui .home-meta{
 display:flex;justify-content:space-between;padding:clamp(9px,2.25vh,24px) 5%;color:#3d5e7c;
 font-size:clamp(10px,1vw,14px);font-weight:800;letter-spacing:.07em;text-transform:uppercase
}
@media(orientation:portrait),(max-width:560px){
 #bop-cup-ui .home-hero:before{background-position:center 25%;mask-image:linear-gradient(black 65%,transparent 98%)}
 #bop-cup-ui.glacier-home h1{font-size:min(14vw,7.4vh);bottom:5%}
 #bop-cup-ui .mode-dock{grid-template-columns:1fr 1fr;gap:7px;padding:8px}
 #bop-cup-ui.glacier-home .mode-dock button{height:clamp(48px,6.9vh,76px);border-radius:14px;font-size:clamp(20px,5.8vw,30px)}
 #bop-cup-ui.glacier-home .mode-dock button:first-child,#bop-cup-ui.glacier-home .mode-dock button:last-child{grid-column:1/-1}
 #bop-cup-ui.glacier-home .mode-dock button:first-child{font-size:clamp(28px,8.4vw,42px);height:clamp(54px,8.4vh,91px)}
}
@media(max-height:480px) and (orientation:landscape){
 #bop-cup-ui .mode-dock{grid-template-columns:1.1fr 1fr 1fr 1.32fr;width:97%;border-radius:18px;padding:4px;gap:3px}
 #bop-cup-ui.glacier-home .mode-dock button:nth-child(n){grid-column:auto;height:44px;font-size:clamp(14px,2.85vw,23px);border-radius:12px}
 #bop-cup-ui .home-meta{padding:5px 4%;font-size:9px}
 #bop-cup-ui.glacier-home h1{font-size:8.1vh}
}
@media(prefers-reduced-motion:reduce){
 #bop-cup-ui:is(.glacier-home,.arena-select) button{transition:none}
}
/* Only the gallery scrolls. Both slots and the confirmation button remain reachable. */
#bop-cup-ui.arena-select{overflow:hidden}
#bop-cup-ui.arena-select .cup-shell{min-height:0}
#bop-cup-ui.arena-select .cup-shell>*{flex-shrink:0}
#bop-cup-ui.arena-select .picker-header{
 display:flex;align-items:center;gap:clamp(6px,1.4vw,20px);padding:clamp(1px,.8vh,10px) var(--edge);
 background:linear-gradient(105deg,#fff 55%,#e4f5ff);border-bottom:1px solid var(--line)
}
#bop-cup-ui.arena-select .picker-header h1{font:clamp(21px,4vw,42px)/1 var(--display);letter-spacing:0}
#bop-cup-ui .picker-mode{font:clamp(14px,1.8vw,22px)/1 var(--display);text-transform:uppercase;background:#95d9ff;padding:.24em .6em;transform:skew(-9deg);border-radius:4px}
#bop-cup-ui.arena-select h2{color:var(--muted);font-size:clamp(11px,1.3vw,17px);text-transform:none;letter-spacing:0;margin:0;line-height:1.1}
#bop-cup-ui.arena-select .arena-count{color:#314e66;font-size:12px;margin-left:auto!important;white-space:nowrap}
#bop-cup-ui .home-lineup{height:clamp(118px,30vh,390px);position:relative;display:flex;background:#fff;isolation:isolate;overflow:hidden}
#bop-cup-ui.arena-select .home-slot{
 flex:1;position:relative;overflow:hidden;border-radius:0;isolation:isolate;container-type:size;
 background:linear-gradient(115deg,#a1d9ff,#f6fbff);justify-content:flex-start;align-items:flex-end
}
#bop-cup-ui.arena-select .home-slot:last-child{margin-left:-6%;clip-path:polygon(11.32% 0,100% 0,100% 100%,0 100%);justify-content:flex-end;background:linear-gradient(245deg,#a1d9ff,#f6fbff)}
#bop-cup-ui .slot-art,#bop-cup-ui .slot-scene,#bop-cup-ui .slot-painting{position:absolute;inset:0;pointer-events:none}
#bop-cup-ui .slot-art{z-index:-1;overflow:hidden}
#bop-cup-ui .home-slot:last-child .slot-art{transform:scaleX(-1)}
#bop-cup-ui .slot-scene{
 background-image:url('bop-ui/glacier/scenes.webp');background-size:200% 300%;
 min-width:225cqh;min-height:44.45cqw;left:50%;top:50%;width:100%;height:100%;translate:-50% -50%
}
#bop-cup-ui .slot-art .arena-portrait{
 position:absolute;inset:0;margin:auto;display:block;width:min(107%,135cqh);height:100%;
 left:50%;right:auto;translate:-50% 0;object-fit:cover;object-position:center 32%;
 mask-image:linear-gradient(95deg,transparent 3%,black 20% 78%,transparent 97%)
}
#bop-cup-ui .slot-painting{
 width:102%;height:102%;min-width:204cqh;min-height:51cqw;left:59%;top:43%;translate:-59% -43%
}
#bop-cup-ui .slot-painting img{display:block;position:absolute;width:200%;height:200%;max-width:none}
#bop-cup-ui .slot-drawing{
 position:absolute;pointer-events:none;inset:2% auto 2% 4%;height:96%;width:84%;object-fit:contain;
 object-position:68% center;z-index:-1;filter:drop-shadow(0 .9cqh 1.2cqh #06142ea1)
}
#bop-cup-ui .home-slot:last-child .slot-drawing{left:auto;right:4%;transform:scaleX(-1)}
#bop-cup-ui .home-slot:has(.slot-drawing) .slot-art{filter:brightness(.6) saturate(.83)}
#bop-cup-ui .home-slot.empty:before{
 content:'+';position:absolute;inset:0;display:grid;place-items:center;color:#689cca;
 font:italic 800 clamp(36px,8vh,92px)/1 system-ui;padding-bottom:24px;
 background:radial-gradient(#4889bb33 1px,transparent 1.5px) 0 0/7px 7px,linear-gradient(117deg,transparent 22%,#ffffff61 22% 31%,transparent 31% 33%,#ffffff70 33% 35%,transparent 35%)
}
#bop-cup-ui .home-slot.active:before{color:#1264a1}
#bop-cup-ui.arena-select .home-slot.active:after{content:'';position:absolute;inset:auto 0 0;height:4px;background:#179dfb}
#bop-cup-ui .slot-label{
 display:flex;align-items:stretch;max-width:86%;margin:0 0 .53em -.28em;background:white;
 transform:skewX(-11deg);font:clamp(20px,2.5vw,40px)/1 var(--display);text-transform:uppercase;
 border-radius:4px;box-shadow:.13em .12em #339cef,0 3px 18px #05142c77
}
#bop-cup-ui .home-slot:last-child .slot-label{margin-right:-.28em;flex-direction:row-reverse;box-shadow:-.13em .12em #339cef,0 3px 18px #05142c77}
#bop-cup-ui .slot-label strong{font-weight:400;overflow-wrap:anywhere;padding:.19em .51em .23em}
#bop-cup-ui .slot-label.long-name{font-size:clamp(13px,3.6vw,22px)}
#bop-cup-ui .slot-label b{background:linear-gradient(115deg,#abe4ff,#53b9ff);padding:.19em .68em .23em;display:grid;place-items:center;font-weight:400}
#bop-cup-ui .home-lineup .cup-vs{
 position:absolute;inset:0;pointer-events:none;display:grid;place-items:center;
 width:14%;margin:auto;color:white;font:clamp(36px,7.6vw,112px)/1 var(--display);letter-spacing:-.07em;
 text-shadow:0 .065em #142c4a,0 0 .23em #0d82ef;
 -webkit-text-stroke:.09em #142c4a;paint-order:stroke fill;isolation:isolate
}
#bop-cup-ui .home-lineup .cup-vs:before{
 content:'';position:absolute;inset:-2px 0;z-index:-1;background:#fff;
 clip-path:polygon(67% 0,76% 0,56% 44%,71% 42%,33% 100%,24% 100%,44% 56%,29% 58%)
}
@media(prefers-reduced-motion:no-preference){
 #bop-cup-ui .slot-painting{animation:duel-in .24s ease-out}
}
@keyframes duel-in{from{scale:1.08;filter:brightness(1.3)}to{scale:1;filter:brightness(1)}}
#bop-cup-ui.arena-select .roster-search{position:relative;margin:0;padding:8px var(--edge);flex-wrap:nowrap;background:white;border-bottom:1px solid var(--line)}
#bop-cup-ui.arena-select .roster-search input{
 font:600 16px system-ui;letter-spacing:-.025em;padding:0 12px;height:44px;min-width:0;border:1px solid var(--line);
 border-radius:12px;background:#eff2f6;color:var(--ink)
}
#bop-cup-ui.arena-select .roster-search .home-symbol{position:absolute;top:50%;translate:0 -50%;left:calc(var(--edge) + 10px);z-index:1;pointer-events:none;color:#387da9;width:19px;height:19px}
#bop-cup-ui.arena-select .roster-search input{padding-left:34px}
#bop-cup-ui.arena-select .roster-search input::placeholder{color:#596b7d}
#bop-cup-ui.arena-select .match-summary{margin:0;padding:2px var(--edge);overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
#bop-cup-ui.arena-select .select-scroll{
 flex:1 1 0;min-height:0;overflow:auto;overscroll-behavior:contain;touch-action:pan-y;
 scrollbar-color:#94b7d5 #eff2f6;padding:10px var(--edge)
}
#bop-cup-ui.arena-select .arena-roster{grid-template-columns:repeat(auto-fill,minmax(126px,1fr));gap:clamp(6px,.8vw,14px);margin:0;align-content:start}
#bop-cup-ui.arena-select .arena-check{display:none}
#bop-cup-ui.arena-select .home-pick.picked .arena-check{
 display:grid;right:0;top:0;width:auto;padding:1px 7px 3px 11px;background:#93d9ff;color:var(--ink);border:0;border-radius:0;clip-path:polygon(14% 0,100% 0,100% 100%,0 100%);font:17px var(--display)
}
#bop-cup-ui.arena-select .needs-download .download-lock{color:white;background:#142337df;border-color:#ffffffa0}
#bop-cup-ui.arena-select .select-footer{padding:7px var(--edge);flex-wrap:nowrap;background:#fff;border-color:var(--line)}
#bop-cup-ui .select-tools{display:flex;gap:10px}
#bop-cup-ui.arena-select .select-tools button{flex-direction:row-reverse;padding:0 10px;font-size:14px;font-weight:800}
#bop-cup-ui.arena-select .select-tools .configured{background:#d5edff}
#bop-cup-ui.arena-select .select-footer .primary{min-height:46px;border-radius:14px;flex:1;padding:0 8px;letter-spacing:.02em;font:clamp(21px,2.35vw,31px)/1 var(--display)}
@media(max-width:650px){
 #bop-cup-ui.arena-select .arena-roster{grid-template-columns:repeat(3,minmax(0,1fr))}
 #bop-cup-ui.arena-select .home-lineup{height:clamp(118px,21vh,206px)}
 #bop-cup-ui .slot-label{font-size:clamp(16px,4.6vw,23px)}
 #bop-cup-ui.arena-select .arena-count{font-size:10px;white-space:normal;text-align:right}
 #bop-cup-ui.arena-select .roster-search{gap:6px}
 #bop-cup-ui.arena-select .roster-search .cup-muted:not(.no-results){position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
 #bop-cup-ui.arena-select .picker-header h2{display:none}
 #bop-cup-ui.arena-select .picker-header h1{white-space:nowrap}
 #bop-cup-ui.arena-select .no-results{position:absolute;top:calc(100% + 10px);left:var(--edge);color:var(--muted)}
 #bop-cup-ui.arena-select .select-tools{gap:5px}
 #bop-cup-ui.arena-select .select-tools button{font-size:11px;flex-direction:column-reverse;gap:1px;min-width:64px;padding:3px 6px;background:#eff5fa;border-radius:11px}
 #bop-cup-ui.arena-select .select-tools .home-symbol{width:20px;height:20px}
}
@media(max-width:365px){
 #bop-cup-ui.arena-select .picker-mode{display:none}
}
@media(max-height:520px){
 #bop-cup-ui.arena-select .picker-header{padding-block:0}
 #bop-cup-ui.arena-select .home-lineup{height:24vh}
 #bop-cup-ui.arena-select .slot-label{font-size:16px;margin-bottom:4px}
 #bop-cup-ui.arena-select .roster-search,#bop-cup-ui.arena-select .select-footer{padding-block:2px}
 #bop-cup-ui.arena-select .arena-roster{grid-template-columns:repeat(auto-fill,minmax(91px,1fr))}
 #bop-cup-ui.arena-select .select-scroll{padding-block:5px}
}
@media(hover:hover){
 #bop-cup-ui.glacier-home button:not(:disabled):hover,#bop-cup-ui.arena-select .select-tools button:hover{filter:brightness(.96) saturate(1.2)}
 #bop-cup-ui.arena-select .home-pick:hover{border-color:#63b8ff}
}

#bop-cup-ui .match-option-preview{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin:8px 0 16px}
#bop-cup-ui .match-option-fighter{display:flex;align-items:center;gap:10px;min-height:82px;padding:8px;background:linear-gradient(135deg,#1c3754,#111929);border:1px solid #546887;border-radius:6px;min-width:0}#bop-cup-ui .match-option-fighter:last-child{background:linear-gradient(135deg,#512b32,#15192a)}
#bop-cup-ui .match-option-fighter .arena-portrait{width:62px;height:66px;flex:0 0 62px;object-fit:contain}#bop-cup-ui .match-option-label{min-width:0;display:grid;gap:4px}#bop-cup-ui .match-option-label small{font-size:10px;color:#ffca71;letter-spacing:.09em}#bop-cup-ui .match-option-label strong{font-size:clamp(12px,2.5vw,19px);overflow-wrap:anywhere}
#bop-cup-ui .match-rule-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,215px),1fr));gap:10px;margin:0 0 14px}#bop-cup-ui .match-rule-grid[hidden]{display:none}#bop-cup-ui .match-rule-grid label{display:flex;flex-direction:column;gap:8px;padding:12px;background:#152235;border:1px solid #4d5e79;border-radius:6px;font-size:12px;font-weight:800;text-transform:uppercase;letter-spacing:.045em}#bop-cup-ui .match-rule-grid select{width:100%;min-height:44px;font-size:15px;text-transform:none;letter-spacing:normal}
#bop-cup-ui .match-summary{font-size:11px;margin:3px 0!important;line-height:1.2}#bop-cup-ui .match-summary[hidden]{display:none}

`;document.head.append(css);panel=node('section');panel.id='bop-cup-ui';panel.hidden=true;panel.setAttribute('role','dialog');panel.setAttribute('aria-label','Battle of Power Cup');content=node('div',undefined,'cup-shell');panel.append(content);document.body.append(panel);}
function hide(){if(panel&&!panel.hidden){panel.hidden=true;document.body.style.touchAction=priorTouch;}}
function show(title,sub){bracketResize?.disconnect();battleControls(false);uncover();hold=false;mount();panel.classList.remove('arena-select','glacier-home','competition-setup','has-lineup','grand-final');if(panel.hidden){priorTouch=document.body.style.touchAction;document.body.style.touchAction='auto';}const top=node('div',undefined,'arena-top');top.append(node('div','BATTLE OF POWER / ARENA','cup-kicker'),node('div','LEGENDARY AI','arena-live'));content.replaceChildren(top,node('h1',title));
 if(sub){content.append(node('p',sub));}
 panel.hidden=false;panel.scrollTop=0;
}
let competitionActive=false;
async function cancel(){if(competitionActive&&!await BOPConfirm('End this competition? Completed recorded results are kept, but the current bracket will close.')){return;}if(competitionActive&&extraMode==='cup'){clearCheckpoint();}flightFinish('cancelled');competitionActive=false;command='cancel';cover('Returning to arena');hide();}
function recoverScreen(reason,extra=false){
 flightFinish('interrupted');extraTelemetry=null;
 show('Match paused',reason);
 if(extra){extraProgress();renderRecent();}
 else{progress();bracket(false,true);}
 const row=node('div',undefined,'cup-actions recovery-actions');
 const retry=()=>{command='retry';cover('Preparing rematch');hide();};
 row.append(button('Retry same match',retry,'primary'),button('End competition',cancel));
 content.append(row);
 if(new URLSearchParams(location.search).get('dev')==='1'){
  row.append(button('Retry with native AI',()=>{safeNext=true;retry();}),button('Export flight recorder',flightDownload));
 }
 return '';
}

function selectField(label,options){const l=node('label',label),s=node('select');for(const [v,t] of options){const o=node('option',t);o.value=v;s.append(o);}l.append(s);BOPOptionPicker(s,label);return[l,s];}
function stageName(r){const remaining=tree.length-r;if(remaining===0){return 'Grand final';}if(remaining===1){return 'Semi-finals';}if(remaining===2){return 'Quarter-finals';}return 'Round of '+(2**(remaining+1));}
// Same byes/order as native bopCupRound. Every future entry references an actual prior result.
function buildTree(ids){let src=ids.map(id=>({id})),r=0;const result=[];while(src.length>1){r++;let cap=1;while(cap<src.length){cap*=2;}const byes=cap-src.length,items=[];for(let i=0;i<byes;i++){items.push({round:r,index:items.length,a:src[i],b:null});}for(let i=byes;i<src.length;i+=2){items.push({round:r,index:items.length,a:src[i],b:src[i+1]});}result.push(items);src=items.map(match=>({match}));}return result;}
function resolve(ref){if(!ref){return null;}if('id'in ref){return ref.id;}const m=ref.match,a=resolve(m.a),b=resolve(m.b);if(!m.b){return a;}if(a===null||b===null){return null;}const hit=history.find(x=>x[0]===m.round&&x[1]===a&&x[2]===b);return hit?hit[3]:null;}
function matchup(a,b){const v=node('div',undefined,'cup-matchup');for(const [idx,id] of [a,b].entries()){const side=node('div',undefined,'cup-side');side.append(teamArt([id]),node('small',idx?'CPU 02':'CPU 01'),node('span',name(id)));if(idx){v.append(node('div','VS','cup-vs'));}v.append(side);}content.append(v);}
function progress(){const bar=node('div',undefined,'cup-progress'),fill=node('div');fill.style.width=(total?Math.min(100,history.length/total*100):0)+'%';bar.append(fill);content.append(node('div',`${history.length} / ${total} matches completed`,'cup-muted'),bar);}
let bracketZoom=0.70,bracketFit=false,bracketResize;
function bracket(canHold=false,compact=false,target=content){
 if(!tree.length)return;
 const label=node('div',undefined,'cup-toolbar');label.append(node('div','KNOCKOUT BRACKET','cup-kicker'));const scroll=node('div',undefined,'cup-bracket-scroll');scroll.setAttribute('aria-label','Scrollable connected tournament bracket');const board=node('div',undefined,'cup-board'),w=172,h=79,g=44,row=99,top=40;const first=tree[0].length;const x=i=>14+i*(w+g);board.style.width=(x(tree.length)+w+14)+'px';board.style.height=(top+first*row+12)+'px';scroll.append(board);
const activeRound=current?current[0]:Math.max(1,rounds.length),boardWidth=x(tree.length)+w+14,boardHeight=top+first*row+12;board.style.minWidth='0';const zoomText=node('span','','cup-muted');zoomText.setAttribute('aria-live','polite');const minus=button('−',()=>stepZoom(-.10)),plus=button('+',()=>stepZoom(.10));minus.setAttribute('aria-label','Zoom out bracket');plus.setAttribute('aria-label','Zoom in bracket');const overview=button('Overview',()=>{bracketFit=!bracketFit;applyZoom(true);});function fitScale(){return Math.min(1,scroll.clientWidth/boardWidth,Math.max(160,Math.min(window.innerHeight*.64,720))/boardHeight);}function applyZoom(focus){const z=compact?(tree.length===1?Math.min(1,scroll.clientWidth/boardWidth):.85):bracketFit?Math.max(.12,fitScale()):bracketZoom;board.style.zoom=String(z);zoomText.textContent=Math.round(z*100)+'%';overview.textContent=bracketFit?'Details':'Overview';minus.disabled=!bracketFit&&bracketZoom<=.35;plus.disabled=!bracketFit&&bracketZoom>=1;if(bracketFit&&!compact){scroll.scrollLeft=0;scroll.scrollTop=0;}else if(focus){scroll.scrollLeft=Math.max(0,(x(activeRound-1)-10)*z);if(current){const m=tree[current[0]-1]?.find(q=>resolve(q.a)===current[1]&&resolve(q.b)===current[2]);if(m)scroll.scrollTop=Math.max(0,m.y*z-scroll.clientHeight*.3);}}}function stepZoom(delta){const old=Number(board.style.zoom)||.7,cx=(scroll.scrollLeft+scroll.clientWidth/2)/old,cy=(scroll.scrollTop+scroll.clientHeight/2)/old;bracketFit=false;bracketZoom=Math.round(Math.max(.35,Math.min(1,old+delta))*100)/100;applyZoom(false);scroll.scrollLeft=Math.max(0,cx*bracketZoom-scroll.clientWidth/2);scroll.scrollTop=Math.max(0,cy*bracketZoom-scroll.clientHeight/2);}
 if(!compact)label.append(minus,zoomText,plus,button('Current round',()=>{bracketFit=false;applyZoom(true);}),overview);
 if(canHold){const pause=button('Hold bracket',()=>{hold=!hold;pause.textContent=hold?'Resume tournament':'Hold bracket';});label.append(pause);}
 target.append(label,scroll);
function at(el,l,t,width,height){Object.assign(el.style,{left:l+'px',top:t+'px',width:width+'px',height:height+'px'});board.append(el);return el;}
function line(l,t,width,height,won){at(node('div',undefined,'cup-line'+(won?' won':'')),l,t,Math.max(2,width),Math.max(2,height));}
for(let i=0;i<tree.length;i++){const col=tree[i];at(node('div',stageName(i+1),'cup-coltitle'),x(i),12,w,20);for(const m of col){m.y=i===0?top+m.index*row:((m.a.match.y+m.b.match.y)/2);}}
for(let i=1;i<tree.length;i++)for(const m of tree[i]){const cx=x(i-1)+w,mx=cx+g/2,cy=m.y+h/2;for(const ref of [m.a,m.b]){const py=ref.match.y+h/2,done=resolve(ref)!==null;line(cx,py,mx-cx,2,done);line(mx,Math.min(py,cy),2,Math.abs(py-cy),done);line(mx,cy,x(i)-mx,2,done);}}
for(let i=0;i<tree.length;i++){for(const m of tree[i]){const a=resolve(m.a),b=resolve(m.b),win=resolve({match:m}),active=!!current&&current[0]===m.round&&current[1]===a&&current[2]===b&&win===null;const tile=node('div',undefined,'cup-tile'+(active?' active':win!==null?' done':''));const head=node('div',undefined,'cup-tile-head');head.append(node('span',m.b?'MATCH '+(m.index+1-tree[i].filter(q=>!q.b).length):'BYE'),node('span',active?'NEXT':win!==null?'COMPLETE':'PENDING'));tile.append(head);for(const [idx,id] of [a,b].entries()){const bye=!m.b&&idx===1, status=bye?'pending':id===null?'pending':win===id?'win':win!==null?'lost':'';const slot=node('div',undefined,'cup-slot '+status);if(!bye&&id!==null){slot.append(portraitFor(id));}slot.append(node('span',bye?'Automatic advance':name(id),'arena-slot-name'),node('span',bye?'—':win!==null&&id===win?(!m.b?'ADV':'WIN'):win!==null&&id!==null?'OUT':'','cup-mark'));tile.append(slot);}at(tile,x(i),m.y,w,h);}}
const final=tree[tree.length-1][0],champ=resolve({match:final});at(node('div','BOP CUP','cup-coltitle'),x(tree.length),12,w,20);line(x(tree.length-1)+w,final.y+h/2,g,2,champ!==null);const end=node('div',undefined,'cup-tile'+(champ!==null?' done':''));end.append(node('div','CHAMPION','cup-tile-head'),node('div',champ===null?'To be decided':'🏆 '+name(champ),'cup-slot '+(champ===null?'pending':'win')));at(end,x(tree.length),final.y+14,w,51);
 if(compact){
  scroll.classList.add('paused-bracket');
  if(typeof ResizeObserver==='function'){
   bracketResize=new ResizeObserver(()=>applyZoom(true));
   bracketResize.observe(scroll);
  }
 }
 applyZoom(true); }

// Battle Intelligence: only actual decisive results received from the native engine.
const STATS_KEY='bop-cup-stats-v28';
let battleStats={version:1,matches:[],cups:[]};
try{const saved=JSON.parse(localStorage.getItem(STATS_KEY)||'null');if(saved?.version===1&&Array.isArray(saved.matches)&&Array.isArray(saved.cups)){battleStats={version:1,matches:saved.matches.filter(x=>Array.isArray(x)&&x.length===4&&x.slice(1).every(y=>typeof y==='string')).slice(-3000),cups:saved.cups.filter(x=>Array.isArray(x)&&x.length===2&&typeof x[1]==='string').slice(-500)};}}catch{}
let recorded=new Set(),crowned=false;
function persistStats(){try{localStorage.setItem(STATS_KEY,JSON.stringify(battleStats));}catch{}}
function recordResult(x){const [r,a,b,w]=x;if(!roster.has(a)||!roster.has(b)||(w!==a&&w!==b)){return;}const id=[r,a,b].join(':');if(recorded.has(id)){return;}recorded.add(id);battleStats.matches.push([Date.now(),name(a),name(b),name(w)]);battleStats.matches=battleStats.matches.slice(-3000);persistStats();}
function recordChampion(id){if(crowned||!roster.has(Number(id))){return;}crowned=true;battleStats.cups.push([Date.now(),name(id)]);battleStats.cups=battleStats.cups.slice(-500);persistStats();}
function showStats(back){show('Battle intelligence','Actual recorded Cup outcomes · V2.8 onwards · stored on this device');const map=new Map(),get=n=>{if(!map.has(n)){map.set(n,{n,w:0,l:0,c:0});}return map.get(n);};for(const [,a,b,w] of battleStats.matches){get(w).w++;get(w===a?b:a).l++;}for(const [,w] of battleStats.cups){get(w).c++;}const summary=node('div',`${battleStats.matches.length} decisive matches · ${battleStats.cups.length} completed cups`,'cup-kicker');content.append(summary);const grid=node('div',undefined,'cup-grid');for(const x of [...map.values()].sort((a,b)=>b.c-a.c||b.w-a.w||a.n.localeCompare(b.n))){const tile=node('div',undefined,'cup-fighter');const col=node('div');col.append(node('strong',x.n),node('div',`${x.w}W · ${x.l}L · ${x.w+x.l?Math.round(100*x.w/(x.w+x.l)):0}% wins · ${x.c} cups`,'cup-muted'));tile.append(col);grid.append(tile);}content.append(grid);if(!map.size){content.append(node('p','No completed matches recorded yet. Start a tournament to collect real results.'));}const pairs=node('div',undefined,'cup-row'),a=node('select'),b=node('select'),result=node('p');a.setAttribute('aria-label','First fighter');b.setAttribute('aria-label','Second fighter');const names=[...map.keys()].sort((a,b)=>a.localeCompare(b));for(const n of names){for(const sel of [a,b]){const o=node('option',n);o.value=n;sel.append(o);}}if(names.length>=2){b.selectedIndex=1;const refresh=()=>{const aa=a.value,bb=b.value;let aw=0,bw=0;for(const [,p,q,w] of battleStats.matches){if((p===aa&&q===bb)||(q===aa&&p===bb)){if(w===aa){aw++;}else if(w===bb){bw++;}}}result.textContent=aa===bb?'Select two different fighters.':`${aa} ${aw} — ${bw} ${bb}`;};a.onchange=b.onchange=refresh;pairs.append(a,b);content.append(node('div','HEAD TO HEAD','cup-kicker'),pairs,result);refresh();}renderCombatAnalysis();const row=node('div',undefined,'cup-actions');row.append(button('Back',back,'primary'));content.append(row);}

// Competition suite. Historical Cup data is not mixed with balance-lab samples.
const universe=new Map();let extraMode='cup',extraRows=[],extraTotal=0,extraTelemetry=null,labRows=[];
const modeNames={cup:'Battle of Power Cup',power:'Tournament of Power',wars:'Universe Wars',lab:'Balance Laboratory'};
const LAB_KEY='bop-balance-lab-v29';
try{const raw=JSON.parse(localStorage.getItem(LAB_KEY)||'[]');if(Array.isArray(raw))labRows=raw.filter(x=>x&&typeof x.a==='string'&&typeof x.b==='string'&&[1,2].includes(x.side)).slice(-4000);}catch{}
function persistLab(){try{localStorage.setItem(LAB_KEY,JSON.stringify(labRows.slice(-4000)));}catch{}}
// Current decisive 1v1 samples are separate from older Cup and lab history.
// This is observation only: statistics never feed back into stats or win selection.
const COMBAT_KEY='bop-combat-v'+COMBAT_REV.replaceAll('.',''), strategyNames=['Escalation','Counterplay','Energy & finishers','Mobility & mixups'];
let combatRows=[],combatSaveWarning='',abilityCatalogPromise;
try{const a=JSON.parse(localStorage.getItem(COMBAT_KEY)||'[]');if(Array.isArray(a))combatRows=a.filter(r=>r?.revision===COMBAT_REV&&typeof r.a==='string'&&typeof r.b==='string'&&[1,2].includes(r.side)).slice(-600);}catch{}
function persistCombat(){try{let payload=JSON.stringify(combatRows.slice(-600));while(payload.length>650000&&combatRows.length>1){combatRows.shift();payload=JSON.stringify(combatRows);}localStorage.setItem(COMBAT_KEY,payload);combatSaveWarning='';}catch{combatSaveWarning='Device storage is full; the latest samples are available in this session only.';}}
function saveCombat(a,b,side,mode){const t=extraTelemetry;if(!t||t.revision!==COMBAT_REV||!t.sampleTicks.some(Boolean)||!roster.has(a)||!roster.has(b)||![1,2].includes(side)){return;}combatRows.push({revision:COMBAT_REV,build:flightBuild(),at:Date.now(),mode,a:name(a),b:name(b),keys:[portraitKeys.get(a)||'',portraitKeys.get(b)||''],side,telemetry:t});combatRows=combatRows.slice(-600);persistCombat();}
function combatSummary(rows){const m=new Map();for(const r of rows){const t=r.telemetry;if(!t){continue;}for(const [i,n] of [r.a,r.b].entries()){const key=r.keys?.[i]||n;const v=m.get(key)||{key,n,w:0,l:0,forms:0,supers:0,charges:0,counter:0,mobility:0,special:0,ticks:0,stun:0,attack:0,damage:0,gain:0,spent:0,idleGain:0,meterSum:0,full:0,states:{},strategies:[0,0,0,0],phases:[0,0,0,0],sustained:{},interrupted:{},damageWindow:{},sequence:{},unclassifiedAttack:{},followOpportunity:{},eligibleRoute:{},readyRoute:{},objectiveStart:{},objectiveReached:{},objectiveEnd:{},helperSlotPeak:0,neutralSample:0,stunPeak:0,decisionSample:0,busySample:0,lowMeterSample:0,cooldownSample:0,opponents:new Set(),matchup:new Map()};v[r.side===i+1?'w':'l']++;v.opponents.add(r[i?'a':'b']);const against=r[i?'a':'b'];const rec=v.matchup.get(against)||[0,0];rec[r.side===i+1?0:1]++;v.matchup.set(against,rec);for(const k of ['forms','supers','charges','counter','mobility','special']){v[k]+=Number(t[k]?.[i])||0;}v.ticks+=Number(t.sampleTicks?.[i])||0;v.stun+=Number(t.stunTicks?.[i])||0;v.attack+=Number(t.attackTicks?.[i])||0;v.damage+=Number(t.damageTaken?.[i])||0;v.gain+=Number(t.energyGain?.[i])||0;v.spent+=Number(t.energySpent?.[i])||0;v.idleGain+=Number(t.idleGain?.[i])||0;v.meterSum+=Number(t.meterSum?.[i])||0;v.full+=Number(t.fullMeterTicks?.[i])||0;v.stunPeak=Math.max(v.stunPeak,Number(t.stunPeak?.[i])||0);v.helperSlotPeak=Math.max(v.helperSlotPeak,Number(t.helperSlotPeak?.[i])||0);for(const [k,q] of Object.entries(t.abilities?.[i]||{})){if(/^\d+$/.test(k)&&Number.isFinite(q)){v.states[k]=(v.states[k]||0)+q;}}for(const q of t.strategies?.[i]||[]){if(Number.isInteger(q)&&q>=0&&q<4){v.strategies[q]++;}}for(const q of t.phases?.[i]||[]){if(Number.isInteger(q)&&q>=0&&q<4){v.phases[q]++;}}for(const k of ['sustained','interrupted','damageWindow','sequence','unclassifiedAttack','followOpportunity','eligibleRoute','readyRoute','objectiveStart','objectiveReached','objectiveEnd']){for(const [id,count] of Object.entries(t[k]?.[i]||{})){if(/^\d+$/.test(id)&&Number.isFinite(count)){v[k][id]=(v[k][id]||0)+count;}}}for(const k of ['decisionSample','busySample','lowMeterSample','cooldownSample','neutralSample']){v[k]+=Number(t[k]?.[i])||0;}m.set(key,v);}}return [...m.values()];}
async function combatExport(rows){const snapshot=rows.slice();let catalog=null;try{catalog=await Promise.race([loadAbilityCatalog(),new Promise(resolve=>setTimeout(()=>resolve(null),5000))]);}catch{}const a=document.createElement('a'),url=URL.createObjectURL(new Blob([JSON.stringify({version:COMBAT_REV,notes:'Decisive 1v1 matches only; complete 60-tick samples; state entries are attempts, sustained means observed in state for 12 ticks, damageWindow means opponent HP fell during state (not verified attribution), interrupted means transition to hit/custom state, sequence means distinct observed follow-up within 150 ticks, not proof of a combo; unclassifiedAttack counts uncatalogued attack-state entries; followOpportunity counts observed setup exits; dualSuper means overlapping ultimate states, not a collision; decision blockers are broad sampled indicators, not exact native prerequisites; targeted CPU balancing is static, not automatically determined by results; flight recorder includes interrupted/draw attempts separately; snapshots report native state, HP, power, superpause, allocated helper slots and camera framing samples. V4 eligibility and readiness are once-per-round observed route indicators; readiness omits only extracted positive meter thresholds; objectiveReached means target state entered, not proof of successful completion. objectiveEnd means expired or abandoned without observed entry. Form graph is static possible-write evidence, not a guaranteed progression path.',abilityCatalog:catalog,matches:snapshot,flightRecorder:{attempts:flightLog,active:flight,checkpoint,warning:flightStorageWarning}},null,2)],{type:'application/json'}));a.href=url;a.download='bop-combat-v610.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
function loadAbilityCatalog(){if(!abilityCatalogPromise){abilityCatalogPromise=fetch('bop-ability-catalog.json',{cache:'no-cache'}).then(r=>{if(!r.ok){throw new Error('Catalog unavailable');}return r.json();}).then(x=>{if(x.version!==COMBAT_REV||!x.fighters){throw new Error('Catalog version mismatch');}return x.fighters;}).catch(e=>{abilityCatalogPromise=null;throw e;});}return abilityCatalogPromise;}
function renderCombatAnalysis(){const details=node('details',undefined,'arena-options'),summary=node('summary','Combat analysis · V'+COMBAT_REV);details.append(summary);const body=node('div');details.append(body);const list=combatSummary(combatRows).sort((a,b)=>a.n.localeCompare(b.n));body.append(node('p',`${combatRows.length} decisive 1v1 fixtures · Cup, Tournament of Power, Universe Wars and Laboratory. V${COMBAT_REV} samples are not mixed with older revisions. Sampled 60-tick windows omit incomplete tails; HP lost is not verified damage dealt. Energy gains are observed meter increases, not isolated passive regeneration.`,'cup-muted'));if(combatSaveWarning){body.append(node('p',combatSaveWarning));}
 if(!list.length){body.append(node('p','Start a competition or a Balance Laboratory session to collect real combat evidence.'));}
 const selector=node('select');selector.setAttribute('aria-label','Analyse fighter');for(const x of list){const o=node('option',x.n);o.value=x.key;selector.append(o);}const result=node('div');if(list.length){body.append(selector,result);}let cat=null;
 const refresh=()=>{const x=list.find(x=>x.key===selector.value);if(!x){return;}result.replaceChildren();const n=x.w+x.l,p=x.w/n,secs=x.ticks/60;const flags=[];if(n<12||x.opponents.size<3){flags.push('Collect more matches against different opponents before tuning.');}else{if(p>=.75){flags.push('Review excessive win rate and strong matchups.');}if(p<=.25){flags.push('Review weak matchups and missed ability opportunities.');}if(x.stun/x.ticks>.40){flags.push('Review time spent in hitstun or knocked down.');}if(x.attack/x.ticks>.65&&p>=.65){flags.push('Review prolonged offensive pressure.');}if(x.full/x.ticks>.25){flags.push('Review sustained full energy meter and positive meter gains.');}}const profile=cat?.[x.key];if(profile){for(const k of ['form','super']){if(n>=12&&(profile.routes?.[k]?.length||0)>0&&!x[k==='form'?'forms':'supers']){flags.push('Review unused '+(k==='form'?'transformation':'ultimate')+' routes and native prerequisites.');}}}
  if(profile){const active=(profile.abilities||[]).filter(a=>a.enabled&&['form','super','special'].includes(a.kind));const observed=active.filter(a=>x.states[a.state]>0);result.append(node('p',`Advanced route coverage: ${observed.length} / ${active.length} observed across recorded matches. Unused does not mean eligible in every fight.`,'cup-muted'));}const top=Object.entries(x.states).sort((a,b)=>b[1]-a[1]);const total=top.reduce((a,b)=>a+b[1],0);if(n>=12&&total>=15&&top[0][1]/total>.65&&top.length>1){flags.push('Review repeated use of ability state '+top[0][0]+'.');}result.append(node('h3',x.n),node('div',`${x.w}W · ${x.l}L · ${Math.round(p*100)}% · ${x.opponents.size} opponents`,'cup-kicker'),metric(p*100));if(profile){result.append(node('div','Combat personality: '+profile.personality,'cup-muted'));}
  const kpis=node('div',undefined,'cup-grid');for(const [label,value] of [['Form entries / match',(x.forms/n).toFixed(1)],['Ultimate entries / match',(x.supers/n).toFixed(1)],['Charge entries / match',(x.charges/n).toFixed(1)],['Counter entries / match',(x.counter/n).toFixed(1)],['Mobility entries / match',(x.mobility/n).toFixed(1)],['Special entries / match',(x.special/n).toFixed(1)],['Sampled seconds',Math.round(secs)],['Hitstun / down time',x.ticks?Math.round(100*x.stun/x.ticks)+'%':'—'],['Longest sampled stun chain',(x.stunPeak/60).toFixed(1)+' s'],['Attacking time',x.ticks?Math.round(100*x.attack/x.ticks)+'%':'—'],['HP lost / sampled sec',secs?(x.damage/secs).toFixed(1):'—'],['Energy gained / sec',secs?(x.gain/secs).toFixed(1):'—'],['Energy spent / sec',secs?(x.spent/secs).toFixed(1):'—'],['Idle-state gains / sec',secs?(x.idleGain/secs).toFixed(1):'—'],['Average energy meter',x.ticks?Math.round(x.meterSum/(10*x.ticks))+'%':'—'],['Time at full meter',x.ticks?Math.round(100*x.full/x.ticks)+'%':'—']]){const v=node('div',undefined,'cup-fighter');v.append(node('strong',String(value)),node('div',label,'cup-muted'));kpis.append(v);}const sum=o=>Object.values(o).reduce((a,b)=>a+b,0),entriesTotal=sum(x.states);if(n>=8&&entriesTotal>=12&&sum(x.interrupted)/entriesTotal>.35){flags.push('Review frequent hit/custom-state interruptions');}if(n>=8&&x.decisionSample>=30&&x.lowMeterSample/x.decisionSample>.65){flags.push('Review low-meter availability');}if(n>=8&&entriesTotal>=12&&Object.keys(x.states).length<=3){flags.push('Review ability diversity');}result.append(kpis,node('h3','Review recommendations'),node('p',flags.length?flags.join(' • '):'No threshold flags in the current sample. No automatic nerfs are applied.','cup-muted'));const deeper=node('div',undefined,'cup-grid');for(const [label,value] of [['Distinct observed abilities',Object.keys(x.states).length],['Distinct eligible routes',Object.keys(x.eligibleRoute).length],['Distinct preparation-ready routes',Object.keys(x.readyRoute).length],['Objectives started',sum(x.objectiveStart)],['Objective state entered',sum(x.objectiveReached)],['Objectives abandoned',sum(x.objectiveEnd)],['Peak sampled helper slots',x.helperSlotPeak],['Sustained entries',sum(x.sustained)],['Hit/custom-state interruptions',sum(x.interrupted)],['Entries with opponent HP loss',sum(x.damageWindow)],['Observed follow-up sequences',sum(x.sequence)],['Follow-up opportunities',sum(x.followOpportunity)],['Unclassified attack entries',sum(x.unclassifiedAttack)],['Neutral state samples',x.decisionSample?Math.round(100*x.neutralSample/x.decisionSample)+'%':'—'],['Limit-break phase entries',x.phases[3]],['Low meter samples',x.decisionSample?Math.round(100*x.lowMeterSample/x.decisionSample)+'%':'—'],['Busy state samples',x.decisionSample?Math.round(100*x.busySample/x.decisionSample)+'%':'—'],['Any ability on cooldown',x.decisionSample?Math.round(100*x.cooldownSample/x.decisionSample)+'%':'—']]){const card=node('div',undefined,'cup-fighter');card.append(node('strong',String(value)),node('div',label,'cup-muted'));deeper.append(card);}result.append(node('h3','Ascension · ability exploration'),deeper,node('p','These are state observations, not proof of completed transformations, successful attacks or exact gate failures.','cup-muted'));
  const entries=node('div');for(const [id,count] of top.slice(0,12)){const ability=profile?.abilities?.find(a=>String(a.state)===id);const k=ability?.name||ability?.kind||'ability';entries.append(node('div',`${k} #${id} · ${count} entries · ${x.sustained[id]||0} sustained · ${x.interrupted[id]||0} interrupted · ${x.damageWindow[id]||0} HP-loss windows`,'cup-muted'));}if(top.length){result.append(node('h3','Most observed abilities'),entries);}const unknown=Object.entries(x.unclassifiedAttack).sort((a,b)=>b[1]-a[1]);if(unknown.length){result.append(node('h3','Unclassified attack states'),node('p',unknown.slice(0,20).map(([id,n])=>'#'+id+' × '+n).join(' · '),'cup-muted'));}if(profile){const missing=node('details',undefined,'arena-options');missing.append(node('summary','Ability coverage & skipped routes'));missing.append(node('p',`${profile.nativeGuards||0} guarded native entries · ${profile.comboRoutes?.length||0} explicit cancel routes · ${Object.keys(profile.objectiveCosts||{}).length} energy objectives`,'cup-muted'));for(const [id,graph] of Object.entries(profile.formGraph||{})){if(graph.possibleUnlocks?.length){missing.append(node('p',`Form #${id} · possible unlocks: ${graph.possibleUnlocks.join(', ')}`,'cup-muted'));}}const counts=profile.counts||{};missing.append(node('p',Object.entries(counts).map(([k,n])=>k+': '+n).join(' · '),'cup-muted'));for(const [kind,id,reason] of (profile.skipped||[]).slice(0,60)){missing.append(node('p',`${kind} ${id??''} · ${reason}`,'cup-muted'));}result.append(missing);const unused=Object.entries(profile.routes||{}).flatMap(([kind,ids])=>ids.filter(id=>!x.states[id]).map(id=>kind+' #'+id));if(unused.length){result.append(node('h3','Additional AI routes not observed'),node('p',unused.slice(0,24).join(' · ')+(unused.length>24?' …':''),'cup-muted'));const gates=node('details',undefined,'arena-options');gates.append(node('summary','Native prerequisite hints'));for(const a of (profile.abilities||[]).filter(a=>a.enabled&&!x.states[a.state]).slice(0,24)){gates.append(node('p',`${a.kind} #${a.state} · ${(a.requirements||[]).join(' · ')||'No extracted resource/form hints'}`,'cup-muted'));}result.append(gates);}}
  const matchups=node('div');for(const [opp,[w,l]] of [...x.matchup.entries()].sort((a,b)=>(b[1][0]+b[1][1])-(a[1][0]+a[1][1])).slice(0,10)){matchups.append(node('div',`${opp} · ${w}W / ${l}L`,'cup-muted'));}result.append(node('h3','Head to head'),matchups,node('h3','Strategy selections'),node('p',strategyNames.map((s,i)=>s+': '+x.strategies[i]).join(' · '),'cup-muted'));
 };selector.onchange=refresh;refresh();const buttons=node('div',undefined,'cup-actions');buttons.append(button('Export V'+COMBAT_REV+' samples',()=>combatExport(combatRows)),button('Export flight recorder',flightDownload));body.append(buttons);
 const load=node('button','Load ability catalog');load.type='button';const status=node('div',undefined,'cup-muted');load.onclick=async()=>{load.disabled=true;status.textContent='Loading build catalog…';try{cat=await loadAbilityCatalog();status.textContent=`${Object.keys(cat).length} fighter profiles loaded. Classifications are inferred from native script entries, not proof of successful activation.`;refresh();const grid=node('div',undefined,'cup-grid');for(const [key,p] of Object.entries(cat)){const card=node('div',undefined,'cup-fighter'),v=node('div');const routes=p.routes||{},enabled=Object.values(routes).reduce((s,a)=>s+a.length,0),known=p.abilities?.length||0;v.append(node('strong',p.personality||key),node('div',`${key} · ${enabled} additional AI routes · ${known} catalogued entry states · ${p.counts?.attack||0} attack entries · ${p.counts?.unclassified||0} unclassified`,'cup-muted'),node('div',Object.entries(routes).map(([k,a])=>k+' '+a.length).join(' · '),'cup-muted'));card.append(v);grid.append(card);}status.append(grid);load.textContent='Catalog loaded';}catch(e){status.textContent='This build’s catalog could not be loaded. '+e.message;load.disabled=false;}};body.append(load,status);content.append(details);
}

function makeTelemetry(){return {revision:COMBAT_REV,forms:[0,0],supers:[0,0],charges:[0,0],counter:[0,0],mobility:[0,0],special:[0,0],combos:[0,0],sampleTicks:[0,0],stunTicks:[0,0],attackTicks:[0,0],damageTaken:[0,0],energyGain:[0,0],energySpent:[0,0],idleGain:[0,0],meterSum:[0,0],fullMeterTicks:[0,0],abilities:[{},{}],strategies:[[],[]],phases:[[],[]],sustained:[{},{}],interrupted:[{},{}],damageWindow:[{},{}],sequence:[{},{}],unclassifiedAttack:[{},{}],followOpportunity:[{},{}],eligibleRoute:[{},{}],readyRoute:[{},{}],objectiveStart:[{},{}],objectiveReached:[{},{}],objectiveEnd:[{},{}],persistentForm:[{},{}],helperSlotPeak:[0,0],neutralSample:[0,0],stunPeak:[0,0],decisionSample:[0,0],busySample:[0,0],lowMeterSample:[0,0],cooldownSample:[0,0],clashes:0,dualSuper:0,kos:0,samples:0,started:performance.now()};}
let eventBox,eventTimeout;
let directorSound=true,directorFX=true,directorAudio=null,directorLastCue=0,directorLastVisual=0,directorEffect=null,directorEffectTimer=0;
try{directorSound=localStorage.getItem('bop-director-audio')!=='off';directorFX=localStorage.getItem('bop-director-fx')!=='off';}catch{}
window.BOP31DuckEnabled=directorSound;
function armDirectorAudio(){if(!directorSound||document.hidden){return;}try{const A=window.AudioContext||window.webkitAudioContext;if(!A){return;}if(!directorAudio){directorAudio=new A();}if(directorAudio.state==='suspended'){directorAudio.resume().catch(()=>{});}}catch{}}
document.addEventListener('pointerdown',armDirectorAudio,{passive:true});document.addEventListener('keydown',armDirectorAudio,{passive:true});
function directorCue(kind){if(!directorSound||!directorAudio||directorAudio.state!=='running'||document.hidden){return;}const now=performance.now();if(now-directorLastCue<350){return;}directorLastCue=now;try{const t=directorAudio.currentTime,osc=directorAudio.createOscillator(),gain=directorAudio.createGain();const spec={form:[95,170,.35],super:[140,52,.23],clash:[170,45,.19],ko:[85,33,.42],phase:[75,110,.25]}[kind];if(!spec){return;}osc.type='sine';osc.frequency.setValueAtTime(spec[0],t);osc.frequency.exponentialRampToValueAtTime(spec[1],t+spec[2]);gain.gain.setValueAtTime(.001,t);gain.gain.linearRampToValueAtTime(.045,t+.035);gain.gain.exponentialRampToValueAtTime(.001,t+spec[2]);osc.connect(gain);gain.connect(directorAudio.destination);osc.start(t);osc.stop(t+spec[2]+.02);osc.onended=()=>{osc.disconnect();gain.disconnect();};}catch{}}
function directorVisual(kind,side){if(!directorFX||matchMedia('(prefers-reduced-motion: reduce)').matches||document.hidden){return;}const canvas=document.getElementById('ikemen-canvas');if(!canvas){return;}const now=performance.now();if(now-directorLastVisual<240){return;}directorLastVisual=now;const r=canvas.getBoundingClientRect();if(r.width<10||r.height<10){return;}if(!directorEffect){const css=node('style');css.textContent=`#bop31-impact{position:fixed;pointer-events:none;z-index:118;overflow:hidden;contain:strict}#bop31-impact[hidden]{display:none!important}#bop31-impact i{position:absolute;inset:0;opacity:0;animation:bop31flash .46s ease-out both;background:radial-gradient(ellipse at var(--origin,50%) 48%,transparent 25%,#e5bc6d44 58%,#f1d59899 100%)}#bop31-impact b{position:absolute;left:var(--origin,50%);top:52%;width:16%;aspect-ratio:1;border:2px solid #fff1bd;border-radius:50%;animation:bop31wave .52s ease-out both}#bop31-impact[data-kind=clash] i{background:radial-gradient(ellipse at center,#fff8 0%,transparent 30%,#85ceff77 85%)}#bop31-impact[data-kind=ko] i{background:radial-gradient(ellipse at center,transparent 20%,#d6904355 85%)}#bop31-impact[data-kind=ko] b{border-color:#ffcf85}@keyframes bop31flash{0%{opacity:0}20%{opacity:.72}100%{opacity:0}}@keyframes bop31wave{0%{opacity:.7;transform:translate(-50%,-50%) scale(.3)}100%{opacity:0;transform:translate(-50%,-50%) scale(5)}}@media(prefers-reduced-motion:reduce){#bop31-impact{display:none!important}}`;document.head.append(css);directorEffect=node('div');directorEffect.id='bop31-impact';directorEffect.setAttribute('aria-hidden','true');document.body.append(directorEffect);}Object.assign(directorEffect.style,{left:r.left+'px',top:r.top+'px',width:r.width+'px',height:r.height+'px'});directorEffect.style.setProperty('--origin',kind==='clash'?'50%':side===1?'32%':side===2?'68%':'50%');directorEffect.dataset.kind=kind;directorEffect.replaceChildren(node('i'),node('b'));directorEffect.hidden=false;clearTimeout(directorEffectTimer);directorEffectTimer=setTimeout(()=>directorEffect.hidden=true,600);}
function directorSettings(){homeShow('Cinematic director','Presentation only · original combat rules remain unchanged.');const grid=node('div',undefined,'home-grid');const toggle=(label,sub,on,fn)=>{const b=button('',()=>{fn(!on);directorSettings();},'home-tile');b.dataset.mode='options';b.setAttribute('aria-pressed',String(on));b.append(modeSymbol('gear'),node('strong',label+' · '+(on?'On':'Off')),node('small',sub));return b;};grid.append(toggle('Impact effects','Bounded flashes and shockwaves · respects reduced motion',directorFX,v=>{directorFX=v;try{localStorage.setItem('bop-director-fx',v?'on':'off');}catch{}}),toggle('Cinematic sound','Subtle original impact and awakening cues',directorSound,v=>{directorSound=v;window.BOP31DuckEnabled=v;try{localStorage.setItem('bop-director-audio',v?'on':'off');}catch{}if(v)armDirectorAudio();}));content.append(grid);
 window.BOPLive?.settings(content);
 content.append(button('Back to settings',homeSettings));}

window.BOP29Event=(kind,label,side,value)=>{
 try{
 if(kind==='heartbeat'){battleHeartbeat(Number(side),Number(value));return;}if(kind.startsWith('native')){flightEvent(kind,side,value,label);return;}if(kind.startsWith('flight')){if(kind==='flightHelpers'&&extraTelemetry&&[1,2].includes(Number(side))){extraTelemetry.helperSlotPeak[Number(side)-1]=Math.max(extraTelemetry.helperSlotPeak[Number(side)-1],Number(value)||0);}flightEvent(kind,side,value,label);return;}if(['form','super','special','charge','counter','mobility','phase','clash','dualSuper','ko','sequence','objectiveStart','objectiveReached','objectiveEnd','persistentForm','foreignLock','heldAnimation','stateCycle','stateLoopLimit','invalidProjectile','expansionRecovery','pursuit','breakAway','pushBlock'].includes(kind)){flightEvent(kind,side,value,label);}
 if(extraTelemetry){const t=extraTelemetry;t.samples++;const i=side-1,v=Number(value);if(i>=0&&i<2){const field={form:'forms',super:'supers',charge:'charges',counter:'counter',mobility:'mobility',special:'special'}[kind];if(field){t[field][i]++;if(Number.isInteger(v)&&v>0&&(Object.hasOwn(t.abilities[i],v)||Object.keys(t.abilities[i]).length<128)){t.abilities[i][v]=(t.abilities[i][v]||0)+1;}}if(kind==='combo'){t.combos[i]=Math.max(t.combos[i],v||0);}if(kind==='stunPeak'&&Number.isFinite(v)&&v>=0){t.stunPeak[i]=Math.max(t.stunPeak[i],v);}if(['sampleTicks','stunTicks','attackTicks','damageTaken','energyGain','energySpent','idleGain','meterSum','fullMeterTicks'].includes(kind)&&Number.isFinite(v)&&v>=0){t[kind][i]+=v;}if(kind==='strategy'&&Number.isInteger(v)&&v>=0&&v<4&&t.strategies[i].length<30){t.strategies[i].push(v);}if(kind==='phase'&&Number.isInteger(v)&&v>=0&&v<4&&t.phases[i].length<40){t.phases[i].push(v);}if(['sustained','interrupted','damageWindow','sequence','unclassifiedAttack','followOpportunity','eligibleRoute','readyRoute','objectiveStart','objectiveReached','objectiveEnd','persistentForm'].includes(kind)&&Number.isInteger(v)&&v>=0){const bucket=t[kind][i];if(Object.hasOwn(bucket,v)||Object.keys(bucket).length<128){bucket[v]=(bucket[v]||0)+1;}}if(['decisionSample','busySample','lowMeterSample','cooldownSample','neutralSample'].includes(kind)&&v===1){t[kind][i]++;}}if(kind==='clash'){t.clashes++;}if(kind==='dualSuper'){t.dualSuper++;}if(kind==='ko'){t.kos++;}}
 const live=window.BOPLive?.event(kind,Number(side)-1,Number(value));
 if(kind==='phase'&&Number(value)!==3){return;}if(!['form','super','clash','ko','phase','dualSuper'].includes(kind)||document.hidden||panel&&!panel.hidden){return;}
 const now=performance.now();if(kind!=='ko'&&kind!=='clash'&&now-lastCinematicAt<400){return;}lastCinematicAt=now;directorCue(kind==='dualSuper'?'super':kind);
 if(live){return;}
 const fps=Number(globalThis.__ikemenFPS);if(!window.BOP33SafeMode&&(!Number.isFinite(fps)||fps>=24||kind==='ko')){directorVisual(kind==='dualSuper'?'super':kind,Number(side));}
 if(!eventBox){const css=node('style');css.textContent=`#bop29-event{position:fixed;z-index:119;pointer-events:none;top:24%;left:50%;transform:translateX(-50%);width:min(76vw,400px);padding:10px 16px;text-align:center;color:#f6e1b9;background:linear-gradient(90deg,transparent,#101723e8 20%,#101723e8 80%,transparent);font:950 italic clamp(16px,4vw,34px) system-ui;letter-spacing:.08em;text-shadow:0 2px 8px #000;border-bottom:2px solid #ffbc63;box-shadow:0 12px 35px #0004;transition:opacity .25s}#bop29-event small{display:block;font:600 11px system-ui;color:#d9c29a;margin-top:4px;letter-spacing:.08em}#bop29-event[hidden]{display:none!important}`;document.head.append(css);eventBox=node('div');eventBox.id='bop29-event';document.body.append(eventBox);}
 eventBox.replaceChildren(node('strong',kind==='form'?'AWAKENING':kind==='super'?'ULTIMATE TECHNIQUE':kind==='clash'?'POWER CLASH':kind==='phase'?'LIMIT BREAK':kind==='dualSuper'?'DUAL ULTIMATES':'FINISHING BLOW'),node('small',kind==='form'||kind==='super'||kind==='phase'?label:kind==='clash'?'PROJECTILE COLLISION':kind==='dualSuper'?'SIMULTANEOUS TECHNIQUES':'KNOCKOUT'));eventBox.hidden=false;clearTimeout(eventTimeout);eventTimeout=setTimeout(()=>{eventBox.hidden=true;},kind==='ko'?1800:1200);
 }catch(e){console.warn('Director presentation:',e.message);}
};
function readIds(text){return text.split(',').filter(Boolean).map(Number);}
function teamName(ids){return ids.map(name).join(' + ');}
function extraMatchup(left,right){const v=node('div',undefined,'cup-matchup');for(const [i,team] of [left,right].entries()){const side=node('div',undefined,'cup-side');side.append(teamArt(team),node('small',extraMode==='wars'?universe.get(team[0]):i?'TEAM 02':'TEAM 01'),node('span',teamName(team)));if(i){v.append(node('div','VS','cup-vs'));}v.append(side);}content.append(v);}
function extraProgress(){const bar=node('div',undefined,'cup-progress'),fill=node('div');fill.style.width=(extraTotal?100*extraRows.length/extraTotal:0)+'%';bar.append(fill);content.append(node('div',extraTotal?`${extraRows.length} / ${extraTotal} decisive fixtures`:`${extraRows.length} decisive elimination heats`,'cup-muted'));if(extraTotal)content.append(bar);}
function extraActions(finished=false){const row=node('div',undefined,'cup-actions');if(!finished){const p=button('Hold competition',()=>{hold=!hold;p.textContent=hold?'Resume competition':'Hold competition';});row.append(p);}row.append(button(finished?'Return to menu':'End session',cancel,finished?'primary':''));content.append(row);}
function warsScores(){const scores=new Map();for(const x of extraRows){const a=universe.get(x.left[0]),b=universe.get(x.right[0]);for(const [u,w] of [[a,x.side===1],[b,x.side===2]]){const s=scores.get(u)||{u,w:0,l:0};if(w){s.w++;}else {s.l++;}scores.set(u,s);}}return [...scores.values()].sort((a,b)=>b.w/(b.w+b.l)-a.w/(a.w+a.l)||b.w-a.w||a.u.localeCompare(b.u));}
function renderWars(){const scores=warsScores();content.append(node('h2','Universe standings'));const grid=node('div',undefined,'cup-grid');for(const x of scores){const c=node('div',undefined,'cup-fighter'),v=node('div');v.append(node('strong',x.u),node('div',`${x.w}W · ${x.l}L · ${Math.round(100*x.w/(x.w+x.l))}%`,'cup-muted'),metric(100*x.w/(x.w+x.l)));markUniverse(c,x.u);c.append(v);grid.append(c);}content.append(grid);return scores;}
function renderLab(rows=labRows){const map=new Map();const get=n=>{if(!map.has(n)){map.set(n,{n,w:0,l:0,forms:0,supers:0,charges:0,combo:0,samples:0});}return map.get(n);};for(const r of rows){for(const [i,n] of [r.a,r.b].entries()){const x=get(n);x[r.side===i+1?'w':'l']++;const t=r.telemetry;if(t?.samples>0){x.samples++;x.forms+=Number(t.forms?.[i])||0;x.supers+=Number(t.supers?.[i])||0;x.charges+=Number(t.charges?.[i])||0;x.combo=Math.max(x.combo,Number(t.combos?.[i])||0);}}}content.append(node('h2','Balance Laboratory'),node('p',`${rows.length} decisive fixtures · historical lab totals (all revisions) · stored on this device. Flags are recommendations, not automatic nerfs. State entries are activation attempts, not confirmed successful attacks. Combo is sampled once per second.`));const grid=node('div',undefined,'cup-grid');for(const x of [...map.values()].sort((a,b)=>b.w/(b.w+b.l)-a.w/(a.w+a.l))){const n=x.w+x.l,p=x.w/n;const c=node('div',undefined,'cup-fighter'),v=node('div');let flag=n<12?'Collect more matches':p>=.75?'Review excessive strength':p<=.25?'Review weak matchup performance':'No win-rate flag';v.append(node('strong',x.n),node('div',`${x.w}W · ${x.l}L · ${Math.round(p*100)}% · ${flag}`,'cup-muted'));if(x.samples){v.append(node('div',`${(x.forms/x.samples).toFixed(1)} forms · ${(x.supers/x.samples).toFixed(1)} supers · ${(x.charges/x.samples).toFixed(1)} charges per sampled match · max sampled combo ${x.combo}`,'cup-muted'));}v.append(metric(p*100));c.append(portraitForName(x.n),v);grid.append(c);}content.append(grid);if(!map.size){content.append(node('p','No completed balance tests yet.'));}const row=node('div',undefined,'cup-actions');renderCombatAnalysis();row.append(button('Export results',()=>{const a=document.createElement('a'),url=URL.createObjectURL(new Blob([JSON.stringify({version:'2.9',matches:rows},null,2)],{type:'application/json'}));a.href=url;a.download='bop-balance-v29.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}));content.append(row);}
function renderRecent(){if(extraMode==='wars'){renderWars();}if(extraMode==='lab'){renderLab();}const grid=node('div',undefined,'cup-grid');for(const r of extraRows.slice(-6).reverse()){const c=node('div',undefined,'cup-fighter'),v=node('div');v.append(node('strong',teamName(r.side===1?r.left:r.right)+' wins'),node('div',teamName(r.left)+' vs '+teamName(r.right),'cup-muted'));c.append(v);grid.append(c);}content.append(node('h2','Recent fixtures'),grid);}
function extraUI(action,payload){
 if(action==='extraRecover')return recoverScreen(payload,true);
 if(action==='extraBegin'){window.BOPCinema?.resetReel();competitionActive=true;const [mode,n]=payload.split('|');extraMode=mode;extraTotal=Number(n)||0;extraRows=[];extraTelemetry=null;return '';}
 if(action==='extraMatch'){const [a,b,n,t,attempt]=payload.split('|');extraTelemetry=null;show(modeNames[extraMode],`Fixture ${n}${Number(t)?' of '+t:''}${Number(attempt)>1?' · Draw replay '+attempt:''}`);extraMatchup(readIds(a),readIds(b));extraProgress();extraActions();return '';}
 if(action==='extraResult'){flightFinish('completed');window.BOP33SafeMode=false;const [a,b,s]=payload.split('|'),left=readIds(a),right=readIds(b),side=Number(s);if(![1,2].includes(side)){return 'cancel';}
 const r={left,right,side};extraRows.push(r);if(left.length===1&&right.length===1){saveCombat(left[0],right[0],side,extraMode);}
 if(extraMode==='lab'&&left.length===1&&right.length===1){labRows.push({at:Date.now(),a:name(left[0]),b:name(right[0]),side,telemetry:extraTelemetry?{forms:extraTelemetry.forms,supers:extraTelemetry.supers,charges:extraTelemetry.charges,combos:extraTelemetry.combos,samples:extraTelemetry.samples,revision:COMBAT_REV}:null});labRows=labRows.slice(-4000);persistLab();}extraTelemetry=null;show(teamName(side===1?left:right)+' wins',modeNames[extraMode]);extraMatchup(left,right);extraProgress();renderRecent();extraActions();return '';}
 if(action==='extraDraw'){flightFinish('draw');window.BOP33SafeMode=false;extraTelemetry=null;show('Draw',payload);extraProgress();extraActions();return '';}
 if(action==='extraSurvivors'){show('Arena survivors','Winning teams advance; surviving contenders are rotated into the next heat.');const grid=node('div',undefined,'cup-grid');for(const id of readIds(payload)){const card=node('div',undefined,'cup-fighter'),art=portraitFor(id);art.classList.add('arena-stat-art');card.append(art,node('strong',name(id)));grid.append(card);}content.append(grid);extraProgress();extraActions();return '';}
 if(action==='extraChampion'){competitionActive=false;show('Tournament of Power champion','Final surviving contender');const c=node('div',undefined,'cup-champion');c.append(teamArt([Number(payload)]),node('div','🏆','cup-trophy'),node('strong',name(payload)));content.append(c);const id=Number(payload);
 const road=extraRows.flatMap(r=>{
  const won=r.side===1?r.left:r.right;
  if(!won.includes(id))return [];
  return (r.side===1?r.right:r.left).map(podiumFighter);
 });
 window.BOPLive?.celebrate(c,podiumFighter(id),'Tournament of Power',road,{});
 window.BOPCinema?.highlights(content);extraActions(true);return '';}
 if(action==='extraComplete'){
  competitionActive=false;
  show(modeNames[extraMode]+' complete','All scheduled fixtures finished.');
  if(extraMode==='wars'){
   const scores=warsScores(),best=scores[0];
   const win=scores.filter(x=>x.w*(best.w+best.l)===best.w*(x.w+x.l));
   const c=node('div',undefined,'cup-champion'),draw=win.length>1,label=win.map(x=>x.u).join(' / ');
   c.append(node('div','🏆','cup-trophy'),node('strong',draw?label+' — tied':label));
   content.append(c);
   window.BOPLive?.celebrate(c,{label,draw},'Universe Wars',[],{});
  }
  window.BOPCinema?.highlights(content);
  extraProgress();renderRecent();extraActions(true);return '';
 }
 if(action==='extraAbort'){flightFinish('aborted');competitionActive=false;extraTelemetry=null;show('Competition ended',payload);extraProgress();renderRecent();extraActions(true);return '';}
 return 'cancel';
}

// Count each cross-universe pairing once without enumerating the full bracket.
function competitionSelection(ids,universes,mode,repeats){
 let warning=ids.size<2?' Select at least 2 fighters.':'';
 let matches=Math.max(0,ids.size-1);
 if(mode==='power'){
  warning=ids.size<4?' Select at least 4 fighters.':'';
  return {warning,description:'2v2 heats'};
 }
 if(mode==='lab')matches=ids.size*(ids.size-1)*repeats/2;
 if(mode==='wars'){
  const counts=new Map();
  let total=0;
  matches=0;
  for(const id of ids){
   const group=universes.get(id)||'Unassigned';
   const seen=counts.get(group)||0;
   matches+=total-seen;
   counts.set(group,seen+1);
   total++;
  }
  if(!matches||counts.has('Unassigned'))warning=' Select fighters from at least two assigned universes.';
 }
 return {warning,description:matches+' matches'};
}
// Keep the rail in selection order even when the roster is filtered or paged.
function lineupBanner(remove){
 const banner=node('section',undefined,'lineup-banner'),total=node('strong');
 const label=node('div',undefined,'lineup-title'),rail=node('div',undefined,'lineup-rail');
 label.append(node('small','Lineup'),total);
 total.setAttribute('aria-live','polite');
 banner.setAttribute('aria-label','Selected competitors');
 banner.append(label,rail);
 const tiles=new Map();
 function sync(){
  const previous=tiles.size;
  for(const [id,tile] of tiles){
   if(!chosen.has(id)){tile.remove();tiles.delete(id);}
  }
  let index=0;
  for(const id of chosen){
   let tile=tiles.get(id);
   if(!tile){
    tile=button('',()=>remove(id),'lineup-entry');
    tile.title='Remove '+name(id);
    tile.setAttribute('aria-label',tile.title);
    universeColors(tile,universe.get(id));
    tile.append(portraitFor(id),node('b'),node('span','×'));
    tiles.set(id,tile);
   }
   // Random selection and Select all may reuse tiles in a different order.
   if(rail.children[index]!==tile)rail.insertBefore(tile,rail.children[index]||null);
   const number=String(++index);
   if(tile.children[1].textContent!==number)tile.children[1].textContent=number;
  }
  if(previous!==chosen.size)total.textContent=String(chosen.size);
  banner.hidden=!chosen.size;
  panel.classList.toggle('has-lineup',!!chosen.size);
  if(chosen.size===previous+1)rail.scrollLeft=rail.scrollWidth;
  else if(chosen.size>previous+1)rail.scrollLeft=0;
 }
 return {banner,sync};
}
function arenaOptions(){
 return [[0,'Automatic arena'],...homeStages.map(stage=>[stage.id,stage.label])];
}
function setup(payload,restore=null){
 void refreshInstalled();
 panel?.classList.remove('arena-home','arena-select','glacier-home');competitionActive=false;universe.clear();portraitKeys.clear();extraMode='cup';extraRows=[];extraTelemetry=null;
 roster=new Map(payload.split('\n').filter(Boolean).map(row=>{const [id,label,u,key]=row.split('\t');universe.set(Number(id),u||'Unassigned');if(key){portraitKeys.set(Number(id),key);}return[Number(id),fighterLabel(key,label)];}));
 checkpoint=remapCup(checkpoint);
 chosen=new Set((restore?.ids||[]).filter(id=>roster.has(id)));history=[];rounds=[];tree=[];seeds=[];current=null;command='';recorded=new Set();crowned=false;
 show('Competitions','');
 panel.classList.add('competition-setup');
 const lineup=lineupBanner(id=>{chosen.delete(id);update();});
 content.append(lineup.banner);
 const modes=node('div',undefined,'arena-modes'),mode={value:restore?.mode||'cup'},modeButtons=new Map();
 const modeInfo={cup:['Knockout bracket','Single elimination. Last fighter standing wins.',['luffy','naruto']],power:['2v2 elimination','At least 4 fighters. Rotating 2v2 heats, followed by a final duel.',['guy','kaido']],wars:['Cross-universe battles','Every selected fighter faces opponents from other universes. Highest win percentage wins.',['madara','whitebeard']],lab:['Matchup testing','Every pair fights on alternating sides. Real results flag potential balance issues, without automatic changes. Large sessions can take hours.',['law','kakashi']]};
 for(const [key,title] of Object.entries(modeNames)){const b=button('',()=>{mode.value=key;update();},'arena-mode'),art=node('div',undefined,'arena-mode-art');for(const k of modeInfo[key][2]){art.append(portrait(k,k));}b.append(art,node('strong',title),node('small',modeInfo[key][0]));modes.append(b);modeButtons.set(key,b);}
 const hint=node('p',undefined,'mode-hint'),count=node('p',undefined,'arena-count'),grid=node('div',undefined,'arena-roster'),boxes=new Map();
 const controls=node('div',undefined,'cup-row'),n=node('input');n.type='number';n.min=2;n.max=roster.size;n.value=restore?.amount??Math.min(8,roster.size);n.setAttribute('aria-label','Number of random participants');
 controls.append(button('Select all',()=>{chosen=new Set(roster.keys());update();}),button('Clear',()=>{chosen.clear();update();}),n,button('Random selection',()=>{let size=Math.max(2,Math.min(roster.size,Math.floor(Number(n.value)||2)));let a=[...roster.keys()];for(let i=a.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[a[i],a[j]]=[a[j],a[i]];}chosen=new Set(a.slice(0,size));update();}));
 const bar=node('div',undefined,'arena-controlbar');bar.append(count,controls);
 const list=rosterList([...roster].map(([id,label])=>({id,label,universe:universe.get(id),search:label+' '+universe.get(id)+' '+(portraitKeys.get(id)||'')})),grid,(rows,reset)=>{
 if(reset){boxes.clear();}
 for(const {id,label} of rows){const l=node('label',undefined,'arena-fighter'),b=node('input');b.type='checkbox';b.setAttribute('aria-label','Select '+label);b.onchange=async()=>{
 const key=portraitKeys.get(id);
 if(b.checked&&preview&&!installed.has(key)){
  b.checked=false;
  if(!await ensureFighters([key]))return;
  b.checked=true;
 }
 if(b.checked){chosen.add(id);}else{chosen.delete(id);}
 update();
};l.append(b);fillFighterCard(l,portraitFor(id),label,universe.get(id));lockCard(l,portraitKeys.get(id));grid.append(l);boxes.set(id,b);}},update,universeFilter(universe.values()));
 const [arenaLabel,arena]=selectField('Arena',arenaOptions());
 arenaLabel.className='competition-arena';
 arena.value=restore?.stage||'0';
 content.append(modes,hint,arenaLabel,bar,list.bar,grid);
 const opts=node('div',undefined,'cup-row'),[wl,w]=selectField('Format',[[2,'Best of 3'],[1,'Best of 1'],[3,'Best of 5']]),[tl,t]=selectField('Round timer',[[99,'99 sec'],[60,'60 sec'],[120,'120 sec'],[240,'240 sec']]),[sl,s]=selectField('Seeding',[['random','Random'],['manual','Selection order']]),[rl,reps]=selectField('Lab repeats per pair',[[2,'2 · alternating sides'],[4,'4 · alternating sides']]);
 w.value=restore?.format||'1';t.value=restore?.timer||'240';s.value=restore?.seed||'random';reps.value=restore?.repeats||'2';opts.append(wl,tl,sl,rl);const advanced=node('details',undefined,'arena-options');advanced.append(node('summary','Match rules & records'),opts);advanced.open=!!restore?.open;bar.before(advanced);
 const schedule=node('div',undefined,'cup-row');
 const picks=restore?.picks||{};
 function roundFields(){
  const size=mode.value==='cup'&&chosen.size>2?Math.ceil(Math.log2(chosen.size)):0;
  if(schedule.childElementCount===size)return;
  schedule.replaceChildren();
  for(let i=0;i<size;i++){
   const title=i===size-1?'Grand final arena':'Round '+(i+1)+' arena';
   const key=i===size-1?'final':i;
   const [label,select]=selectField(title,[['','Use tournament arena'],...arenaOptions()]);
   select.value=picks[key]??'';
   select.onchange=()=>picks[key]=select.value;
   schedule.append(label);
  }
 }
 advanced.append(schedule);
 function scheduledStages(stage){
  if(mode.value!=='cup')return null;
  const rounds=Array.from(schedule.querySelectorAll('select'),select=>select.value===''?stage:Number(select.value));
  return rounds.some(id=>id!==stage)?rounds:null;
 }
 const actions=node('div',undefined,'arena-footer');
 const start=button('Start Battle of Power Cup',async()=>{
  if(start.disabled)return;
  if(preview&&!await ensureFighters([...chosen].map(id=>portraitKeys.get(id))))return;
  const stage=Number(arena.value);
  const roundStages=scheduledStages(stage);
  if(preview&&!await prepareArenas([stage,...(roundStages??[])]))return;
  extraMode=mode.value;
  const fighters=[...chosen].join(',');
  if(extraMode==='cup'){
   if(validCheckpoint(checkpoint)&&!await BOPConfirm('Replace your saved Cup with a new tournament?'))return;
   resumePending=null;
   cupRules={wins:Number(w.value),seconds:Number(t.value),stage,roundStages};
   command=`start|${w.value}|${t.value}|8|${s.value}|${fighters}`;
  }else{
   const repeats=extraMode==='lab'?reps.value:1;
   command=`extra|${extraMode}|${w.value}|${t.value}|${repeats}|${fighters}`;
  }
  command+=arenaSuffix(stage,roundStages);
  cover('Preparing competition');
  hide();
 },'primary');
 const state=()=>({ids:[...chosen],mode:mode.value,stage:arena.value,format:w.value,timer:t.value,seed:s.value,repeats:reps.value,amount:n.value,picks,open:advanced.open});
 if(validCheckpoint(checkpoint)){
  const cp=checkpoint;
  const resume=button(`Resume saved Cup · ${cp.results.length}/${cp.seeds.length-1}`,async()=>{
   if(preview&&!await ensureFighters(cp.seeds.map(id=>portraitKeys.get(id))))return;
   await restoreCup(cp);
  },'primary');
  modes.before(resume);
 }else if(checkpoint){
 content.append(node('p','A saved Cup exists but its roster no longer matches this build. Start a new Cup.','cup-muted'));
 }
 const records=node('div',undefined,'record-actions');
 records.append(button('Battle intelligence',()=>{const saved=state();showStats(()=>setup(payload,saved));}),button('Lab history',()=>{const saved=state();show('Balance Laboratory','Historical balance test results');renderLab();const r=node('div',undefined,'cup-actions');r.append(button('Back',()=>setup(payload,saved),'primary'));content.append(r);}));advanced.append(records);actions.append(button('Back',cancel),start);content.append(actions);
 function update(){
  lineup.sync();roundFields();
  const modeKey=mode.value;
  const info=competitionSelection(chosen,universe,modeKey,Number(reps.value));
  count.textContent=chosen.size+' / '+roster.size+' selected · '+info.description;
  start.disabled=!!info.warning;
  start.textContent=modeKey==='cup'?'Start Battle of Power Cup':'Start '+modeNames[modeKey];
  hint.textContent=modeInfo[modeKey][1]+(chosen.size?info.warning:'');
  sl.hidden=modeKey!=='cup';
  rl.hidden=modeKey!=='lab';
  for(const [key,b] of modeButtons){b.setAttribute('aria-pressed',String(key===modeKey));}
  for(const [id,b] of boxes){b.checked=chosen.has(id);}
 }
 reps.onchange=update;list.render();resumeRecycledCup();
}
function actions(txt='Cancel cup'){const row=node('div',undefined,'cup-actions');row.append(button(txt,cancel,txt==='Return to menu'?'primary':''));content.append(row);}
// Full viewport home + quick selection. Native engine supplies the roster and consumes only validated commands.
let homeCommand='',homeRoster=[],homeMode='',homeA=null,homeB=null,homeStages=[];
const defaultMatchRules=()=>({team:'single',stage:0,timer:0,wins:0,partners:[null,null],pal:[0,0]});
let homeRules=defaultMatchRules(),homeScroll=0,fullInitialized=false,fullWanted=true,fullPending=false;
function updateFullButton(){const b=document.getElementById('bop-home-fullscreen');if(b){b.setAttribute('aria-label',document.fullscreenElement?'Exit fullscreen':'Enter fullscreen');b.setAttribute('aria-pressed',String(!!document.fullscreenElement));}}
function stopFullGesture(){document.removeEventListener('click',fullGesture,true);document.removeEventListener('keydown',fullGesture,true);}
async function enterFull(){if(!fullWanted||fullPending||document.fullscreenElement||!document.documentElement.requestFullscreen){return;}fullPending=true;try{await document.documentElement.requestFullscreen();stopFullGesture();}catch{}finally{fullPending=false;updateFullButton();}}
function fullGesture(e){if(!e.isTrusted||e.target?.closest?.('#bop-home-fullscreen')){return;}if(fullWanted&&!document.fullscreenElement){void enterFull();}}
function initFull(){
 if(fullInitialized)return;
 fullInitialized=true;
 if(!document.fullscreenEnabled||!document.documentElement.requestFullscreen)return;
 document.addEventListener('fullscreenchange',()=>{
  if(document.fullscreenElement){stopFullGesture();}
  else if(!fullPending){fullWanted=false;stopFullGesture();}
  updateFullButton();
 });
 document.addEventListener('click',fullGesture,true);
 document.addEventListener('keydown',fullGesture,true);
 if(navigator.userActivation?.isActive)void enterFull();
}
async function toggleFull(){if(fullPending){return;}try{if(document.fullscreenElement){fullWanted=false;stopFullGesture();await document.exitFullscreen();}else{fullWanted=true;await enterFull();}}catch{}finally{updateFullButton();}}
const findHomeFighter=id=>homeRoster.find(f=>f.id===id);
function validHomePalette(id,pal){return pal===0||!!findHomeFighter(id)?.pals.includes(pal);}
function homeMatchReady(){return !!findHomeFighter(homeA)&&!!findHomeFighter(homeB)&&validHomePalette(homeA,homeRules.pal[0])&&validHomePalette(homeB,homeRules.pal[1])&&(homeRules.team==='single'||homeRules.partners.every(id=>!!findHomeFighter(id)));}
function homeMatchCommand(){const r=homeRules;if(r.team==='single'&&!r.stage&&!r.timer&&!r.wins&&!r.pal.some(Boolean)){return `quick|${homeMode}|${homeA}|${homeB}`;}const a=[homeA],b=[homeB];if(r.team!=='single'){a.push(r.partners[0]);b.push(r.partners[1]);}return `match|${homeMode}|${r.team}|${a.join(',')}|${b.join(',')}|${r.stage}|${r.timer}|${r.wins}|${r.pal[0]}|${r.pal[1]}`;}

const homeModes={randomtest:['Competitions','Tournaments · universe wars','trophy'],freebattle:['Fight','Take control · challenge a fighter','swords'],training:['Training','Master your moves','target'],watch:['Spectate','Watch Legendary AI battle','eye'],options:['Settings','Display · controls · game options','gear']};
const homeArt={
 arena:'<path d="M7 80 37 24l18 31 13-21 25 46zM28 41l10 9 8-9"/><circle cx="74" cy="15" r="7"/>',
 screen:'<rect x="9" y="14" width="82" height="55" rx="7"/><path d="M50 69v16m-21 0h42"/>',
 film:'<rect x="10" y="15" width="80" height="70" rx="8"/><path d="M24 15v70m52-70v70M10 37h14m-14 26h14m52-26h14M76 63h14M42 36l20 14-20 14z"/>',
 search:'<circle cx="42" cy="42" r="29"/><path d="m63 63 24 24"/>',
 fullscreen:'<path d="M14 38V14h24m24 0h24v24m0 24v24H62m-24 0H14V62"/>',
 back:'<path d="M45 20 14 50l31 30M14 50h72"/>',
 random:'<path d="M10 25h12c24 0 27 50 52 50h14L72 59m16 16L72 91M10 75h12q11 0 20-15m16-20q9-15 16-15h14L72 9m16 16L72 41"/>',
 sliders:'<path d="M8 30h15m27 0h42M8 70h42m27 0h15"/><circle cx="36" cy="30" r="12"/><circle cx="64" cy="70" r="12"/>',
 swords:'<path d="M18 18 75 75m-11 0 11-11M10 10l21 8-13 13zM82 18 25 75m0-11 11 11m54-65-21 8 13 13z"/><path d="M41 44l14 14M45 58l13-13"/>',target:'<circle cx="50" cy="50" r="34"/><circle cx="50" cy="50" r="22"/><circle cx="50" cy="50" r="9"/><path d="M50 5v16m0 58v16M5 50h16m58 0h16"/>',eye:'<path d="M6 50Q50 3 94 50 50 97 6 50Z"/><circle cx="50" cy="50" r="20"/><path d="m46 39 15 11-15 11z"/>',trophy:'<path d="M29 14h42v26q0 24-21 27-21-3-21-27zM29 23H11v8q0 18 22 20m38-28h18v8q0 18-22 20M50 67v17M33 90h34M42 84h16"/><path d="m50 24 4 9 10 1-8 7 2 10-8-5-8 5 2-10-8-7 10-1z"/>',gear:'<path d="m43 9 14 0 3 13 10 6 13-4 7 12-10 9v11l10 9-7 12-13-4-10 6-3 12H43l-3-12-10-6-13 4-7-12 10-9V45l-10-9 7-12 13 4 10-6z"/><circle cx="50" cy="50" r="16"/>'};
function modeSymbol(kind){const art=node('div',undefined,'home-symbol');art.setAttribute('aria-hidden','true');art.innerHTML='<svg viewBox="0 0 100 100" fill="none" stroke="currentColor" stroke-width="6" stroke-linejoin="round" stroke-linecap="round">'+homeArt[kind]+'</svg>';return art;}
function homeShow(title,sub){show(title,sub);panel.classList.add('arena-home');panel.setAttribute('aria-label',title);}
function homeHide(){panel?.classList.remove('arena-home','arena-select','glacier-home');panel?.setAttribute('aria-label','Battle of Power Cup');const tools=document.getElementById('bop-tools');if(tools){tools.classList.remove('bop-full-tools');tools.hidden=true;}hide();}
// The build embeds only display data. Native references are assigned by
// Ikemen at startup and must be resolved again by key before dispatch.
// Keep the preview, native roster and competition bracket on the same labels.
// Pack IDs are stable and are also used by saved brackets and asset URLs.
const fighterNames=new Map(Object.entries({
 as_nodt:'Äs Nödt',baki_hanma:'Baki Hanma',bonney_v2:'Jewelry Bonney',
 gaara_stardust:'Gaara (Stardust)',garou:'Monster Garou',garou_cosmic:'Cosmic Garou',
 genos:'Genos',guy:'Might Guy (Eight Gates)',halibel_mounir:'Tier Harribel',
 ichigo:'Ichigo (TYBW)',kid:'Eustass Kid',ken:'Ken Masters',
 m_bison:'M. Bison',
 neji_babydesu:'Neji (Baby Desu)',renji:'Renji Abarai',rock_lee_stardust:'Rock Lee (Stardust)',
 sado_inseph:'Sado (InSeph)',sagat:'Sagat',shinji:'Shinji Hirako',
 tatsumaki_kuro:'Tatsumaki',tenjiro:'Tenjiro Kirinji',
 toshiro:'Toshiro Hitsugaya',uryu:'Uryu Ishida',whitebeard_prime:'Whitebeard (Prime)'
}));
function fighterLabel(key,label){
 // Only the Egghead pack carries this variant. Keep the base fighter's name.
 if(key==='luffy'&&label==='Luffy Egg Head')return 'Luffy (Egghead)';
 return fighterNames.get(key)||label.replaceAll('_',' ');
}
const preview=window.BOPRoster?.map(f=>({...f,label:fighterLabel(f.key,f.label)}));
let installed=new Set(),installBusy=false,awaitingEngine=null,engineReady=false;
function paintLocks(){
 for(const card of document.querySelectorAll('[data-fighter-key]')){
  const locked=!installed.has(card.dataset.fighterKey);
  card.classList.toggle('needs-download',locked);
  card.setAttribute('aria-description',locked?'Download required':'Downloaded');
 }
}
function lockCard(card,key){
 if(!preview)return;
 card.dataset.fighterKey=key;
 const badge=node('span',undefined,'download-lock');badge.setAttribute('aria-hidden','true');
 card.append(badge);
}
let installGeneration=0;
async function refreshInstalled(){
 if(!preview)return;
 const generation=++installGeneration;
 void refreshArenas();
 try{
  const result=await BOPAssets.installedFighters();
  if(generation===installGeneration&&!installBusy){installed=result;paintLocks();}
 }
 catch(e){console.warn('Checking installed fighters:',e.message);}
}
function progressDialog(){
 const dialog=node('dialog',undefined,'download-dialog');
 const title=node('strong','Checking saved files…'),bar=node('progress'),stop=button('Cancel',cancelInstall);
 const controller=new AbortController();
 function cancelInstall(){controller.abort();}
 dialog.addEventListener('cancel',e=>{e.preventDefault();cancelInstall();});
 dialog.append(title,bar,stop);document.body.append(dialog);dialog.showModal();
 return {dialog,title,bar,controller,get cancelled(){return controller.signal.aborted;}};
}
const ensureFighters=list=>installSelection(list,false);
const arenaKey=label=>window.BOPCinema?.arenaKey(label);
let savedArenas=new Set();
function paintArenaLock(button){
 const locked=!savedArenas.has(button.dataset.arenaKey);
 button.classList.toggle('needs-download',locked);
 button.setAttribute('aria-description',locked?'Download required':'Downloaded');
}
function paintArenaLocks(){
 document.querySelectorAll('[data-arena-key]').forEach(paintArenaLock);
}
async function refreshArenas(){
 if(!preview)return;
 const generation=installGeneration;
 try{
  const saved=await BOPAssets.installedArenas();
  if(generation!==installGeneration||installBusy)return;
  savedArenas=saved;
  paintArenaLocks();
 }catch(error){console.warn('Checking saved arenas',error);}
}
window.BOPMaps={
 enabled:Boolean(preview),
 decorate(button,label){
  const key=arenaKey(label);
  if(!key||!preview)return;
  button.dataset.arenaKey=key;
  const lock=node('span',undefined,'download-lock');
  lock.setAttribute('aria-hidden','true');
  button.append(lock);
  paintArenaLock(button);
 },
 choose(label){
  const key=arenaKey(label);
  return key?installSelection([key],true,label):true;
 }
};
function autoArena(){
 const pool=homeStages.filter(stage=>savedArenas.has(arenaKey(stage.label)));
 return String(pool.length?pool[Math.floor(Math.random()*pool.length)].id:0);
}
async function prepareArenas(ids){
 if(!preview)return true;
 const keys=ids.map(id=>arenaKey(homeStages.find(s=>s.id===id)?.label)).filter(Boolean);
 if(ids.includes(0)){
  await refreshArenas();
  // The launcher can start a quick fight before native IDs are available.
  const first=savedArenas.values().next().value;
  if(!keys.length)keys.push(first||(homeMode==='training'?'stage0-720':'bop-1'));
 }
 if(!keys.length)return true;
 const title=homeStages.find(s=>arenaKey(s.label)===keys[0])?.label||
  (keys[0]==='stage0-720'?'Training Room':window.BOPCinema.themes[Number(keys[0].slice(4))-1]?.[0]);
 return installSelection(keys,true,new Set(keys).size===1?title:'tournament arenas');
}
async function downloadSelection(ui,plan,keys,title){
 ui.dialog.close();
 const label=title||(keys.length===1?preview.find(f=>f.key===keys[0])?.label:keys.length+' fighters');
 if(!await BOPConfirm('Save '+BOPAssets.mib(plan.total)+' on this device to play. Existing files are reused.','Download '+label+'?','Download'))return false;
 ui.dialog.showModal();ui.title.textContent='Downloading…';ui.bar.max=plan.total;ui.bar.value=0;
 const result=await BOPAssets.saveOffline(plan,(saved,total,files,count,pending=0)=>{
  ui.bar.value=saved+pending;
  const status=pending&&saved+pending>=total?'Verifying… ':BOPAssets.mib(saved+pending)+' of '+BOPAssets.mib(total);
  ui.title.textContent=status+' · '+files+'/'+count+' saved';
 },()=>ui.cancelled,ui.controller);
 return !result.cancelled;
}
async function installSelection(list,arena,title){
 if(!preview)return true;
 const keys=[...new Set(list)];
 if(!keys.length||installBusy)return false;
 installBusy=true;
 const ui=progressDialog();
 const [savedKeys,planner]=arena?[savedArenas,BOPAssets.arenaPlan]:[installed,BOPAssets.fighterPlan];
 ++installGeneration;
 try{
  const plan=await planner(keys,()=>ui.cancelled,ui.controller.signal);
  if(ui.cancelled)return false;
  if(plan.total){
   for(const key of keys)savedKeys.delete(key);
   if(!await downloadSelection(ui,plan,keys,title))return false;
  }
  for(const key of keys)savedKeys.add(key);
  return true;
 }catch(e){
  if(ui.cancelled)return false;
  ui.dialog.close();
  await BOPConfirm(e.message+'. Check your connection and free space, then try again.','Download incomplete','OK');
  return false;
 }finally{
  ui.dialog.remove();installBusy=false;paintLocks();paintArenaLocks();void refreshInstalled();
 }
}
function requestEngine(action){
 awaitingEngine=action;
 homeHide();
 document.getElementById('overlay')?.classList.remove('hidden');
 window.BOPStartEngine();
}
function dispatchPending(){
 const action=awaitingEngine;awaitingEngine=null;
 if(action.type==='menu'){homeSend(action.value);return;}
 const resolve=key=>homeRoster.find(f=>f.key===key)?.id??null;
 homeA=resolve(action.a);homeB=resolve(action.b);
 if(action.type==='advanced'){homeAdvanced(action.arena);return;}
 if(!homeMatchReady()){
  quickPicker();content.prepend(node('p','The roster changed. Please select your fighters again.'));return;
 }
 homeSend(homeMatchCommand());
}
function loadPreview(){
 window.addEventListener("bop-offline-saved",()=>{void refreshInstalled();});
 homeRoster=preview.map((f,id)=>({...f,id,pals:[]}));
 document.getElementById('overlay')?.classList.add('hidden');
 homeDashboard();initFull();
 if(memoryResumeToken())homeSend('randomtest');
}
function homeSend(value){if(homeCommand)return;
 if(preview&&!engineReady){
  requestEngine(/^(quick|match)\|/.test(value)?{type:'battle',a:findHomeFighter(homeA)?.key,b:findHomeFighter(homeB)?.key}:{type:'menu',value});
  return;
 }
 homeCommand=value;
 if(value==='randomtest'){cover('Opening competitions');}
 else if(value.startsWith('quick|')||value.startsWith('match|')){matchMode=homeMode;
 for(const f of homeRoster)if((f.id===homeA||f.id===homeB)&&f.key)window.BOPAssets?.selected('chars/'+f.key+'/');
 cover('Entering the arena');battleControls(true);
 }
 homeHide();
}
function homeDashboard(){
 window.BOPLive?.warmMotion([]);
 homeMode='';homeA=homeB=null;homeRules=defaultMatchRules();homeScroll=0;
 homeShow('Battle of Power','');
 panel.classList.add('glacier-home');
 const header=node('div',undefined,'home-header'),logo=node('h1','Battle of ');
 logo.append(node('strong','Power'));
 const hero=node('div',undefined,'home-hero'),grid=node('div',undefined,'mode-dock');
 hero.append(logo);
 const full=button('',toggleFull,'full-toggle');
 full.id='bop-home-fullscreen';
 full.append(modeSymbol('fullscreen'));full.disabled=!document.fullscreenEnabled;
 if(full.disabled)full.title='Fullscreen is not supported by this browser';
 for(const [key,[title,sub,art]] of Object.entries(homeModes)){
  const tile=button('',()=>{
   if(key==='options'){homeSettings();return;}
   if(key==='randomtest'){homeSend(key);return;}
   homeMode=key;homeA=homeB=null;quickPicker();
  },'home-tile');
  tile.dataset.mode=key;tile.setAttribute('aria-label',title);tile.title=sub;
  tile.append(modeSymbol(art));
  if(key==='options')header.append(tile);
  else{
   tile.append(node('strong',title));
   if(key==='randomtest')tile.append(node('small','Cup  /  Teams  /  Universe Wars'));
   grid.append(tile);
  }
 }
 header.append(full);
 const info=node('div',undefined,'home-meta');
 info.append(node('span',homeRoster.length+' fighters · Legendary AI'),node('span',window.BOPVersion?.snapshot?.().label||'V'+COMBAT_REV));
 content.replaceChildren(header,hero,grid,info);
 // Opt-in visual checks only. No third-party requests, clicks or tracking.
 const previewAd=new URLSearchParams(location.search).get('testAd');
 if(previewAd==='space'||previewAd==='sea'){
  const banner=node('aside',undefined,'bop-test-banner');
  banner.dataset.theme=previewAd;
  banner.append(node('small','TEST AD'),node('span',previewAd==='sea'?'Fishing Buddy · Plan your next catch':'Solar Drift · Explore the planets'));
  info.replaceWith(banner);
 }
 updateFullButton();
}
function homeSettings(){homeShow('Settings','Make the arena yours.');const grid=node('div',undefined,'home-grid');for(const [icon,label,sub,act] of [['screen','Display & storage','Rendering quality · offline assets · refresh version',()=>{const tools=document.getElementById('bop-tools');if(tools){tools.classList.add('bop-full-tools');tools.hidden=false;tools.scrollTop=0;}}],['gear','Native game settings','Controls · audio · gameplay options',()=>homeSend('options')],['film','Cinematic director','Battle detail · lighting · sound',directorSettings]]){const b=button('',act,'home-tile');b.dataset.mode='options';b.setAttribute('aria-label',label);b.append(modeSymbol(icon),node('strong',label),node('small',sub));grid.append(b);}content.append(grid,button('Back to home',homeDashboard));}
function homeAdvanced(openArena=false){
 void refreshArenas();
 if(preview&&!engineReady)return requestEngine({type:'advanced',arena:openArena,a:findHomeFighter(homeA)?.key,b:findHomeFighter(homeB)?.key});
 homeShow('Match options','Keep your selected fighters and customise the match.');
 const optionsPreview=node('div',undefined,'match-option-preview');for(const [i,id] of [homeA,homeB].entries()){const f=findHomeFighter(id),c=node('div',undefined,'match-option-fighter');if(f){c.append(portrait(f.key,f.label));}
 c.append(node('div',undefined,'match-option-label'));c.lastChild.append(node('small',i===0?'PLAYER 1':'PLAYER 2'),node('strong',f?.label||'Not selected'));optionsPreview.append(c);}content.append(optionsPreview);
 const r={...homeRules,partners:[...homeRules.partners],pal:[...homeRules.pal]};
 const fields=node('div',undefined,'match-rule-grid');
 const add=(label,opts,value,change,parent=fields)=>{const [l,s]=selectField(label,opts);s.value=String(value);s.addEventListener('change',()=>change(s.value));parent.append(l);return s;};
 const training=homeMode==='training';const teamOptions=[['single','Single · 1 vs 1'],['simul','Simul · 2 vs 2'],['tag','Tag · 2 vs 2'],['turns','Turns · 2 vs 2']];
 const partners=node('div',undefined,'match-rule-grid match-partners');
 add('Team mode',training?teamOptions.slice(0,1):teamOptions,r.team,v=>{r.team=v;partners.hidden=v==='single';});
 const arena=add('Arena',arenaOptions(),r.stage,v=>r.stage=Number(v));
 if(!training){add('Round timer',[[0,'Game default'],[60,'60 seconds'],[99,'99 seconds'],[120,'120 seconds'],[240,'240 seconds']],r.timer,v=>r.timer=Number(v));add('Rounds to win',[[0,'Game default'],[1,'1 win'],[2,'2 wins'],[3,'3 wins']],r.wins,v=>r.wins=Number(v));}
 r.pal=[0,0]; // Canonical costume; distinct palettes are assigned only to duplicate fighters.
 for(let i=0;i<2;i++){const sel=add(`Player ${i+1} teammate`,[['','Choose teammate'],...homeRoster.map(f=>[f.id,f.label])],r.partners[i]??'',v=>r.partners[i]=v===''?null:Number(v),partners);sel.setAttribute('aria-label',`Player ${i+1} teammate`);}
 partners.hidden=r.team==='single';content.append(fields,partners,node('p','Legendary AI is automatic. Turns mode uses team size to determine rounds. Training keeps its normal unlimited timer.','cup-muted'));
 const foot=node('div',undefined,'arena-footer');foot.append(button('Cancel',quickPicker),button('Apply options',()=>{homeRules=r;quickPicker();},'primary'));content.append(foot);
 if(openArena)arena.nextElementSibling.click();
}
function hasCustomRules(r){
 return Boolean(r.team!=='single'||r.stage||r.timer||r.wins||r.pal.some(Boolean));
}
function describeRules(r){
 const parts=[r.team==='single'?'1 vs 1':r.team.toUpperCase()+' · 2 vs 2'];
 if(r.team!=='single')parts.push(r.partners.map(id=>findHomeFighter(id)?.label||'Choose teammate').join(' / '));
 if(r.stage)parts.push(homeStages.find(s=>s.id===r.stage)?.label);
 if(r.timer)parts.push(r.timer+'s');
 if(r.wins)parts.push(r.wins+' wins');
 return parts.filter(Boolean).join(' · ');
}
// Each painted sheet has four equal frames, in reading order. Stable fighter
// IDs keep variants distinct even when two fighters have the same display name.
const duelSheets=[
 ['pain','shanks','naruto','luffy'],
 ['kakashi','gojo','goku_dbs','ichigo'],
 ['vegeta','mihawk','zoro','sasuke'],
 ['zoro_d','sanji','whitebeard','kaido'],
 ['rayleigh','law','guy','obito'],
 ['itachi','minato','madara','akainu']
];
const bannerWorlds=[/one piece/i,/naruto|boruto/i,/bleach/i,/dragon ball/i,/jujutsu/i];
function renderMatchSlot(slot,f,index,title){
 const tag=node('span',undefined,'slot-label');
 const name=f?f.label:title;
 tag.classList.toggle('long-name',name.length>13);
 tag.append(node('b','P'+(index+1)),node('strong',name));
 slot.replaceChildren(tag);
 slot.classList.toggle('empty',!f);
 if(!f)return;
 const art=node('div',undefined,'slot-art');
 art.setAttribute('aria-hidden','true');
 const world=bannerWorlds.findIndex(pattern=>pattern.test(f.universe));
 const frame=world<0?5:world;
 const scene=node('div',undefined,'slot-scene');
 scene.style.backgroundPosition=(frame%2*100)+'% '+(Math.floor(frame/2)*50)+'%';
 art.append(scene,portrait(f.key,f.label));
 slot.prepend(art);
 window.BOPLive?.illustrate(slot,f.key);
 const sheet=duelSheets.findIndex(ids=>ids.includes(f.key));
 if(sheet<0)return;
 const i=duelSheets[sheet].indexOf(f.key);
 const panelArt=node('div',undefined,'slot-painting'),img=node('img');
 img.alt='';img.decoding='async';
 img.style.left=-(i%2)*100+'%';
 img.style.top=-Math.floor(i/2)*100+'%';
 // Keep the AI portrait visible until the wide illustration has loaded.
 img.onload=()=>art.replaceChildren(panelArt);
 img.src='bop-ui/glacier/duel-'+(sheet+1)+'.webp';
 panelArt.append(img);
}
function quickPicker(){
 void refreshInstalled();
 const mode=homeModes[homeMode],titleOf=i=>homeMode==='watch'?'Fighter 0'+(i+1):i===0?'Your fighter':homeMode==='training'?'Practice opponent':'Opponent';
 homeShow('Select your fighters',mode[0]+' / Tap a fighter to select. Confirm when ready.');panel.classList.add('arena-select');
 const back=button('',homeDashboard,'picker-back');
 back.setAttribute('aria-label','Back');back.append(modeSymbol('back'));
 const top=node('div',undefined,'picker-header');
 top.append(back,node('h1','Select fighters'),node('span',mode[0],'picker-mode'));
 content.replaceChildren(top);
 let side=homeA===null?0:1;
 const lineup=node('div',undefined,'home-lineup'),slots=[],slotValues=[undefined,undefined];
 for(let i=0;i<2;i++){const b=button('',()=>{side=i;update();},'home-slot');b.setAttribute('aria-label','Edit '+titleOf(i));slots.push(b);}
 lineup.append(slots[0],node('strong','VS','cup-vs'),slots[1]);content.append(lineup);
 const heading=node('h2'),count=node('span',undefined,'arena-count');
 count.setAttribute('aria-live','polite');top.append(heading,count);
 const universe=universeFilter(homeRoster.map(f=>f.universe));
 const scroller=node('div',undefined,'select-scroll');scroller.tabIndex=0;scroller.setAttribute('role','region');scroller.setAttribute('aria-label','Fighter roster');const grid=node('div',undefined,'arena-roster'),cards=new Map();scroller.append(grid);content.append(scroller);
 const list=rosterList(homeRoster.map(f=>({...f,search:f.label+' '+f.universe+' '+f.key})),grid,(rows,reset)=>{
 if(reset){cards.clear();}
 for(const f of rows){const b=button('',async()=>{
 if(preview&&!installed.has(f.key)&&!await ensureFighters([f.key]))return;
 if(side===0){
  if(homeA!==f.id)homeRules.pal[0]=0;
  homeA=f.id;
  if(homeB===null)side=1;
 }else{
  if(homeB!==f.id)homeRules.pal[1]=0;
  homeB=f.id;
  if(homeA===null)side=0;
 }
 update();},'arena-fighter home-pick');b.dataset.id=f.id;b.setAttribute('aria-label',f.label);const check=fillFighterCard(b,portrait(f.key,f.label),f.label,f.universe);lockCard(b,f.key);grid.append(b);cards.set(f.id,{b,check});}},update,universe);scroller.before(list.bar);
 if(!homeRoster.length)scroller.append(node('p','No playable fighters are available. Return to the home menu.','cup-muted'));
 const footer=node('div',undefined,'arena-footer select-footer'),tools=node('div',undefined,'select-tools');
 const launchText={watch:'Watch battle',training:'Start training'};
 const launch=button(launchText[homeMode]||'Start fight',async()=>{
  if(launch.disabled||!homeMatchReady())return;
  const ids=[homeA,homeB];
  if(homeRules.team!=='single')ids.push(...homeRules.partners);
  const keys=ids.map(id=>findHomeFighter(id).key);
  const command=homeMatchCommand();
  if(preview&&!await ensureFighters(keys))return;
  if(preview&&!await prepareArenas([homeRules.stage]))return;
  if(!launch.isConnected||launch.disabled||homeMatchCommand()!==command)return;
  launch.disabled=true;
  launch.setAttribute('aria-busy','true');
  launch.textContent='Loading fighters…';
  try{
   window.BOPLive?.warmMotion(keys);
   if(launch.isConnected&&homeMatchReady()&&homeMatchCommand()===command)homeSend(command);
  }finally{
   launch.removeAttribute('aria-busy');
   launch.textContent=launchText[homeMode]||'Start fight';
   launch.disabled=!homeMatchReady();
  }
 },'primary');
 const random=button('Random fighters',async()=>{
  if(!homeRoster.length)return;
  const ready=homeRoster.filter(f=>installed.has(f.key));
  const pool=ready.length>=2?ready:homeRoster;
  const pick=rows=>rows[Math.floor(Math.random()*rows.length)];
  const a=pick(pool),b=pool.length>1?pick(pool.filter(f=>f!==a)):a;
  if(preview&&!await ensureFighters([a.key,b.key]))return;
  homeA=a.id;homeB=b.id;homeRules.pal=[0,0];side=1;update();});
 const advanced=button('More options',()=>{homeScroll=scroller.scrollTop;homeAdvanced();});
 const arena=button('Arena',()=>{homeScroll=scroller.scrollTop;homeAdvanced(true);});
 for(const [control,icon] of [[random,'random'],[arena,'arena'],[advanced,'sliders']]){
  control.setAttribute('aria-label',control.textContent);
  control.replaceChildren(node('span',control===random?'Random':control===arena?'Arena':'Options','control-label'),modeSymbol(icon));tools.append(control);
 }
 footer.append(tools,launch);content.append(footer);
 const rulesSummary=node('p',undefined,'match-summary cup-muted');list.bar.before(rulesSummary);
 function update(){
  const ready=homeMatchReady();
  heading.textContent=ready?'Match ready':titleOf(side);
  const picks=[homeA,homeB].map(findHomeFighter).filter(Boolean);
  count.textContent=picks.length+' / 2 selected';
  window.BOPLive?.warmMotion(picks.map(f=>f.key));
  for(const [i,b] of slots.entries()){
   const id=i===0?homeA:homeB;
   if(slotValues[i]!==id){
    slotValues[i]=id;
    renderMatchSlot(b,findHomeFighter(id),i,titleOf(i));
   }
   b.classList.toggle('active',i===side);
   b.setAttribute('aria-pressed',String(i===side));
  }
  for(const [id,{b,check}] of cards){
   const index=Number(id===homeA)+2*Number(id===homeB);
   b.setAttribute('aria-pressed',String(index>0));
   b.classList.toggle('picked',index>0);
   check.textContent=['✓','P1','P2','1+2'][index];
   b.dataset.side=['','one','two','both'][index];
  }
  launch.disabled=!ready||launch.hasAttribute('aria-busy');
  const configured=hasCustomRules(homeRules);
  rulesSummary.hidden=!configured;
  rulesSummary.textContent=configured?describeRules(homeRules):'';
  arena.classList.toggle('configured',!!homeRules.stage);
  advanced.classList.toggle('configured',configured);
 }
 list.render();scroller.scrollTop=homeScroll;
}
let lastLaunchError=null,reopenCup=false;
function readHomeRoster(payload){
 homeRoster=[];
 homeStages=[];
 for(const row of payload.split('\n').filter(Boolean)){
  const [id,label,universe,key,pals]=row.split('\t');
  if(id==='@stage'){
   const stage=Number(label);
   if(Number.isInteger(stage)&&stage>0&&universe)homeStages.push({id:stage,label:universe});
   continue;
  }
  const ref=Number(id);
  if(!Number.isInteger(ref)||ref<0||!label)continue;
  const palettes=(pals||'').split(',').map(Number).filter(x=>Number.isInteger(x)&&x>0);
  homeRoster.push({id:ref,label:fighterLabel(key,label),universe:universe||'Unassigned',key,pals:palettes});
 }
}
function homeOpen(payload){
 flightFinish(battleExitPending?'interrupted':'engine-return');
 window.BOP33SafeMode=false;
 unlockBattle();uncover();battleControls(false);homeCommand='';
 readHomeRoster(payload);
 engineReady=true;
 if(reopenCup){
  reopenCup=false;homeCommand='randomtest';
 }else if(awaitingEngine)dispatchPending();
 else restoreHome();
 return 'ok';
}
function restoreHome(){
 const error=lastLaunchError;
 lastLaunchError=null;
 if(error&&homeModes[homeMode]&&homeA!==null&&homeB!==null){
  quickPicker();
  content.insertBefore(node('p',error,'cup-muted'),content.children[3]||null);
 }else{
  homeDashboard();
 }
 initFull();
 if(memoryResumeToken())homeCommand='randomtest';
}

function podiumFighter(id){
 const key=portraitKeys.get(Number(id)),world=universe.get(Number(id));
 const sheet=duelSheets.findIndex(ids=>ids.includes(key));
 return {key,label:name(id),world,accent:(universeMarks.get(world)||allMark)[0],sheet,
  cell:sheet<0?0:duelSheets[sheet].indexOf(key)};
}
function championActions(payload){
 const details=node('div',undefined,'podium-details'),victory=content.querySelector('.victory');
 if(victory)details.append(victory);
 const fold=node('div',undefined,'podium-bracket');
 const controls=node('div',undefined,'podium-actions');
 const expand=button('View bracket',()=>{
  fold.hidden=!fold.hidden;
  expand.setAttribute('aria-expanded',String(!fold.hidden));
  expand.textContent=fold.hidden?'View bracket':'Hide bracket';
  if(!fold.hidden)fold.scrollIntoView({block:'nearest'});
 });
 expand.setAttribute('aria-expanded','false');
 controls.append(expand,button('Battle intelligence',()=>showStats(()=>window.BOPCupUI('champion',payload))));
 const row=node('div',undefined,'podium-actions');
 row.append(button('Return to menu',cancel),button('New tournament',()=>{
  reopenCup=true;command='cancel';cover('Preparing competition');hide();
 },'primary'));
 details.append(controls,row);
 content.append(details,fold);
 bracket(false,false,fold);
 fold.hidden=true;
 window.BOPCinema?.highlights(content);
}

window.BOPCupUI=(action,payload='')=>{try{if(action==='displayMode')return window.BOPAssets.display.pacing;
 if(action==='autoArena')return autoArena();
 if(action==='displayStats'){window.BOPAssets.displayStats(payload);return '';}
 if(action==='battleExitPoll'){if(!battleExitPending||battleExitSent){return '';}battleExitSent=true;return 'exit';}
 if(action==='nativeMatchReady'){window.BOPAssets.releaseBattleTransient();if(!battleExitPending){battleControls(true);uncover();}return '';}
 if(action==='homeBattleStart'){window.BOPCinema?.resetReel();competitionActive=false;current=null;extraTelemetry=makeTelemetry();matchMode=payload||homeMode||'watch';flightStart({mode:matchMode});cover('Entering the arena');homeHide();battleControls(true);return '';}
 if(action==='homeBattleEnd'){flightFinish(payload||'engine-return');extraTelemetry=null;battleControls(false);cover('Returning to arena');return '';}
 if(action==='homeRejected'){lastLaunchError=payload;console.error('Native match launch:',payload);homeCommand='';battleControls(false);if(homeModes[homeMode]){quickPicker();}else {homeDashboard();}content.insertBefore(node('p',payload,'cup-muted'),content.children[3]||null);return '';}
 if(action==='homeOpen'){return homeOpen(payload);}
 if(action==='homePoll'){const c=homeCommand;homeCommand='';return c;}
 if(action==='homeClose'){homeHide();return '';}
 if(action==='poll'){let c=command;command='';return c||(hold?'hold':'');}
 if(action==='setup'){setup(payload);return '';}
 if(action==='resumeHistory'){const cp=resumePending;resumePending=null;replayingCheckpoint=validCheckpoint(cp)?cp:null;return replayingCheckpoint?cp.results.map(r=>r.slice(0,4).join(',')).join(';'):'';}
 if(action==='resumeReject'){if(checkpoint){checkpoint.results=checkpoint.results.slice(0,history.length);persistCheckpoint();}flightEvent('checkpointMismatch',0,0,payload);return '';}
 if(action==='replay'){const x=payload.split(',').map(Number);history.push(x);addCheckpointResult(x);current=null;return '';}
 if(action.startsWith('extra')){return extraUI(action,payload);}
 if(action==='close'||action==='fight'){
  if(action==='fight'){extraTelemetry=makeTelemetry();window.BOP33SafeMode=safeNext;safeNext=false;if(safeRequested){try{const u=new URL(location.href);u.searchParams.delete('combatSafe');window.history.replaceState(null,'',u.href);}catch{}}flightStart();cover('Entering the arena');}
  if(action==='close'){flightFinish('engine-close');window.BOP33SafeMode=false;competitionActive=false;extraTelemetry=null;cover('Returning to arena');battleControls(false);}else{battleControls(true);}
  hide();if(eventBox){eventBox.hidden=true;}
  return '';
 }
 if(action==='recover'){return recoverScreen(payload);}
 if(action==='begin'){window.BOPCinema?.resetReel();competitionActive=true;seeds=payload.split(',').map(Number);total=seeds.length-1;tree=buildTree(seeds);startCheckpoint(payload);return '';}
 if(action==='round'){const [r,items]=payload.split('|');rounds.push({number:Number(r),items:items.split(';').filter(Boolean).map(x=>x.split(','))});return '';}
 if(action==='match'){extraTelemetry=null;const [r,m,t,a,b,attempt]=payload.split(',').map(Number);current=[r,a,b];if(checkpoint){checkpoint.current={round:r,a,b,attempt};persistCheckpoint();}show(stageName(r),`Match ${m} of ${t}${attempt>1?' · Draw replay '+attempt:''} · Starting automatically`);panel.classList.toggle('grand-final',r===tree.length);matchup(a,b);progress();bracket(true);actions();return '';}
 if(action==='result'){const x=payload.split(',').map(Number);history.push(x);addCheckpointResult(x);recordResult(x);flightFinish('completed');window.BOP33SafeMode=false;if(x[3]===x[1]||x[3]===x[2]){saveCombat(x[1],x[2],x[3]===x[1]?1:2,'cup');}extraTelemetry=null;current=null;if(recycleCupMemory()){return '';}show(name(x[3])+' advances',`${x[4]} of ${x[5]} decisive matches completed`);matchup(x[1],x[2]);progress();bracket(true);actions();return '';}
 if(action==='draw'){flightFinish('draw');window.BOP33SafeMode=false;extraTelemetry=null;show('Draw',payload);progress();bracket(true);actions();return '';}
 if(action==='champion'){clearCheckpoint();competitionActive=false;recordChampion(payload);current=null;show('Battle of Power Cup champion','Tournament complete');const card=node('div',undefined,'cup-champion');card.append(teamArt([Number(payload)]),node('div','🏆','cup-trophy'),node('div','CHAMPION','cup-kicker'),node('strong',name(payload)));content.append(card);
 const winner=Number(payload);
 const path=history.filter(x=>x[3]===winner).map(x=>podiumFighter(x[1]===winner?x[2]:x[1]));
 const finalRound=history.at(-1)?.[0]||0;
 window.BOPLive?.celebrate(card,podiumFighter(winner),'Battle of Power Cup',path,{entrants:seeds.length,rounds:finalRound});
 championActions(payload);
 return '';
 }
 if(action==='abort'){clearCheckpoint();flightFinish('aborted');competitionActive=false;current=null;show('Tournament ended',payload);progress();bracket();actions('Return to menu');return '';}
 return '';
 }catch(e){console.error('Cup UI:',e);return 'cancel';}};
if(preview)window.BOPShowHome=loadPreview;
})();
