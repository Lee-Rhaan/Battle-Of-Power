/* Battle of Power: content-addressed disk cache, real transfer progress and diagnostics. */
(() => {
  'use strict';
  const base = new URL('./', location.href);
  const cacheName = 'battle-of-power-assets-v1:' + base.pathname;
  const inFlight = new Map(), active = new Map(), errors = [];
  const counters = {network:0, disk:0, requests:0, hits:0, failures:0};
  let manifestPromise, cachePromise, started = false, lastError = '', cacheWarning = '', prefetching = false;
  const mib = n => (n / 1048576).toFixed(1) + ' MB';
  const el = (tag, text) => { const node=document.createElement(tag); if(text) node.textContent=text; return node; };
  function report(path, error) {
    const message = `${path}: ${error?.message || error}`;
    errors.push(message); if(errors.length>30) errors.shift();
    counters.failures++; lastError=message; console.warn('[Battle of Power]',message);
  }
  function cache() {
    if(!cachePromise) cachePromise=(async()=>{try{return await caches.open(cacheName);}catch(e){cacheWarning="Device cache unavailable";return null;}})();
    return cachePromise;
  }
  function entryURL(e) {return new URL('asset-blobs/'+e.sha+'.bin',base).href;}
  function update(path, text, loaded, total, source) {
    const old=active.get(path)||{since:Date.now()};
    active.set(path,{...old,text,loaded,total,source});
  }
  function done(path) {active.delete(path);}
  async function manifest() {
    if(!manifestPromise) manifestPromise=(async()=>{
      const response=await fetch(new URL('bop-manifest.json',base),{cache:'no-store'});
      if(!response.ok) throw new Error('Asset index HTTP '+response.status);
      const data=await response.json();
      if(data.version!==1 || !Array.isArray(data.entries) || !data.engine) throw new Error('Invalid asset index');
      for(const dir of data.dirs||[]) if(typeof dir!=='string'||dir.startsWith('/')||dir.includes('\\')||dir.split('/').includes('..')) throw new Error('Invalid asset directory');
      const seen=new Set();
      for(const e of data.entries) {
        if(!/^[a-f0-9]{64}$/.test(e.sha) || typeof e.path!=='string' || e.path.startsWith('/') || e.path.includes('\\') || e.path.split('/').includes('..') || seen.has(e.path.toLowerCase()) || !Number.isSafeInteger(e.bytes) || e.bytes<0 || !Number.isSafeInteger(e.raw) || e.raw<0 || ![0,8].includes(e.method)) throw new Error('Invalid asset entry: '+e.path);
        seen.add(e.path.toLowerCase());
      }
      if(!/^[a-f0-9]{64}$/.test(data.engine.sha) || !Number.isSafeInteger(data.engine.bytes) || data.engine.bytes<=0) throw new Error('Invalid engine index');
      return data;
    })();
    return manifestPromise;
  }
  async function evict(e) {const c=await cache(); if(c) await c.delete(entryURL(e));}
  async function readBody(response, expected, path, source, controller) {
    if(!response.ok) throw new Error('HTTP '+response.status);
    let timer;
    function resetTimeout(){if(controller){clearTimeout(timer); timer=setTimeout(()=>controller.abort(),90000);}}
    try {
      const output = new Uint8Array(expected);
      let offset=0;
      if(!response.body) {
        const raw=new Uint8Array(await response.arrayBuffer());
        if(raw.length!==expected) throw new Error('Unexpected asset length');
        output.set(raw); offset=raw.length;
        counters[source==='disk'?'disk':'network']+=raw.length;
      } else {
        const reader=response.body.getReader();
        try {
          while(true) {
            resetTimeout(); const {done:finished,value}=await reader.read();
            if(finished) break;
            if(offset+value.length>expected) throw new Error('Asset exceeded expected size');
            output.set(value,offset); offset+=value.length;
            counters[source==='disk'?'disk':'network']+=value.length;
            update(path,source==='disk'?'Reading saved asset':'Downloading asset',offset,expected,source);
          }
        } catch(e){try{await reader.cancel();}catch{} throw e;}
      }
      if(offset!==expected) throw new Error('Asset incomplete: '+offset+'/'+expected);
      return output;
    } finally {clearTimeout(timer);}
  }
  async function transfer(url, size, path, mime) {
    const c=await cache();
    if(c){
      try {
        const hit=await c.match(url);
        if(hit){counters.hits++; update(path,'Reading saved asset',0,size,'disk'); return await readBody(hit,size,path,'disk');}
      }catch(e){try{await c.delete(url);}catch{} console.warn('[Battle of Power] Cache read failed',e);}
    }
    let last;
    for(let attempt=0;attempt<2;attempt++){
      const controller=new AbortController();
      const timer=setTimeout(()=>controller.abort(),90000);
      try {
        counters.requests++; update(path,attempt?'Retrying download':'Downloading asset',0,size,'network');
        const response=await fetch(url,{signal:controller.signal,cache:'no-store'}); clearTimeout(timer);
        const bytes=await readBody(response,size,path,'network',controller);
        if(c){
          update(path,'Saving to device',size,size,'network');
          try{await c.put(url,new Response(bytes,{headers:{'Content-Type':mime}}));}catch(e){cacheWarning='Cache write failed: '+e.message;console.warn('[Battle of Power] Cache write failed',e);}
        }
        return bytes;
      }catch(e){last=e;}finally{clearTimeout(timer);}
    }
    throw last;
  }
  function shared(url,size,path,mime) {
    if(inFlight.has(url)) return inFlight.get(url);
    const p=transfer(url,size,path,mime).finally(()=>inFlight.delete(url));
    inFlight.set(url,p); return p;
  }
  async function read(e,path){return shared(entryURL(e),e.bytes,path,'application/octet-stream');}
  async function engine(){
    const {engine:e}=await manifest(); const path='Fighting engine';
    const url=new URL('ikemen.wasm?v='+e.sha,base).href;
    try {const bytes=await shared(url,e.bytes,path,'application/wasm'); return new Response(bytes,{headers:{'Content-Type':'application/wasm'}});}
    catch(e){report(path,e);throw e;}finally{done(path);}
  }
  function phase(path,text){const a=active.get(path); update(path,text,a?.total||0,a?.total||0,a?.source||'disk');}
  async function prefetch(prefixes, status){
    if(prefetching)return; prefetching=true;
    try {
      const m=await manifest(); const unique=new Map();
      for(const e of m.entries) if(prefixes.some(p=>e.path.toLowerCase().startsWith(p)))unique.set(e.sha,e);
      const list=[...unique.values()]; let completed=0, total=list.reduce((n,e)=>n+e.bytes,0);
      const c=await cache(); if(!c)throw new Error('Device cache unavailable. Use a regular HTTPS browser tab.');
      for(const e of list){
        const path='Prefetch: '+e.path;
        try{
          // Do not decompress or hydrate the engine filesystem during prefetch.
          if(!(await c.match(entryURL(e)))) await read(e,path);
          if(!(await c.match(entryURL(e)))) throw new Error('Storage quota or cache write failure');
          completed+=e.bytes;status(`Saved ${mib(completed)} / ${mib(total)}`);
        }finally{done(path);}
      }
      status('Selected assets are saved. Start a match normally.');
    }catch(e){report('Preload',e);status('Preload stopped: '+e.message);}finally{prefetching=false;}
  }
  function ready(){started=true;}
  window.BOPAssets={manifest,read,engine,phase,done,report,evict,ready};
  window.addEventListener('error',e=>{if(e.message)report('Browser',e.message);});
  window.addEventListener('unhandledrejection',e=>report('Runtime',e.reason));
  const style=el('style');style.textContent=`
  #bop-load,#bop-tools,#bop-toggle{font:12px/1.35 system-ui,sans-serif;color:#f6f3ed;z-index:120;position:fixed;box-sizing:border-box}
  #bop-load{top:50%;left:50%;transform:translate(-50%,-50%);width:min(76vw,340px);background:rgba(13,17,27,.95);border:1px solid #75603d;border-radius:12px;padding:14px;pointer-events:none;box-shadow:0 12px 40px #0009}
  #bop-load strong{font-size:14px} #bop-load small{display:block;color:#aeb8c9;overflow-wrap:anywhere;margin-top:5px}
  #bop-meter{height:5px;background:#343945;border-radius:4px;overflow:hidden;margin:10px 0 5px} #bop-meter i{display:block;background:#e5b76b;height:100%;width:0%}
  #bop-toggle{top:calc(env(safe-area-inset-top,0px) + 5px);left:50%;transform:translateX(-50%);border:1px solid #71674e;background:#171a23c9;border-radius:20px;padding:5px 12px;opacity:.86}
  #bop-tools{top:calc(env(safe-area-inset-top,0px) + 38px);left:50%;transform:translateX(-50%);width:min(92vw,430px);max-height:80dvh;overflow:auto;background:#111521f5;border:1px solid #625335;border-radius:12px;padding:13px;box-shadow:0 10px 50px #0009}
  #bop-tools p{margin:7px 0;color:#c6ccda;overflow-wrap:anywhere} #bop-tools button{font:inherit;color:#f6f3ed;background:#292f3c;border:1px solid #4c5362;padding:8px 10px;border-radius:7px;margin:3px;touch-action:manipulation}
  #bop-tools button:disabled{opacity:.5} #bop-tools h3{margin:0 0 7px;font-size:15px} #bop-tools[hidden],#bop-load[hidden],#bop-toggle[hidden]{display:none!important}
  `;document.head.append(style);
  const loading=el('div');loading.id='bop-load';loading.hidden=true;
  const headline=el('strong','Preparing battle assets'),detail=el('small'),meter=el('div'),fill=el('i'),amount=el('small');meter.id='bop-meter';meter.append(fill);loading.append(headline,detail,meter,amount);
  const toggle=el('button','Assets');toggle.id='bop-toggle';toggle.hidden=true;
  const panel=el('section');panel.id='bop-tools';panel.hidden=true;
  const stats=el('p'), message=el('p','Assets save automatically when downloaded. Preload a fighter before playing to reduce network stalls.');
  panel.append(el('h3','Battle of Power · Asset centre'),stats,message);
  const btn=(label,action)=>{const b=el('button',label);b.addEventListener('click',e=>{e.stopPropagation();action(b);});panel.append(b);return b;};
  const preloadButtons=[];
  function preloadButton(label,prefixes){preloadButtons.push(btn(label,()=>{preloadButtons.forEach(b=>b.disabled=true);prefetch(prefixes,t=>message.textContent=t).finally(()=>preloadButtons.forEach(b=>b.disabled=false));}));}
  preloadButton('Preload Luffy',['chars/luffy/']);preloadButton('Preload both Zoros',['chars/zoro/','chars/zoro_d/']);preloadButton('Preload stages',['stages/']);
  btn('Keep downloads',async()=>{try{const ok=await navigator.storage?.persist?.(); message.textContent=ok?'Browser granted persistent storage.':'Browser manages storage automatically; downloads may be evicted.';}catch(e){message.textContent=e.message;}});
  btn('Copy diagnostics',async()=>{
    const info={counters,lastError,cacheWarning,errors,active:[...active.entries()],engineLog:(window.__ikemenBootLog||[]).slice(-50),storage:await navigator.storage?.estimate?.(),userAgent:navigator.userAgent};
    try{await navigator.clipboard.writeText(JSON.stringify(info,null,2));message.textContent='Diagnostics copied.';}catch{message.textContent=JSON.stringify(info);}
  });
  btn('Clear asset cache',async()=>{if(prefetching||active.size){message.textContent='Finish asset transfers first.';return;}if(confirm('Remove downloaded game assets? Your game saves and settings are not removed.')){try{await caches.delete(cacheName);cachePromise=null;message.textContent='Asset cache cleared.';}catch(e){message.textContent=e.message;}}});
  btn('Close',()=>panel.hidden=true);
  toggle.addEventListener('click',()=>panel.hidden=!panel.hidden);
  document.body.append(loading,toggle,panel);
  setInterval(()=>{
    const tasks=[...active.entries()];
    const visible=tasks.filter(([p,a])=>!p.startsWith('Prefetch: ')&&Date.now()-a.since>300);
    // A transfer overlay only; no claim of native engine parse/compile progress.
    loading.hidden=!started||panel.hidden===false||!visible.length;
    if(!loading.hidden){
      const [path,a]=visible[0];headline.textContent=a.text;detail.textContent=path.replace(/^\/ikemen\//,'');
      fill.style.width=(a.total?Math.min(100,100*a.loaded/a.total):0)+'%';
      amount.textContent=`${mib(a.loaded)} / ${mib(a.total)} · ${visible.length} active file(s)`;
    }
    toggle.hidden=!started;toggle.textContent=lastError?'Assets · !':'Assets';
    if(!panel.hidden) stats.textContent=`This session: ${mib(counters.network)} network · ${mib(counters.disk)} from saved cache · ${counters.hits} cache hits${cacheWarning?' · '+cacheWarning:''}${lastError?' · Last error: '+lastError:''}`;
  },200);
})();
