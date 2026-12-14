// Exercise the production launcher with independent Cache Storage and IDB stores.
import {test, beforeEach, after} from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';

const base='https://game.invalid/native/';
const sha=bytes=>createHash('sha256').update(bytes).digest('hex');
const url=bytes=>base+'asset-blobs/'+sha(bytes)+'.bin';
const asset='sprite', engine='engine';
const entry={sha:sha(asset),path:'test.sff',bytes:6,raw:6,method:0};
const manifest={version:2,groups:[],entries:[entry,{...entry,path:'copy.sff'}],
                engine:{gzipSha:sha(engine),gzipBytes:6}};

async function launcher(){
 const disk=new Map(),db=new Map(),requests=[];
 const cache={
  match:async key=>disk.has(key)?new Response(disk.get(key)):undefined,
  put:async(key,res)=>disk.set(key,await res.arrayBuffer()),
  delete:async key=>disk.delete(key)
 };
 function transaction(){
  const tx={objectStore:()=>({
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
   if(String(u)===base+'bop-manifest.json')return Response.json(manifest);
   requests.push(u);
   return new Response(u===url(asset)?asset:engine);
  }};
 const originals=new Map(Object.keys(context).map(key=>[key,Object.getOwnPropertyDescriptor(globalThis,key)]));
 after(()=>{
  for(const [key,descriptor] of originals){
   if(descriptor)Object.defineProperty(globalThis,key,descriptor);
   else delete globalThis[key];
  }
 });
 Object.assign(globalThis,context);
 await import('../../bop-assets.js');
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
