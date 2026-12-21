// Browser presentation only. The native fighter, clock and match outcome stay authoritative.
(() => {
'use strict';
const cinema=window.BOPCinema;
const scenes=cinema.themes.map(row=>row[0]);
const motion=matchMedia('(prefers-reduced-motion: reduce)');
const modes=['Performance','Balanced','Cinematic'];
const lights=cinema.lightNames;
const clamp=(x,min=0,max=1)=>Math.min(max,Math.max(min,x));
const el=(tag,cls,text)=>{
 const node=document.createElement(tag);
 node.className=cls;
 if(text!=null)node.textContent=text;
 return node;
};
function preference(key,list,initial){
 try{
  const i=list.indexOf(localStorage.getItem('bop-'+key));
  if(i>=0)return i;
 }catch{}
 return initial;
}
let quality=preference('detail',modes,1),light=preference('light',lights,0);
const artModes=['Classic sprites','Enhanced sprites'];
let art=preference('fighter-art',artModes,1);
const switches=['Off','On'];
let music=preference('score',switches,1),replay=preference('replay',switches,1);
function settings(content){
 function group(title,key,list,index,set){
  const section=el('fieldset','live-switch');
  section.append(el('legend','',title));
  list.forEach((label,i)=>{
   const button=el('button','',label);
   button.type='button';
   button.setAttribute('aria-pressed',String(i===index));
   button.onclick=()=>{
    set(i);
    for(const b of section.querySelectorAll('button'))b.setAttribute('aria-pressed',String(b===button));
    try{localStorage.setItem('bop-'+key,label);}catch{}
   };
   section.append(button);
  });
  content.append(section);
 }
 group('Battle detail','detail',modes,quality,i=>quality=i);
 group('Fighter art','fighter-art',artModes,art,i=>art=i);
 group('Arena lighting','light',lights,light,i=>light=i);
 group('Adaptive music','score',switches,music,i=>music=i);
 group('Instant replay','replay',switches,replay,i=>replay=i);
 content.append(el('small','cup-muted','Enhanced sprites are the default at every detail level, including Performance. Illustrated One Piece art loads before the match. Choose Classic sprites for the original artwork. Reduced motion disables replays and camera effects.'));
}
let drawingIndex;
// Keep compressed rows off the GPU. WebGL copies a pose synchronously,
// so the upload buffer can be shared across characters and afterimages.
let scratch=new Uint32Array(0);
// Small runs dominate hair, outlines and streaks. Avoid a temporary
// typed-array view there, retaining the native bulk copy for long runs.
function copyRun(data,run,n,to){
 if(n<=24){
  for(let k=0;k<n;k++)scratch[to+k]=data[run+k];
 }else scratch.set(data.subarray(run,run+n),to);
}
function motionPixels({rows,data,jumps,stride},x,y,w,h){
 const count=w*h;
 if(scratch.length<count)scratch=new Uint32Array(count);
 else scratch.fill(0,0,count);
 for(let row=0;row<h;row++){
  const line=y+row;
  // A previous release's worker can finish while the game is updating.
  const skip=jumps?jumps[line*stride+(x>>>7)]:0;
  for(let i=rows[line]+skip;i<rows[line+1];){
   const header=data[i++],left=header>>>16,length=header&65535;
   if(left>=x+w)break;
   const start=Math.max(left,x),end=Math.min(left+length,x+w);
   if(start<end)copyRun(data,i+start-left,end-start,row*w+start-x);
   i+=length;
  }
 }
 return new Uint8Array(scratch.buffer,0,count*4);
}
// A single worker bounds peak decode memory, including on a mirror match.
let decoder,idleTimer,queue=Promise.resolve();
function packMotion(blob,signal){
 return new Promise(resolve=>{
  clearTimeout(idleTimer);
  decoder??=new Worker('bop-ui/glacier/motion-worker.js');
  const worker=decoder;
  const stop=()=>{
   worker.terminate();
   decoder=null;
  };
  // Cancel the active decode too. Otherwise a stuck worker can block the
  // entire queue, even after the fighter or match has changed.
  const finish=data=>{
   clearTimeout(watchdog);
   signal.removeEventListener('abort',cancel);
   worker.onmessage=worker.onerror=worker.onmessageerror=null;
   if(data)idleTimer=setTimeout(stop,1000);
   else stop();
   resolve(data);
  };
  const cancel=()=>finish(null);
  // One stalled decode should fall back to Image and free the worker queue.
  const watchdog=setTimeout(cancel,4000);
  signal.addEventListener('abort',cancel,{once:true});
  worker.onmessage=event=>finish(event.data);
  worker.onerror=worker.onmessageerror=cancel;
  try{worker.postMessage(blob);}catch{cancel();}
 });
}
// The same 74 rectangles serve 138 sprite IDs. Keep registration tied to
// these exact exports. Coordinates refer to the original page before cropping.
// Each tuple gives crown x/y, signed width, rotation and optional occlusion
// line in the stance sheet (shorter behind raised arms, longer over the chest).
const roshiPages=[
 'master_roshi_definitive-motion-0-a6ed2a5d56620fd2.webp',
 'master_roshi_definitive-motion-1-7ea84726f477928e.webp'
];
const roshiAnchors=[
 [
  [125,4,57,6,139],[388,4,57,2,139],[562,4,57,-4],[824,11,44,-6],
  [1072,4,57,2],[1309,4,57,0],[1541,4,57,0],[1717,4,57,0],
  [159,270,57,0],[389,270,57,0],[599,273,55,-8],[778,270,57,0],
  [992,270,69,0],[1223,312,57,9],[1465,273,67,10],[1721,270,67,5],
  [142,539,62,0],[397,539,57,0],[633,536,64,-7],[906,536,71,0],
  [1143,536,60,0],[1357,601,46,0],[1582,608,46,0],[1784,539,53,0],
  [151,802,62,0],[418,805,-55,7,116],[615,802,53,0],[754,802,53,0],
  [951,802,67,-6],[1221,805,80,-6,164],[1396,805,53,0,164],[1570,805,55,0,164],
  [1738,805,53,0,164],[100,1071,55,0,164],[279,1317,44,177],[498,1080,57,18],
  [833,1069,67,0],[1078,1069,62,0],[1305,1069,55,-3],[1589,1069,62,0],
  [133,1335,57,0],[401,1335,57,0],[667,1335,57,0],[933,1335,57,0],
  [1202,1335,57,0],[1479,1335,57,0],[23,1688,44,-81],[394,1591,48,0,102],
  [658,1591,48,0,102],[924,1591,46,0],[1307,1702,-41,84],[1458,1592,46,0,102]
 ],
 [
  [138,6,53,0],[401,5,55,0],[670,5,55,0],[828,162,51,-72],
  [1195,5,53,10],[1472,5,53,0],[25,356,41,-96],[372,281,42,0,112],
  [557,334,37,-85],[924,245,46,0,100],[1250,257,55,0],[1460,244,46,0,164],
  [122,461,46,0,106],[376,469,40,0,106],[641,461,46,0],[890,499,36,0,103],
  [1167,460,41,0,106],[1536,477,52,13],[108,663,41,0],[487,678,50,15],
  [622,662,37,0,120],[25,892,39,-82]
 ]
];
function drawRoshi(image,page,ref){
 const canvas=document.createElement('canvas');
 canvas.width=image.width;canvas.height=image.height;
 const ctx=canvas.getContext('2d');
 ctx.imageSmoothingQuality='high';
 ctx.drawImage(image,0,0);
 const face=new Path2D('M101 76 Q99 47 123 46 Q145 44 151 67 L157 66 L153 77 L160 76 L157 90 L148 94 Q163 95 165 111 L155 108 Q165 124 155 145 Q125 139 122 113 L115 126 Q100 119 96 102 L104 95 Q96 87 101 76 Z');
 const chest=new Path2D(face);
 chest.moveTo(107,106);
 chest.bezierCurveTo(135,119,151,106,154,123);
 chest.bezierCurveTo(153,145,144,161,122,161);
 chest.bezierCurveTo(111,159,96,134,107,106);
 chest.closePath();
 for(const [x,y,width,angle,cut=146] of roshiAnchors[page]){
  ctx.save();
  ctx.translate(x,y);
  ctx.rotate(angle*Math.PI/180);
  ctx.scale(width/57,Math.abs(width)/71);
  ctx.translate(-127,-45);
  ctx.clip(cut>146?chest:face);
  ctx.drawImage(ref,96,45,71,cut-45,96,45,71,cut-45);
  ctx.restore();
 }
 return canvas;
}

async function motionImage(blob){
 const image=new Image();
 image.src=URL.createObjectURL(blob);
 try{await image.decode();}finally{URL.revokeObjectURL(image.src);}
 return image;
}
async function motionLayer(blob,file,signal){
 const index=roshiPages.indexOf(file);
 if(index<0)return null;
 try{
  const url='bop-ui/cels/master_roshi_definitive-0-6bd24e9fa9bf21f9.webp';
  const response=await fetch(url,{signal});
  if(!response.ok)return null;
  const [image,face]=await Promise.all([motionImage(blob),motionImage(await response.blob())]);
  if(!signal.aborted)return drawRoshi(image,index,face);
 }catch{
  // Older offline installs may only have the base pages.
 }
 return null;
}
async function packLayer(blob,layer,signal){
 if(signal.aborted)return null;
 if(!layer)return packMotion(blob,signal);
 const bitmap=await createImageBitmap(layer);
 try{return signal.aborted?null:await packMotion(bitmap,signal);}
 finally{bitmap.close();}
}
function decodeMotion(blob,layer,signal){
 const result=queue.then(()=>packLayer(blob,layer,signal)).catch(()=>null);
 // The queue must not retain the last decoded sheet after a match.
 queue=result.then(()=>undefined);
 return result;
}
function canvasPage(page,image){
 page.naturalWidth=image.width;
 page.naturalHeight=image.height;
 page.pixels=(x,y,w,h)=>{
  const canvas=document.createElement('canvas');
  canvas.width=w;canvas.height=h;
  canvas.getContext('2d').drawImage(image,x,y,w,h,0,0,w,h);
  return canvas;
 };
}
async function loadMotion(page,file){
 try{
  const {signal}=page.controller;
  let blob=await window.BOPAssets?.motionSheet?.(file,signal);
  if(!blob){
   const response=await fetch('bop-ui/cels/'+file,{signal});
   if(!response.ok)return;
   blob=await response.blob();
  }
  const layer=await motionLayer(blob,file,signal);
  const packed=await decodeMotion(blob,layer,signal);
  if(signal.aborted)return;
  if(packed){
   page.pixels=(x,y,w,h)=>motionPixels(packed,x,y,w,h);
   page.naturalWidth=packed.width;
   page.naturalHeight=packed.height;
  }else{
   // Older browsers without worker canvas support still upload only a pose.
   canvasPage(page,layer||await motionImage(blob));
  }
  page.complete=true;
 }catch{
  // A failed preload gets one more chance when the match is confirmed.
 }
}
const pendingMotion=new Map();
let motionCatalog;
function motionPage(file){
 const page={controller:new AbortController(),complete:false,naturalWidth:0,naturalHeight:0};
 page.ready=loadMotion(page,file);
 return page;
}
window.BOPMotionImage=file=>{
 const page=pendingMotion.get(file);
 pendingMotion.delete(file);
 if(!page?.complete)page?.controller.abort();
 return page;
};
function releaseUnused(files){
 for(const [file,page] of pendingMotion){
  if(files.has(file))continue;
  page.controller.abort();
  pendingMotion.delete(file);
 }
}
let selection=0,preparing=0;
function selectMotion(files){
 releaseUnused(files);
 for(const file of files){
  if(!/^[a-z0-9_-]+\.webp$/.test(file))continue;
  if(!pendingMotion.has(file))pendingMotion.set(file,motionPage(file));
 }
}
async function warmMotion(keys){
 if(preparing)return;
 const current=++selection;
 if(!art||!keys.length){
  releaseUnused(new Set());
  return;
 }
 try{
  motionCatalog??=fetch('bop-ui/cels/motion.json',{cache:'no-cache'}).then(response=>response.json());
  const catalog=await motionCatalog;
  if(current!==selection)return;
  selectMotion(new Set(keys.flatMap(key=>catalog[key]||[])));
 }catch{
  motionCatalog=null;
 }
}
async function confirmPage(page,file){
 await page.ready;
 // A warmup request may only fail after the player has confirmed. Retry
 // once inside the same deadline and never revive a canceled selection.
 if(page.complete||pendingMotion.get(file)!==page)return;
 const retry=motionPage(file);
 pendingMotion.set(file,retry);
 await retry.ready;
}
// The engine supplies exact filenames for every mode, even if the picker
// catalog is stale. Large lineups can take longer than eight seconds on
// mobile. Grant more time only while pages arrive, with a hard upper bound.
async function prepareMotion(files){
 const current=++selection;
 preparing=current;
 let idle,limit;
 try{
  selectMotion(new Set(art?files:[]));
  if(!pendingMotion.size)return;
  let reset;
  const timeout=new Promise(resolve=>{
   reset=()=>{
    clearTimeout(idle);
    idle=setTimeout(resolve,8000);
   };
   reset();
   limit=setTimeout(resolve,30000);
  });
  const pages=Array.from(pendingMotion,async ([file,page])=>{
   await confirmPage(page,file);
   if(preparing===current&&pendingMotion.get(file)?.complete)reset();
  });
  await Promise.race([Promise.all(pages),timeout]);
 }finally{
  if(preparing===current)preparing=0;
  clearTimeout(idle);
  clearTimeout(limit);
 }
}
async function illustrate(slot,key){
 if(!/^[a-z0-9_-]+$/.test(key))return;
 try{
  const selected=slot.firstElementChild;
  drawingIndex??=fetch('bop-ui/cels/index.json').then(response=>response.json());
  const frames=(await drawingIndex)[key];
  if(!frames)return;
  const [file,rects]=frames;
  if(!/^[a-z0-9_-]+\.webp$/.test(file)||!rects.length)return;
  const sheet=new Image();
  sheet.src='bop-ui/cels/'+file;
  await sheet.decode();
  if(!slot.isConnected||slot.firstElementChild!==selected)return;
  const drawing=el('canvas','slot-drawing');
  drawing.setAttribute('aria-hidden','true');
  drawing.width=520;
  drawing.height=560;
  const ctx=drawing.getContext('2d');
  if(!ctx)return;
  const scale=Math.min(...rects.map(([, ,w,h])=>Math.min(518/w,557/h)));
  slot.append(drawing);
  let i=0;
  function frame(){
   if(!drawing.isConnected||slot.closest('[hidden]'))return;
   const [x,y,w,h]=rects[i];
   ctx.clearRect(0,0,drawing.width,drawing.height);
   ctx.drawImage(sheet,x,y,w,h,(520-w*scale)/2,558-h*scale,w*scale,h*scale);
   i=(i+1)%rects.length;
   if(!motion.matches&&quality>0)setTimeout(frame,165);
  }
  frame();
 }catch{
  // An uncached illustration never blocks selection or removes the portrait.
  drawingIndex=null;
 }
}
function filterArenas(list){
 const worlds=new Set(cinema.themes.map(row=>row[1]));
 const filter=el('select','arena-filter');
 filter.setAttribute('aria-label','Filter arenas by universe');
 filter.add(new Option('All universes',''));
 for(const world of [...worlds].sort((a,b)=>a.localeCompare(b,'en')))filter.add(new Option(world,world));
 filter.onchange=()=>{
  for(const button of list.children){
   const tag=button.querySelector('.venue-tag');
   button.hidden=Boolean(filter.value&&tag?.textContent!==filter.value);
  }
  list.scrollTop=0;
 };
 list.before(filter);
}
function thumbnail(button,label){
 const thumb=el('span','stage-thumb');
 thumb.ariaHidden='true';
 const i=scenes.indexOf(label);
 if(i>=0)cinema.gallery(thumb,i);
 else if(/training|stage0/i.test(label))thumb.classList.add('dojo');
 else thumb.classList.add('shuffle');
 button.prepend(thumb);
}

let match,hud,canvas,fx,clock,stage,players=[],lastNames,round,painted,words;
let bursts=[],focusUntil=0,shakeUntil=0,noticeUntil=0;
function begin(options){
 end();
 match={...options,stagecraft:cinema.setup({...options,music,replay}),byKey:new Map(options.fighters.map(f=>[f.key,f]))};
}
function hide(){
 if(!hud||hud.hidden)return;
 hud.hidden=fx.hidden=true;
 match.stagecraft.layer.hidden=match.stagecraft.replay.hidden=true;
 document.body.classList.remove('live-match');
 canvas.style.removeProperty('transform');
 canvas.style.removeProperty('transform-origin');
 lastNames=null;
 bursts=[];
 focusUntil=shakeUntil=noticeUntil=0;
}
function end(){
 hide();
 cinema.stop(match?.stagecraft);
 hud?.remove();fx?.remove();
 match=hud=fx=canvas=words=null;
 players=[];clock=stage=lastNames=null;bursts=[];
}
function mount(){
 canvas=document.getElementById('ikemen-canvas');
 if(!canvas?.clientWidth)return false;
 hud=el('section','live-hud');
 hud.setAttribute('aria-label','Match score');
 hud.classList.toggle('cup-final',match.final);
 fx=el('canvas','live-paint');
 fx.ariaHidden='true';
 fx.width=quality===2?1280:800;
 fx.height=fx.width*9/16;
 hud.hidden=fx.hidden=true;
 match.stagecraft.layer.hidden=match.stagecraft.replay.hidden=true;
 document.body.append(hud,fx);
 if(getComputedStyle(hud).getPropertyValue('--live-ready')!=='1'){
  hud.remove();fx.remove();hud=null;return false;
 }
 cinema.attach(match.stagecraft,canvas,fx);
 match.ctx=fx.getContext('2d');
 match.ctx?.scale(fx.width/1280,fx.height/720);
 return true;
}
function lineup(names,data){
 hud.replaceChildren();
 players=[];bursts=[];focusUntil=shakeUntil=noticeUntil=painted=0;
 const middle=el('div','live-center');
 clock=el('strong','live-time');
 middle.append(clock,el('span','live-round',match.final?'FINAL':'R '+data[0]));
 stage=el('div','live-stage');
 const teams=[el('div','live-team'),el('div','live-team away')];
 hud.append(teams[0],middle,teams[1],stage);
 const rows=names.trimEnd().split('\n');
 for(let i=0;i<data[7];i++){
  const at=8+i*13,side=data[at],team=teams[side];
  const [key,display]=rows[i].split('\t');
  const f=match.byKey.get(key);
  const label=f?.label||display||key;
  const card=el('article','live-fighter');
  const face=el('div','live-face');
  face.append(el('span','',label.slice(0,1)));
  if(/^[a-z0-9_-]+$/.test(key)){
   const img=el('img','');
   img.alt='';img.onerror=()=>img.remove();img.src='bop-ui/'+key+'.webp';
   face.append(img);
  }
  const accent=f?.accent||(side?'#ff885e':'#38ceff');
  card.style.setProperty('--signature',accent);
  const name=el('strong','live-name',label);
  const score=el('span','live-score');
  const life=el('div','live-life'),damage=el('div','live-loss'),hp=el('div','live-fill');
  const meter=el('div','live-meter'),power=el('div','live-power'),count=el('b','live-count');
  life.append(damage,hp);
  meter.append(power);
  const hits=el('div','live-hits');
  const call=el('div','live-call');
  card.append(face,name,score,life,meter,count,hits,call);
  team.append(card);
  players.push({at,key,label,universe:f?.universe,side,accent,card,score,hp,damage,meter,power,count,hits,call,
   contact:data[at+10],lastLife:data[at+2],air:data[at+11],callUntil:0,aura:0,trail:0});
 }
 round=data[0];lastNames=names;
}
function setText(node,text){
 if(node.textContent!==text)node.textContent=text;
}
function burst(kind,p,now){
 cinema.contact(match.stagecraft,p,kind,now);
 if(bursts.length>=20)bursts.shift();
 bursts.push({kind,at:now,x:p.x,y:kind==='slam'?p.foot:p.y,color:p.accent});
 if(kind==='heavy'||kind==='slam')shakeUntil=now+115;
}
function healthLevel(fraction){
 if(fraction<=.2)return 'low';
 return fraction<=.45?'mid':'high';
}
function updateBars(p,d){
 const a=p.at,power=d[a+4],capacity=Math.max(1,d[a+5]);
 const fraction=clamp(d[a+2]/Math.max(1,d[a+3])),combo=d[a+6];
 if(p.wins!==d[3+p.side]){
  p.wins=d[3+p.side];
  const target=d[5+p.side];
  setText(p.score,target>5?p.wins+'/'+target:'◆'.repeat(clamp(p.wins,0,5))+'◇'.repeat(clamp(target-p.wins,0,5)));
 }
 if(p.fraction!==fraction){
  p.hp.style.transform='scaleX('+fraction+')';
  p.damage.style.transform='scaleX('+fraction+')';
  p.hp.dataset.level=healthLevel(fraction);
  p.fraction=fraction;
 }
 if(p.capacity!==capacity){
  p.meter.style.setProperty('--segments',clamp(capacity/1000,1,12));
  p.capacity=capacity;
 }
 if(p.energy!==power){
  p.power.style.transform='scaleX('+clamp(power/capacity)+')';
  p.meter.classList.toggle('max',power>=capacity);
  setText(p.count,String(Math.floor(power/1000)));
  p.energy=power;
 }
 setText(p.hits,combo>=2?combo+' HITS':'');
}
function positionFighter(p,d,now,detail){
 const a=p.at,x=d[a+7]*.128,foot=d[a+8]*.072,h=clamp(d[a+9]*.072,55,440);
 if(detail&&d[1]===2&&Math.abs(x-p.x)>22&&Math.abs(x-p.x)<340&&now>(p.nextTrail||0)){
  p.trail=now+120;p.nextTrail=now+70;
  p.dx=clamp(p.x-x,-180,180);
 }
 p.x=x;p.foot=foot;p.y=foot-h*.5;p.height=h;
}
function update(p,d,now,detail){
 updateBars(p,d);
 positionFighter(p,d,now,detail);
 if(p.callUntil<now&&p.callUntil){p.callUntil=0;p.call.textContent='';p.card.classList.remove('surge');}
 const a=p.at,life=d[a+2],max=Math.max(1,d[a+3]),serial=d[a+10];
 if(detail&&serial!==p.contact){
  const heavy=(p.lastLife-life)/max>=.065||!life||p.air< -20;
  if(serial&1){
   burst('guard',p,now);
  }else{
   burst(heavy?'heavy':'hit',p,now);
   p.hitUntil=now+750;
  }
 }
 if(detail&&p.air< -3&&d[a+11]>=0){
  cinema.landed(match.stagecraft,p,now);
  if(now<p.hitUntil)burst('slam',p,now);
 }
 p.contact=serial;p.lastLife=life;p.air=d[a+11];
}
function detailLevel(){
 if(!match.effects||motion.matches||window.BOP33SafeMode||document.hidden)return 0;
 const fps=Number(window.__ikemenFPS);
 return fps>0&&fps<24?0:quality;
}
const calls={pushBlock:'Push block',breakAway:'Breakaway',form:'Awakening',super:'Ultimate',dualSuper:'Dual ultimate',counter:'Counter',clash:'Power clash',phase:'Limit break',ko:'Knockout'};
function fighterEvent(p,kind,value,now){
 if(kind==='persistentForm'){
  p.card.classList.toggle('awakened',value>0);
  if(value>0)p.aura=now+950;
  return;
 }
 if(kind==='mobility'){p.trail=now+200;p.dx=p.side?100:-100;}
 if(kind==='pursuit'){
  const enemy=players.find(f=>f.side!==p.side);
  p.trail=now+160;
  p.dx=enemy&&enemy.x<p.x?80:-80;
 }
 if(kind==='charge')p.aura=now+650;
}
function showCall(p,kind,value,now){
 noticeUntil=now+360;
 p.callUntil=now+(kind==='form'?2000:1050);
 p.card.classList.toggle('surge',detailLevel()>0);
 p.call.textContent=calls[kind];
 if(kind==='form'||kind==='super'){
  p.aura=now+900;
  const until=p.callUntil;
  match.catalog().then(catalog=>{
   const entry=catalog[p.key]?.abilities?.find(a=>a.state===value);
   if(entry?.name&&p.callUntil===until){
    p.call.textContent=entry.name;
    if(p.caption)p.caption.textContent=entry.name;
   }
  }).catch(()=>{});
 }
}
function highlight(p,kind,now){
  if(kind==='form'||kind==='breakAway')burst('wave',p,now);
  if(kind==='pushBlock')burst('guard',p,now);
  if(kind==='clash'||kind==='dualSuper'){
   const enemy=players.find(f=>f.side!==p.side);
   if(enemy)burst('wave',{x:(p.x+enemy.x)/2,y:(p.y+enemy.y)/2,accent:'#c8f5ff'},now);
  }
  if(['super','dualSuper','ko','form'].includes(kind))focusUntil=now+(kind==='ko'?950:470);
}
function event(kind,side,value){
 if(!hud||hud.hidden)return false;
 if(kind==='ko')side=players.find(p=>p.lastLife>0)?.side??side;
 const p=players.find(p=>p.side===side)||players[0];
 if(!p||!match.effects)return true;
 const now=performance.now();
 fighterEvent(p,kind,value,now);
 if(!Object.hasOwn(calls,kind)||kind==='phase'&&value!==3)return true;
 if(!['ko','clash','dualSuper'].includes(kind)&&now<noticeUntil)return true;
 showCall(p,kind,value,now);
 if(detailLevel()){
  highlight(p,kind,now);
  cinema.event(match.stagecraft,p,kind,now);
 }
 return true;
}

function fighterFX(ctx,p,time,detail){
 const {x,y,height,accent}=p;
 if(p.aura>time){
  const r=height*.76;
  const glow=ctx.createRadialGradient(x,y,0,x,y,r);
  glow.addColorStop(0,accent+'00');glow.addColorStop(.63,accent+'70');glow.addColorStop(1,accent+'00');
  ctx.fillStyle=glow;ctx.fillRect(x-r,y-r,2*r,2*r);
  ctx.fillStyle='#e0ffff';
  for(let i=0;i<detail*7;i++){
   const t=time*.002+i*5.31;
   ctx.fillRect(x+Math.sin(t)*r*.75,p.foot-(t%1)*height*1.2,2,10);
  }
 }
 if(p.trail>time){
  ctx.globalAlpha=clamp((p.trail-time)/200);
  ctx.fillStyle=accent;
  for(let i=0;i<5;i++)ctx.fillRect(x,y+(i-2)*height*.09,(p.dx||90)*(1+i%3*.3),3);
  ctx.globalAlpha=1;
 }
}
function drawCracks(ctx,t,count){
 ctx.save();
 ctx.scale(1,.29);
 ctx.strokeStyle='#31263c';
 ctx.lineWidth=3;
 for(let i=0;i<count;i++){
  ctx.rotate(2.4);
  const len=55+i%4*14;
  ctx.beginPath();ctx.moveTo(0,0);ctx.lineTo(len*.45,-6);ctx.lineTo(len*.55,4);ctx.lineTo(len,0);ctx.stroke();
 }
 ctx.restore();
 ctx.fillStyle='#49384a';ctx.globalAlpha=clamp(1-3*t);
 for(let i=-5;i<6;i++)ctx.fillRect(i*t*75,-Math.sin(t*9)*(42+(i*i)%7*9),7,6);
}
function drawSparks(ctx,t,count,size){
 const radius=size*Math.sqrt(t);
 for(let i=0;i<count;i++){
  ctx.rotate(2.4);
  ctx.fillStyle=i%2?'#fff9cd':'#ffab35';
  ctx.beginPath();ctx.moveTo(radius*.28,-6*(1-t));ctx.lineTo(radius*(1+i%4*.28),0);
  ctx.lineTo(radius*.28,6*(1-t));ctx.fill();
 }
}
const durations={slam:1200,wave:530};
const radii={heavy:120,wave:260};
function impact(ctx,b,time,detail){
 const t=(time-b.at)/(durations[b.kind]??260);
 if(t>=1)return false;
 ctx.save();ctx.translate(b.x,b.y);ctx.globalAlpha=1-t;
 const size=radii[b.kind]??68,guard=b.kind==='guard';
 if(guard||b.kind==='wave'){
  ctx.strokeStyle=guard?'#97faff':b.color;ctx.lineWidth=(1-t)*8;
  ctx.beginPath();ctx.ellipse(0,0,size*(t+.22)*(guard?.5:1),size*(t+.42),0,0,Math.PI*2);ctx.stroke();
 }else if(b.kind==='slam'){
  drawCracks(ctx,t,8*detail);
 }else{
  drawSparks(ctx,t,8*detail,size);
 }
 ctx.restore();return true;
}
// Extend atmospheric animation into the painted phone sky. Keep world
// coordinates and the replay crop fixed around the middle 16:9 viewport.
function frameEffects(ctx,detail){
 const tall=detail&&canvas.classList.contains('portrait-battle');
 const ratio=tall?Math.min(3,Math.ceil(innerHeight/innerWidth*8)/8):9/16;
 const height=Math.round(fx.width*ratio);
 const padding=(ratio*1280-720)/2;
 if(fx.height!==height){
  fx.height=height;
  fx.style.height=tall?ratio*100+'vw':'';
  fx.style.top=tall?'calc(50% - '+ratio*50+'vw)':'';
  fx.style.bottom=tall?'auto':'';
  const scale=fx.width/1280;
  ctx.setTransform(scale,0,0,scale,0,padding*scale);
 }
 match.stagecraft.padding=padding;
 ctx.clearRect(0,-padding,1280,720+padding*2);
}
function paint(now,detail){
 const ctx=match.ctx;
 if(!ctx)return;
 if(now-painted<(detail===2?14:30)&&detail===match.lastDetail)return;
 if(!detail&&match.lastDetail===0)return;
 match.lastDetail=detail;painted=now;
 frameEffects(ctx,detail);
 cinema.paint(ctx,match.stagecraft,now,detail);
 let transform='';
 if(detail){
  const focus=Math.max(clamp((focusUntil-now)/350),match.stagecraft.heat*.35);
  if(focus){
   const xs=players.map(p=>p.x);
   const left=Math.min(...xs),right=Math.max(...xs);
   const amount=focus*clamp((1120-right+left)/700)*.036*detail;
   const pivot=clamp((left+right)/25.6,25,75)+'% ';
   fx.style.transformOrigin=pivot+(match.stagecraft.padding?'calc(50% + 2.8125vw)':'55%');
   canvas.style.transformOrigin=pivot+(canvas.classList.contains('portrait-battle')?'calc(50% + 2.8125vw)':'55%');
   transform='scale('+(1+amount)+')';
   const shade=ctx.createRadialGradient(640,375,150,640,375,700);
   shade.addColorStop(0,'#0b184000');shade.addColorStop(1,'rgba(5,14,47,'+focus*.66+')');
   ctx.fillStyle=shade;ctx.fillRect(0,0,1280,720);
  }
  if(shakeUntil>now)transform+=' translateX('+Math.sin(now*.15)*detail+'px)';
  for(const p of players)fighterFX(ctx,p,now,detail);
  bursts=bursts.filter(b=>impact(ctx,b,now,detail));
 }else bursts=[];
 if(transform!==canvas.style.transform)canvas.style.transform=fx.style.transform=transform;
}
window.BOPArenaFrame=(buffer,names,arena,...view)=>{
 try{
  if(!match||!buffer){hide();return false;}
  if(!hud&&!mount())return false;
  if(words?.buffer!==buffer.buffer)words=new Int32Array(buffer.buffer);
  if(lastNames!==names||round!==words[0])lineup(names,words);
  if(hud.hidden){
   hud.hidden=fx.hidden=false;match.lastDetail=null;
   document.body.classList.add('live-match');
   match.stagecraft.layer.hidden=false;
  }
  setText(stage,arena);
  const now=performance.now(),detail=detailLevel();
  // Hold the compact layout through brief gaps between transformation frames.
  if(view[4])match.compactUntil=now+600;
  hud.classList.toggle('tall-sprite',now<match.compactUntil);
  setText(clock,words[2]<0?'∞':String(words[2]));
  clock.classList.toggle('urgent',words[2]>=0&&words[2]<=10);
  for(const p of players)update(p,words,now,detail);
  const sample=cinema.update(match.stagecraft,players,words,arena,view,now,detail,light);
  paint(now,detail);
  return 1+detail+(sample?4:0)+(art===0?8:0);
 }catch(error){
  end();console.warn('Using native fight display',error);return false;
 }
};

function celebrate(...args){
 window.BOPPodium?.(...args,quality>0&&!motion.matches);
}
window.BOPLive={begin,end,event,settings,thumbnail,filterArenas,illustrate,celebrate,warmMotion,prepareMotion,get enhanced(){return art===1;}};
})();
