/* Decode and validate archive entries outside the UI thread. */
'use strict';
const table = Uint32Array.from({length:256},(_,i)=>{let c=i;for(let j=0;j<8;j++)c=c&1?0xedb88320^(c>>>1):c>>>1;return c>>>0;});
self.onmessage=async ({data:m})=>{
  try {
    const input=new Uint8Array(m.buffer);
    let bytes=input;if(m.method!==0){try{bytes=new Uint8Array(await new Response(new Blob([input]).stream().pipeThrough(new DecompressionStream('deflate-raw'))).arrayBuffer());}catch{const tail=new Uint8Array(8),v=new DataView(tail.buffer);v.setUint32(0,m.crc,true);v.setUint32(4,m.size,true);bytes=new Uint8Array(await new Response(new Blob([new Uint8Array([31,139,8,0,0,0,0,0,0,255]),input,tail]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer());}}
    if(bytes.length!==m.size)throw Error('Unexpected decoded length');
    let crc=0xffffffff;for(let i=0;i<bytes.length;i++)crc=table[(crc^bytes[i])&255]^(crc>>>8);
    if(((crc^0xffffffff)>>>0)!==m.crc)throw Error('CRC mismatch');
    self.postMessage({id:m.id,buffer:bytes.buffer},[bytes.buffer]);
  }catch(e){self.postMessage({id:m.id,error:String(e.message||e)});}
};
