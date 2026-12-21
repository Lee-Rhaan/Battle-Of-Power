// Exercise the production launcher with independent Cache Storage and IDB stores.
import {test, beforeEach, after} from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {deflateRawSync,crc32} from 'node:zlib';
import {createHash} from 'node:crypto';

const base='https://game.invalid/native/';
const sha=bytes=>createHash('sha256').update(bytes).digest('hex');
const url=bytes=>base+'asset-blobs/'+sha(bytes)+'.bin';
const asset='sprite', engine='engine';
const entry={sha:sha(asset),path:'test.sff',bytes:6,raw:6,method:0};
const manifest={version:2,groups:[],entries:[entry,{...entry,path:'copy.sff'}],
                engine:{gzipSha:sha(engine),gzipBytes:6}};

async function launcher(index=manifest,blobs=new Map()){
 const disk=new Map(),db=new Map(),requests=[];
 const cache={
  keys:async()=>[...disk.keys()].map(url=>({url})),
  match:async key=>disk.has(key)?new Response(disk.get(key)):undefined,
  put:async(key,res)=>disk.set(key,await res.arrayBuffer()),
  delete:async key=>disk.delete(key)
 };
 function transaction(){
  const tx={objectStore:()=>({
   getAllKeys:()=>request([...db.keys()]),
   get:key=>request(db.get(key)),
   put:(value,key)=>request(db.set(key,value)),
   delete:key=>request(db.delete(key))
  })};
  function request(result){
   const r={result};
   queueMicrotask(()=>{r.onsuccess();tx.oncomplete();});
   return r;
  }
  return tx;
 }
 const indexedDB={open(){
  const r={result:{transaction}};
  queueMicrotask(()=>r.onsuccess());
  return r;
 }};
 const document={currentScript:{src:base+'bop-assets.js'},documentElement:{dataset:{bopLauncher:''}},
  getElementById:()=>null,addEventListener(){},createElement:()=>({}),head:{append(){}}};
 // Load the same module as the browser with only its browser APIs stubbed.
 const context={document,window:{addEventListener(){}},location:new URL(base),setInterval(){},
  indexedDB,caches:{open:async()=>cache},fetch:async u=>{
   if(String(u)===base+'bop-manifest.json')return Response.json(index);
   requests.push(u);
   return new Response(blobs.get(u)??(u===url(asset)?asset:engine));
  }};
 const originals=new Map(Object.keys(context).map(key=>[key,Object.getOwnPropertyDescriptor(globalThis,key)]));
 after(()=>{
  for(const [key,descriptor] of originals){
   if(descriptor)Object.defineProperty(globalThis,key,descriptor);
   else delete globalThis[key];
  }
 });
 Object.assign(globalThis,context);
 const require=createRequire(import.meta.url);
 const script=require.resolve('../../bop-assets.js');
 delete require.cache[script];
 require(script);
 return {api:context.window.BOPAssets,disk,db,requests,cache};
}

const {api,disk,db,requests,cache}=await launcher();
const put=cache.put;
beforeEach(()=>{
 disk.clear();db.clear();requests.length=0;cache.put=put;
});

test('offline check verifies bytes, deduplicates files and detects silent eviction',async()=>{
 disk.set(url(asset),'x');
 disk.set(url(engine),'broken');
 const plan=await api.offlinePlan();
 assert.equal(plan.total,12);
 assert.equal(plan.files,2);
 assert.equal(requests.length,0);
 await api.saveOffline(plan,()=>{});
 assert.equal((await api.offlinePlan()).total,0);
 assert.equal(requests.length,2);
 disk.delete(url(asset));
 assert.equal((await api.offlinePlan()).total,6);
 assert.equal(api.canReuse(entry),false);
});

test('corrupt cache does not hide or erase a valid database copy',async()=>{
 disk.set(url(asset),'broken');
 db.set(url(asset),new Blob([asset]));
 db.set(url(engine),new Blob(['broken']));
 const plan=await api.offlinePlan();
 assert.equal(plan.total,6);
 assert.equal(plan.missing[0].sha,sha(engine));
 assert.equal(db.has(url(asset)),true);
 assert.equal(db.has(url(engine)),false);
});

test('a lost write cannot report a successful installation',async()=>{
 cache.put=async()=>{};
 await assert.rejects(api.saveOffline(await api.offlinePlan(),()=>{}),/failed verification/);
});

test('cold roster lookup shares the menu transfer without downloading fighter scripts',async()=>{
 const core='ab',first={...entry,sha:sha('a'),bytes:1,path:'chars/a/a.def'};
 const second={...first,sha:sha('b'),path:'chars/b/b.act'};
 const members=[first,second].map((e,offset)=>({sha:e.sha,offset,bytes:1}));
 const index={...manifest,entries:[first,second],corepack:{sha:sha(core),bytes:2,members}};
 const fresh=await launcher(index,new Map([[url(core),core]]));
 const values=await Promise.all(index.entries.map(e=>fresh.api.read(e,e.path)));
 assert.deepEqual(values.map(b=>new TextDecoder().decode(b)),['a','b']);
 assert.deepEqual(fresh.requests,[url(core)]);
});

test('large archive reads overlap only during a confirmed battle load',async()=>{
 const path='chars/a/a.sff',raw=2097152,blobs=new Map();
 const chunks=Array.from({length:33},(_,i)=>{
  const pixels=Buffer.alloc(raw,i);
  const packed=deflateRawSync(pixels);
  blobs.set(url(packed),packed);
  // CRC32 calculated separately from the production decoder.
  const crc=crc32(pixels);
  return {path:path+'.bopblock/'+String(i).padStart(6,'0'),parent:path,
          raw,offset:i*raw,sha:sha(packed),bytes:packed.length,method:8,crc};
 });
 const parent={...entry,path,raw:raw*chunks.length,ranges:chunks,rawSha:sha('archive'),
               rangeBytes:chunks.reduce((n,c)=>n+c.bytes,0)};
 const fresh=await launcher({...manifest,entries:[parent,...chunks]},blobs);
 const load=i=>fresh.api.readDecoded(chunks[i]);
 assert.equal((await load(0)).length,raw);
 assert.equal(fresh.requests.length,1);
 fresh.api.nativePhase(path,true);
 assert.equal((await load(1))[0],1);
 assert.equal((await load(2))[0],2);
 // A prefetched second read may resolve before the next cache lookup.
 // Wait for the actual worker queue rather than the foreground read.
 const deadline=performance.now()+5000;
 while(fresh.api.diagnostics().counters.decoded<5&&performance.now()<deadline){
  await new Promise(resolve=>setTimeout(resolve,10));
 }
 assert.equal(fresh.api.diagnostics().counters.decoded,5);
 assert.equal(fresh.api.diagnostics().blocksAhead,2);
 fresh.api.nativePhase(path,false);
 assert.equal(fresh.api.diagnostics().blocksAhead,0);
 assert.equal(new Set(fresh.requests).size,5);
 assert.equal(fresh.requests.length,5);
});

test('automatic display settings respect device hints and manual choices',()=>{
 const budget={deviceMemory:4,hardwareConcurrency:8};
 const fast={deviceMemory:8,hardwareConcurrency:8};
 const low=api.displayProfile('auto',budget,1440);
 assert.equal(low.height,486);
 assert.equal(low.pacing,'economy');
 assert.equal(api.displayProfile('auto',{},1280).height,540);
 assert.equal(api.displayProfile('auto',fast,1440).height,720);
 assert.equal(api.displayProfile('invalid',fast,720).pacing,'auto');
 const manual=api.displayProfile('high',budget,720);
 assert.equal(manual.height,720);
 assert.equal(manual.pacing,'native');
});

test('a confirmed fighter prepares only its own program and animation file',async()=>{
 const script='battle-program',air='animation-definitions';
 const program={sha:sha(script),bytes:script.length,members:[]};
 const animation={...entry,path:'chars/a/run.air',sha:sha(air),raw:air.length,bytes:air.length};
 const index={...manifest,entries:[animation],scriptpacks:{a:program},
  groups:[{id:'b',kind:'fighter',primary:[]},{id:'a',kind:'fighter',primary:[],animations:[animation.path]}]};
 const blobs=new Map([[url(script),script],[url(air),air]]);
 const fresh=await launcher(index,blobs);
 await fresh.api.selected('/ikemen/chars/a/a.def');
 const deadline=performance.now()+2000;
 while(!fresh.disk.has(url(air))&&performance.now()<deadline)await new Promise(resolve=>setTimeout(resolve,10));
 assert.deepEqual(fresh.requests,[url(script),url(air)]);
 assert.equal(new TextDecoder().decode(await fresh.api.read(animation,animation.path)),air);
 assert.equal(fresh.requests.length,2);
 fresh.api.releaseBattleTransient();
});

test('Cup replay follows stable keys when a fighter retires',async()=>{
 const {readFile}=await import('node:fs/promises');
 const {runInNewContext}=await import('node:vm');
 const source=await readFile(new URL('../../bop-assets.js',import.meta.url),'utf8');
 const functions=source.slice(source.indexOf('function validCheckpoint('),source.indexOf('// WASM linear memory'));
 const ids=new Map([[3,'ace'],[4,'tanjiro'],[5,'kratos']]);
 const COMBAT_REV=source.match(/const COMBAT_REV='([\d.]+)'/)[1];
 const remap=runInNewContext(functions+'\nremapCup',{COMBAT_REV,roster:ids,portraitKeys:ids});
 const old={version:'6.0.0',keys:{3:'ace',5:'tanjiro',6:'kratos'},seeds:[3,5,6],
  wins:1,seconds:240,results:[[1,5,6,6,1,2]],current:{round:2,a:3,b:6,attempt:1}};
 for(const version of ['7.0.0','7.4.0','7.4.1','7.5.0','7.5.1','7.6.0','7.7.0','7.8.0','8.0.0','9.0.0','9.0.1','10.0.0',COMBAT_REV])assert.ok(remap({...old,version}));
 const updated=remap(old);
 assert.deepEqual([...updated.seeds],[3,4,5]);
 assert.deepEqual([...updated.results[0]],[1,4,5,5,1,2]);
 assert.equal(updated.current.b,5);
 assert.equal(remap(updated),updated);
 const retired={...old,keys:{...old.keys,5:'yoriichi'}};
 assert.equal(remap(retired),retired);
});


test('fighter installation downloads only selected physical files and recovers eviction',async()=>{
 const path='chars/a/a.sff',part={...entry,path:path+'.bopblock/000000',parent:path,offset:0};
 const parent={...entry,path,ranges:[part],rangeBytes:entry.bytes,rawSha:entry.sha,sha:sha('virtual')};
 const script={...entry,path:'chars/a/a.cns',sha:sha('member')};
 const other={...entry,path:'chars/b/b.snd',sha:sha('unused')};
 const pack={sha:sha('scripts'),bytes:7,members:[{sha:script.sha,offset:0,bytes:6}]};
 const index={...manifest,entries:[parent,part,script,other],scriptpacks:{a:pack},groups:[
  {id:'a',kind:'fighter',paths:[path,part.path,script.path]},
  {id:'b',kind:'fighter',paths:[other.path]}]};
 const fresh=await launcher(index,new Map([[url('scripts'),'scripts']]));
 const plan=await fresh.api.fighterPlan(['a','a']);
 assert.equal(plan.total,13);
 assert.equal(fresh.requests.length,0);
 await fresh.api.saveOffline(plan,()=>{});
 assert.equal(fresh.requests.length,2);
 assert.deepEqual(new Set(fresh.requests),new Set([url(asset),url('scripts')]));
 assert.deepEqual([...await fresh.api.installedFighters()],['a']);
 fresh.disk.delete(url(asset));
 assert.equal((await fresh.api.installedFighters()).size,0);
 fresh.db.set(url(asset),new Blob([asset]));
 assert.equal((await fresh.api.fighterPlan(['a'])).total,0);
 fresh.db.set(url(asset),new Blob(['broken']));
 assert.equal((await fresh.api.fighterPlan(['a'])).total,6);
});

test('cancelling an installation leaves verified files available for resume',async()=>{
 const fresh=await launcher();
 const plan=await fresh.api.offlinePlan();
 let stopped=false;
 const result=await fresh.api.saveOffline(plan,()=>{stopped=true;},()=>stopped);
 assert.equal(result.cancelled,true);
 assert.equal(result.files,1);
 const remaining=await fresh.api.offlinePlan();
 assert.equal(remaining.total,plan.total-result.saved);
 const resumed=await fresh.api.saveOffline(remaining,()=>{});
 assert.equal(resumed.cancelled,false);
 assert.equal((await fresh.api.offlinePlan()).total,0);
});

test('competition totals count only eligible pairs across the entire roster',async()=>{
 const {runInNewContext}=await import('node:vm');
 const {readFile}=await import('node:fs/promises');
 const source=await readFile(new URL('../../bop-assets.js',import.meta.url),'utf8');
 const select=runInNewContext(source.slice(source.indexOf('function competitionSelection('),source.indexOf('function setup(payload,'))+'\ncompetitionSelection');
 const ids=new Set([0,1,2,3]),universes=new Map([[0,'A'],[1,'A'],[2,'B'],[3,'C']]);
 assert.equal(select(ids,universes,'wars',1).description,'5 matches');
 assert.equal(select(ids,universes,'lab',2).description,'12 matches');
 assert.equal(select(ids,universes,'cup',1).description,'3 matches');
 universes.delete(3);
 assert.ok(select(ids,universes,'wars',1).warning);
});

test('whole-game install serves bundled scripts offline without duplicate transfers',async()=>{
 const script={...entry,path:'chars/a/a.cns',sha:sha('member')};
 const pack={sha:sha('member!'),bytes:7,members:[{sha:script.sha,offset:0,bytes:6}]};
 const index={...manifest,entries:[script],scriptpacks:{a:pack},
  groups:[{id:'a',kind:'fighter',paths:[script.path]}]};
 const fresh=await launcher(index,new Map([[url('member!'),'member!']]));
 await fresh.api.saveOffline(await fresh.api.offlinePlan(),()=>{});
 assert.equal(fresh.requests.length,2);
 assert.deepEqual(new Set(fresh.requests),new Set([url('member!'),url(engine)]));
 assert.deepEqual([...await fresh.api.installedFighters()],['a']);
 const result=await fresh.api.read(script,script.path);
 assert.equal(new TextDecoder().decode(result),'member');
 assert.equal(fresh.requests.length,2);
 const duplicate={...script,path:'chars/b/b.cns'};
 const other=await launcher({...index,entries:[script,duplicate]});
 const plan=await other.api.offlinePlan();
 assert.ok(plan.missing.some(e=>e.sha===script.sha));
});

test('roster fills a tall viewport, reaches the last card and works without observers',async()=>{
 const {runInNewContext}=await import('node:vm');
 const {readFile}=await import('node:fs/promises');
 const source=await readFile(new URL('../../bop-assets.js',import.meta.url),'utf8');
 const code=source.slice(source.indexOf('let rosterObserver;'),source.indexOf('function portraitFor(id)'));
 const rows=Array.from({length:225},(_,i)=>({search:'fighter '+i}));
 let visible=[],intersect;
 const grid={isConnected:true,parentElement:{clientHeight:90,classList:{contains:()=>false}},
  get scrollHeight(){return visible.length;},
  get lastElementChild(){return visible.at(-1);},
  replaceChildren(){visible=[];}};
 const context={node:()=>({value:'',style:{},setAttribute(){},append(){}}),paintLocks(){}};
 const draw=batch=>visible.push(...batch);
 const create=env=>runInNewContext(code+'\nrosterList',env)(rows,grid,draw,()=>{});
 create(context).render();
 assert.deepEqual(visible,rows);
 const list=create({...context,IntersectionObserver:class {
  constructor(callback){intersect=callback;}
  observe(){}
  disconnect(){}
 }});
 list.render();
 assert.equal(visible.length,96);
 for(let i=0;i<3;i++)intersect([{target:grid.lastElementChild,isIntersecting:true}]);
 assert.deepEqual(visible,rows);
});

test('cancelling a stalled CDN transfer aborts the request and allows immediate retry', {timeout:2000}, async()=>{
 const host='https://battle-of-power-assets.rhaanking.workers.dev';
 const index={...manifest,groups:[{id:'a',kind:'fighter',paths:[entry.path]}],
  remoteAssets:{schema:1,base:host,blobs:{[entry.sha]:{bytes:6,parts:[{sha:entry.sha,bytes:6}]}}}};
 const {api}=await launcher(index);
 const plan=await api.fighterPlan(['a']);
 const original=globalThis.fetch;
 let attempts=0;
 let markStarted;
 const started=new Promise(resolve=>{markStarted=resolve;});
 try{
  globalThis.fetch=(u,{signal})=>{
   attempts++;
   assert.equal(u,host+'/assets/'+entry.sha+'.bin');
   markStarted(signal);
   return new Promise((_,reject)=>signal.addEventListener('abort',()=>reject(signal.reason)));
  };
  const pending=api.saveOffline(plan,()=>assert.fail('Unexpected save'));
  const signal=await started;
  api.cancelOffline();
  assert.equal((await pending).cancelled,true);
  assert.equal(signal.aborted,true);
  assert.equal(attempts,1);
  globalThis.fetch=async()=>new Response(asset);
  assert.equal((await api.saveOffline(plan,()=>{})).files,1);
  assert.equal((await api.fighterPlan(['a'])).total,0);
 }finally{globalThis.fetch=original;}
});

test('an unresponsive cache cannot hold the install lock after cancel', {timeout:2000},async()=>{
 const {api,cache}=await launcher();
 const plan=await api.offlinePlan();
 const put=cache.put;
 let markStarted;
 const started=new Promise(resolve=>{markStarted=resolve;});
 cache.put=()=>{markStarted();return new Promise(()=>{});};
 const pending=api.saveOffline(plan,()=>assert.fail('Unexpected save'));
 await started;
 api.cancelOffline();
 assert.equal((await pending).cancelled,true);
 cache.put=put;
 assert.equal((await api.saveOffline(plan,()=>{})).saved,plan.total);
});

test('arena picks recover portrait eviction and never install unrelated maps',async()=>{
 const sprite={...entry,path:'stages/bop-1.sff'};
 const other={...entry,path:'stages/bop-2.sff',sha:sha('unused')};
 const world={...entry,path:'stages/portrait/01.webp',sha:sha('clouds'),crc:crc32('clouds')};
 const stageDeps={'stages/bop-1.def':[sprite.path,world.path],'stages/bop-2.def':[other.path]};
 const {api,disk,requests}=await launcher({...manifest,entries:[sprite,other,world],stageDeps},
  new Map([[url('clouds'),'clouds']]));
 assert.equal((await api.installedArenas()).size,0);
 const plan=await api.arenaPlan(['bop-1']);
 assert.equal(requests.length,0);
 await api.saveOffline(plan,()=>{});
 assert.deepEqual([...await api.installedArenas()],['bop-1']);
 assert.equal((await api.arenaPlan(['bop-2'])).total,6);
 assert.equal(await (await api.arenaArt('bop-1')).text(),'clouds');
 disk.delete(url('clouds'));
 assert.equal((await api.installedArenas()).size,0);
 assert.equal((await api.arenaPlan(['bop-1'])).total,6);
 assert.deepEqual(new Set(requests),new Set([url(asset),url('clouds')]));
});

test('motion sheets load verified Cloudflare bytes and survive an offline replay',async()=>{
 const host='https://battle-of-power-assets.rhaanking.workers.dev';
 const data='original WebP',digest=sha(data),file='hero-motion-0-'+digest.slice(0,16)+'.webp';
 const remote=host+'/assets/'+digest+'.bin';
 const index={...manifest,remoteAssets:{schema:1,base:host,blobs:{},motion:{[file]:{sha:digest,bytes:data.length}}}};
 const blobs=new Map([[remote,data]]);
 const {api,disk,requests}=await launcher(index,blobs);
 const sheet=await api.motionSheet(file);
 assert.equal(sheet.type,'image/webp');
 assert.equal(await sheet.text(),data);
 assert.deepEqual(requests,[remote]);
 blobs.clear();
 assert.equal(await (await api.motionSheet(file)).text(),data);
 assert.equal(requests.length,1);
 disk.set(url(data),'X'+data.slice(1));
 blobs.set(remote,'Y'+data.slice(1));
 await assert.rejects(api.motionSheet(file),/SHA-256 mismatch/);
 assert.equal(disk.has(url(data)),false);
 assert.equal(await api.motionSheet('local.webp'),null);
 assert.equal(api.active.size,0);
});
