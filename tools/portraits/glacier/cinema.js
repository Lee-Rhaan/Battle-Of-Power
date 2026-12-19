// Presentation is driven by native frames. No timers advance combat or pick winners.
(()=>{
'use strict';
const themes=[
 ['High Seas','One Piece','surf','#90faff'],['Leaf Valley','Naruto','leaves','#c7ff65'],
 ['Blossom Gate','Spirit realm','petals','#ffbada'],['Red Canyon','Badlands','dust','#ffc079'],
 ['Neon Skyline','Tokyo','storm','#f697ff'],['Broken City','Ruins','ash','#ff9851'],
 ['Jade Orbit','Dragon Ball','orbs','#74ffe6'],['Last Core','Dragon Ball','lava','#ff963e'],
 ['Thunder Falls','Naruto','falls','#a2f5ff'],['Ashen District','Naruto','ash','#ffb249'],
 ['Imperial Harbor','One Piece','surf','#d5fdff'],['Cloud Kingdom','One Piece','light','#ffe6ac'],
 ['Spirit Citadel','Bleach','orbs','#75ecff'],['Silver Expanse','Bleach','dust','#e8e8ff'],
 ['Midnight Crossing','Jujutsu Kaisen','rain','#e765ff'],['Infinity Hall','Demon Slayer','lanterns','#ffa842'],
 ['Shadow Dominion','Solo Leveling','shadow','#bb73ff'],['Starfall','Marvel','stars','#ffb47a'],
 ['Stormspire','DC','storm','#8cd3ff'],['Underground Pit','Baki','pit','#ffdb9a'],
 ['Crown Coliseum','Championship','stadium','#ffdf86'],
 ['Aurora Keep','Frostlands','snow','#89ffea'],['Temple of Dawn','Lost empire','leaves','#ffec83'],
 ['Sky Circuit','Stratosphere','speed','#80faff'],['Sunken Court','Deep ocean','bubbles','#96faff'],
 ['Ember Shrine','Caldera','lava','#ff9237'],['Astral Archive','Observatory','stars','#ffde93'],
 ["Kame Island","Dragon Ball","surf","#90faff"],
 ["Kami's Lookout","Dragon Ball","light","#ffe6ac"],
 ["Namek Rupture","Dragon Ball","lava","#ff9241"],
 ["Capsule City","Dragon Ball","speed","#80faff"],
 ["Hokage Monument","Naruto","leaves","#c7ff65"],
 ["Valley of the End","Naruto","falls","#a2f5ff"],
 ["Hidden Sand","Naruto","dust","#ffc079"],
 ["Hidden Rain","Naruto","rain","#98acff"],
 ["Marineford","One Piece","surf","#90faff"],
 ["Sabaody Grove","One Piece","bubbles","#74ffe6"],
 ["Wano Flower Capital","One Piece","lanterns","#ffa842"],
 ["Water Seven","One Piece","surf","#90faff"],
 ["Las Noches","Bleach","shadow","#bb73ff"],
 ["Seireitei Heights","Bleach","orbs","#75ecff"],
 ["Mount Fujikasane","Demon Slayer","petals","#ffbada"],
 ["Swordsmith Village","Demon Slayer","snow","#bfeaff"],
 ["Shibuya Eclipse","Jujutsu Kaisen","storm","#ed9bff"],
 ["UA High","My Hero Academia","leaves","#c7ff65"],
 ["City A Invasion","One Punch Man","ash","#ff9851"],
 ["Shinshinkai Dojo","Baki","leaves","#c7ff65"],
 ["Wall Maria","Attack on Titan","ash","#ff9851"],
 ["World Tree","Sword Art Online","orbs","#75ecff"],
 ["Central Command","Fullmetal Alchemist","storm","#ed9bff"],
 ["Magnolia Guild","Fairy Tail","light","#ffe6ac"],
 ["Hage Village","Black Clover","leaves","#c7ff65"],
 ["Heavens Arena","Hunter x Hunter","speed","#80faff"],
 ["Twelve Houses","Saint Seiya","stars","#ffde93"],
 ["Morioh Coast","JoJo's Bizarre Adventure","surf","#90faff"],
 ["World Martial Arts Ring","Dragon Ball","light","#ffe6ac"],
 ["Hyperbolic Time Chamber","Dragon Ball","orbs","#75ecff"],
 ["World of Void","Dragon Ball","stars","#ffde93"],
 ["Sacred World of the Kai","Dragon Ball","petals","#ffbada"],
 ["King Kai's Planet","Dragon Ball","light","#ffe6ac"],
 ["Cell Games","Dragon Ball","dust","#ffc079"],
 ["Ichiraku After Hours","Naruto","lanterns","#ffa842"],
 ["Forest of Death","Naruto","shadow","#bb73ff"],
 ["Great Naruto Bridge","Naruto","surf","#90faff"],
 ["Uchiha Hideout","Naruto","ash","#ff9851"],
 ["Hidden Cloud","Naruto","light","#ffe6ac"],
 ["Training Ground Three","Naruto","falls","#a2f5ff"],
 ["Enies Lobby","One Piece","falls","#a2f5ff"],
 ["Impel Down","One Piece","storm","#ed9bff"],
 ["Whole Cake Island","One Piece","petals","#ffbada"],
 ["Zou","One Piece","leaves","#c7ff65"],
 ["Alubarna","One Piece","dust","#ffc079"],
 ["Fish-Man Island","One Piece","bubbles","#74ffe6"],
 ["Urahara Shop","Bleach","leaves","#c7ff65"],
 ["Sokyoku Hill","Bleach","dust","#ffc079"],
 ["Silbern","Bleach","snow","#bfeaff"],
 ["Karakura High","Bleach","orbs","#75ecff"],
 ["Inner World","Bleach","rain","#98acff"],
 ["Hueco Mundo Gate","Bleach","shadow","#bb73ff"],
 ["Forest of Menos","Bleach","orbs","#75ecff"],
 ["Royal Palace","Bleach","lanterns","#ffa842"],
 ["Butterfly Mansion","Demon Slayer","petals","#ffbada"],
 ["Mugen Train","Demon Slayer","ash","#ff9851"],
 ["Mount Natagumo","Demon Slayer","shadow","#bb73ff"],
 ["Yoshiwara","Demon Slayer","lanterns","#ffa842"],
 ["Mount Sagiri","Demon Slayer","falls","#a2f5ff"],
 ["Ubuyashiki Ruins","Demon Slayer","lava","#ff9241"],
 ["Tsuzumi Garden","Demon Slayer","leaves","#c7ff65"],
 ["Haganezuka Dojo","Demon Slayer","light","#ffe6ac"],
 ["Tokyo Jujutsu High","Jujutsu Kaisen","leaves","#c7ff65"],
 ["Sugisawa High","Jujutsu Kaisen","shadow","#bb73ff"],
 ["Shibuya Underground","Jujutsu Kaisen","speed","#80faff"],
 ["Malevolent Shrine","Jujutsu Kaisen","lava","#ff9241"],
 ["Horizon of the Captivating Skandha","Jujutsu Kaisen","surf","#90faff"],
 ["Goodwill Ballpark","Jujutsu Kaisen","light","#ffe6ac"],
 ["Kyoto Jujutsu High","Jujutsu Kaisen","leaves","#c7ff65"],
 ["Shinjuku Skyline","Jujutsu Kaisen","storm","#ed9bff"],
 ["Eishu Detention Center","Jujutsu Kaisen","shadow","#bb73ff"],
 ["Sendai Colony","Jujutsu Kaisen","snow","#bfeaff"]
];
const lightNames=['Original','Morning','Sunset','Moonlight','Rain','Storm','Devastated'];
const tints=['','#fff3b31c','#fc672f29','#18276856','#07264142','#15143555','#96391538'];
const styles={
 'One Piece':['#fc4051','bolt'],'Naruto':['#68faff','spiral'],'Bleach':['#98ecff','spirit'],
 'Dragon Ball':['#ffe44a','bolt'],'Jujutsu Kaisen':['#b795ff','shadow'],'Demon Slayer':['#51efff','wave'],
 'Solo Leveling':['#a775ff','shadow'],'Baki':['#ffdfa7','dust'],'DC':['#74bdff','bolt'],
 'Marvel':['#ff6655','flare'],'One Punch Man':['#ffd360','wave'],'Ben 10':['#9bff36','flare'],
 'Sonic':['#58baff','spiral'],'Fullmetal Alchemist':['#7df4ff','bolt'],'Street Fighter':['#ff8a3e','flare'],
 'Crossover':['#73ffe5','spiral'],'God of War':['#ff4e35','flare'],
 'Journey to the West':['#ffdc75','wave'],'King of Fighters':['#707aff','flare']
};
const rivals=[['luffy','kaido'],['naruto','sasuke'],['goku','vegeta'],['gojo','sukuna'],['ichigo','aizen'],['zoro','mihawk'],['batman','superman'],['kakashi','obito'],['itachi','sasuke']];
const tau=Math.PI*2;
const clamp=x=>Math.min(1,Math.max(0,x));
const node=(tag,cls,text)=>{
 const e=document.createElement(tag);e.className=cls;
 if(text)e.textContent=text;
 return e;
};
// The gallery is part of the shell. Full-resolution materials are read
// only from verified local storage and released when the match ends.
function arenaKey(label){
 const i=themes.findIndex(row=>row[0]===label);
 if(i>=0)return 'bop-'+(i+1);
 if(/training|stage0/i.test(label))return 'stage0-720';
 return '';
}
const portrait=matchMedia('(orientation:portrait) and (pointer:coarse)');
// Foot line of each painted walkway, measured from the top of the full image.
// The reference is stable even when the phone crops different amounts of sky.
const walkways=[
 .610,.575,.605,.581,.611,.586,.592,.562,.580,
 .604,.587,.612,.577,.614,.549,.585,.588,.618,
 .625,.592,.581,.553,.553,.596,.584,.586,.594,
 .548,.558,.558,.554,.568,.580,.559,.555,.569,
 .555,.550,.560,.568,.566,.558,.575,.550,.552,
 .574,.555,.586,.565,.596,.556,.580,.576,.560,
 .551,.578,.543,.547,.562,.562,.545,.568,.540,
 .609,.559,.586,.554,.552,.550,.557,.564,.580,
 .561,.565,.586,.576,.578,.556,.588,.562,.582,
 .567,.587,.551,.548,.569,.572,.544,.581,.579,
 .596,.578,.575,.564,.553,.590,.540,.555,.552
];
function clearScenery(s){
 s.backdrop.remove();
 s.projection=null;
 if(s.url)URL.revokeObjectURL(s.url);
 s.url=null;
}
async function loadScenery(s,arena){
 clearScenery(s);
 const layer=s.backdrop=node('div','live-scenery');
 const [,,weather,color]=themes[s.scene]||['','','grid','#6cb9ff'];
 layer.setAttribute('aria-hidden','true');
 layer.style.setProperty('--glow',color);
 layer.dataset.weather=weather;
 s.origin=s.brightness=s.motion=s.lighting=s.lastHeat=undefined;
 s.game.before(layer);
 const key=arenaKey(arena);
 if(!key||weather==='grid'||!window.BOPAssets?.arenaArt)return;
 const art=await window.BOPAssets.arenaArt(key);
 if(!art||s.backdrop!==layer||!layer.isConnected)return;
 const image=node('img','arena-world');
 image.alt='';
 image.src=s.url=URL.createObjectURL(art);
 await image.decode();
 if(s.backdrop!==layer||!layer.isConnected)return;
 layer.append(image);
 s.projection=[image,0,0,0,0];
}
// Both renderers use these same destination bounds in native 1280x720
// coordinates. The full image extends beyond the native crop on both sides.
// Native ground motion includes vertical follow, shake and zoom.
window.BOPPortraitFrame=(arena,pan,ground,_zoom,shake,brightness)=>{
 const s=active;
 if(!portrait.matches||!s?.projection||s.arena!==arena)return null;
 const frame=s.projection,image=frame[0];
 const ratio=image.naturalHeight/image.naturalWidth,foot=walkways[s.scene];
 frame[5]=innerHeight/innerWidth;
 const half=640*frame[5];
 // Frame the painting once around the foot line. The stage camera already
 // moves the actors. Following its zoom again cropped the landmarks at FIGHT.
 const above=(half+Math.max(ground,675)-360)/foot;
 const below=(half-Math.min(ground,595)+360)/(1-foot);
 const width=Math.max(1344,Math.max(above,below)/ratio+4);
 const height=width*ratio;
 const travel=(width-1280)/2;
 // Leave room for horizontal shake even at either end of the stage.
 const shift=Math.max(16-travel,Math.min(travel-16,pan*.12));
 const left=-travel+Math.max(-travel,Math.min(travel,shift-shake));
 const top=ground-height*foot;
 // Keep both renderers on the last shared bounds for subpixel rounding noise.
 const delta=Math.max(Math.abs(frame[1]-left),Math.abs(frame[2]-top),Math.abs(frame[3]-width));
 if(delta>.001){
  frame[1]=left;frame[2]=top;frame[3]=width;frame[4]=height;
  image.style.transform='translate3d('+left/12.8+'vw,'+(top-360)/12.8+'vw,0) scale('+width/1280+')';
 }
 if(s.brightness!==brightness){
  image.style.filter=brightness===1?'':'brightness('+brightness+')';
  s.brightness=brightness;
 }
 // Match focus and cinematic screen shake around the exact same pivot.
 const style=s.backdrop.style,game=s.game.style;
 if(style.transform!==game.transform)style.transform=game.transform;
 const origin=(game.transformOrigin.split(' ')[0]||'50%')+' calc(50% + 2.8125vw)';
 if(s.origin!==origin){
  s.origin=origin;
  style.transformOrigin=origin;
 }
 return frame;
};
function scenery(s,arena){
 const changed=s.arena!==arena;
 if(changed){
  s.arena=arena;s.scene=themes.findIndex(row=>row[0]===arena);
  s.life=populate(s.scene);
  s.scars=[];
 }
 if(!portrait.matches){
  if(s.backdrop.isConnected)clearScenery(s);
  return;
 }
 if(changed||!s.backdrop.isConnected){
  loadScenery(s,arena).catch(error=>console.warn('Arena portrait',error));
 }
 const layer=s.backdrop;
 if(s.lighting!==s.light){
  s.lighting=s.light;
  layer.style.setProperty('--wash',tints[s.light]||'transparent');
 }
 if(s.motion!==s.detail){
  s.motion=s.detail;
  layer.classList.toggle('moving',s.detail>0);
 }
 const level=Math.round(s.heat*20)/20;
 if(s.lastHeat!==level){
  s.lastHeat=level;
  layer.style.setProperty('--heat',level);
 }
}
function gallery(thumb,i){
 const [,world,weather,color]=themes[i];
 // Original sheet has nine rows. Each expansion fits its own offline transfer.
 const sheet=i<27?0:1+Math.floor((i-27)/24);
 const tile=sheet?(i-27)%24:i;
 thumb.dataset.sheet=sheet;
 thumb.style.backgroundPosition=(tile%3*50)+'% '+Math.floor(tile/3)*100/(sheet?7:8)+'%';
 thumb.style.setProperty('--sky',color);
 thumb.dataset.weather=weather;
 thumb.append(node('span','venue-tag',world));
}
function isRival(players){
 const keys=players.map(p=>p.key);
 return rivals.some(pair=>pair.every(prefix=>keys.some(key=>key.startsWith(prefix))));
}
function signature(p){
 return styles[p.universe]||[p.accent,'spirit'];
}
function glow(ctx,x,y,r,color,strength){
 const g=ctx.createRadialGradient(x,y,0,x,y,r);
 g.addColorStop(0,color);g.addColorStop(1,color+'00');
 ctx.save();ctx.globalAlpha=strength;ctx.fillStyle=g;
 ctx.fillRect(x-r,y-r,r*2,r*2);ctx.restore();
}
function line(ctx,x,y,toX,toY){
 ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(toX,toY);ctx.stroke();
}
function arc(ctx,x,y,r,phase){
 ctx.beginPath();ctx.moveTo(x,y);
 for(let i=1;i<=7;i++){
  const k=r*i/7, offset=Math.cos(i*13.82+phase*3)*r*.12;
  ctx.lineTo(x+k*Math.cos(phase)+offset,y+k*Math.sin(phase)-offset);
 }
 ctx.stroke();
}
function particles(ctx,kind,color,now,detail,padding){
 const rain=kind==='storm'||kind==='rain',down=rain||['leaves','petals','falls','light','stars','snow'].includes(kind);
 const span=724+padding*2;
 const count=(rain?62:18)*detail*(1+padding/900);
 ctx.save();ctx.fillStyle=ctx.strokeStyle=color;
 for(let i=0;i<count;i++){
  const t=now*.001*(1+i%4*.09)+i*1.72;
  const velocity=rain?580:35;
  const x=(i*293+t*36+Math.cos(t)*24+1280)%1290;
  const dy=(t*velocity+i*91)%span,y=(down?dy:span-dy)-padding;
  ctx.globalAlpha=.28+(i%4)*.14;
  if(rain){line(ctx,x,y,x-5,y+19);continue;}
  if(kind==='bubbles'){
   ctx.beginPath();ctx.arc(x,y,2+i%5,0,tau);ctx.stroke();continue;
  }
  if(kind==='speed'){
   const tail=(i*151+now*.44)%1460-150;
   line(ctx,tail,y,tail+92,y-8);continue;
  }
  const r=kind==='petals'||kind==='leaves'?6:2.6;
  ctx.beginPath();ctx.ellipse(x,y,r,1.6,Math.sin(t*4),0,tau);ctx.fill();
 }
 ctx.restore();
}
function firework(ctx,t,x,y,color){
 const progress=t%1;
 ctx.save();ctx.strokeStyle=color;ctx.lineWidth=2;ctx.globalAlpha=1-progress;
 for(let i=0;i<28;i++){
  const angle=i*tau/28,r=Math.sqrt(progress)*(80+i%3*18);
  const dx=r*Math.cos(angle),dy=r*Math.sin(angle);
  line(ctx,x+dx*.83,y+dy*.83+progress*36,x+dx,y+dy+progress*36);
 }
 ctx.restore();
}
function venueMotion(ctx,kind,color,t,ground,detail){
 if(kind==='stadium'){
  firework(ctx,t/3,226,157,color);firework(ctx,t/4+.5,995,138,'#c9edff');
 }
 if(kind==='pit'||kind==='stadium'||kind==='light'){
  for(const x of [270,1040]){
   ctx.fillStyle='#fff9ca12';ctx.beginPath();ctx.moveTo(x,0);
   ctx.lineTo(x+Math.sin(t)*150-140,ground);ctx.lineTo(x+Math.sin(t)*150+140,ground);ctx.fill();
  }
 }
 if(kind==='surf'||kind==='falls'){
  ctx.save();ctx.strokeStyle='#d7ffff8c';ctx.lineWidth=2;
  for(let i=0;i<35*detail;i++){
   const x=i*147%1280,y=ground-116-35*Math.sin(i+t*1.5);
   line(ctx,x,y,x+5+Math.sin(t*3+i)*5,y-3);
  }
  ctx.restore();
 }
 if(kind==='storm'&&detail===2&&t%9<.6){
  ctx.save();ctx.globalAlpha=Math.sin(t%9*Math.PI/.6)*.6;ctx.lineWidth=3;
  ctx.strokeStyle='#e5f7ff';arc(ctx,915,0,300,2.1);ctx.restore();
 }
 if(['lava','stars','shadow','lanterns'].includes(kind)){
  for(let i=0;i<6;i++)glow(ctx,100+i*223,220+Math.cos(t+i)*140,100,color,.18);
 }
}
// Props use the native camera's world units, so a broken lantern stays
// broken when the camera leaves it behind and returns later in the match.
const habitats={
 surf:'gulls',falls:'gulls',rain:'traffic',storm:'traffic',speed:'traffic',
 lava:'embers',ash:'embers',bubbles:'shoal',stars:'comets',shadow:'wisps',
 orbs:'wisps',lanterns:'festival',stadium:'festival',pit:'embers'
};
// A second plane below the painted walkway. Keep its motion tied to the
// visible portrait extent so the controls never mark the end of the world.
const underpasses={
 reef:[1,11,25,28,37,39,47,55,62,64,67,69,73,82,94],
 mist:[2,4,9,22,29,33,36,42,43,51,52,59,61,66,68,71,86],
 transit:[5,15,19,24,31,35,44,50,53,77,78,92,97,99],
 cinders:[6,8,10,20,26,30,46,48,65,83,87,89,93],
 astral:[7,12,13,14,17,18,27,40,49,54,57,58,60,63,74,76,79,80,84,91,98],
 festival:[16,21,34,38,56,70,72,81,85,88,95],
 canopy:[3,23,32,41,45,75,90,96]
};
function underpass(scene){
 return Object.keys(underpasses).find(key=>underpasses[key].includes(scene+1));
}
function school(ctx,t,flight,dir){
 for(let i=0;i<12;i++){
  const lane=i%3,beat=t*(6+lane)+i;
  const x=(t*(61+lane*12)+i*97+flight*125)%1590-155;
  const y=434+lane*114+58*Math.sin(i*3.7+t)+flight*36*Math.cos(i);
  const size=1+lane*.53;
  ctx.save();ctx.translate(dir<0?1280-x:x,y);
  ctx.scale(dir*size,size);ctx.rotate(.14*Math.cos(t+i));
  ctx.globalAlpha=.7+lane*.09;
  ctx.fillStyle=['#12436c','#0c5480','#073151'][lane];
  fish(ctx,beat);
  ctx.fillStyle=i%3?'#69f5ff':'#ffb139';
  ctx.beginPath();ctx.ellipse(0,-1,9,2,.05,0,tau);ctx.fill();
  ctx.fillStyle='#fffce1';ctx.fillRect(5,-2,1.6,1.6);
  ctx.restore();
 }
}
function shallows(ctx,t,flight,dir){
 school(ctx,t,flight,dir);
 ctx.strokeStyle='#ceffff';
 for(let i=0;i<28;i++){
  const u=(i*.618+t*.12)%1;
  const x=(i*181)%1280+12*Math.cos(t*2+i),y=940-657*u;
  ctx.globalAlpha=.75*Math.sin(u*Math.PI);
  ctx.lineWidth=1+i%2;ctx.beginPath();ctx.arc(x,y,2+i%5,0,tau);ctx.stroke();
  const crest=353+(i*157)%247+Math.sin(t*2+i)*9;
  ctx.globalAlpha*=.54;
  ctx.beginPath();ctx.moveTo(x,crest);
  ctx.quadraticCurveTo(x+21,crest-4,x+41+15*Math.cos(i+t*2),crest);ctx.stroke();
 }
}
function updraft(ctx,t,flight,dir){
 for(let i=0;i<7;i++){
  const lane=i%3;
  const x=(t*96+i*256+flight*94)%1630-180;
  const y=435+i*42+72*Math.sin(t+i*.45)-flight*(60+lane*33);
  ctx.save();ctx.translate(dir<0?1280-x:x,y);
  ctx.rotate(dir*Math.cos(t+i)*.24);
  const scale=1.1+i*.27;
  ctx.scale(scale,scale);
  ctx.fillStyle='#162842';wing(ctx,t*4+i);
  ctx.translate(0,-1);ctx.fillStyle='#fff6df';wing(ctx,t*4+i);
  ctx.restore();
 }
}
function express(ctx,t,flight){
 for(let lane=0;lane<3;lane++){
  const speed=260+lane*134,x=(t*speed+lane*552)%2160-550;
  const y=422+lane*151;
  const color=lane===1?'#ff6557':'#a2f5ff';
  ctx.save();ctx.translate(640,y);ctx.rotate((lane-1)*.21);
  ctx.scale(lane===1?-1:1,1);ctx.translate(x-640,0);
  const trail=ctx.createLinearGradient(-410,0,0,0);
  trail.addColorStop(0,color+'00');trail.addColorStop(1,color);
  ctx.strokeStyle=trail;ctx.lineWidth=3+flight*3;
  line(ctx,-410,0,0,0);line(ctx,-250,9,0,9);
  glow(ctx,0,4,34,color,.85);
  ctx.restore();
 }
}
function windfall(ctx,t,flight,kind,color){
 const rising=kind!=='canopy',festival=kind==='festival';
 const count=festival?6:22;
 for(let i=0;i<count;i++){
  const u=(i*.618+t*(.05+i%4*.012))%1;
  const y=224+u*807,x=(i*287)%1280+Math.sin(i+t*.7)*(60+flight*90);
  ctx.save();ctx.translate(x,rising?1255-y:y);
  ctx.globalAlpha=Math.sin(u*Math.PI)*.87;
  if(festival){
   ctx.scale(1+u,1+u);skyLantern(ctx,color,t+i);
  }else if(rising){
   glow(ctx,0,0,16+i%7,color,.53);
   ctx.fillStyle='#fff7ce';ctx.beginPath();ctx.ellipse(0,0,3,6,Math.sin(i+t),0,tau);ctx.fill();
  }else{
   ctx.rotate(i+t*1.4);ctx.scale(1,.7+.5*Math.cos(i+t*3));
   ctx.fillStyle=i%2?color:'#ffa34b';
   ctx.beginPath();ctx.moveTo(-15,0);ctx.quadraticCurveTo(3,-12,14,0);
   ctx.quadraticCurveTo(-2,13,-15,0);ctx.fill();
   ctx.strokeStyle='#fff8bf';line(ctx,-14,0,10,0);
  }
  ctx.restore();
 }
}
function foreground(ctx,s,now,color){
 const depth=720+(s.padding||0)-s.ground;
 if(depth<340)return;
 const {below,phase,alarm,direction}=s.life;
 const flight=Math.sin(Math.PI*clamp((alarm-now)/1850));
 const t=now*.001+phase;
 ctx.save();
 ctx.translate((s.center-640)*.15,s.ground);
 ctx.scale(1,depth/1000);
 switch(below){
 case 'reef':shallows(ctx,t,flight,direction);break;
 case 'mist':updraft(ctx,t,flight,direction);break;
 case 'transit':express(ctx,t,flight);break;
 default:windfall(ctx,t,flight,below,color);
 }
 ctx.restore();
}
function populate(scene){
 const weather=themes[scene]?.[2];
 if(!weather)return null;
 const habitat=habitats[weather]||'flock';
 const props=[];
 const phase=crypto.getRandomValues(new Uint16Array(1))[0]*tau/65536;
 // Leave the central fighting lane clear. Place breakables at the edges
 // of the opening shot and just beyond it as the camera follows a dash.
 for(const i of [-2,-1,1,2]){
  const world=i*118+Math.sin(phase+i)*7;
  props.push({world,broken:null,angle:i*2.4+phase});
 }
 return {habitat,below:underpass(scene),props,phase,alarm:0,direction:1,damage:0};
}
function disturb(s,world,now,strong){
 const life=s.life;
 if(!life)return;
 life.alarm=now+1850;
 life.direction=world>0?-1:1;
 const reach=strong?95:44;
 for(const prop of life.props){
  const offset=prop.world-world;
  if(prop.broken!==null||Math.abs(offset)>reach)continue;
  prop.broken=now;
  prop.direction=offset<0?-1:1;
  life.damage++;
 }
}
function wing(ctx,t){
 const lift=Math.sin(t)*7;
 ctx.beginPath();ctx.moveTo(-11,lift);
 ctx.quadraticCurveTo(-4,lift-3,0,1);
 ctx.quadraticCurveTo(5,lift-4,11,lift);
 ctx.quadraticCurveTo(5,lift-1,0,4);
 ctx.closePath();ctx.fill();
}
function fish(ctx,t){
 ctx.beginPath();ctx.ellipse(0,0,11,4,0,0,tau);ctx.fill();
 const tail=-16+3*Math.sin(t);
 ctx.beginPath();ctx.moveTo(-7,0);ctx.lineTo(tail,-5);ctx.lineTo(tail,5);ctx.fill();
}
function shuttle(ctx,color){
 ctx.fillStyle='#1c2035';
 ctx.beginPath();ctx.ellipse(0,0,23,5,0,0,tau);ctx.fill();
 ctx.fillRect(-11,-8,19,6);
 ctx.fillStyle=color;ctx.fillRect(-10,-7,16,2);ctx.fillRect(-22,-1,4,2);
 line(ctx,-21,0,-63,0);
}
function skyLantern(ctx,color,t){
 ctx.rotate(Math.sin(t)*.18);
 glow(ctx,0,0,38,color,.3);
 ctx.fillStyle='#ca4324';ctx.fillRect(-6,-9,12,18);
 ctx.fillStyle='#ffb153';ctx.fillRect(-5,-8,10,14);
 ctx.fillStyle='#fff5a9';ctx.fillRect(-3,1,6,6);
}
function traveler(ctx,kind,t,color){
 ctx.fillStyle=kind==='gulls'?'#fffbee':'#15243b';
 ctx.strokeStyle=color;
 switch(kind){
 case 'traffic':shuttle(ctx,color);break;
 case 'shoal':fish(ctx,t*8);break;
 case 'festival':skyLantern(ctx,color,t);break;
 case 'comets':
  line(ctx,0,0,-71,-29);
  glow(ctx,0,0,9,color,.95);break;
 case 'embers':
 case 'wisps':
  glow(ctx,0,0,17,color,.64);
  ctx.fillStyle='#fff9cd';ctx.beginPath();ctx.ellipse(0,0,2,4,Math.sin(t),0,tau);ctx.fill();break;
 default:wing(ctx,t*9);
 }
}
function migration(ctx,s,now,color){
 const {habitat,alarm,phase,direction}=s.life;
 const escape=clamp((alarm-now)/1850);
 const t=now*.001+phase;
 const rising=['embers','wisps','festival'].includes(habitat);
 const fast=habitat==='traffic'||habitat==='comets';
 const sky=s.padding||0;
 const count=fast?3:6*s.detail;
 for(let i=0;i<count;i++){
  const lane=i%3,speed=fast?130+lane*46:48+lane*4;
  const wave=t+i*2.3;
  let x=(t*speed+i*397)%1540-130;
  let y=164+lane*48+Math.sin(wave)*18-sky*(.07+lane*.31);
  if(rising){
   x=(i*283+phase*165)%1280+Math.sin(wave)*33;
   y=s.ground-90-(t*35+i*147)%(580+sky);
  }
  if(habitat==='comets')y+=x*.41;
  const flee=Math.sin(escape*Math.PI);
  ctx.save();
  ctx.translate(x+direction*flee*106+(s.center-640)*.09,y-flee*(40+i*8));
  ctx.scale(.6+lane*.2,.6+lane*.2);
  ctx.globalAlpha=.72;
  traveler(ctx,habitat,wave+flee,color);
  ctx.restore();
 }
}
function beacon(ctx,kind,color,t){
 ctx.fillStyle='#222039';
 ctx.fillRect(-3,-65,6,65);
 ctx.fillRect(-8,-9,16,9);
 if(kind==='traffic'){
  ctx.fillRect(-14,-74,28,27);
  ctx.fillStyle=color;ctx.fillRect(-11,-71,22,21);
  ctx.strokeStyle='#212239';ctx.lineWidth=3;
  line(ctx,-6,-55,0,-66);line(ctx,0,-66,6,-55);
 }else{
  ctx.fillRect(-17,-68,34,4);
  ctx.fillRect(-12,-73,24,5);
  ctx.fillStyle=color;
  ctx.fillRect(-9,-63,18,16);
  ctx.fillStyle='#fffbd1';ctx.fillRect(-5,-60,10,11);
  ctx.fillStyle='#25223b';ctx.fillRect(-12,-47,24,4);
  ctx.strokeStyle=color;ctx.lineWidth=2;
  line(ctx,0,-41,Math.sin(t*3)*5,-25);
 }
 glow(ctx,0,-58,47,color,.28+Math.sin(t*4)*.05);
}
function spire(ctx,color,t){
 ctx.fillStyle='#28243e';
 ctx.beginPath();ctx.moveTo(-12,0);ctx.lineTo(-15,-32);
 ctx.lineTo(-3,-58);ctx.lineTo(12,-39);ctx.lineTo(7,0);ctx.fill();
 ctx.fillStyle=color;ctx.beginPath();ctx.moveTo(-15,-32);
 ctx.lineTo(-3,-58);ctx.lineTo(-4,-26);ctx.lineTo(7,0);ctx.fill();
 glow(ctx,-3,-37,29,color,.28+.12*Math.cos(t*2));
}
function fragments(ctx,prop,now,color){
 const age=(now-prop.broken)/1000;
 ctx.fillStyle='#282337';ctx.fillRect(-7,-13,14,13);
 for(let i=0;i<9;i++){
  const seed=prop.angle+i*2.4;
  const t=clamp(age/(.54+.22*Math.cos(seed)));
  const x=(prop.direction*41+Math.sin(seed)*49)*t;
  const y=-52*(1-t)-Math.sin(t*Math.PI)*(25+i*6);
  ctx.save();ctx.translate(x,y);ctx.rotate(seed+t*8);
  ctx.fillStyle=i%3?'#292339':color;ctx.fillRect(-4,-3,9,6);
  ctx.restore();
 }
 if(age<.5)glow(ctx,0,-53,78,color,.6*(1-age*2));
}
function sceneryLife(ctx,s,now){
 if(!s.life)return;
 const {habitat,props,damage}=s.life,color=themes[s.scene][3];
 migration(ctx,s,now,color);
 foreground(ctx,s,now,color);
 const scale=s.unit/2.9;
 const crystal=['wisps','embers','comets','shoal'].includes(habitat);
 for(const prop of props){
  const x=s.center+prop.world*s.unit;
  if(x< -120||x>1400)continue;
  const y=s.ground-49*scale;
  // Keep painted props from obscuring a fighter passing in front.
  const near=s.players.some(p=>Math.abs(p.x-x)<p.height*.36&&p.foot>y-110);
  ctx.save();ctx.translate(x,y);ctx.scale(scale,scale);
  ctx.globalAlpha=near ? .15 : .88;
  const t=now*.001+prop.angle;
  if(prop.broken!==null)fragments(ctx,prop,now,color);
  else if(crystal)spire(ctx,color,t);
  else beacon(ctx,habitat,color,t);
  ctx.restore();
 }
 if(damage>=4)glow(ctx,640,s.ground+240,760,color,.12+Math.sin(now*.002)*.035);
}
function paintSky(ctx,s,now,detail){
 const tint=tints[s.light];
 if(tint&&!s.game.classList.contains('portrait-battle')){ctx.fillStyle=tint;ctx.fillRect(0,0,1280,720);}
 if(!detail)return;
 const [,,weather,color]=themes[s.scene]||['','','clear','#a1d7ff'];
 const kind=['rain','storm','ash'][s.light-4]||weather;
 if(kind!=='clear')particles(ctx,kind,color,now,detail,s.padding||0);
 venueMotion(ctx,kind,color,now/1000,s.ground,detail);
 if(s.pressure)glow(ctx,640,800,680,'#ff5729',.18);
 if(s.lastRound)glow(ctx,640,-270,620,'#ffc53b',.21);
}
function scar(s,x,now,strong){
 if(s.scars.length>=14)s.scars.shift();
 const world=(x-s.center)/s.unit;
 disturb(s,world,now,strong);
 if(strong){
  s.wave={start:now,world};
  s.backdrop.classList.add('strike');
 }
 s.scars.push({world,at:now,size:strong?35:19});
}
function drawScar(ctx,s,mark,now){
 const x=s.center+mark.world*s.unit, r=mark.size*s.unit;
 if(x< -r||x>1280+r)return;
 ctx.save();ctx.translate(x,s.ground);
 ctx.save();ctx.scale(1,.23);
 ctx.fillStyle='#100d2180';ctx.beginPath();ctx.arc(0,0,r*.32,0,tau);ctx.fill();
 for(let i=0;i<10;i++){
  ctx.rotate(2.4);
  const length=r*(.6+(i%4)*.18);
  ctx.fillStyle='#151227ca';ctx.beginPath();ctx.moveTo(0,-7);ctx.lineTo(length*.55,4);
  ctx.lineTo(length*.63,-3);ctx.lineTo(length,8);ctx.lineTo(length*.6,2);
  ctx.lineTo(length*.55,10);ctx.lineTo(0,6);ctx.fill();
 }
 ctx.restore();
 const age=(now-mark.at)/1000;
 if(age<2.5){
  ctx.globalAlpha=clamp(1-age/2.5)*.27;ctx.fillStyle='#c8b7a8';
  for(let i=-2;i<=2;i++){ctx.beginPath();ctx.arc(i*age*25,-age*(24+i*6),14+age*10,0,tau);ctx.fill();}
 }
 ctx.restore();
}
function wreckage(ctx,s,now,detail){
 if(!s.scars.length)return;
 for(const mark of s.scars)drawScar(ctx,s,mark,now);
 if(s.scars.length<3||detail!==2)return;
 // Debris piles and rising smoke grow at the edges, outside the center of play.
 for(let i=0;i<Math.min(10,s.scars.length);i++){
  const x=i%2?1280-i*19:i*19,y=s.ground-74;
  const size=12+(i*19)%24;
  ctx.fillStyle='#1e1b2c9c';
  ctx.beginPath();ctx.moveTo(x-size,y);ctx.lineTo(x-7,y-size);ctx.lineTo(x+size,y-4);ctx.fill();
  glow(ctx,x,y-size,43,'#ff8632',.25+.1*Math.sin(i+now*.005));
  glow(ctx,x+17*Math.sin(i+now*.001),y-(now*.025+i*43)%225,88,'#34293f',.25);
 }
}
function energyStroke(ctx,p,style,color,r,a,i,t){
 if(style==='bolt'){arc(ctx,p.x,p.y,r,a);return;}
 const dx=Math.cos(a)*r,dy=Math.sin(a)*r;
 switch(style){
 case 'flare':
 case 'dust':{
  const lift=(t*.55+i*.38)%1;
  const y=p.foot-lift*r*(style==='dust'?.54:2.1);
  ctx.fillStyle=color;
  ctx.beginPath();ctx.ellipse(p.x+dx*.75,y,4,(style==='dust'?5:37)*(1-lift),dx*.003,0,tau);
  ctx.fill();
  break;
 }
 case 'spiral':
  ctx.beginPath();ctx.ellipse(p.x,p.y,r,r*.45,a*.5,a,a+1.5);ctx.stroke();
  break;
 case 'wave':
  ctx.beginPath();ctx.arc(p.x,p.y,r*(.63+i*.1),a,a+1.4);ctx.stroke();
  break;
 default:
  glow(ctx,p.x+dx,p.y+dy,style==='shadow'?32:17,color,.66);
 }
}
function energy(ctx,p,now){
 const [color,style]=signature(p);
 const progress=clamp(((p.pulseUntil||0)-now)/800);
 if(!progress&&p.aura<now)return;
 const t=now*.006,r=p.height*.58;
 ctx.save();ctx.lineWidth=3;ctx.strokeStyle=color;ctx.globalAlpha=.7;
 for(let i=0;i<6;i++)energyStroke(ctx,p,style,color,r,t+i*tau/6,i,t);
 ctx.restore();
 if(progress)glow(ctx,p.x,p.y,p.height*1.5,color,.29*progress);
}
function dust(ctx,p,now){
 const age=(now-p.landed)/430;
 if(!(age>=0&&age<1))return;
 ctx.save();ctx.globalAlpha=(1-age)*.65;ctx.fillStyle=p.dust;
 for(let i=-5;i<=5;i++){
  ctx.beginPath();ctx.ellipse(p.x+i*20*age,p.foot-Math.sin(age*Math.PI)*(i*i%7+2)*4,8+age*10,5+age*5,0,0,tau);ctx.fill();
 }
 ctx.restore();
}
// Burst outwards from the contact point. The venue supplies the material.
function impactFront(ctx,s,now){
 const wave=s.wave;
 if(!wave)return;
 const t=(now-wave.start)/760;
 if(t>=1){s.wave=null;s.backdrop.classList.remove('strike');return;}
 const [,,weather,color]=themes[s.scene]||['','','dust','#dcf5ff'];
 const water=['surf','rain','falls','storm'].includes(weather);
 const x=s.center+wave.world*s.unit;
 ctx.save();ctx.globalAlpha=(1-t)*.78;ctx.fillStyle=ctx.strokeStyle=color;
 ctx.lineWidth=2+(1-t)*3;
 ctx.beginPath();ctx.ellipse(x,s.ground,600*Math.sqrt(t),42*t,0,0,tau);ctx.stroke();
 for(let i=0;i<42;i++){
  const sign=i%2?1:-1;
  const dx=sign*(88+i*14)*Math.sqrt(t);
  const dy=(40+(i*37)%123)*Math.sin(Math.PI*t);
  const y=s.ground-dy;
  if(water){line(ctx,x+dx,y,x+dx-sign*7,y+16-28*t);continue;}
  ctx.beginPath();ctx.ellipse(x+dx,y,2+i%7,3,sign*(t*9+i),0,tau);ctx.fill();
 }
 ctx.restore();
}
// Build tension from real combat, with a short attack and a slower release.
// Only the presentation changes. The simulation keeps its original timing.
function intensity(s,data,now){
 const dt=Math.min(100,now-s.lastFrame);
 s.lastFrame=now;
 if(!s.detail||s.state!==2){
  s.heat=0;s.burstUntil=0;
  return;
 }
 let hits=0;
 for(const p of s.players)hits=Math.max(hits,data[p.at+6]);
 const pressure=s.pressure ? .48 : 0;
 const target=now<s.burstUntil?1:clamp((hits-2)/11+pressure);
 s.heat+=(target-s.heat)*(1-Math.exp(-dt/(target>s.heat?145:650)));
 if(s.heat<.01)s.heat=0;
}
function rush(ctx,s,now,detail){
 const amount=clamp((s.heat-.42)/.58);
 if(!amount)return;
 const color=themes[s.scene]?.[3]||'#b5eaff';
 ctx.save();ctx.strokeStyle=color;
 // Keep motion at the edges so attacks and life bars remain clear.
 for(let i=0;i<18*detail;i++){
  const angle=i*2.4,x=Math.cos(angle)*795,y=Math.sin(angle)*470;
  const phase=(now/620+i*.618)%1,outer=1.14-.27*phase;
  const inner=outer-amount*(.14+.08*Math.sin(i));
  ctx.globalAlpha=amount*.56*Math.sin(phase*Math.PI);
  ctx.lineWidth=1+i%3;
  line(ctx,640+x*outer,360+y*outer,640+x*inner,360+y*inner);
 }
 ctx.restore();
}
function paint(ctx,s,now,detail){
 paintSky(ctx,s,now,detail);
 if(!detail)return;
 sceneryLife(ctx,s,now);
 rush(ctx,s,now,detail);
 wreckage(ctx,s,now,detail);
 impactFront(ctx,s,now);
 for(const p of s.players){
  dust(ctx,p,now);energy(ctx,p,now);
  if(p.impact>now)glow(ctx,p.x,p.y,95,signature(p)[0],clamp((p.impact-now)/240)*.55);
 }
}
function landed(s,p,now){
 p.landed=now;
 p.dust=themes[s.scene]?.[3]||'#d6c3a8';
}
function contact(s,p,kind,now){
 if(kind!=='guard')p.impact=now+200;
 if(kind==='heavy'||kind==='slam'){
  scar(s,p.x,now,kind==='slam');
  s.burstUntil=Math.max(s.burstUntil,now+(kind==='slam'?330:150));
 }
 if(kind==='heavy'&&s.stadium)crowd(s,.038);
}
function card(s,title,subtitle,art,duration,kind){
 const panel=node('div','cinema-flash '+kind);
 if(art){
  const image=art.cloneNode();image.alt='';panel.append(image);
 }
 const copy=node('div','');
 const caption=node('small','',subtitle);
 copy.append(node('strong','',title),caption);panel.append(copy);
 s.layer.replaceChildren(panel);
 clearTimeout(s.remove);
 s.remove=setTimeout(()=>panel.remove(),duration);
 return caption;
}
function entrance(s){
 if(!s.detail||s.entered||s.state>1||s.players.length<2)return;
 s.entered=true;
 const rival=isRival(s.players);
 let title=rival?'Rival showdown':'Face off';
 if(s.options.final)title=rival?'Rivals · Grand final':'Grand final';
 else if(s.lastRound&&s.round>1)title='Final round';
 const first=s.players[0],second=s.players.find(f=>f.side!==first.side);
 if(second)card(s,title,first.label+'  /  '+second.label,null,1150,'intro');
 if(s.stadium)crowd(s,.07);
}
function event(s,p,kind,now){
 if(!s.detail)return;
 if(['clash','dualSuper','super'].includes(kind))s.burstUntil=now+620;
 if(kind==='clash'||kind==='dualSuper'){
  s.clash=now+380;
  const opponent=s.players.find(f=>f.side!==p.side);
  if(opponent)scar(s,(p.x+opponent.x)/2,now,true);
  if(s.detail===2)slowClash(s);
 }
 if(kind!=='super'&&kind!=='form')return;
 p.pulseUntil=now+800;
 if(kind==='super')scar(s,p.x,now,true);
 if(s.state!==2||now<s.cutAt)return;
 s.cutAt=now+3500;
 const image=p.card.querySelector('img');
 p.caption=card(s,p.label,kind==='super'?'Ultimate technique':'Awakening',image,920,'cut-in side-'+p.side);
}
function tone(audio,bus,frequency,length,type,volume){
 const osc=audio.createOscillator(),gain=audio.createGain(),t=audio.currentTime;
 osc.type=type;osc.frequency.value=frequency;
 gain.gain.setValueAtTime(.0001,t);gain.gain.exponentialRampToValueAtTime(volume,t+.02);
 gain.gain.exponentialRampToValueAtTime(.0001,t+length);
 osc.connect(gain).connect(bus);osc.start();osc.stop(t+length);
}
function soundBus(s){
 const audio=s.options.audio?.();
 if(audio?.state!=='running'||document.hidden)return null;
 if(!s.bus){
  s.bus=audio.createGain();s.bus.gain.value=.55;s.bus.connect(audio.destination);
 }
 return audio;
}
function crowd(s,volume){
 const audio=soundBus(s);
 if(!audio||s.roarUntil>audio.currentTime)return;
 s.roarUntil=audio.currentTime+1.8;
 const source=audio.createBufferSource(),gain=audio.createGain(),filter=audio.createBiquadFilter();
 const clip=audio.createBuffer(1,Math.floor(audio.sampleRate*1.8),audio.sampleRate);
 const data=clip.getChannelData(0);
 for(let i=0;i<data.length;i++)data[i]=(Math.random()*2-1)*(.8+.17*Math.sin(i*.001));
 source.buffer=clip;filter.type='bandpass';filter.frequency.value=840;filter.Q.value=.65;
 const t=audio.currentTime;
 gain.gain.setValueAtTime(0,t);gain.gain.linearRampToValueAtTime(volume,t+.36);
 gain.gain.linearRampToValueAtTime(0,t+1.8);
 source.connect(filter).connect(gain).connect(s.bus);source.start();
}
const bass=[55,55,65.41,49,43.65,43.65,49,41.2];
function score(s,now){
 if(now<s.nextBeat||s.state!==2||!s.music)return;
 const fast=s.heat>.6||s.pressure||s.lastRound&&(s.round>1||s.options.final);
 s.nextBeat=now+(fast?200:310);
 const audio=soundBus(s);
 if(!audio)return;
 const i=s.beat++,root=bass[Math.floor(i/4)%bass.length];
 tone(audio,s.bus,root,.44,'triangle',.105);
 if(i%4===0)tone(audio,s.bus,root*3,1.1,'sine',.038);
 if(fast)tone(audio,s.bus,root*[4,6,8,6][i%4],.19,'triangle',.052);
 if(i%2===0)tone(audio,s.bus,78,.12,'sine',.13);
}

// The rolling buffer belongs to this tab. Only a few low-resolution frames
// survive a match, and the oldest tournament clip is released first.
let active,clips=[];
function resetReel(){clips=[];}
function showFrame(canvas,frame){
 canvas.getContext('2d').drawImage(frame,0,0,canvas.width,canvas.height);
}
function screen(width,cls){
 const out=node('canvas',cls);out.width=width;out.height=width*9/16;return out;
}
window.BOPRecordFrame=()=>{
 const s=active;
 if(!s?.recording)return;
 try{
  const frames=s.resolved?s.finish:s.ring;
  if(!frames)return;
  const frame=frames.length>=s.capacity?frames.shift():screen(s.width,'');
  const ctx=frame.getContext('2d',{alpha:false});
  // Replays use the original widescreen framing in both orientations.
  const crop=Math.min(s.game.height,s.game.width*9/16);
  ctx.drawImage(s.game,0,(s.game.height-crop)/2,s.game.width,crop,0,0,frame.width,frame.height);
  const band=s.fx.width*9/16;
  ctx.drawImage(s.fx,0,(s.fx.height-band)/2,s.fx.width,band,0,0,frame.width,frame.height);
  frames.push(frame);
 }catch{ s.recording=false;s.ring=[]; }
};
function slowClash(s){
 if(s.ring.length<4||!s.options.watching||s.state!==2)return;
 // A short slow-motion insert keeps the live action visible underneath.
 s.insert=s.ring.slice(-4);
}
function animateReplay(s,now){
 const clash=s.insert&&s.clash>now;
 const frames=clash?s.insert:s.finish;
 const elapsed=clash?now-s.clash+380:now-s.finishAt-850;
 if(!frames||elapsed<0||elapsed>=frames.length*(clash?95:125)){
  s.replay.hidden=true;return;
 }
 s.replay.hidden=false;
 s.replay.classList.toggle('clash',!!clash);
 s.caption.textContent=clash?'Clash  /  Slow motion':'Final blow  /  Replay';
 showFrame(s.monitor,frames[Math.floor(elapsed/(clash?95:125))]);
}
function highlights(container){
 if(!clips.length)return;
 const section=node('section','film-reel'),viewer=screen(448,'film-screen');
 const title=node('h3','', 'Match highlights'),buttons=node('div','film-buttons');
 const label=node('div','film-title');
 let tick;
 const play=(clip,button)=>{
  clearInterval(tick);
  for(const b of buttons.children)b.setAttribute('aria-pressed',String(b===button));
  label.textContent=clip.title;
  let i=0;
  tick=setInterval(()=>{
   if(!section.isConnected||i>=clip.frames.length){clearInterval(tick);return;}
   showFrame(viewer,clip.frames[i++]);
  },130);
 };
 for(const [index,clip] of clips.entries()){
  const button=node('button','', '▶  '+(index+1)+' · '+clip.arena);
  button.type='button';button.onclick=()=>play(clip,button);buttons.append(button);
 }
 const last=clips.at(-1);
 showFrame(viewer,last.frames.at(-1));label.textContent=last.title;
 section.append(title,viewer,label,buttons);container.append(section);
}
function finishRound(s,flags,now){
 if(!flags||s.resolved)return;
 s.resolved=true;s.finishAt=now;
 const ko=!!(flags&4),perfect=!!(flags&8);
 const winner=s.players.find(p=>p.side===(flags&3)-1);
 const fallen=s.players.find(p=>p.side!==(flags&3)-1&&p.fraction===0);
 if(ko&&fallen&&s.detail)scar(s,fallen.x,now,true);
 let title=ko?'K.O.':'Time up';
 if(perfect)title='Perfect';
 if(s.detail)card(s,title,winner?.label||'',null,1150,'finish');
 if(s.stadium)crowd(s,.12);
 if(!ko||s.ring.length<4||!s.detail)return;
 s.finish=s.ring.slice();
 s.ring=[];
 if(flags&16){
  const names=s.players.map(p=>p.label).join('  /  ');
  clips.push({title:names,arena:s.arena,frames:s.finish});
  if(clips.length>3)clips.shift();
 }
}
function setup(options){
 const s={
  options,backdrop:node('div',''),scars:[],cutAt:0,roarUntil:0,nextBeat:0,beat:0,recordAt:0,
  music:options.music,scene:-1,round:0,center:640,unit:4,ground:635,
  ring:[],layer:node('div','cinema-layer'),replay:node('div','instant-replay'),
  monitor:screen(448,''),caption:node('b','')
 };
 s.replay.hidden=true;s.replay.append(s.monitor,s.caption);
 active=s;
 return s;
}
function attach(s,game,fx){
 s.fx=fx;s.game=game;
 document.body.append(s.layer,s.replay);
}
function newRound(s,data,now){
 s.heat=s.burstUntil=0;s.lastFrame=now;s.backdrop.classList.remove('strike');
 s.round=data[0];s.entered=false;s.resolved=false;
 s.wave=null;s.finish=null;s.insert=null;s.ring=[];s.finishAt=0;s.cutAt=0;s.clash=0;
 s.replay.hidden=true;s.layer.replaceChildren();
 s.lastRound=data[5]>0&&data[6]>0&&data[3]===data[5]-1&&data[4]===data[6]-1;
 s.recording=s.options.replay;
}
function update(s,players,data,arena,view,now,detail,light){
 if(s.round!==data[0]||s.lastFrame===undefined)newRound(s,data,now);
 s.state=data[1];s.detail=detail;s.light=light;s.players=players;
 s.pressure=players.some(p=>p.fraction>0&&p.fraction<.24)||data[2]>=0&&data[2]<=10;
 if(view[2]>0)[s.center,s.ground,s.unit]=view;
 intensity(s,data,now);
 scenery(s,arena);
 s.stadium=s.options.final||s.scene===19||s.scene===20;
 entrance(s);
 if(s.state===2&&s.layer.querySelector('.intro'))s.layer.replaceChildren();
 score(s,now);
 finishRound(s,view[3],now);
 if(detail)animateReplay(s,now);
 else s.replay.hidden=true;
 if(!detail||!s.recording||!view[2])return false;
 // Keep the decisive strike and its immediate follow-through in the clip.
 if(s.resolved){
  if(!s.finish||now-s.finishAt>220)return false;
  if(now===s.finishAt)s.recordAt=now;
 }else if(s.state!==2)return false;
 if(now<s.recordAt)return false;
 s.recordAt=now+(detail===2?65:95);
 s.width=detail===2?448:320;s.capacity=detail===2?16:12;
 return true;
}
function stop(s){
 if(!s)return;
 clearScenery(s);
 clearTimeout(s.remove);s.layer.remove();s.replay.remove();s.bus?.disconnect();
 if(active===s)active=null;
}
window.BOPCinema={themes,arenaKey,lightNames,gallery,setup,attach,stop,update,event,paint,contact,landed,highlights,resetReel};
})();
