"use strict";

const artworkDialog=document.querySelector("#steam-artwork-dialog");
const artworkState={listing:null,jobs:null,selection:new Set(),batch:null,busy:false,running:false,generation:0,limit:5,confirm:null};

function artworkFrame(body){
  const focus=artworkDialog.contains(document.activeElement)?document.activeElement.id:null;
  artworkDialog.innerHTML=`<div class="settings-heading"><div><span class="eyebrow">FEINLIST · STEAM ARTWORK</span><h2 id="steam-artwork-title">Steam posters</h2></div><button type="button" class="icon-button" data-close="steam-artwork-dialog" aria-label="Close">${icon("close")}</button></div>${body}<p id="artwork-error" class="form-error" role="alert"></p>`;
  if(artworkDialog.open)(focus&&document.getElementById(focus)||artworkDialog.querySelector("button"))?.focus({preventScroll:true});
}
function artworkBusy(value){
  artworkState.busy=value;
  for(const input of artworkDialog.querySelectorAll("button,input,select"))if(!input.matches("[data-close],#artwork-stop")){
    if(value){if(!("artworkDisabled" in input.dataset))input.dataset.artworkDisabled=String(input.disabled);input.disabled=true;}
    else if("artworkDisabled" in input.dataset){input.disabled=input.dataset.artworkDisabled==="true";delete input.dataset.artworkDisabled;}
  }
}
async function artworkAction(action){
  if(artworkState.busy)return;
  artworkBusy(true);
  try{await action();}
  catch(error){
    if(artworkState.running){artworkState.running=false;if(artworkDialog.open&&artworkState.batch)renderArtworkBatch();}
    const note=document.querySelector("#artwork-error");if(note)note.textContent=error.message;
  }
  finally{artworkBusy(false);}
}
async function openSteamArtwork(ids=null){
  if(artworkDialog.open||artworkState.busy)return;
  ++artworkState.generation;
  Object.assign(artworkState,{batch:null,running:false,confirm:null,selection:new Set()});
  artworkFrame('<p class="settings-copy">Finding Steam games without covers…</p>');showDialog(artworkDialog);
  await artworkAction(async()=>{
    const [listing,jobs]=await Promise.all([callApi("steam_artwork_items"),callApi("steam_artwork_jobs")]);
    const scope=ids?new Set(ids):null;
    Object.assign(artworkState,{listing,jobs,selection:new Set(listing.ids.filter(id=>!scope||scope.has(id)).slice(0,5))});
    if(artworkDialog.open)renderArtworkSelection();
  });
}
function renderArtworkSelection(){
  const s=artworkState,p=s.listing;
  artworkFrame(`<p class="settings-copy">Add genuine vertical Steam Library Capsules using saved AppIDs. Existing covers and intentional removals are protected. No API key or repeat library import is needed.</p><p class="settings-hint">Start with 5–10 games. Creating a batch makes no network requests. First check availability, then confirm a download. Artwork is validated at full size; banners and icons are rejected.</p><div class="import-pagination"><button type="button" class="secondary-button compact-button" id="artwork-select-all">Select all without covers</button><button type="button" class="secondary-button compact-button" id="artwork-select-none">Deselect all</button><span>${s.selection.size} selected · ${p.total} eligible games</span></div><div class="import-table-wrap"><table class="import-table"><thead><tr><th>Select</th><th>Game</th><th>Steam AppID</th></tr></thead><tbody>${p.items.map(item=>`<tr><td><input type="checkbox" data-artwork-select="${item.id}" aria-label="Select ${escapeHTML(item.title)}" ${s.selection.has(item.id)?"checked":""}></td><td data-user-content>${escapeHTML(item.title)}</td><td>${item.appid}</td></tr>`).join("")}</tbody></table></div><div class="import-pagination"><button type="button" class="secondary-button compact-button" id="artwork-items-previous" ${p.page===0?"disabled":""}>← Previous</button><span>${p.page+1} / ${p.pages}</span><button type="button" class="secondary-button compact-button" id="artwork-items-next" ${p.page+1>=p.pages?"disabled":""}>Next →</button><button type="button" class="primary-button" id="artwork-create" ${s.selection.size?"":"disabled"}>Create batch</button></div><h3>Saved batches</h3><p class="settings-hint">Completed images are kept. Opening a batch never starts requests.</p>${s.jobs.jobs.map(job=>`<button type="button" class="secondary-button artwork-saved" data-artwork-job="${job.id}">${escapeHTML(job.created_at.slice(0,16).replace("T"," "))} · ${job.total} games · Open</button>`).join("")||'<p class="settings-hint">No saved batches.</p>'}<div class="import-pagination"><button type="button" class="secondary-button compact-button" id="artwork-jobs-previous" ${s.jobs.page===0?"disabled":""}>← Previous</button><span>${s.jobs.page+1} / ${s.jobs.pages}</span><button type="button" class="secondary-button compact-button" id="artwork-jobs-next" ${s.jobs.page+1>=s.jobs.pages?"disabled":""}>Next →</button></div>`);
}
const artworkLabels={pending:"Not checked",checking:"Checking…",available:"Available",downloading:"Downloading…",cached:"Cached · ready to save",done:"Saved locally",missing:"Unavailable",invalid:"Unsuitable image",error:"Retry needed",skipped:"Protected / changed"};
function renderArtworkBatch(){
  const s=artworkState,p=s.batch,c=p.counts;
  const checked=p.total-(c.pending||0)-(c.checking||0),saved=c.done||0;
  const remaining=(c.pending||0)+(c.checking||0)+(c.available||0)+(c.downloading||0)+(c.cached||0);
  artworkFrame(`<p class="settings-copy">${s.running?(p.phase==="check"?"Checking public Steam resources…":"Downloading and validating vertical posters…"):c.error?"Batch paused after an error. Review the result and retry when ready.":remaining?"Batch paused. Continue when you are ready.":"Batch finished. Results are saved on this computer."}</p><div class="import-summary"><span>Total<strong>${p.total}</strong></span><span>Checked<strong>${checked}</strong></span><span>Available<strong>${(c.available||0)+(c.cached||0)}</strong></span><span>Saved<strong>${saved}</strong></span><span>Unavailable / review<strong>${(c.missing||0)+(c.invalid||0)+(c.error||0)+(c.skipped||0)}</strong></span></div><progress id="artwork-progress" max="${p.total||1}" value="${p.phase==="download"?saved+(c.invalid||0)+(c.missing||0)+(c.skipped||0):checked}"></progress><p id="artwork-current" class="settings-hint" role="status">${s.running?"One game at a time. Stop keeps completed results.":"No requests are running from this window. Completed posters will not be downloaded again."}</p><div class="import-bulk"><label>Games in next batch<input id="artwork-limit" type="number" min="1" max="100" value="${s.limit}"></label><button type="button" class="secondary-button" id="artwork-check" ${c.pending?"":"disabled"}>Check availability</button><button type="button" class="primary-button" id="artwork-download" ${(c.available||0)+(c.cached||0)?"":"disabled"}>Download available posters</button><button type="button" class="secondary-button" id="artwork-stop" ${s.running?"":"disabled"}>Stop</button></div>${s.confirm?`<p class="import-confirmation">${s.confirm==="check"?"Check":"Download"} up to ${s.limit} games. Each game may use several requests to official Steam resources. Existing data is preserved.</p><button type="button" class="primary-button" id="artwork-confirm-run">Confirm ${s.confirm==="check"?"check":"download"}</button>`:""}<div class="import-table-wrap"><table class="import-table"><thead><tr><th>Game</th><th>AppID</th><th>Result</th></tr></thead><tbody>${p.rows.map(row=>`<tr><td class="import-work-title" data-user-content>${escapeHTML(row.title)}</td><td>${row.appid}</td><td>${artworkLabels[row.state]||escapeHTML(row.state)}${row.size?` · ${Math.ceil(row.size/1024)} KB`:""}<small class="artwork-note">${escapeHTML(row.message)}</small></td></tr>`).join("")}</tbody></table></div><div class="import-pagination"><button type="button" class="secondary-button compact-button" id="artwork-previous" ${p.page===0?"disabled":""}>← Previous</button><span>${p.page+1} / ${p.pages}</span><button type="button" class="secondary-button compact-button" id="artwork-next" ${p.page+1>=p.pages?"disabled":""}>Next →</button><button type="button" class="text-button" id="artwork-retry" ${(c.error||0)+(c.invalid||0)?"":"disabled"}>Retry failed / unsuitable images</button><button type="button" class="text-button" id="artwork-choose">Choose other games</button></div><p class="settings-hint">Availability checks inspect public asset descriptions and response headers. Actual file format, size, 2:3 proportions and decoding are checked during the confirmed download. If a full-size poster is missing, the FeinList placeholder stays.</p>`);
  if(s.running)artworkBusy(true);
}
async function runArtwork(){
  const s=artworkState;if(s.busy||!s.confirm)return;
  const phase=s.confirm,generation=s.generation;s.confirm=null;s.running=true;
  await artworkAction(async()=>{
    s.batch=await callApi("resume_steam_artwork",s.batch.id,phase,s.limit,true);
    while(s.running&&generation===s.generation&&artworkDialog.open&&s.batch.state==="active"){
      renderArtworkBatch();
      const next=s.batch.rows.find(row=>phase==="check"?row.state==="pending":["available","cached"].includes(row.state));
      document.querySelector("#artwork-current").textContent=next?`${phase==="check"?"Checking":"Downloading"}: ${next.title} · AppID ${next.appid}`:"Processing the next game…";
      s.batch=await callApi("next_steam_artwork",s.batch.id,s.batch.page);
    }
    s.running=false;
    if(generation===s.generation&&artworkDialog.open)renderArtworkBatch();
    await loadItems();
  });
  s.running=false;
}
async function stopArtwork(){
  const s=artworkState;s.running=false;
  if(!s.batch)return;
  const note=document.querySelector("#artwork-current");if(note)note.textContent="Stopping the optional download. Completed results are kept…";
  try{
    const batch=await callApi("pause_steam_artwork",s.batch.id);
    if(!s.busy&&artworkDialog.open){s.batch=batch;renderArtworkBatch();}
  }catch(error){if(note?.isConnected)note.textContent=error.message;}
}
async function artworkPage(page,kind="batch"){
  await artworkAction(async()=>{
    if(kind==="batch"){artworkState.batch=await callApi("get_steam_artwork",artworkState.batch.id,page);renderArtworkBatch();}
    else if(kind==="items"){artworkState.listing=await callApi("steam_artwork_items",page);renderArtworkSelection();}
    else{artworkState.jobs=await callApi("steam_artwork_jobs",page);renderArtworkSelection();}
  });
}
document.addEventListener("click",event=>{
  const target=event.target,s=artworkState;
  if(target.closest("#steam-posters"))void openSteamArtwork();
  if(!artworkDialog.contains(target))return;
  if(target.closest("#artwork-stop")){void stopArtwork();return;}
  if(s.busy)return;
  if(target.closest("#artwork-select-all")){s.selection=new Set(s.listing.ids);renderArtworkSelection();}
  if(target.closest("#artwork-select-none")){s.selection.clear();renderArtworkSelection();}
  if(target.closest("#artwork-create"))void artworkAction(async()=>{s.batch=await callApi("create_steam_artwork",[...s.selection],true);renderArtworkBatch();});
  const job=target.closest("[data-artwork-job]");if(job)void artworkAction(async()=>{s.batch=await callApi("get_steam_artwork",job.dataset.artworkJob);s.confirm=null;renderArtworkBatch();});
  if(target.closest("#artwork-check,#artwork-download")){
    s.limit=Math.max(1,Math.min(100,Number(document.querySelector("#artwork-limit").value)||5));
    s.confirm=target.closest("#artwork-check")?"check":"download";renderArtworkBatch();
  }
  if(target.closest("#artwork-confirm-run"))void runArtwork();
  if(target.closest("#artwork-previous"))void artworkPage(s.batch.page-1);
  if(target.closest("#artwork-next"))void artworkPage(s.batch.page+1);
  if(target.closest("#artwork-items-previous"))void artworkPage(s.listing.page-1,"items");
  if(target.closest("#artwork-items-next"))void artworkPage(s.listing.page+1,"items");
  if(target.closest("#artwork-jobs-previous"))void artworkPage(s.jobs.page-1,"jobs");
  if(target.closest("#artwork-jobs-next"))void artworkPage(s.jobs.page+1,"jobs");
  if(target.closest("#artwork-retry"))void artworkAction(async()=>{s.batch=await callApi("retry_steam_artwork",s.batch.id);renderArtworkBatch();});
  if(target.closest("#artwork-choose"))void artworkAction(async()=>{s.listing=await callApi("steam_artwork_items");s.jobs=await callApi("steam_artwork_jobs");s.batch=null;s.selection=new Set(s.listing.ids.slice(0,5));s.confirm=null;renderArtworkSelection();});
});
document.addEventListener("change",event=>{
  if(event.target.matches("[data-artwork-select]")){
    const id=Number(event.target.dataset.artworkSelect);if(event.target.checked)artworkState.selection.add(id);else artworkState.selection.delete(id);renderArtworkSelection();
  }
});
artworkDialog.addEventListener("close",()=>{
  ++artworkState.generation;artworkState.confirm=null;
  if(artworkState.running||artworkState.batch?.state==="active")void stopArtwork();
});
