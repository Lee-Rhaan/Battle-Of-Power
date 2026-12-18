// Render each winner's collectible at export resolution, using their own
// roster key, supplied illustration, world colours, title and actual run.
(()=>{
'use strict';
const make=(tag,cls,text)=>{
 const el=document.createElement(tag);el.className=cls;
 if(text)el.textContent=text;
 return el;
};
async function image(path){
 const img=new Image();img.src='bop-ui/'+path+'.webp';
 try{await img.decode();return img;}catch{return null;}
}
async function artwork(f){
 if(!f.key||!/^[a-z0-9_-]+$/.test(f.key))return null;
 if(f.sheet>=0){
  const sheet=await image('glacier/duel-'+(f.sheet+1));
  if(sheet)return {img:sheet,x:f.cell%2,y:Math.floor(f.cell/2),grid:2};
 }
 const img=await image(f.key);
 return img?{img,x:0,y:0,grid:1}:null;
}
function gradient(ctx,top,bottom,...colors){
 const wash=ctx.createLinearGradient(0,top,0,bottom);
 colors.forEach((color,i)=>wash.addColorStop(i/(colors.length-1),color));
 return wash;
}
function backdrop(ctx,cup,f){
 const ink=f.accent||'#68b4ff';
 ctx.fillStyle='#071930';ctx.fillRect(0,0,1080,1110);
 if(cup)ctx.drawImage(cup,0,0,cup.width*.57,cup.height,0,0,1080,706);
 ctx.fillStyle=gradient(ctx,0,720,'#081c39c9',ink+'52','#051225');
 ctx.fillRect(0,0,1080,720);
 const seed=Array.from(f.key||f.label).reduce((n,c)=>(n*31+c.codePointAt(0))%8191,17);
 ctx.save();ctx.translate(530,429);ctx.rotate(seed);
 for(let i=0;i<42;i++){
  ctx.rotate(Math.PI/21);
  ctx.fillStyle=i%2?ink+'48':'#ffec9844';
  ctx.beginPath();ctx.moveTo(0,0);ctx.lineTo(820,0);ctx.lineTo(820,18+(seed*i)%85);ctx.fill();
 }
 ctx.restore();
}
function portrait(ctx,art){
 if(!art)return;
 const {img,grid,x,y}=art,w=img.width/grid,h=img.height/grid,side=Math.min(w,h);
 ctx.save();
 ctx.beginPath();ctx.arc(477,448,369,0,Math.PI*2);
 ctx.shadowBlur=52;ctx.shadowColor='#ffc84c';ctx.strokeStyle='#ffdf8a';ctx.lineWidth=14;ctx.stroke();
 ctx.clip();ctx.shadowBlur=0;
 ctx.drawImage(img,x*w+(w-side)/2,y*h+(h-side)*.32,side,side,107,78,740,740);
 ctx.restore();
 ctx.beginPath();ctx.arc(477,448,388,0,Math.PI*2);
 ctx.strokeStyle='#fff0b6';ctx.lineWidth=3;ctx.stroke();
}
function paint(ctx,f,title,road,[cup,art,trophy]){
 backdrop(ctx,cup,f);
 portrait(ctx,art);
 ctx.fillStyle=gradient(ctx,504,808,'#06102000','#071832ef','#06142a');
 ctx.fillRect(0,504,1080,606);
 if(trophy){
  const x=art?790:296,w=art?270:488;
  ctx.save();ctx.shadowBlur=25;ctx.shadowColor='#0b1737';
  ctx.drawImage(trophy,x,art?373:113,w,w*trophy.height/trophy.width);ctx.restore();
 }
 const gold=gradient(ctx,730,870,'#fff8cf','#ffd263','#efa032','#ffed96');
 ctx.textAlign='center';
 function label(content,y,font,color,width=998){
  ctx.font=font;ctx.fillStyle=color;
  ctx.fillText(content.toUpperCase(),540,y,width);
 }
 ctx.fillStyle='#071832';ctx.fillRect(0,0,1080,82);
 ctx.fillStyle=gold;ctx.fillRect(0,79,1080,4);
 label('★    '+title+'    ★',55,'bold 37px sans-serif','#ffe39a');
 if(f.world)label(f.world,688,'bold 36px sans-serif','#c4eaff',650);
 label(f.draw?'Draw':'Champion',853,'197px BopDisplay, sans-serif',gold);
 label(f.label,977,'118px BopDisplay, sans-serif','#ffffff',946);
 const footer=road.length?'FINAL    /    VS    '+road.at(-1).label:'BATTLE OF POWER';
 label(footer,1061,'bold 31px sans-serif','#ffdf9d',934);
}
function download(canvas){
 canvas.toBlob(blob=>{
  if(!blob)return;
  const link=document.createElement('a');
  link.href=URL.createObjectURL(blob);link.download='Battle-of-Power-champion.png';
  link.click();setTimeout(()=>URL.revokeObjectURL(link.href),30000);
 });
}
function stats(panel,road,info){
 const row=make('div','victory-stats');
 for(const [label,value] of [['Fighters',info.entrants],[info.rounds===1?'Round':'Rounds',info.rounds],['Defeated',road.length]]){
  if(!value)continue;
  const box=make('div','');
  box.append(make('b','',String(value)),make('span','',label));
  row.append(box);
 }
 if(row.childElementCount>1)panel.append(row);
 if(!road.length)return;
 const strip=make('div','victory-path');
 for(const [index,opponent] of road.entries()){
  const item=make('div','victory-opponent');
  if(opponent.key&&/^[a-z0-9_-]+$/.test(opponent.key)){
   const art=make('img','');art.alt='';art.src='bop-ui/'+opponent.key+'.webp';item.append(art);
  }
  item.append(make('small','',index===road.length-1?'Final':'Win '+(index+1)),make('strong','',opponent.label));
  strip.append(item);
 }
 panel.append(make('h3','','Road to glory'),strip);
}
function celebration(card){
 card.append(make('div','victory-glint'));
 for(let i=0;i<48;i++){
  const chip=make('i','victory-chip');
  chip.style.left=i*29%100+'%';
  chip.style.animationDelay=(i%13)*.13+'s';
  card.append(chip);
 }
}
window.BOPPodium=(card,f,title,road,info,animate)=>{
 const canvas=make('canvas','victory-print');
 canvas.width=1080;canvas.height=1110;
 const ctx=canvas.getContext('2d');
 if(!ctx)return;
 const panel=make('div','victory');
 const save=make('button','victory-save','Save victory poster');
 save.disabled=true;save.type='button';save.onclick=()=>download(canvas);
 card.after(panel);stats(panel,road,info);panel.append(save);
 Promise.all([image('glacier/cup'),artwork(f),image('glacier/trophy'),document.fonts.load('64px BopDisplay')])
 .then(assets=>{
  if(!card.isConnected)return;
  paint(ctx,f,title,road,assets);
  canvas.setAttribute('aria-label',f.label+' · '+title+(f.draw?' draw':' champion'));
  card.classList.add('victory-card');card.replaceChildren(canvas);
  save.disabled=false;
  if(animate)celebration(card);
 }).catch(error=>{
  save.remove();console.warn('Victory poster unavailable',error);
 });
};
})();
