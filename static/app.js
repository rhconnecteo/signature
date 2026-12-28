const $ = id => document.getElementById(id);
let docs=[], current=null, page=1, kind="original", ink=false, drawing=false;
let placement=null, moving=false, serial=0, busy=false;
const pad=$("pad"), ctx=pad.getContext("2d");
ctx.lineWidth=4;ctx.lineCap="round";ctx.lineJoin="round";ctx.strokeStyle="#193a64";ctx.fillStyle="#193a64";
const image=$("page"), wrap=$("page-wrap"), mark=$("mark");
function notice(text,error=false){$("message").textContent=text;$("message").className=error?"error":"";$("message").hidden=!text}
async function api(url,options){const r=await fetch(url,options);if(!r.ok){let e=await r.json().catch(()=>({}));throw Error(typeof e.detail==="string"?e.detail:"Erreur HTTP "+r.status)}return r.json()}
const url=d=>"/api/documents/"+d.kind+"/"+d.id;
function switchKind(k){kind=k;document.querySelectorAll(".tab").forEach(t=>t.classList.toggle("active",t.dataset.kind===kind));renderList()}
function renderList(){$("files").replaceChildren();const rows=docs.filter(d=>d.kind===kind);if(!rows.length){const p=document.createElement("p");p.className="hint";p.textContent="Aucun document."; $("files").append(p)}rows.forEach(d=>{const b=document.createElement("button");b.className="file-row"+(current?.id===d.id?" selected":"");b.textContent=d.name;const s=document.createElement("small");s.textContent=(d.size/1024).toFixed(1)+" Ko";b.append(s);b.onclick=()=>select(d);$("files").append(b)})}
async function refresh(){try{docs=await api("/api/documents");renderList()}catch(e){notice(e.message,true)}}
async function select(d){const mine=++serial;try{const data=await api(url(d));if(mine!==serial)return;current=data;page=1;placement=null;$("signed-download").hidden=true;switchKind(d.kind);showPage()}catch(e){notice(e.message,true)}}
function showPage(){if(!current)return;placement=null;mark.hidden=true;wrap.hidden=true;$("empty").hidden=false;$("doc-name").textContent=current.name;$("doc-meta").textContent=current.kind==="signed"?"PDF signé • nouvelle version":"PDF original";$("download").hidden=false;$("download").href=url(current)+"/download";$("page-label").textContent=page+" / "+current.pages;$("prev").disabled=page===1;$("next").disabled=page===current.pages;const src=url(current)+"/page/"+page;image.onload=()=>{wrap.hidden=false;$("empty").hidden=true;update()};image.onerror=()=>{notice("Impossible d'afficher cette page.",true);update()};image.src=src;update()}
$("prev").onclick=()=>{if(page>1){page--;showPage()}};$("next").onclick=()=>{if(page<current.pages){page++;showPage()}};
$("refresh").onclick=refresh;document.querySelectorAll(".tab").forEach(b=>b.onclick=()=>switchKind(b.dataset.kind));
$("file").onchange=async e=>{const f=e.target.files[0];if(!f)return;try{notice("Importation…");const fd=new FormData();fd.append("file",f);const d=await api("/api/documents",{method:"POST",body:fd});await refresh();await select(d);notice("PDF enregistré dans PDF_originaux.")}catch(err){notice(err.message,true)}finally{e.target.value=""}};
function point(e){const r=pad.getBoundingClientRect();return [(e.clientX-r.left)*pad.width/r.width,(e.clientY-r.top)*pad.height/r.height]}
pad.onpointerdown=e=>{drawing=true;pad.setPointerCapture(e.pointerId);const [x,y]=point(e);ctx.beginPath();ctx.arc(x,y,2,0,Math.PI*2);ctx.fill();ctx.beginPath();ctx.moveTo(x,y);ink=true;update()};
pad.onpointermove=e=>{if(drawing){ctx.lineTo(...point(e));ctx.stroke();update()}};
pad.onpointerup=pad.onpointercancel=()=>{drawing=false;update()};
$("clear").onclick=()=>{ctx.clearRect(0,0,pad.width,pad.height);ink=false;update()};
const clamp=(x,a,b)=>Math.min(Math.max(x,a),b);
function dimensions(){let w=Number($("scale").value)/100;let h=w*pad.height/pad.width*image.naturalWidth/image.naturalHeight;if(h>0.9){w*=0.9/h;h=0.9}return {width:w,height:h}}
function place(e){if(!current||wrap.hidden||!ink)return;const r=wrap.getBoundingClientRect();placement={cx:(e.clientX-r.left)/r.width,cy:(e.clientY-r.top)/r.height};update()}
wrap.onpointerdown=e=>{if(!ink){notice("Dessine d'abord ta signature.",true);return}moving=true;wrap.setPointerCapture(e.pointerId);place(e)};wrap.onpointermove=e=>{if(moving)place(e)};wrap.onpointerup=wrap.onpointercancel=()=>{moving=false};
$("scale").oninput=()=>{$("size-label").textContent=$("scale").value+" %";update()};
function coordinates(){const {width,height}=dimensions();return {x:clamp(placement.cx-width/2,0,1-width),y:clamp(placement.cy-height/2,0,1-height),width,height}}
function update(){const ready=!!(current&&ink&&placement&&!wrap.hidden);mark.hidden=!ready;$("save").disabled=!ready||busy;if(ready){const p=coordinates();Object.assign(mark.style,{left:p.x*100+"%",top:p.y*100+"%",width:p.width*100+"%",height:p.height*100+"%"});mark.src=pad.toDataURL("image/png")}}
$("save").onclick=async()=>{if(busy||!placement||!ink)return;busy=true;update();try{const d=await api(url(current)+"/sign",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({page,...coordinates(),signature:pad.toDataURL("image/png")})});await refresh();await select(d);$("signed-download").href=url(d)+"/download";$("signed-download").hidden=false;notice("PDF signé enregistré. L'original est conservé.")}catch(e){notice(e.message,true)}finally{busy=false;update()}};
refresh();
