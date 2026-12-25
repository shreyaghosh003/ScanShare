"use strict";
const $=id=>document.getElementById(id);
let cfg=null, roomRecord=null, roomData=null, socket=null, wsTimer=null, pollTimer=null, generation=0, qrBlob=null, qrUrl=null, qrSlug=null;
let chosen=[], offerRecord=null, currentJob=null, sending=false, xhr=null, cancelled=false, inviteSlug=null, notified=new Set(), directProgress={};
let toastTimer=null, saved=readStore("scanshare-rooms",[]), directPreference=readStore("scanshare-direct",false);
function readStore(k,d){try{return JSON.parse(localStorage.getItem(k))??d}catch{return d}}
function writeStore(k,v){try{localStorage.setItem(k,JSON.stringify(v))}catch{}}
function el(tag,cls,txt){const e=document.createElement(tag);if(cls)e.className=cls;if(txt!==undefined)e.textContent=txt;return e}
function btn(txt,fn,cls="button"){const b=el("button",cls,txt);b.type="button";b.onclick=fn;return b}
function show(id){["home","create","receiver","sender"].forEach(x=>$(x).classList.toggle("hidden",x!==id));window.scrollTo(0,0)}
function error(msg=""){$("alert").textContent=msg;$("alert").classList.toggle("hidden",!msg)}
function toast(msg){$("toast").textContent=msg;$("toast").classList.remove("hidden");clearTimeout(toastTimer);toastTimer=setTimeout(()=>$("toast").classList.add("hidden"),4500)}
function human(n){return n<1024?n+" B":n<1024**2?(n/1024).toFixed(1)+" KiB":(n/1024**2).toFixed(1)+" MiB"}
function date(t){return new Date(t*1000).toLocaleString()}
function status(s){return {waiting:"Waiting for approval",approved:"Approved",transferring:"Transferring",completed:"Completed",rejected:"Declined",cancelled:"Cancelled",expired:"Expired"}[s]||s}
function badge(s){return el("span","pill "+s,status(s))}
function empty(txt){const e=el("div","empty");e.append(el("strong","","⇄"),el("span","",txt));return e}
function icon(name){return el("span","file-icon",(name.split(".").pop()||"FILE").slice(0,4).toUpperCase())}
async function api(path,key=null,body=undefined,method=undefined){const opts={method:method||(body===undefined?"GET":"POST"),headers:{}};if(key)opts.headers.Authorization="Bearer "+key;if(body!==undefined){opts.headers["Content-Type"]="application/json";opts.body=JSON.stringify(body)}const r=await fetch(path,opts);if(!r.ok){let d;try{d=await r.json()}catch{}throw Error(typeof d?.detail==="string"?d.detail:"Request failed ("+r.status+")")}return r}
async function json(...a){return(await api(...a)).json()}
async function copy(text){try{if(navigator.clipboard&&window.isSecureContext)await navigator.clipboard.writeText(text);else{const a=el("textarea");a.value=text;document.body.append(a);a.select();const ok=document.execCommand("copy");a.remove();if(!ok)throw Error("Copy failed")}toast("Copied to clipboard")}catch{prompt("Copy this value:",text)}}
function saveFile(blob,name){const a=el("a");const url=URL.createObjectURL(blob);a.href=url;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),30000)}
function stopConnection(){generation++;clearTimeout(wsTimer);clearInterval(pollTimer);if(socket){socket.onclose=null;socket.close();socket=null}Direct.closeAll();$("connectionDot").classList.remove("online");$("connectionText").textContent="Ready"}
function openSocket(role,id,key,apply,onSignal){stopConnection();const gen=generation;let connected=false;
  function connect(){if(gen!==generation)return;const ws=new WebSocket((location.protocol==="https:"?"wss://":"ws://")+location.host+"/ws/"+role+"/"+id);socket=ws;
    ws.onopen=()=>{ws.send(key)};
    ws.onmessage=e=>{if(gen!==generation)return;let m;try{m=JSON.parse(e.data)}catch{return}if(m.type==="snapshot"){connected=true;$("connectionDot").classList.add("online");$("connectionText").textContent="Live";apply(m.data)}else onSignal?.(m)};
    ws.onclose=e=>{if(gen!==generation)return;connected=false;$("connectionDot").classList.remove("online");$("connectionText").textContent="Polling";if(e.code!==4001)wsTimer=setTimeout(connect,1800)};
    ws.onerror=()=>ws.close();
  }
  connect();pollTimer=setInterval(async()=>{if(gen!==generation||connected)return;try{const data=await json(role==="receiver"?"/api/rooms/"+id:"/api/jobs/"+id,key);if(gen===generation)apply(data)}catch(e){if(gen===generation)error(e.message)}},2300);
}
function relaySignal(m){if(!socket||socket.readyState!==WebSocket.OPEN)throw Error("Signal connection unavailable");socket.send(JSON.stringify(m))}
function home(){stopConnection();roomRecord=null;roomData=null;error();show("home");renderSaved();renderSent()}
document.querySelectorAll("[data-home]").forEach(b=>b.onclick=home);
function rememberSent(j,key){let h=readStore("scanshare-sent",[]);h=[{id:j.id,key,name:$("sendTitle").textContent||"Receiver",state:j.state,total:j.total,created:j.created},...h.filter(x=>x.id!==j.id)].slice(0,30);writeStore("scanshare-sent",h)}
async function renderSent(){const root=$("sentHistory");const h=readStore("scanshare-sent",[]);root.replaceChildren();if(!h.length){root.append(empty("No sent transfers on this browser yet."));return}for(const item of h){const r=el("div","job"),line=el("div","row"),info=el("div","job-title");info.append(el("strong","",item.name),el("span","",human(item.total)+" · "+date(item.created)));let b=badge(item.state);line.append(info,b);r.append(line);root.append(r);try{const j=await json("/api/jobs/"+item.id,item.key);b.textContent=status(j.state);b.className="pill "+j.state;if(["waiting","approved","transferring"].includes(j.state))r.append(btn("Cancel request",async()=>{try{await json("/api/jobs/"+item.id+"/cancel",item.key,{});renderSent()}catch(e){error(e.message)}},"button danger small"))}catch{b.textContent="Expired / unavailable"}}}
$("clearSent").onclick=()=>{writeStore("scanshare-sent",[]);renderSent()};
function renderSaved(){const root=$("savedRooms");root.replaceChildren();if(!saved.length){root.append(empty("No receivers created on this browser yet."));return}for(const r of saved){const row=el("div","job");const info=el("div","job-title");info.append(el("strong","",r.name),el("span","",r.mode==="permanent"?"Permanent QR":"Temporary QR"));row.append(info,btn("Open",()=>enterRoom(r),"button secondary small"));root.append(row)}}
$("homeSend").onclick=()=>{$("joinPanel").hidden=false;$("joinLink").focus()};
$("homeReceive").onclick=()=>{error();show("create")};
$("recoverButton").onclick=()=>{$("recoverPanel").hidden=!$("recoverPanel").hidden};
$("joinForm").onsubmit=e=>{e.preventDefault();try{const u=new URL($("joinLink").value);if(!["http:","https:"].includes(u.protocol)||u.username||u.password||!/^\/send\/[A-Za-z0-9_-]+$/.test(u.pathname))throw Error("Paste a valid ScanShare receiver link.");location.href=u.origin+u.pathname}catch(e){error(e.message)}};
$("recoverForm").onsubmit=async e=>{e.preventDefault();try{const r=JSON.parse($("recoveryInput").value);if(!r.id||!r.key)throw Error("Invalid recovery key");const d=await json("/api/rooms/"+r.id,r.key);saveRoom({...d.room,key:r.key});await enterRoom({...d.room,key:r.key})}catch(e){error(e.message)}};
document.querySelectorAll('input[name="mode"]').forEach(r=>r.onchange=()=>{$("durationWrap").hidden=document.querySelector('input[name="mode"]:checked').value!=="temporary"});
function saveRoom(r){saved=[{id:r.id,key:r.key,name:r.name,mode:r.mode},...saved.filter(x=>x.id!==r.id)];writeStore("scanshare-rooms",saved)}
$("roomForm").onsubmit=async e=>{e.preventDefault();error();const b=e.submitter;b.disabled=true;try{const mode=document.querySelector('input[name="mode"]:checked').value;const d=await json("/api/rooms",null,{name:$("roomName").value,mode,minutes:Number($("duration").value)});const r={...d.room,key:d.key};saveRoom(r);await enterRoom(r)}catch(e){error(e.message)}finally{b.disabled=false}};
async function enterRoom(r){try{stopConnection();error();roomRecord=r;roomData=await json("/api/rooms/"+r.id,r.key);notified=new Set();qrSlug=null;show("receiver");$("directToggle").checked=directPreference&&Direct.available();$("directToggle").disabled=!Direct.available();$("directAvailability").textContent=Direct.available()?"Direct mode keeps received bytes in this browser's local storage.":"Direct mode requires HTTPS (or localhost) and a compatible browser. Relay works over local HTTP.";applyRoom(roomData);openSocket("receiver",r.id,r.key,applyRoom,receiverSignal)}catch(e){error(e.message)}}
function applyRoom(data){if(!roomRecord||data.room.id!==roomRecord.id)return;roomData=data;const r=data.room;const jobs=data.jobs;
  $("receiverName").textContent=r.name;$("receiverInfo").textContent=(r.mode==="permanent"?"Permanent receiver":"Temporary receiver until "+date(r.expires));$("roomState").textContent=r.open?"Active":"Paused / expired";$("roomState").className="pill "+(r.open?"active":"waiting");$("roomLink").textContent=r.url;$("pauseRoom").textContent=r.open?"Pause QR":"Resume QR";
  if(qrSlug!==r.slug){qrSlug=r.slug;loadQR(r.slug).catch(e=>error(e.message))}
  $("pendingCount").textContent=jobs.filter(j=>j.state==="waiting").length;$("activeCount").textContent=jobs.filter(j=>["approved","transferring"].includes(j.state)).length;$("receivedCount").textContent=jobs.filter(j=>j.state==="completed").length;
  const active=jobs.filter(j=>["waiting","approved","transferring"].includes(j.state)).reverse();const history=jobs.filter(j=>!active.includes(j));
  for(const j of jobs){if(j.state==="waiting"&&!notified.has(j.id)){notified.add(j.id);toast("Incoming request from "+j.sender)}if(j.method==="relay"||["rejected","cancelled","expired"].includes(j.state)){Direct.close(j.id);delete directProgress[j.id]}}
  $("incoming").replaceChildren(...(active.length?active.map(j=>jobCard(j)): [empty("No incoming requests. Share your QR to get started.")]));
  $("history").replaceChildren(...(history.length?history.map(jobCard):[empty("Completed and declined transfers will appear here.")]));
}
async function loadQR(slug){const r=roomRecord;if(!r)return;const b=await(await api("/api/rooms/"+r.id+"/qr",r.key)).blob();if(roomRecord?.id!==r.id||qrSlug!==slug)return;qrBlob=b;if(qrUrl)URL.revokeObjectURL(qrUrl);qrUrl=URL.createObjectURL(b);$("qr").src=qrUrl}
function jobCard(j){const d=el("article","job"),title=el("div","job-title"),row=el("div","row");title.append(el("strong","",j.sender),el("span","",j.files.length+" file(s) · "+human(j.total)+" · "+date(j.created)));row.append(title,badge(j.state));d.append(row);
  for(const f of j.files){const r=el("div","file-row"),info=el("div","file-details");info.append(el("strong","",f.name),el("small","",human(f.size)));r.append(icon(f.name),info);
    if(j.state==="completed"){r.append(btn("Preview",()=>viewFile(j,f),"button secondary small"),btn("Save",()=>downloadFile(j,f),"button small"))}else if(f.uploaded)r.append(el("span","pill active","Uploaded"));d.append(r)}
  if(j.state==="waiting"){const a=el("div","button-row");a.append(btn("Decline",()=>decision(j,false),"button danger"),btn("Accept",()=>decision(j,true)));d.append(a)}
  if(j.state==="approved"||j.state==="transferring"){const p=el("progress");p.id="progress-"+j.id;p.max=Math.max(1,j.total);p.value=j.method==="direct"?(directProgress[j.id]||0):j.received||0;d.append(p,el("p","muted small",j.method==="direct"?"Direct WebRTC":j.method==="relay"?"Self-hosted relay · "+human(p.value)+" received":"Waiting for sender to start"),btn("Cancel transfer",()=>cancelReceiver(j),"button danger small"))}
  if(j.state==="completed")d.append(el("p","muted small",j.method==="direct"?"Direct · saved in this browser":"Relay · available for "+cfg.retention_hours+" hours"));
  return d;
}
async function decision(j,accept){try{error();await json("/api/rooms/"+roomRecord.id+"/jobs/"+j.id+"/decision",roomRecord.key,{accept,direct:accept&&$("directToggle").checked&&Direct.available()});applyRoom(await json("/api/rooms/"+roomRecord.id,roomRecord.key))}catch(e){error(e.message)}}
async function cancelReceiver(j){try{await json("/api/rooms/"+roomRecord.id+"/jobs/"+j.id+"/cancel",roomRecord.key,{});Direct.close(j.id);applyRoom(await json("/api/rooms/"+roomRecord.id,roomRecord.key))}catch(e){error(e.message)}}
async function receiverSignal(m){if(m.type!=="offer"){Direct.signal(m);return}try{const rec=roomRecord;if(!rec)return;const fresh=await json("/api/rooms/"+rec.id,rec.key);const job=fresh.jobs.find(j=>j.id===m.job);if(!job||roomRecord?.id!==rec.id||!$("directToggle").checked)return;await Direct.receive({msg:m,job,room:rec.id,iceServers:cfg.ice,signal:relaySignal,retention:cfg.retention_hours,complete:(jid,hashes)=>json("/api/rooms/"+rec.id+"/jobs/"+jid+"/direct-complete",rec.key,{hashes}),progress:(jid,n)=>{directProgress[jid]=n;const bar=$("progress-"+jid);if(bar)bar.value=n}})}catch(e){toast("Direct connection unavailable; sender can use relay.")}}
$("copyLink").onclick=()=>copy(roomData.room.url);
$("downloadQR").onclick=()=>{if(qrBlob)saveFile(qrBlob,"ScanShare-QR.svg")};
$("settingsButton").onclick=()=>{$("settingsPanel").classList.remove("hidden");$("settingsPanel").scrollIntoView({behavior:"smooth"})};
$("closeSettings").onclick=()=>$("settingsPanel").classList.add("hidden");
$("directToggle").onchange=()=>{directPreference=$("directToggle").checked;writeStore("scanshare-direct",directPreference)};
$("recoveryKey").onclick=()=>copy(JSON.stringify({id:roomRecord.id,key:roomRecord.key}));
async function control(action){try{const r=roomRecord;await json("/api/rooms/"+r.id+"/control",r.key,{action});if(action==="delete"){saved=saved.filter(x=>x.id!==r.id);writeStore("scanshare-rooms",saved);await Direct.prune(cfg.retention_hours,r.id).catch(()=>{});home()}else applyRoom(await json("/api/rooms/"+r.id,r.key))}catch(e){error(e.message)}}
$("pauseRoom").onclick=()=>control(roomData.room.open?"pause":"resume");
$("rotateRoom").onclick=()=>{if(confirm("Replace the QR link? Old printed QR codes will stop working."))control("rotate")};
$("deleteRoom").onclick=()=>{if(confirm("Delete this receiver and its received files? This cannot be undone."))control("delete")};
async function directBlob(f){const rec=await Direct.get(f.id);if(!rec)throw Error("This direct file is stored in the original receiver browser, or its retention period expired.");return rec.blob}
async function downloadFile(j,f){try{if(j.method==="direct"){saveFile(await directBlob(f),f.name);return}const r=await json("/api/rooms/"+roomRecord.id+"/jobs/"+j.id+"/files/"+f.id+"/ticket",roomRecord.key,{});const a=el("a");a.href=r.url;a.download=f.name;document.body.append(a);a.click();a.remove()}catch(e){error(e.message)}}
let previewURL=null;
async function viewFile(j,f){try{let blob,txt;const ext=f.name.split(".").pop().toLowerCase();const imgTypes={png:"image/png",jpg:"image/jpeg",jpeg:"image/jpeg",webp:"image/webp",gif:"image/gif"};const texts=["txt","csv","md","json","log","xml"];
  if(j.method==="direct"){const b=await directBlob(f);if(imgTypes[ext]&&b.size<=15*1024*1024)blob=new Blob([b],{type:imgTypes[ext]});else if(texts.includes(ext))txt=await b.slice(0,65536).text();else throw Error("Preview supports common images and text; save other files to open them.")}
  else{const r=await api("/api/rooms/"+roomRecord.id+"/jobs/"+j.id+"/files/"+f.id+"/preview",roomRecord.key);if(r.headers.get("content-type").includes("application/json"))txt=(await r.json()).text;else blob=await r.blob()}
  $("previewTitle").textContent=f.name;$("previewContent").replaceChildren();if(blob){previewURL=URL.createObjectURL(blob);const img=el("img");img.src=previewURL;img.alt=f.name;$("previewContent").append(img)}else $("previewContent").append(el("pre","",txt));$("previewDialog").showModal()
}catch(e){error(e.message)}}
$("previewClose").onclick=()=>$("previewDialog").close();$("previewDialog").onclose=()=>{if(previewURL)URL.revokeObjectURL(previewURL);previewURL=null;$("previewContent").replaceChildren()};
async function senderPage(slug){inviteSlug=slug;show("sender");try{const invite=await json("/api/invite/"+slug);$("sendTitle").textContent="Send to "+invite.name;$("sendSubtitle").textContent="Select the files you want to send."}catch(e){error(e.message);$("sendTitle").textContent="Receiver unavailable";$("sendForm").classList.add("hidden")}}
function renderFiles(){const root=$("fileList");root.replaceChildren();chosen.forEach((f,i)=>{const r=el("div","file-row"),info=el("div","file-details");info.append(el("strong","",f.name),el("small","",human(f.size)));r.append(icon(f.name),info,btn("Remove",()=>{chosen.splice(i,1);renderFiles()},"text-button"));root.append(r)});$("requestButton").disabled=!chosen.length}
function addFiles(list){error();for(const f of list){if(f.size>cfg.max_file){error(f.name+" exceeds the per-file limit.");continue}if(chosen.length>=cfg.max_files||chosen.reduce((n,x)=>n+x.size,0)+f.size>cfg.max_total){error("Request size or file count limit reached.");break}chosen.push(f)}renderFiles()}
$("fileInput").onchange=e=>{addFiles(e.target.files);e.target.value=""};
$("dropzone").ondragover=e=>{e.preventDefault();$("dropzone").classList.add("drag")};$("dropzone").ondragleave=()=>$("dropzone").classList.remove("drag");$("dropzone").ondrop=e=>{e.preventDefault();$("dropzone").classList.remove("drag");addFiles(e.dataTransfer.files)};
$("sendForm").onsubmit=async e=>{e.preventDefault();if(!chosen.length)return;error();$("requestButton").disabled=true;try{const d=await json("/api/invite/"+inviteSlug+"/offer",null,{name:$("senderName").value,files:chosen.map(f=>({name:f.name,size:f.size}))});offerRecord=d;currentJob=d.job;rememberSent(d.job,d.key);cancelled=false;$("sendForm").classList.add("hidden");$("sendStatus").classList.remove("hidden");applySender(d.job);openSocket("sender",d.job.id,d.key,applySender,m=>Direct.signal(m))}catch(e){error(e.message);$("requestButton").disabled=false}};
function progress(n,total){const p=total?Math.min(100,Math.round(n/total*100)):100;$("sendProgress").value=p;$("progressText").textContent=p+"% · "+human(n)+" / "+human(total)}
function applySender(j){currentJob=j;if(offerRecord)rememberSent(j,offerRecord.key);$("sendBadge").className="pill "+j.state;$("sendBadge").textContent=status(j.state);$("sendState").textContent=status(j.state);
  const terminal=["completed","rejected","cancelled","expired"].includes(j.state);$("cancelSend").classList.toggle("hidden",terminal);$("anotherSend").classList.toggle("hidden",!terminal);
  if(j.state==="waiting")$("sendMessage").textContent="The receiver must accept before files are sent. Keep this page open.";
  if(j.state==="approved"&&!sending&&!cancelled){$("sendMessage").textContent="Receiver accepted. Starting transfer…";transfer()}
  if(j.state==="transferring")$("sendMessage").textContent="Keep this page open while your files transfer.";
  if(terminal){$("retrySend").classList.add("hidden");if(j.state==="completed"){progress(j.total,j.total);$("sendMessage").textContent="Your files are ready for the receiver to save."}else $("sendMessage").textContent="This request has ended.";if(j.state!=="completed"){cancelled=true;if(xhr)xhr.abort();Direct.close(j.id)}}
}
function putFile(j,f,meta,offset){return new Promise((resolve,reject)=>{const x=new XMLHttpRequest();xhr=x;x.open("PUT","/api/jobs/"+j.id+"/files/"+meta.id);x.setRequestHeader("Authorization","Bearer "+offerRecord.key);x.upload.onprogress=e=>progress(offset+e.loaded,j.total);x.onload=()=>{xhr=null;if(x.status>=200&&x.status<300)resolve();else{let msg="Upload failed ("+x.status+")";try{msg=JSON.parse(x.responseText).detail||msg}catch{}reject(Error(msg))}};x.onerror=()=>{xhr=null;reject(Error("Network interrupted. Retrying is safe for completed files."))};x.onabort=()=>{xhr=null;reject(Error("Upload cancelled"))};x.send(f)})}
async function transfer(forceRelay=false){if(sending||cancelled||!offerRecord)return;sending=true;error();$("retrySend").classList.add("hidden");let j=currentJob;try{j=await json("/api/jobs/"+j.id,offerRecord.key);if(j.state==="completed"){applySender(j);return}
  if(!forceRelay&&j.direct_allowed&&j.total<=cfg.direct_max&&Direct.available()&&socket?.readyState===WebSocket.OPEN&&j.method!=="relay"){
    try{await json("/api/jobs/"+j.id+"/begin",offerRecord.key,{method:"direct"});$("transferMethod").textContent="Trying direct WebRTC";await Direct.send({job:j,files:chosen,iceServers:cfg.ice,signal:relaySignal,progress});applySender(await json("/api/jobs/"+j.id,offerRecord.key));return}catch(e){if(cancelled)return;try{relaySignal({type:"abort",job:j.id})}catch{};const fresh=await json("/api/jobs/"+j.id,offerRecord.key);if(fresh.state==="completed"){applySender(fresh);return}toast("Direct connection unavailable. Using your ScanShare server.")}
  }
  if(cancelled)return;await json("/api/jobs/"+j.id+"/begin",offerRecord.key,{method:"relay"});j=await json("/api/jobs/"+j.id,offerRecord.key);$("transferMethod").textContent="Self-hosted relay";let offset=0;
  for(let i=0;i<chosen.length;i++){if(cancelled)return;const f=j.files[i];if(!f.uploaded)await putFile(j,chosen[i],f,offset);offset+=f.size;progress(offset,j.total)}
  applySender(await json("/api/jobs/"+j.id,offerRecord.key));
}catch(e){if(!cancelled){error(e.message);$("retrySend").classList.remove("hidden")}}finally{sending=false}}
$("retrySend").onclick=()=>transfer(true);
$("cancelSend").onclick=async()=>{try{await json("/api/jobs/"+offerRecord.job.id+"/cancel",offerRecord.key,{});cancelled=true;if(xhr)xhr.abort();Direct.close(offerRecord.job.id);applySender(await json("/api/jobs/"+offerRecord.job.id,offerRecord.key))}catch(e){error(e.message)}};
$("anotherSend").onclick=()=>location.reload();
(async()=>{try{cfg=await json("/api/config");Direct.prune(cfg.retention_hours).catch(()=>{});if("serviceWorker" in navigator&&window.isSecureContext)navigator.serviceWorker.register("/sw.js").catch(()=>{});const m=location.pathname.match(/^\/send\/([A-Za-z0-9_-]+)$/);if(m)await senderPage(m[1]);else home()}catch(e){show("home");error("ScanShare server is unavailable: "+e.message)}})();
