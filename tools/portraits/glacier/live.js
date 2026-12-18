// Browser presentation only. The native fighter, clock and match outcome stay authoritative.
(() => {
'use strict';
const scenes=['High Seas','Leaf Valley','Blossom Gate','Red Canyon','Neon Skyline','Broken City'];
const motion=matchMedia('(prefers-reduced-motion: reduce)');
const modes=['Performance','Balanced','Cinematic'];
const lights=['Original','Sunset','Moonlight'];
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
 group('Arena lighting','light',lights,light,i=>light=i);
}
function thumbnail(button,label){
 const thumb=el('span','stage-thumb');
 thumb.ariaHidden='true';
 const i=scenes.indexOf(label);
 if(i>=0)thumb.style.backgroundPosition=(i%2*100)+'% '+Math.floor(i/2)*50+'%';
 else if(/training|stage0/i.test(label))thumb.classList.add('dojo');
 else if(/takezo/i.test(label))thumb.classList.add('moon');
 else thumb.classList.add('shuffle');
 button.prepend(thumb);
}

let match,hud,canvas,fx,clock,stage,players=[],lastNames,round,scene,painted,words;
let bursts=[],focusUntil=0,shakeUntil=0,noticeUntil=0;
function begin(options){
 end();
 match={...options,byKey:new Map(options.fighters.map(f=>[f.key,f]))};
}
function hide(){
 if(!hud||hud.hidden)return;
 hud.hidden=fx.hidden=true;
 document.body.classList.remove('live-match');
 canvas.style.removeProperty('transform');
 canvas.style.removeProperty('transform-origin');
 lastNames=null;
 bursts=[];
 focusUntil=shakeUntil=noticeUntil=0;
}
function end(){
 hide();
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
 document.body.append(hud,fx);
 if(getComputedStyle(hud).getPropertyValue('--live-ready')!=='1'){
  hud.remove();fx.remove();hud=null;return false;
 }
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
  players.push({at,key,side,accent,card,score,hp,damage,meter,power,count,hits,call,
   contact:data[at+10],lastLife:data[at+2],air:data[at+11],callUntil:0,aura:0,trail:0});
 }
 round=data[0];lastNames=names;
}
function setText(node,text){
 if(node.textContent!==text)node.textContent=text;
}
function burst(kind,p,now){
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
 if(detail&&p.air< -3&&d[a+11]>=0&&now<p.hitUntil)burst('slam',p,now);
 p.contact=serial;p.lastLife=life;p.air=d[a+11];
}
function detailLevel(){
 if(!match.effects||motion.matches||window.BOP33SafeMode||document.hidden)return 0;
 const fps=Number(window.__ikemenFPS);
 return fps>0&&fps<24?0:quality;
}
const calls={form:'Awakening',super:'Ultimate',dualSuper:'Dual ultimate',counter:'Counter',clash:'Power clash',phase:'Limit break',ko:'Knockout'};
function fighterEvent(p,kind,value,now){
 if(kind==='persistentForm'){
  p.card.classList.toggle('awakened',value>0);
  if(value>0)p.aura=now+950;
  return;
 }
 if(kind==='mobility'){p.trail=now+200;p.dx=p.side?100:-100;}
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
   if(entry?.name&&p.callUntil===until)p.call.textContent=entry.name;
  }).catch(()=>{});
 }
}
function highlight(p,kind,now){
  if(kind==='form')burst('wave',p,now);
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
 if(kind!=='ko'&&now<noticeUntil)return true;
 showCall(p,kind,value,now);
 if(detailLevel())highlight(p,kind,now);
 return true;
}

// All effects are drawn in a 1280 x 720 space over the native viewport. No
// texture readback, retained sprite copies or separate simulation loop.
function atmosphere(ctx,now,detail){
 const tint=['','#fc672f24','#18276847'][light];
 if(tint){ctx.fillStyle=tint;ctx.fillRect(0,0,1280,720);}
 if(!detail||scene<0)return;
 const drift=[-1,1,1,-1,-1,-1][scene];
 ctx.fillStyle=['#bbf8ff','#ecff78','#ffbfd6','#ffe18a','#ffc3ff','#ff9847'][scene];
 for(let i=0;i<detail*13;i++){
  const t=now*.001+i*137;
  const x=(i*293+t*48+Math.cos(t)*24)%1290;
  const y=(t*(24+i%7)+i*113)%700;
  ctx.globalAlpha=.35+(i%5)*.13;
  ctx.beginPath();
  ctx.ellipse(x,drift>0?y:700-y,scene===2?8:4,1.8,Math.sin(t*4),0,Math.PI*2);
  ctx.fill();
 }
 ctx.globalAlpha=1;
 if(scene===4&&detail===2){
  const phase=now%9400;
  if(phase<480){
   ctx.save();
   ctx.globalAlpha=.62*Math.sin(phase*Math.PI/480);
   ctx.strokeStyle='#fce4ff';ctx.shadowColor='#8275ff';ctx.shadowBlur=12;ctx.lineWidth=3;
   ctx.beginPath();ctx.moveTo(405,0);ctx.lineTo(295,74);ctx.lineTo(341,69);
   ctx.lineTo(220,150);ctx.lineTo(258,142);ctx.lineTo(157,218);ctx.stroke();
   ctx.restore();
  }
  const glow=.12*(1+Math.sin(now*.002));
  const cloud=ctx.createLinearGradient(0,0,0,300);
  cloud.addColorStop(0,'rgba(191,164,255,'+glow+')');
  cloud.addColorStop(1,'rgba(160,130,255,0)');
  ctx.fillStyle=cloud;
  ctx.fillRect(0,0,1280,300);
 }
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
function paint(now,detail){
 const ctx=match.ctx;
 if(!ctx)return;
 if(now-painted<(detail===2?14:30)&&detail===match.lastDetail)return;
 if(!detail&&match.lastDetail===0)return;
 match.lastDetail=detail;painted=now;
 ctx.clearRect(0,0,1280,720);
 atmosphere(ctx,now,detail);
 let transform='';
 if(detail){
  const focus=clamp((focusUntil-now)/350);
  if(focus){
   const xs=players.map(p=>p.x);
   const left=Math.min(...xs),right=Math.max(...xs);
   const amount=focus*clamp((1120-right+left)/700)*.036*detail;
   canvas.style.transformOrigin=fx.style.transformOrigin=clamp((left+right)/25.6,25,75)+'% 55%';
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
window.BOPArenaFrame=(buffer,names,arena)=>{
 try{
  if(!match||!buffer){hide();return false;}
  if(!hud&&!mount())return false;
  if(words?.buffer!==buffer.buffer)words=new Int32Array(buffer.buffer);
  if(lastNames!==names||round!==words[0])lineup(names,words);
  if(hud.hidden){
   hud.hidden=fx.hidden=false;match.lastDetail=null;
   document.body.classList.add('live-match');
   scene=scenes.indexOf(arena);
   stage.textContent=arena;
  }
  const now=performance.now(),detail=detailLevel();
  setText(clock,words[2]<0?'∞':String(words[2]));
  clock.classList.toggle('urgent',words[2]>=0&&words[2]<=10);
  for(const p of players)update(p,words,now,detail);
  paint(now,detail);
  return 1+detail;
 }catch(error){
  end();console.warn('Using native fight display',error);return false;
 }
};

function celebrate(card,name,key,competition,path){
 const poster=el('canvas','victory-print');
 poster.width=1080;poster.height=720;
 const ctx=poster.getContext('2d');
 if(!ctx)return;
 const load=async src=>{
  const img=new Image();img.src='bop-ui/'+src+'.webp';
  try{await img.decode();return img;}catch{return null;}
 };
 const save=el('button','victory-save','Save victory poster');
 save.disabled=true;save.type='button';
 const panel=el('div','victory');
 card.after(panel);
 if(path.length)panel.append(el('div','victory-path','Defeated  ·  '+path.join('  ›  ')));
 panel.append(save);
 save.onclick=()=>poster.toBlob(blob=>{
  if(!blob)return;
  const link=el('a','');
  link.href=URL.createObjectURL(blob);link.download='Battle-of-Power-champion.png';
  link.click();setTimeout(()=>URL.revokeObjectURL(link.href),30000);
 });
 Promise.all([load('glacier/cup'),key&&/^[a-z0-9_-]+$/.test(key)?load(key):null,document.fonts.ready])
 .then(([cup,portrait])=>{
  if(!card.isConnected||!cup){save.remove();return;}
  ctx.fillStyle='#061931';ctx.fillRect(0,0,1080,720);
  ctx.drawImage(cup,1080-1590,0,1590,530);
  if(portrait){
   ctx.save();ctx.beginPath();ctx.moveTo(0,0);ctx.lineTo(615,0);ctx.lineTo(456,570);ctx.lineTo(0,570);ctx.clip();
   ctx.drawImage(portrait,0,0,615,615);ctx.strokeStyle='#ffdd89';ctx.lineWidth=16;ctx.stroke();ctx.restore();
  }
  const shade=ctx.createLinearGradient(0,230,0,535);
  shade.addColorStop(0,'#06193100');shade.addColorStop(1,'#061931');
  ctx.fillStyle=shade;ctx.fillRect(0,230,1080,490);
  ctx.textAlign='center';
  function label(text,y,font,color){
   ctx.fillStyle=color;ctx.font=font;ctx.fillText(text.toUpperCase(),540,y,994);
  }
  label(competition,425,'bold 32px sans-serif','#d1ebff');
  label('★  CHAMPION  ★',524,'105px BopDisplay, sans-serif','#ffde83');
  label(name,612,'82px BopDisplay, sans-serif','#ffffff');
  label(path.length?path.join('   ›   '):'BATTLE OF POWER',682,'bold 31px sans-serif','#9edcff');
  card.classList.add('victory-card');
  poster.setAttribute('aria-label',name+' · '+competition+' champion');
  card.replaceChildren(poster);save.disabled=false;
  if(!motion.matches&&quality){
   for(let i=0;i<34;i++){
    const chip=el('i','victory-chip');
    chip.style.left=i*29%100+'%';
    chip.style.animationDelay=(i%13)*.1+'s';
    card.append(chip);
   }
  }
 }).catch(error=>{
  save.remove();
  console.warn('Victory poster unavailable',error);
 });
}
window.BOPLive={begin,end,event,settings,thumbnail,celebrate};
})();
