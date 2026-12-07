/* BOP 1.3: native streaming inflate with integrated integrity check. */
'use strict';
const table=Uint32Array.from({length:256},(_,i)=>{let c=i;for(let j=0;j<8;j++)c=c&1?0xedb88320^(c>>>1):c>>>1;return c>>>0;});
async function decodeAsset(m){
 const input=new Uint8Array(m.buffer);let bytes;
 if(m.method===8){
  const tail=new Uint8Array(8),v=new DataView(tail.buffer);v.setUint32(0,m.crc,true);v.setUint32(4,m.size,true);
  try{
   bytes=new Uint8Array(await new Response(new Blob([new Uint8Array([31,139,8,0,0,0,0,0,0,255]),input,tail]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer());
   if(bytes.length!==m.size)throw Error('Unexpected decoded length');
   return bytes;
  }catch{bytes=new Uint8Array(await new Response(new Blob([input]).stream().pipeThrough(new DecompressionStream('deflate-raw'))).arrayBuffer());}
 }else if(m.method===0)bytes=input;else throw Error('Unsupported compression');
 if(bytes.length!==m.size)throw Error('Unexpected decoded length');
 let crc=0xffffffff;for(let i=0;i<bytes.length;i++)crc=table[(crc^bytes[i])&255]^(crc>>>8);
 if(((crc^0xffffffff)>>>0)!==m.crc)throw Error('CRC mismatch');return bytes;
}
self.onmessage=async({data:m})=>{try{const bytes=await decodeAsset(m);self.postMessage({id:m.id,buffer:bytes.buffer},[bytes.buffer]);}catch(e){self.postMessage({id:m.id,error:String(e.message||e)});}};
