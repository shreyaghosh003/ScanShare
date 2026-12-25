// Optional direct WebRTC data-channel transport. The application defaults to
// authenticated HTTP relay on insecure origins/unavailable peers. No external
// STUN/TURN service is selected automatically.
const Direct = (() => {
  const peers = new Map(), CHUNK = 32 * 1024, HIGH = 512 * 1024;
  const available = () => !!(window.isSecureContext && window.RTCPeerConnection && window.crypto?.subtle && window.indexedDB);
  const wait = ms => new Promise(r => setTimeout(r, ms));
  function timeout(promise, ms, message) {
    let timer; return Promise.race([promise,new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error(message)),ms)})]).finally(()=>clearTimeout(timer));
  }
  function deferred(){let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b});promise.catch(()=>{});return {promise,resolve,reject}}
  async function sha(blob){const h=await crypto.subtle.digest("SHA-256",await blob.arrayBuffer());return [...new Uint8Array(h)].map(x=>x.toString(16).padStart(2,"0")).join("")}
  async function ice(pc) {
    if(pc.iceGatheringState==="complete")return;
    await new Promise(resolve=>{const cb=()=>{if(pc.iceGatheringState==="complete")finish()};const timer=setTimeout(finish,5500);function finish(){clearTimeout(timer);pc.removeEventListener("icegatheringstatechange",cb);resolve()}pc.addEventListener("icegatheringstatechange",cb)});
  }
  function openDb(){return new Promise((resolve,reject)=>{const r=indexedDB.open("scanshare-direct-v1",1);r.onupgradeneeded=()=>r.result.createObjectStore("files",{keyPath:"id"});r.onsuccess=()=>resolve(r.result);r.onerror=()=>reject(r.error)})}
  async function tx(mode,fn){const d=await openDb();try{return await new Promise((resolve,reject)=>{const t=d.transaction("files",mode);const r=fn(t.objectStore("files"));t.oncomplete=()=>resolve(r?.result);t.onerror=()=>reject(t.error);t.onabort=()=>reject(t.error||Error("Storage transaction aborted"))})}finally{d.close()}}
  const store=(rec)=>tx("readwrite",s=>s.put(rec)), get=id=>tx("readonly",s=>s.get(id));
  async function prune(retention,room=null,job=null){if(!window.indexedDB)return;await tx("readwrite",s=>{const r=s.openCursor();r.onsuccess=()=>{const c=r.result;if(c){const v=c.value;if((room&&v.room===room&&(!job||v.job===job))||Date.now()-v.created>retention*3600000)c.delete();c.continue()}};return null})}
  function close(job){const p=peers.get(job);if(p){peers.delete(job);try{p.pc.close()}catch{};p.onAbort?.()}}
  function closeAll(){for(const job of [...peers.keys()])close(job)}
  function signal(msg){const p=peers.get(msg.job);if(msg.type==="abort"){close(msg.job);return}if(msg.type==="answer"&&p&&p.role==="sender")p.pc.setRemoteDescription({type:"answer",sdp:msg.sdp}).catch(e=>p.failed.reject(e))}
  async function send({job,files,iceServers,signal:relaySignal,progress}){
    if(!available())throw Error("Direct transfer not supported.");
    const pc=new RTCPeerConnection({iceServers});const opened=deferred(),failed=deferred(),done=deferred();let ack=null,stopped=false;
    const p={pc,role:"sender",failed,onAbort:()=>{stopped=true;failed.reject(Error("Direct connection closed"))}};peers.set(job.id,p);
    const dc=pc.createDataChannel("scanshare-v1",{ordered:true});dc.binaryType="arraybuffer";dc.onopen=()=>opened.resolve();dc.onerror=()=>failed.reject(Error("Data channel error"));dc.onclose=()=>failed.reject(Error("Data channel closed"));
    dc.onmessage=e=>{try{const m=JSON.parse(e.data);if(m.t==="ack"&&ack&&m.id===ack.id)ack.resolve();else if(m.t==="done")done.resolve();else if(m.t==="error")failed.reject(Error("Receiver could not save direct files"))}catch{}};
    pc.onconnectionstatechange=()=>{if(["failed","closed"].includes(pc.connectionState))failed.reject(Error("Peer connection failed"))};
    const guarded=(pr,ms,message)=>timeout(Promise.race([pr,failed.promise]),ms,message);
    try{
      await pc.setLocalDescription(await pc.createOffer());await ice(pc);
      relaySignal({type:"offer",job:job.id,sdp:pc.localDescription.sdp});
      await guarded(opened.promise,18000,"Direct connection timed out");
      let bytes=0;
      for(let i=0;i<files.length;i++){
        const f=files[i], meta=job.files[i], hash=await sha(f);ack={id:meta.id,...deferred()};
        dc.send(JSON.stringify({t:"file",id:meta.id,hash}));
        for(let offset=0;offset<f.size;offset+=CHUNK){
          const until=Date.now()+15000;
          while(dc.bufferedAmount>HIGH){if(stopped||dc.readyState!=="open"||Date.now()>until)throw Error("Direct transfer interrupted");await wait(20)}
          const part=await f.slice(offset,offset+CHUNK).arrayBuffer();dc.send(part);bytes+=part.byteLength;progress(bytes,job.total);
        }
        dc.send(JSON.stringify({t:"end"}));await guarded(ack.promise,30000,"Receiver verification timed out");
      }
      dc.send(JSON.stringify({t:"finish"}));await guarded(done.promise,30000,"Direct completion timed out");
    }finally{peers.delete(job.id);pc.close()}
  }
  async function receive({msg,job,room,iceServers,signal:relaySignal,complete,retention,progress}){
    if(!available()||job.method!=="direct"||job.state!=="transferring"||job.total>64*1024*1024)return;
    if(peers.has(job.id))close(job.id);
    const pc=new RTCPeerConnection({iceServers});let aborted=false,finished=false,finalizing=false,chain=Promise.resolve(),current=null,index=0,bytes=0;const hashes={};
    const cleanup=()=>{if(!finished&&!finalizing)prune(retention,room,job.id).catch(()=>{})};
    const p={pc,role:"receiver",onAbort:()=>{aborted=true;cleanup()}};peers.set(job.id,p);
    let timer=setTimeout(()=>close(job.id),45000);
    const renew=()=>{clearTimeout(timer);timer=setTimeout(()=>close(job.id),45000)};
    pc.ondatachannel=ev=>{
      const dc=ev.channel;if(dc.label!=="scanshare-v1"){dc.close();return}dc.binaryType="arraybuffer";
      dc.onclose=()=>{clearTimeout(timer);if(!finished){aborted=true;cleanup()}if(peers.get(job.id)===p)peers.delete(job.id);pc.close()};
      const handle=async(data)=>{
        if(aborted)return;renew();
        if(typeof data!=="string"){
          if(!current||!(data instanceof ArrayBuffer)||current.loaded+data.byteLength>current.meta.size)throw Error("Invalid file data");
          current.parts.push(data);current.loaded+=data.byteLength;bytes+=data.byteLength;progress?.(job.id,bytes,job.total);return;
        }
        const m=JSON.parse(data);
        if(m.t==="file"){
          const meta=job.files[index];
          if(current||!meta||meta.id!==m.id||!/^[0-9a-f]{64}$/.test(m.hash))throw Error("Invalid file header");
          current={meta,hash:m.hash,loaded:0,parts:[]};
        }else if(m.t==="end"){
          if(!current||current.loaded!==current.meta.size)throw Error("File size mismatch");
          const b=new Blob(current.parts,{type:"application/octet-stream"});const h=await sha(b);
          if(h!==current.hash||aborted)throw Error("File checksum mismatch");
          await store({id:current.meta.id,room,job:job.id,blob:b,created:Date.now(),name:current.meta.name});
          if(aborted){cleanup();return}hashes[current.meta.id]=h;dc.send(JSON.stringify({t:"ack",id:current.meta.id}));current=null;index++;
        }else if(m.t==="finish"){
          if(current||index!==job.files.length)throw Error("Incomplete transfer");
          finalizing=true;try{await complete(job.id,hashes);finished=true}finally{finalizing=false}try{dc.send(JSON.stringify({t:"done"}))}catch{}clearTimeout(timer);
        }else throw Error("Unknown message");
      };
      dc.onmessage=e=>{chain=chain.then(()=>handle(e.data)).catch(()=>{aborted=true;try{dc.send(JSON.stringify({t:"error"}))}catch{};cleanup();close(job.id)})};
    };
    try{
      await pc.setRemoteDescription({type:"offer",sdp:msg.sdp});await pc.setLocalDescription(await pc.createAnswer());await ice(pc);
      if(!aborted)relaySignal({type:"answer",job:job.id,sdp:pc.localDescription.sdp});
    }catch(e){clearTimeout(timer);close(job.id);throw e}
  }
  return {available,send,receive,signal,close,closeAll,get,prune};
})();
