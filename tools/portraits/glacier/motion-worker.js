// Decode one WebP at a time, outside the combat thread. Rows contain runs
// of nontransparent RGBA pixels prefixed by their column and length.
'use strict';
function packRows(pixels,width,height){
 const rows=new Uint32Array(height+1);
 // Each header costs one word and replaces at least one empty pixel
 // between adjacent runs, plus at most one extra word per row.
 const packed=new Uint32Array(pixels.length+height);
 let end=0;
 for(let y=0;y<height;y++){
  const start=y*width,stop=start+width;
  let i=start;
  while(i<stop){
   if(pixels[i]===0){i++;continue;}
   const left=i;
   while(i<stop&&pixels[i]!==0)i++;
   packed[end++]=((left-start)<<16)|(i-left);
   packed.set(pixels.subarray(left,i),end);
   end+=i-left;
  }
  rows[y+1]=end;
 }
 const {stride,jumps}=indexRows(packed,rows,width,height);
 return {width,height,rows,data:packed.slice(0,end),stride,jumps};
}
// Each 128-pixel column points to the first run that can overlap it.
// Offsets are relative to the row, bounded by its width plus one word.
function indexRows(packed,rows,width,height){
 const stride=Math.ceil(width/128),jumps=new Uint16Array(stride*height);
 for(let y=0;y<height;y++){
  let j=rows[y];
  for(let col=1;col<stride;col++){
   while(j<rows[y+1]){
    const head=packed[j],len=head&65535;
    if((head>>>16)+len>col*128)break;
    j+=1+len;
   }
   jumps[y*stride+col]=j-rows[y];
  }
 }
 return {stride,jumps};
}
async function decode(blob){
 const image=await createImageBitmap(blob);
 try{
  const {width,height}=image;
  if(width>2048||height>2048)throw new Error('Oversized motion sheet');
  const canvas=new OffscreenCanvas(width,height);
  const ctx=canvas.getContext('2d',{willReadFrequently:true});
  ctx.drawImage(image,0,0);
  const pixels=ctx.getImageData(0,0,width,height).data;
  return packRows(new Uint32Array(pixels.buffer),width,height);
 }finally{
  image.close();
 }
}
globalThis.onmessage=async({data})=>{
 try{
  const page=await decode(data);
  globalThis.postMessage(page,[page.jumps.buffer,page.rows.buffer,page.data.buffer]);
 }catch{
  globalThis.postMessage(null);
 }
};
