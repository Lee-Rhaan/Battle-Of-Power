/* Battle of Power 2.2: shared launcher/game asset store and diagnostics. */
(()=>{'use strict';
const base=new URL('./',document.currentScript.src), cacheName='battle-of-power-assets-v1:'+base.pathname;
const active=new Map(), downloads=new Map(), persisted=new Set(), errors=[], samples=[];
const warm=new Map();let warmBytes=0,warmTimer;const warmLimit=32*1024*1024;
function discardWarm(u){const b=warm.get(u);if(b){warmBytes-=b.byteLength;warm.delete(u);}}
function rememberWarm(u,b){if(b.byteLength>warmLimit)return;discardWarm(u);while(warmBytes+b.byteLength>warmLimit&&warm.size)discardWarm(warm.keys().next().value);warm.set(u,b);warmBytes+=b.byteLength;clearTimeout(warmTimer);warmTimer=setTimeout(()=>{warm.clear();warmBytes=0;},20000);}
function takeWarm(u){const b=warm.get(u);discardWarm(u);return b;}

const counters={network:0,disk:0,requests:0,hits:0,decoded:0,decodeMs:0,failures:0,warm:0};
let manifestPromise,cachePromise,worker,workerId=0,workerJobs=new Map(),cacheWarning='',lastError='',started=false,preparing=false,frameStats={},wasmMemory=null;
const mib=n=>(n/1048576).toFixed(1)+' MiB', el=(t,s)=>{const e=document.createElement(t);if(s)e.textContent=s;return e;};
const url=e=>new URL('asset-blobs/'+e.sha+'.bin',base).href;
function report(path,e){lastError=path+': '+String(e?.message||e);errors.push(lastError);if(errors.length>30)errors.shift();counters.failures++;console.warn('[BOP]',lastError);}
function cache(){return cachePromise??=(async()=>{try{return await caches.open(cacheName);}catch(e){cacheWarning='Storage unavailable: '+e.message;return null;}})();}
function update(path,text,loaded=0,total=0,source='network'){active.set(path,{since:active.get(path)?.since||performance.now(),text,loaded,total,source});}
function done(path){active.delete(path);}
function phase(path,text){const a=active.get(path);update(path,text,a?.loaded||0,a?.total||0,a?.source||'local');}
function manifest(){return manifestPromise??=(async()=>{const r=await fetch(new URL('bop-manifest.json',base),{cache:'no-cache'});if(!r.ok)throw Error('Asset index HTTP '+r.status);const m=await r.json();if(m.version!==2||!Array.isArray(m.entries)||!m.engine||!Array.isArray(m.groups))throw Error('Wrong game release. Reload the launcher.');const seen=new Set();for(const e of m.entries){if(!/^[a-f0-9]{64}$/.test(e.sha)||typeof e.path!=='string'||e.path.startsWith('/')||e.path.includes('\\')||e.path.split('/').includes('..')||seen.has(e.path.toLowerCase())||!Number.isSafeInteger(e.bytes)||e.bytes<0||!Number.isSafeInteger(e.raw)||e.raw<0||![0,8].includes(e.method))throw Error('Invalid entry '+e.path);seen.add(e.path.toLowerCase());}validateRanges(m);return m;})().catch(e=>{manifestPromise=null;throw e;});}
// IDB is a fallback for browsers that reject Cache Storage writes. Do not mirror successful writes.
let dbPromise;function database(){return dbPromise??=new Promise(resolve=>{try{const r=indexedDB.open('bop-persistent:'+base.pathname,1);r.onupgradeneeded=()=>{const db=r.result;if(!db.objectStoreNames.contains('files'))db.createObjectStore('files');if(!db.objectStoreNames.contains('modules'))db.createObjectStore('modules');};r.onsuccess=()=>resolve(r.result);r.onerror=r.onblocked=()=>resolve(null);}catch{resolve(null);}});}
async function dbOp(store,mode,fn){const db=await database();if(!db)return null;return new Promise(resolve=>{let result=null;try{const t=db.transaction(store,mode),r=fn(t.objectStore(store));if(r)r.onsuccess=()=>result=r.result??true;t.oncomplete=()=>resolve(result);t.onerror=t.onabort=()=>resolve(null);}catch{resolve(null);}});}
const idbGet=(k)=>dbOp('files','readonly',s=>s.get(k)),idbPut=(k,v)=>dbOp('files','readwrite',s=>s.put(v,k)),idbDelete=(k)=>dbOp('files','readwrite',s=>s.delete(k));
async function evict(e){const u=url(e);persisted.delete(u);discardWarm(u);bypassCore.add(e.sha);const c=await cache();if(c)await c.delete(u).catch(()=>{});await idbDelete(u);}
// Two concurrent large transfers across all calls, not one per character.
let running=0,background=0;const queue=[];
function slot(fn,priority=1,key=''){return new Promise((resolve,reject)=>{const q={fn,resolve,reject,priority,key};queue.push(q);pump();});}
function promote(key){const q=queue.find(x=>x.key===key);if(q){q.priority=1;pump();}}
function pump(){while(running<3&&queue.length){let i=queue.findIndex(x=>x.priority);if(i<0){if(background>=1)break;i=0;}const q=queue.splice(i,1)[0],bg=!q.priority;running++;if(bg)background++;Promise.resolve().then(q.fn).then(q.resolve,q.reject).finally(()=>{running--;if(bg)background--;pump();});}}
async function body(response,size,path,source,controller){if(!response.ok)throw Error('HTTP '+response.status+' — '+(response.url||path));const result=new Uint8Array(size);let off=0,timer,lastProgress=0;const reset=()=>{if(controller){clearTimeout(timer);timer=setTimeout(()=>controller.abort(),45000);}};try{if(!response.body){const b=new Uint8Array(await response.arrayBuffer());if(b.length!==size)throw Error('Incorrect length');result.set(b);off=b.length;}else{const reader=response.body.getReader();try{for(;;){reset();const {done:end,value}=await reader.read();if(end)break;if(off+value.length>size)throw Error('Asset too large');result.set(value,off);off+=value.length;const now=performance.now();if(off===size||now-lastProgress>=100){update(path,source==='disk'?'Reading saved asset':'Downloading',off,size,source);lastProgress=now;}}}catch(e){try{await reader.cancel();}catch{}throw e;}}if(off!==size)throw Error('Incomplete asset '+off+'/'+size);return result;}finally{clearTimeout(timer);counters[source]+=off;}}
async function stored(u,size,path){const c=await cache();if(c){try{const hit=await c.match(u);if(hit){counters.hits++;update(path,'Reading saved asset',0,size,'disk');const b=await body(hit,size,path,'disk');persisted.add(u);return b;}}catch(e){persisted.delete(u);await c.delete(u).catch(()=>{});cacheWarning='Invalid cached entry removed';}}
 const blob=await idbGet(u);if(blob instanceof Blob){if(blob.size!==size){await idbDelete(u);return null;}const b=new Uint8Array(await blob.arrayBuffer());counters.disk+=b.length;counters.hits++;persisted.add(u);return b;}return null;}
async function save(u,bytes,mime){const c=await cache();if(c){try{await c.put(u,new Response(bytes,{headers:{'Content-Type':mime}}));persisted.add(u);return true;}catch(e){cacheWarning='Cache Storage write rejected; trying device database.';}}
 const ok=await idbPut(u,new Blob([bytes],{type:mime}));if(ok!==null){persisted.add(u);return true;}cacheWarning='Device could not save this asset; future visits may need it again.';return false;}
async function checkDigest(bytes,expected){if(!expected)return; if(!globalThis.crypto?.subtle)throw Error('Secure asset verification unavailable');const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');if(hash!==expected)throw Error('Asset SHA-256 mismatch');}
async function removeSaved(u){persisted.delete(u);discardWarm(u);const c=await cache();if(c)await c.delete(u).catch(()=>{});await idbDelete(u);}
async function download(u,size,path,mime='application/octet-stream',existing=true,expected=null){
 if(existing){const b=await stored(u,size,path);if(b){try{await checkDigest(b,expected);return b;}catch(e){await removeSaved(u);cacheWarning='Invalid saved engine removed; retrieving a verified copy.';}}}
 if(size===0)return new Uint8Array();let last;
 for(let attempt=0;attempt<3;attempt++){
  const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),45000);
  try{counters.requests++;update(path,attempt?'Retrying connection':'Loading resources',0,size);
   const res=await fetch(u,{signal:controller.signal,cache:attempt?'reload':'default'});clearTimeout(timer);
   const bytes=await body(res,size,path,'network',controller);await checkDigest(bytes,expected);
   phase(path,'Saving resources');await save(u,bytes,mime);return bytes;
  }catch(e){last=e;}finally{clearTimeout(timer);}
 }
 throw last;
}
// Immutable content names prevent a stale engine build from matching a new manifest.
function shared(u,size,path,mime,priority=1,expected=null){if(downloads.has(u)){if(priority)promote(u);return downloads.get(u);}if(priority&&!expected){const b=takeWarm(u);if(b){counters.hits++;counters.warm+=b.byteLength;return Promise.resolve(b);}}const p=slot(()=>download(u,size,path,mime,true,expected),priority,u).finally(()=>downloads.delete(u));downloads.set(u,p);return p;}
const bypassCore=new Set();let corePackPromise,coreMembers;async function coreRead(e,path,priority){const m=await manifest(),pack=m.corepack;if(!pack)return null;coreMembers??=new Map(pack.members.map(x=>[x.sha,x]));const member=coreMembers.get(e.sha);if(!member)return null;
 // Check the old content cache first, so updates don't force already saved files to be fetched again.
 if(!corePackPromise){const old=await stored(url(e),e.bytes,path);if(old)return old;}
 if(!corePackPromise){const key=new URL('asset-blobs/'+pack.sha+'.bin',base).href;corePackPromise=shared(key,pack.bytes,'Game menu',undefined,priority).then(async raw=>{if(globalThis.crypto?.subtle){const h=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',raw)),x=>x.toString(16).padStart(2,'0')).join('');if(h!==pack.sha){const c=await cache();if(c)await c.delete(key);await idbDelete(key);throw Error('Invalid core bundle checksum');}}return raw;}).catch(err=>{corePackPromise=null;throw err;}).finally(()=>done('Game menu'));}
 try{const raw=await corePackPromise;if(member.offset+member.bytes>raw.length||member.bytes!==e.bytes)throw Error('Invalid menu bundle index');const bytes=raw.slice(member.offset,member.offset+member.bytes);return bytes;}catch{return null;}}
// Small fighter script bundles are loaded lazily and shared across all member reads.
// Keep at most four resident packs (at most 4 MiB); on disk, stable hashes survive releases.
const scriptResident=new Map(),scriptInflight=new Map(),scriptIndex=new Map();let scriptManifest;
function indexScripts(m){if(scriptManifest===m)return;scriptManifest=m;scriptIndex.clear();for(const [id,pack] of Object.entries(m.scriptpacks||{})){if(!/^[a-f0-9]{64}$/.test(pack.sha)||!Number.isSafeInteger(pack.bytes)||pack.bytes<1||pack.bytes>1048576||!Array.isArray(pack.members))continue;for(const x of pack.members){if(/^[a-f0-9]{64}$/.test(x.sha)&&Number.isSafeInteger(x.offset)&&Number.isSafeInteger(x.bytes)&&x.offset>=0&&x.bytes>0&&x.offset+x.bytes<=pack.bytes)scriptIndex.set(id+':'+x.sha,{pack,member:x});}}}
async function scriptBundle(pack,priority=1){const key=pack.sha;if(scriptResident.has(key)){const b=scriptResident.get(key);scriptResident.delete(key);scriptResident.set(key,b);return b;}if(scriptInflight.has(key))return scriptInflight.get(key);const u=new URL('asset-blobs/'+key+'.bin',base).href,label='Fighter scripts: '+key.slice(0,8);const p=(async()=>{try{const b=await shared(u,pack.bytes,label,undefined,priority);if(!globalThis.crypto?.subtle)throw Error('Bundle integrity check unavailable');const h=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',b)),x=>x.toString(16).padStart(2,'0')).join('');if(h!==key){const c=await cache();if(c)await c.delete(u).catch(()=>{});await idbDelete(u);throw Error('Invalid fighter script bundle');}scriptResident.set(key,b);while(scriptResident.size>4)scriptResident.delete(scriptResident.keys().next().value);return b;}finally{done(label);}})().finally(()=>scriptInflight.delete(key));scriptInflight.set(key,p);return p;}
async function scriptRead(m,e,path,priority){indexScripts(m);const id=e.path.toLowerCase().match(/^chars\/([^/]+)\//)?.[1];const hit=id&&scriptIndex.get(id+':'+e.sha);if(!hit||bypassCore.has(e.sha)||hit.member.bytes!==e.bytes)return null;try{if(!scriptResident.has(hit.pack.sha)&&!scriptInflight.has(hit.pack.sha)){const old=await stored(url(e),e.bytes,path);if(old)return old;}const b=await scriptBundle(hit.pack,priority);return b.slice(hit.member.offset,hit.member.offset+hit.member.bytes);}catch{return null;}}
async function read(e,path,priority=1){if(e.ranges)throw Error('Range archive requires readDecoded: '+e.path);if(e.bytes===0)return new Uint8Array();if(quiet.has(path))priority=0;const m=await manifest();if(e.path.toLowerCase().startsWith('chars/')&&e.bytes<=524288){const b=await scriptRead(m,e,path,priority);if(b)return b;}if(!bypassCore.has(e.sha)&&m.corepack&&e.path.toLowerCase().match(/^(data|font|external)\//)&&e.bytes<=65536){const b=await coreRead(e,path,priority);if(b)return b;}return shared(url(e),e.bytes,path,undefined,priority);}
// Large archives are virtual files backed by independently verified raw ranges.
// Old whole-file caches are still recognized by their original compressed SHA.
let rangeMap=new Map(),rangeManifest=null;const rangeInflight=new Map(),legacyMiss=new Set();
let legacyMemo=null,legacyTimer,legacyTail=Promise.resolve();
function validateRanges(m){
 const map=new Map(m.entries.map(e=>[e.path,e]));
 for(const e of m.entries){if(!e.ranges)continue;
  if(!Array.isArray(e.ranges)||!e.ranges.length||!/^[a-f0-9]{64}$/.test(e.rawSha))throw Error('Invalid archive ranges '+e.path);
  let off=0,sum=0;for(let i=0;i<e.ranges.length;i++){const r=e.ranges[i],p=map.get(r.path);
   if(!p||p.ranges||p.parent!==e.path||p.path!==e.path+'.bopblock/'+String(i).padStart(6,'0')||p.offset!==off||r.offset!==off||r.raw!==p.raw||r.sha!==p.sha||r.bytes!==p.bytes||p.raw<=0||p.raw>2097152||i<e.ranges.length-1&&p.raw!==2097152)throw Error('Invalid archive block '+e.path);
   off+=p.raw;sum+=p.bytes;
  }if(off!==e.raw||sum!==e.rangeBytes)throw Error('Archive range size mismatch '+e.path);
 }rangeMap=map;rangeManifest=m;
}
function canReuse(e){if(persisted.has(url(e)))return true;if(e.parent){const parent=rangeMap.get(e.parent);if(parent&&persisted.has(url(parent)))return true;}return !!e.ranges&&e.ranges.every(p=>persisted.has(url(p)));}
function clearLegacy(){legacyMemo=null;clearTimeout(legacyTimer);}
async function legacyArchive(e,path,take=false){
 if(legacyMemo?.sha===e.sha){const b=legacyMemo.bytes;if(take)clearLegacy();return b;}
 if(legacyMiss.has(e.sha))return null;
 // Serialize the legacy decode to avoid holding several large archives in JS.
 const task=legacyTail.catch(()=>{}).then(async()=>{
  if(legacyMemo?.sha===e.sha){const b=legacyMemo.bytes;if(take)clearLegacy();return b;}
  if(legacyMiss.has(e.sha))return null;
  clearLegacy();try{const raw=await stored(url(e),e.bytes,path);if(!raw){legacyMiss.add(e.sha);return null;}
   await checkDigest(raw,e.sha);const b=await decode(e,raw);await checkDigest(b,e.rawSha);
   if(!take&&b.byteLength<=64*1024*1024){legacyMemo={sha:e.sha,bytes:b};legacyTimer=setTimeout(clearLegacy,15000);}return b;
  }catch(err){await removeSaved(url(e));legacyMiss.add(e.sha);return null;}
 });legacyTail=task.then(()=>{},()=>{});return task;
}
async function getPiece(p,path,priority=1){
 // Verify the compressed piece before caching, then verify its decoded length and CRC.
 const label=path+' · '+p.path.split('/').pop();
 try{return await shared(url(p),p.bytes,label,undefined,priority,p.sha);}finally{done(label);}
}
async function readDecoded(e,path=e.path){
 const m=await manifest();if(rangeManifest!==m)validateRanges(m);
 if(!e.ranges){
  if(e.parent){const parent=rangeMap.get(e.parent);let old=null;
   if(parent&&parent.raw<=64*1024*1024&&!persisted.has(url(e)))old=await legacyArchive(parent,path);
   if(old){const b=old.slice(e.offset,e.offset+e.raw);return b;}
   return decode(e,await getPiece(e,path,quiet.has(path)?0:1));
  }
  const raw=await read(e,path);phase(path,'Decoding saved resources');try{return await decode(e,raw);}catch(err){await evict(e);return decode(e,await read(e,path));}
 }
 if(rangeInflight.has(e.sha))return rangeInflight.get(e.sha);
 const task=(async()=>{
  const legacy=await legacyArchive(e,path,true);if(legacy)return legacy;
  // Allocate the original file once; only two compressed/decompressed blocks
  // are in flight for this archive. The global network scheduler limits all transfers.
  const out=new Uint8Array(e.raw);let next=0,complete=0;
  update(path,'Preparing battle resources',0,e.rangeBytes,'local');
  async function runner(){for(;;){const i=next++;if(i>=e.ranges.length)return;const r=e.ranges[i],p=rangeMap.get(r.path),raw=await getPiece(p,path);const b=await decode(p,raw);out.set(b,r.offset);complete+=p.bytes;update(path,'Preparing battle resources',complete,e.rangeBytes,'local');}}
  // Wait for both workers even on failure, so no orphan writes/requests survive retry.
  const results=await Promise.allSettled([runner(),runner()]);const bad=results.find(x=>x.status==='rejected');if(bad)throw bad.reason;
  await checkDigest(out,e.rawSha);return out;
 })().finally(()=>{rangeInflight.delete(e.sha);done(path);});rangeInflight.set(e.sha,task);return task;
}
// Background preparation is restricted to confirmed primary DEF assets. No
// speculative full-character download on hover, menu or a slow/metered link.
const selectedWork=new Set(),quiet=new Set(),recentSelections=new Map();let selectionSerial=0,prewarmTail=Promise.resolve();
function constrained(){const n=navigator.connection;return !!(n?.saveData||['slow-2g','2g','3g'].includes(n?.effectiveType)||(Number.isFinite(n?.downlink)&&n.downlink>0&&n.downlink<=2));}
async function savedPresent(e){const u=url(e),c=await cache();if(c)try{const r=await c.match(u);if(r)return true;}catch{}const b=await idbGet(u);return b instanceof Blob&&b.size===e.bytes;}
async function prepareArchive(e,still,budget){
 if(!still()||budget.left<=0)return;if(e.ranges){if(await savedPresent(e))return;for(const r of e.ranges){if(!still()||budget.left<=0)return;const p=rangeMap.get(r.path);if(!await savedPresent(p)){if(p.bytes>budget.left)return;budget.left-=p.bytes;await getPiece(p,'Next fighter: '+e.path,0);}}}
 else if(e.bytes<=budget.left&&!await savedPresent(e)){budget.left-=e.bytes;const label='Next fighter: '+e.path;try{await shared(url(e),e.bytes,label,undefined,0,e.sha);}finally{done(label);}}
}
async function selected(name){try{
 if(constrained()||document.hidden)return;
 const m=await manifest(),path=String(name).replace(/\\/g,'/').toLowerCase().replace(/^\/?ikemen\//,'');
 const stage=(m.stageDeps||{})[path]||(m.stageDeps||{})['stages/'+path];
 const g=m.groups.find(g=>g.kind==='fighter'&&(path.startsWith('chars/'+g.id+'/')||path.includes('/chars/'+g.id+'/')||path.startsWith(g.id+'/')));
 if(!g&&!stage)return;const key=g?'fighter:'+g.id:'stage:'+path;const ticket=++selectionSerial;recentSelections.delete(key);recentSelections.set(key,ticket);while(recentSelections.size>3)recentSelections.delete(recentSelections.keys().next().value);if(selectedWork.has(key))return;selectedWork.add(key);
 const list=(g?g.primary||[]:stage).map(p=>rangeMap.get(p)).filter(e=>e&&/\.(snd|sff)$/i.test(e.path)).sort((a,b)=>Number(!a.path.toLowerCase().endsWith('.sff'))-Number(!b.path.toLowerCase().endsWith('.sff')));
 const still=()=>recentSelections.has(key)&&!document.hidden&&!constrained()&&!offlineRunning;
 prewarmTail=prewarmTail.catch(()=>{}).then(async()=>{try{const budget={left:4*1024*1024};for(const e of list){if(!still()||budget.left<=0)break;await prepareArchive(e,still,budget);}}catch(e){console.warn('Battle prefetch deferred:',e.message);}finally{selectedWork.delete(key);}});
 }catch(e){console.warn('Battle selection hint deferred:',e.message);}}
// Entire offline roster is opt-in, never performed on first startup or menu.
let offlineRunning=false,offlineCancel=false;
async function offlinePlan(){const m=await manifest(),unique=new Map();for(const e of m.entries)if(!e.ranges&&e.bytes>0)unique.set(e.sha,e);const en=m.engine;unique.set(en.gzipSha,{sha:en.gzipSha,bytes:en.gzipBytes,path:'Fighting engine'});const missing=[];let total=0;for(const e of unique.values())if(!await savedPresent(e)){missing.push(e);total+=e.bytes;}return {missing,total,files:unique.size};}
async function saveOffline(plan,onProgress){if(offlineRunning)throw Error('Offline download already running');offlineRunning=true;offlineCancel=false;recentSelections.clear();let saved=0,files=0;try{for(const e of plan.missing){if(offlineCancel)break;const label='Offline installation';try{await shared(url(e),e.bytes,label,undefined,0,e.sha);if(!persisted.has(url(e)))throw Error('Device storage write failed');saved+=e.bytes;files++;onProgress(saved,plan.total,files,plan.missing.length);}finally{done(label);}}return {saved,files,cancelled:offlineCancel};}finally{offlineRunning=false;}}
const nativeLoads=new Map();function nativePhase(name,begin){const p=String(name).replace(/\\/g,'/');if(!/(^|\/)(chars|stages)\//i.test(p))return;if(begin){const intro=document.getElementById('bop-load');if(started&&intro&&document.getElementById('bop-tools')?.hidden){intro.hidden=false;}const prev=nativeLoads.get(p);nativeLoads.set(p,{since:prev?.since||performance.now(),count:(prev?.count||0)+1});}else{const prev=nativeLoads.get(p);if(prev&&prev.count>1)prev.count--;else nativeLoads.delete(p);if(!nativeLoads.size){const intro=document.getElementById('bop-load');if(intro)intro.hidden=true;}}}
let decodeBusy=false;const decodeQueue=[];
function pumpDecode(){if(decodeBusy||!decodeQueue.length)return;const i=decodeQueue.findIndex(j=>!quiet.has('/ikemen/'+j.e.path));const j=decodeQueue.splice(i<0?0:i,1)[0];decodeBusy=true;decodeOne(j.e,j.raw).catch(()=>decodeLocal(j.e,j.raw)).then(j.resolve,j.reject).finally(()=>{decodeBusy=false;pumpDecode();});}
function decode(e,raw){if(e.raw<=32768)return decodeOne(e,raw);return new Promise((resolve,reject)=>{decodeQueue.push({e,raw,resolve,reject});pumpDecode();});}
async function decodeOne(e,raw){const start=performance.now();try{
 if(e.raw<=32768||typeof Worker==='undefined')return await decodeLocal(e,raw);
 if(!worker){try{worker=new Worker(new URL('bop-worker.js',base));worker.onmessage=({data:m})=>{const j=workerJobs.get(m.id);if(!j)return;workerJobs.delete(m.id);clearTimeout(j.timer);m.error?j.reject(Error(m.error)):j.resolve(new Uint8Array(m.buffer));};worker.onerror=()=>{for(const j of workerJobs.values()){clearTimeout(j.timer);j.reject(Error('Asset worker failed'));}workerJobs.clear();worker.terminate();worker=null;};}catch{return await decodeLocal(e,raw);}}
 const id=++workerId, copy=raw.slice();return await new Promise((resolve,reject)=>{const timer=setTimeout(()=>{workerJobs.delete(id);reject(Error('Asset decode timed out'));worker?.terminate();worker=null;},90000);workerJobs.set(id,{resolve,reject,timer});try{worker.postMessage({id,buffer:copy.buffer,method:e.method,size:e.raw,crc:e.crc},[copy.buffer]);}catch(err){workerJobs.delete(id);clearTimeout(timer);reject(err);}});
 }finally{counters.decodeMs+=performance.now()-start;counters.decoded++;}}
// A ZIP raw-deflate stream can be wrapped in a gzip envelope. The browser's
// native decompressor then validates CRC32 and length in the same pass.
async function inflateChecked(e,raw){const footer=new Uint8Array(8),view=new DataView(footer.buffer);view.setUint32(0,e.crc,true);view.setUint32(4,e.raw,true);const header=new Uint8Array([31,139,8,0,0,0,0,0,0,255]);return new Uint8Array(await new Response(new Blob([header,raw,footer]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer());}
const crcTable=Uint32Array.from({length:256},(_,i)=>{let c=i;for(let j=0;j<8;j++)c=c&1?0xedb88320^(c>>>1):c>>>1;return c>>>0;});
async function decodeLocal(e,raw){let b;if(e.method===8){try{b=await inflateChecked(e,raw);if(b.length!==e.raw)throw Error('Invalid decoded length');return b;}catch{b=new Uint8Array(await new Response(new Blob([raw]).stream().pipeThrough(new DecompressionStream('deflate-raw'))).arrayBuffer());}}else if(e.method===0)b=raw.slice();else throw Error('Unsupported compression');if(b.length!==e.raw)throw Error('Invalid decoded length');let crc=0xffffffff;for(let i=0;i<b.length;i++)crc=crcTable[(crc^b[i])&255]^(crc>>>8);if(((crc^0xffffffff)>>>0)!==e.crc)throw Error('CRC mismatch');return b;}
function bootRecovery(){if(document.documentElement.dataset.bopLauncher!==undefined||document.getElementById('bop-recover'))return;const link=el('a','Repair startup');link.id='bop-recover';link.href=new URL('../recover.html',base).href;link.style.cssText='position:fixed;z-index:99999;top:12vh;left:50%;transform:translateX(-50%);background:#e9bd75;color:#121722;border-radius:8px;padding:12px 20px;font:600 14px system-ui;text-decoration:none';document.body?.append(link);}
async function engine(){const {engine:e}=await manifest(),path='Fighting engine';try{
 if(!/^[a-f0-9]{64}$/.test(e.gzipSha)||!Number.isSafeInteger(e.gzipBytes)||e.gzipBytes<=0||!/^[a-f0-9]{64}$/.test(e.sha))throw Error('Invalid engine manifest');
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
  if(!gl||seen.has(gl))return gl;seen.add(gl);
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
   activeTexture(v){if(lost||!Number.isInteger(v)||v<gl.TEXTURE0||v>=gl.TEXTURE0+maxUnits){unit=null;return pass('activeTexture',[v]);}if(unit===v)return skip();const r=pass('activeTexture',[v]);unit=v;return r;},
   bindTexture(t,v){if(lost||unit===null||!targets.has(t)){bindings.clear();return pass('bindTexture',[t,v]);}const key=unit+':'+t;const known=v===null||typeof v==='object'&&v!==null&&textureTargets.has(v)&&(textureTargets.get(v)===0||textureTargets.get(v)===t);if(known&&bindings.has(key)&&bindings.get(key)===v)return skip();const r=pass('bindTexture',[t,v]);if(known){bindings.set(key,v);if(v!==null)textureTargets.set(v,t);}else bindings.delete(key);return r;},
   useProgram(v){if(!lost&&programKnown&&program===v)return skip();const r=pass('useProgram',[v]);programKnown=!lost&&v===null;if(!lost&&v&&typeof v==='object'){try{if(!linkedPrograms.has(v)&&gl.isProgram(v)&&gl.getProgramParameter(v,gl.LINK_STATUS))linkedPrograms.add(v);programKnown=linkedPrograms.has(v);}catch{programKnown=false;}}program=v;return r;},
   deleteTexture(v){if(v&&typeof v==='object'&&textureTargets.has(v)){textureTargets.delete(v);gpuStats.textureDeletes++;}for(const [k,t] of bindings)if(t===v)bindings.delete(k);return pass('deleteTexture',[v]);},
   deleteProgram(v){if(v&&typeof v==='object')linkedPrograms.delete(v);programKnown=false;program=null;return pass('deleteProgram',[v]);},
   linkProgram(v){if(v&&typeof v==='object')linkedPrograms.delete(v);programKnown=false;return pass('linkProgram',[v]);}
  };
  try{for(const n of methods)Object.defineProperty(gl,n,{configurable:true,writable:true,value:wrappers[n]});}
  catch(e){for(const n of methods)try{if(old.get(n))Object.defineProperty(gl,n,old.get(n));else delete gl[n];}catch{}return gl;}
  canvas.addEventListener('webglcontextlost',()=>{lost=true;reset();});canvas.addEventListener('webglcontextrestored',()=>{lost=false;reset();});gpuStats.installed=true;return gl;
 }
 try{Object.defineProperty(canvas,'getContext',{configurable:true,writable:true,value:function(type,...args){const gl=get.call(this,type,...args);return type==='webgl2'?wrap(gl):gl;}});}catch{}
}
// Device memory is an optional, coarse browser hint. Never infer it on iOS.
function bufferBudget(){const n=Number(navigator.deviceMemory);return (n>0&&n<=4?96:160)*1024*1024;}

function ready(instance){started=true;wasmMemory=instance?.exports?.mem||instance?.exports?.memory||null;}
function diagnostics(){return {release:'2.3',started,gpuState:{...gpuStats},bufferBudget:bufferBudget(),counters:{...counters},frameStats,nativeLoads:[...nativeLoads.keys()],canvas:document.getElementById('ikemen-canvas')?{width:document.getElementById('ikemen-canvas').width,height:document.getElementById('ikemen-canvas').height}:null,engineFps:Number.isFinite(globalThis.__ikemenFPS)?Math.round(globalThis.__ikemenFPS):null,wasmAllocatedBytes:wasmMemory?.buffer?.byteLength||null,fs:globalThis.__fsLazyStats||null,vfs:globalThis.__bopVfsStats?.()||null,cacheWarning,lastError,errors:[...errors],active:[...active.entries()],engineLog:(window.__ikemenBootLog||[]).slice(-60),userAgent:navigator.userAgent};}
window.addEventListener('pointerdown',()=>{navigator.storage?.persist?.().catch(()=>{});},{once:true});
window.BOPAssets={manifest,read,decode,readDecoded,canReuse,engine,warmEngine,instantiate,selected,nativePhase,phase,done,report,evict,ready,diagnostics,active,mib,bufferBudget,installGpuStateCache,offlinePlan,saveOffline,cancelOffline:()=>{offlineCancel=true;}};
window.addEventListener('error',e=>{if(e.message)report('Browser',e.message);});window.addEventListener('unhandledrejection',e=>report('Runtime',e.reason));
if(document.documentElement.dataset.bopLauncher!==undefined)return;
document.addEventListener('visibilitychange',()=>{if(document.hidden){clearLegacy();recentSelections.clear();warm.clear();warmBytes=0;clearTimeout(warmTimer);scriptResident.clear();globalThis.__bopTrimVfs?.();}});
let savedRender=bufferBudget()<128*1024*1024?'low':'balanced';try{savedRender=localStorage.getItem('bop-render')||savedRender;}catch{}const renderPreset=new URLSearchParams(location.search).get('render')||savedRender;const targetCanvas=document.getElementById('ikemen-canvas');installGpuStateCache(targetCanvas);if(targetCanvas&&renderPreset==='low'){targetCanvas.width=854;targetCanvas.height=480;}else if(targetCanvas&&renderPreset==='balanced'){targetCanvas.width=960;targetCanvas.height=540;}
// Measure browser animation callback timing, not game simulation FPS.
let prev=0,windowStart=performance.now();function frame(t){if(document.hidden){prev=0;samples.length=0;windowStart=t;}else if(prev){samples.push(t-prev);if(t-windowStart>=2000){const a=samples.slice().sort((x,y)=>x-y),sum=a.reduce((s,v)=>s+v,0);frameStats={browserCallbacksPerSecond:Math.round(1000*a.length/sum),p95Ms:+(a[Math.floor((a.length-1)*.95)]||0).toFixed(1),over50ms:a.filter(v=>v>50).length};samples.length=0;windowStart=t;}}prev=t;requestAnimationFrame(frame);}if(new URLSearchParams(location.search).get('dev')==='1')requestAnimationFrame(frame);
const canvas=document.getElementById('ikemen-canvas');canvas?.addEventListener('webglcontextlost',()=>report('Graphics','WebGL context lost. Restart the game from launcher.'));
const style=el('style');style.textContent=`#bop-load,#bop-tools,#bop-toggle,#bop-hud{font:12px/1.4 system-ui;color:#f7f3e9;position:fixed;z-index:120;box-sizing:border-box}#bop-load{pointer-events:none;top:50%;left:50%;transform:translate(-50%,-50%);width:min(86vw,440px);background:linear-gradient(112deg,#111b2cf7,#090c13fa 48%,#302017f7);border-top:1px solid #b58c54;border-bottom:1px solid #b58c54;border-radius:2px;padding:22px 24px;text-align:center;overflow:hidden}#bop-load strong{display:block;font-size:clamp(18px,3.2vw,26px);letter-spacing:.14em;font-weight:700}#bop-load .bop-kicker{font-size:9px;letter-spacing:.24em;color:#d6b37d;margin:0 0 9px}#bop-load .bop-rule{height:2px;margin:12px 0;background:#bb9154;transform-origin:left;animation:bop-enter .6s ease-out both}@keyframes bop-enter{from{transform:scaleX(0);opacity:0}to{transform:scaleX(1);opacity:1}}@media(prefers-reduced-motion:reduce){#bop-load .bop-rule{animation:none}}#bop-load small{display:block;overflow-wrap:anywhere;color:#bac4d1;margin-top:5px}#bop-load progress{width:100%;accent-color:#dcb36e}#bop-toggle{top:calc(env(safe-area-inset-top,0px) + 50px);right:10px;left:auto;transform:none;background:#161b25d9;border:1px solid #73674c;border-radius:20px;padding:6px 12px}#bop-tools{top:38px;left:50%;transform:translateX(-50%);width:min(92vw,430px);max-height:80dvh;overflow:auto;background:#111521fa;border:1px solid #625335;border-radius:12px;padding:14px}#bop-tools button,#bop-tools a{font:inherit;color:#fff;background:#292f3c;border:1px solid #545d6c;padding:8px;margin:3px;border-radius:6px;display:inline-block}#bop-tools p{overflow-wrap:anywhere}#bop-hud{left:4px;top:4px;pointer-events:none;background:#000b;padding:3px 6px;border-radius:5px} [id^=bop-][hidden],#bop-tools [hidden]{display:none!important}`;document.head.append(style);
const loading=el('div'),head=el('strong'),detail=el('small'),meter=el('progress'),amount=el('small');loading.id='bop-load';loading.hidden=true;meter.max=1;const kicker=el('small','BATTLE OF POWER · MATCH INTRODUCTION');kicker.className='bop-kicker';const rule=el('div');rule.className='bop-rule';loading.append(kicker,head,rule,detail,meter,amount);head.textContent='ENTER THE ARENA';detail.textContent='Preparing the fight';const toggle=el('button','⚙');toggle.setAttribute('aria-label','Settings');toggle.id='bop-toggle';toggle.hidden=true;const panel=el('section');panel.id='bop-tools';panel.hidden=true;const hud=el('div');hud.id='bop-hud';hud.hidden=true;const stat=el('p'),msg=el('p','Engine FPS is reported separately from browser frame timing when the native engine exposes it. Assets are saved automatically. Browser storage limits apply.');panel.append(el('strong','Settings'),stat,msg);const isDev=new URLSearchParams(location.search).get('dev')==='1';stat.hidden=!isDev;msg.textContent='Game resources are managed automatically.';const btn=(s,fn)=>{const b=el('button',s);b.onclick=fn;if(!isDev&&['Toggle frame monitor','Copy diagnostics','Release idle file buffers','Keep saved resources'].includes(s))b.hidden=true;panel.append(b);};btn('Toggle frame monitor',()=>hud.hidden=!hud.hidden);btn('Copy diagnostics',async()=>{const d=diagnostics();try{d.storage=await navigator.storage?.estimate?.();await navigator.clipboard.writeText(JSON.stringify(d,null,2));msg.textContent='Diagnostics copied.';}catch{msg.textContent=JSON.stringify(d);}});btn('Release idle file buffers',()=>{const n=globalThis.__bopTrimVfs?.(0)||0;msg.textContent='Released '+mib(n)+' of closed read-only file buffers (not Go textures).';});let installEvent=null,reg=null;const install=el('button','Install app');install.onclick=async()=>{if(installEvent){try{await installEvent.prompt();}finally{installEvent=null;}}else msg.textContent='Android: browser menu → Install app. iPhone: Safari → Share → Add to Home Screen → Open as Web App.';};panel.append(install);window.addEventListener('beforeinstallprompt',e=>{e.preventDefault();installEvent=e;});btn('Check for updates',async()=>{try{await reg?.update();msg.textContent=reg?.waiting?'Update ready. Close the game and reopen.':'Update check complete.';}catch(e){msg.textContent=e.message;}});btn('Keep saved resources',async()=>{try{msg.textContent=await navigator.storage?.persist?.()?'Persistent storage granted.':'Storage remains browser-managed.';}catch(e){msg.textContent=e.message;}});
if('serviceWorker'in navigator){navigator.serviceWorker.register('../sw.js',{scope:'../'}).then(r=>{reg=r;}).catch(e=>{cacheWarning='Offline shell unavailable: '+e.message;});}
const quality=el('select');for(const [v,n] of [['low','Performance · 480p'],['balanced','Balanced · 540p'],['high','Original · 720p']]){const o=el('option',n);o.value=v;quality.append(o);}quality.value=renderPreset||'balanced';quality.setAttribute('aria-label','Rendering quality');quality.onchange=()=>{if(confirm('Restart game to apply graphics setting?')){const u=new URL(location.href);u.searchParams.set('render',quality.value);try{localStorage.setItem('bop-render',quality.value);}catch{}location.href=u.href;}else quality.value=renderPreset||'balanced';};panel.append(quality);
const offlineButton=el('button','Save game for offline use');const stopOffline=el('button','Stop after current file');stopOffline.hidden=true;
offlineButton.onclick=async()=>{offlineButton.disabled=true;msg.textContent='Checking saved game resources…';try{const plan=await offlinePlan();if(!plan.missing.length){msg.textContent='All indexed game assets are saved on this device.';return;}const est=await navigator.storage?.estimate?.();if(est&&est.quota-est.usage<plan.total){msg.textContent='Not enough available browser storage for '+mib(plan.total)+'.';return;}if(!confirm('Optional download: '+mib(plan.total)+' of missing game resources. Continue on Wi-Fi? Normal play does not require this.')){msg.textContent='Download cancelled.';return;}stopOffline.hidden=false;const r=await saveOffline(plan,(n,t,f,all)=>{msg.textContent='Saved '+mib(n)+' / '+mib(t)+' · '+f+'/'+all+' files';});msg.textContent=r.cancelled?'Paused. Saved files will be reused next time.':'Game assets saved. Offline availability still depends on browser storage and the installed game shell.';}catch(e){msg.textContent=e.message;}finally{stopOffline.hidden=true;offlineButton.disabled=false;}};stopOffline.onclick=()=>{offlineCancel=true;msg.textContent='Stopping after the current resource…';};panel.append(offlineButton,stopOffline);
btn('Close',()=>panel.hidden=true);const link=el('a','Restart game');link.href='./';link.onclick=e=>{if(!confirm('End this game session and restart?'))e.preventDefault();};if(isDev)panel.append(link);const credits=el('a','Credits');credits.href='https://github.com/Nawaf-AlHussain/FightingGameEngine-Fiiight';credits.target='_blank';credits.rel='noopener';panel.append(credits);toggle.onclick=()=>panel.hidden=!panel.hidden;document.body.append(loading,toggle,panel,hud);
// Display actual work, including cache reads, decompression and native sprite parsing.
// No full-screen blocking overlay and no artificial loading delay.
let lastLoadText='';setInterval(()=>{
 if(document.hidden)return;toggle.hidden=!started;const label=lastError&&isDev?'⚙ !':'⚙';if(toggle.textContent!==label)toggle.textContent=label;
 const now=performance.now(),native=[...nativeLoads],visible=[...active].filter(([p,a])=>now-a.since>200&&!quiet.has(p)&&!p.startsWith('Next fighter:')&&(/(^|\/)(chars|stages)\//i.test(p)||p==='Fighting engine'));
 loading.hidden=!started||!panel.hidden||(!visible.length&&!native.length);
 if(!loading.hidden){const parent=visible.find(([p,a])=>a.text==='Preparing battle resources'&&a.source==='local');let a=parent?{...parent[1]}:visible[0]?.[1];let aggregate=false;if(parent){aggregate=true;const children=[...active].filter(([p])=>p.startsWith(parent[0]+' · ')).map(([,x])=>x);a.loaded=Math.min(a.total,a.loaded+children.reduce((n,c)=>n+c.loaded,0));if(children.some(x=>x.source==='network'))a.source='network';}const text=a?(a.source==='network'?'Downloading missing battle resources':a.text||'Preparing saved resources'):'Preparing sprites and textures';if(text!==lastLoadText){head.textContent='ENTER THE ARENA';detail.textContent=text;lastLoadText=text;}
  if(a&&a.total>0&&a.loaded<a.total){meter.value=a.loaded/a.total;amount.textContent=(aggregate?'Ready · ':a.source==='network'?'Network · ':'Local · ')+mib(a.loaded)+' / '+mib(a.total);}else{meter.removeAttribute('value');amount.textContent='Preparing the fight…';}}
 else lastLoadText='';
 if(hud.hidden&&(!isDev||panel.hidden))return;const d=diagnostics(),f=frameStats;hud.textContent=`Game ${d.engineFps??'–'} FPS · Browser ${f.browserCallbacksPerSecond??'–'} Hz · p95 ${f.p95Ms??'–'}ms`;if(isDev&&!panel.hidden)stat.textContent=`Network ${mib(counters.network)} · Saved reads ${mib(counters.disk)} · ${counters.hits} hits · ${hud.textContent} · WASM allocated ${d.wasmAllocatedBytes?mib(d.wasmAllocatedBytes):'not exposed'} · VFS retained ${d.vfs?mib(d.vfs.bytes):'n/a'}${lastError?' · '+lastError:''}`;
},200);
})();
/* Battle of Power Cup: DOM UI for the native Lua tournament controller. */
(()=>{'use strict';
let panel,content,priorTouch='',command='',roster=new Map(),chosen=new Set(),history=[],rounds=[],total=0;
const node=(tag,txt,cls)=>{const e=document.createElement(tag);if(txt!==undefined)e.textContent=txt;if(cls)e.className=cls;return e;};
function button(txt,fn,cls){const b=node('button',txt,cls||'');b.type='button';b.onclick=fn;return b;}
function mount(){if(panel)return;const css=node('style');css.textContent=`#bop-cup-ui{position:fixed;inset:0;z-index:2147483000;background:rgba(8,12,20,.97);color:#f4f4f6;font:15px system-ui,sans-serif;overflow:auto;overscroll-behavior:contain;touch-action:pan-y;padding:clamp(12px,3vw,28px);box-sizing:border-box}#bop-cup-ui[hidden]{display:none!important}#bop-cup-ui .cup-shell{max-width:850px;margin:auto}#bop-cup-ui h1{font-size:clamp(24px,5vw,40px);margin:8px 0;color:#edbd78;letter-spacing:-.04em}#bop-cup-ui h2{font-size:18px;margin:16px 0 8px}#bop-cup-ui p{color:#b7c1d1;margin:8px 0 14px}#bop-cup-ui button,#bop-cup-ui select,#bop-cup-ui input[type=number]{color:#f5f5f7;background:#202938;border:1px solid #485366;border-radius:8px;padding:10px 13px;font:inherit;touch-action:manipulation}#bop-cup-ui button.primary{background:#edbd78;color:#111720;border-color:#edbd78;font-weight:700}#bop-cup-ui button:disabled{opacity:.4}#bop-cup-ui .cup-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:8px;margin:12px 0}#bop-cup-ui .cup-fighter{display:flex;align-items:center;gap:10px;padding:12px;border:1px solid #394458;border-radius:8px;background:#151d2b;min-width:0}#bop-cup-ui .cup-fighter:has(input:checked){border-color:#edbd78;background:#2b2730}#bop-cup-ui input[type=checkbox]{width:20px;height:20px;accent-color:#edbd78;flex-shrink:0}#bop-cup-ui .cup-row{display:flex;align-items:center;flex-wrap:wrap;gap:9px;margin:10px 0}#bop-cup-ui .cup-row label{display:flex;align-items:center;gap:6px;flex-wrap:wrap}#bop-cup-ui .cup-match{border:1px solid #465165;border-radius:12px;padding:16px;margin:18px 0;background:#151d2b;font-size:clamp(18px,4vw,30px);font-weight:700;text-align:center}#bop-cup-ui .cup-log{border-top:1px solid #343d4e;padding:8px 0;color:#d8dfea;font-size:14px}#bop-cup-ui .cup-muted{color:#a7b2c5;font-size:13px}#bop-cup-ui .cup-gold{color:#edbd78;font-weight:700}`;document.head.append(css);panel=node('section');panel.id='bop-cup-ui';panel.hidden=true;panel.setAttribute('role','dialog');panel.setAttribute('aria-label','Battle of Power Cup');content=node('div',undefined,'cup-shell');panel.append(content);document.body.append(panel);}
function hide(){if(panel&&!panel.hidden){panel.hidden=true;document.body.style.touchAction=priorTouch;}}
function show(title,sub){mount();if(panel.hidden){priorTouch=document.body.style.touchAction;document.body.style.touchAction='auto';}content.replaceChildren(node('div','BATTLE OF POWER / CUP','cup-muted'),node('h1',title),node('p',sub));panel.hidden=false;panel.scrollTop=0;}
function name(id){return roster.get(Number(id))||('Fighter '+id);}
function cancel(){command='cancel';hide();}
function log(){if(!history.length&&!rounds.length)return;content.append(node('h2','Tournament bracket'));for(const r of rounds){content.append(node('div',r.title,'cup-gold'));for(const item of r.items){let text=item[0]==='B'?name(item[1])+' — bye':name(item[1])+' vs '+name(item[2]);const hit=history.find(h=>h[0]===r.number&&h[1]===Number(item[1])&&h[2]===Number(item[2]));if(hit)text+=' → '+name(hit[3]);content.append(node('div',text,'cup-log'));}}}
function selectField(label,options){const l=node('label',label+' '),s=node('select');for(const [v,t] of options){const o=node('option',t);o.value=v;s.append(o);}l.append(s);return[l,s];}
function setup(payload){roster=new Map(payload.split('\n').filter(Boolean).map(row=>{const i=row.indexOf('\t');return[Number(row.slice(0,i)),row.slice(i+1)];}));chosen=new Set();history=[];rounds=[];command='';show('Create tournament','Select any number of distinct fighters. All battles are CPU versus CPU.');const count=node('p'),grid=node('div',undefined,'cup-grid'),boxes=new Map();let start;
const update=()=>{count.textContent=`${chosen.size} / ${roster.size} selected · ${Math.max(0,chosen.size-1)} decisive matches`;if(start)start.disabled=chosen.size<2;for(const [id,b] of boxes)b.checked=chosen.has(id);};
const controls=node('div',undefined,'cup-row'),n=node('input');n.type='number';n.min=2;n.max=roster.size;n.value=Math.min(8,roster.size);n.setAttribute('aria-label','Number of random participants');controls.append(button('Select all',()=>{chosen=new Set(roster.keys());update();}),button('Clear',()=>{chosen.clear();update();}),n,button('Random selection',()=>{let count=Math.max(2,Math.min(roster.size,Math.floor(Number(n.value)||2)));let a=[...roster.keys()];for(let i=a.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[a[i],a[j]]=[a[j],a[i]];}chosen=new Set(a.slice(0,count));update();}));content.append(controls,count,grid);for(const [id,label] of roster){const l=node('label',undefined,'cup-fighter'),b=node('input');b.type='checkbox';b.onchange=()=>{if(b.checked)chosen.add(id);else chosen.delete(id);update();};l.append(b,node('span',label));grid.append(l);boxes.set(id,b);}
const opts=node('div',undefined,'cup-row'),[wl,w]=selectField('Format',[[2,'Best of 3'],[1,'Best of 1'],[3,'Best of 5']]),[tl,t]=selectField('Round timer',[[99,'99 sec'],[60,'60 sec'],[120,'120 sec']]),[al,a]=selectField('CPU level',[[6,'6 — Hard'],[8,'8 — Maximum'],[4,'4 — Normal']]),[sl,s]=selectField('Seeding',[['random','Random'],['manual','Selection order']]);opts.append(wl,tl,al,sl);const actions=node('div',undefined,'cup-row');start=button('Start Battle of Power Cup',()=>{if(chosen.size<2)return;command=`start|${w.value}|${t.value}|${a.value}|${s.value}|${[...chosen].join(',')}`;hide();},'primary');actions.append(start,button('Back',cancel));content.append(opts,actions);update();}
window.BOPCupUI=(action,payload='')=>{try{if(action==='poll'){let c=command;command='';return c;}if(action==='setup'){setup(payload);return '';}if(action==='close'||action==='fight'){hide();return '';}if(action==='begin'){total=payload.split(',').length-1;return '';}if(action==='round'){const [r,items]=payload.split('|');const number=Number(r);rounds.push({number,title:'Knockout round '+number,items:items.split(';').filter(Boolean).map(x=>x.split(','))});return '';}if(action==='match'){const [r,m,t,a,b,attempt]=payload.split(',').map(Number);show(m===t?'Grand final':'Knockout round '+r,`Match ${m} of ${t}${attempt>1?' · Draw replay '+attempt:''}`);content.append(node('div',name(a)+'  VS  '+name(b),'cup-match'),button('Cancel cup',cancel));log();return '';}if(action==='result'){const x=payload.split(',').map(Number);history.push(x);show(name(x[3])+' advances',`${x[4]} of ${x[5]} decisive matches completed`);content.append(button('Cancel cup',cancel));log();return '';}if(action==='draw'){show('Draw',payload);content.append(button('Cancel cup',cancel));return '';}if(action==='champion'){show('Battle of Power Cup champion',name(payload));content.append(node('div','🏆  '+name(payload),'cup-match'));log();content.append(button('Return to menu',cancel,'primary'));return '';}if(action==='abort'){show('Tournament ended',payload);log();content.append(button('Return to menu',cancel,'primary'));return '';}return '';}catch(e){console.error('Cup UI:',e);return 'cancel';}};
})();
