"use strict";

const steamDialog=document.querySelector("#steam-dialog");
const steamState={preview:null,busy:false,confirming:false,images:false,linkIndex:null,links:null,query:""};

function steamFrame(body){
  const focus=steamDialog.contains(document.activeElement)?document.activeElement.id:null;
  steamDialog.innerHTML=`<div class="settings-heading"><div><span class="eyebrow">FEINLIST · GAMES</span><h2 id="steam-title">Import from Steam</h2></div><button type="button" class="icon-button" data-close="steam-dialog" aria-label="Close">${icon("close")}</button></div>${body}<p id="steam-error" class="form-error" role="alert"></p>`;
  if(steamDialog.open)(focus&&document.getElementById(focus)||steamDialog.querySelector("button"))?.focus({preventScroll:true});
}

function steamBusy(busy){
  steamState.busy=busy;steamDialog.setAttribute("aria-busy",String(busy));
  for(const control of steamDialog.querySelectorAll("button,input,select")){
    if(busy){if(!("steamDisabled" in control.dataset))control.dataset.steamDisabled=String(control.disabled);control.disabled=true;}
    else if("steamDisabled" in control.dataset){control.disabled=control.dataset.steamDisabled==="true";delete control.dataset.steamDisabled;}
  }
}

async function steamAction(action){
  if(steamState.busy)return;
  steamBusy(true);
  try{await action();}
  catch(error){document.querySelector("#steam-error").textContent=error.message;steamState.confirming=false;}
  finally{steamBusy(false);}
}

async function openSteamImport(){
  if(steamDialog.open||steamState.busy)return;
  Object.assign(steamState,{preview:null,confirming:false,images:false,linkIndex:null,links:null,query:""});
  steamFrame(`<p class="settings-copy">Bring your available Steam games into your local collection.</p><div id="steam-key-setup"><p class="settings-hint">Loading local connection…</p></div><form id="steam-profile-form"><label class="field-label" for="steam-profile">Steam profile link or SteamID64</label><input id="steam-profile" type="text" maxlength="512" autocomplete="off" spellcheck="false" placeholder="steamcommunity.com/id/your-name" required><p class="settings-hint">Profile and Game details must be visible to the API. No Steam password, Steam Guard or cookies are needed.</p><button type="submit" class="primary-button" id="steam-fetch">Fetch games</button></form><p class="settings-hint">Fetching sends the entered profile identifier to Steam. Only games you confirm are stored locally: names, AppIDs, source links, chosen statuses. Missing details and official covers are completed automatically after import when enabled. Your profile and playtime are not saved or tracked. Data is provided as available, without a guarantee of completeness. Files stay on this device wherever you keep FeinList; nothing is uploaded to other services. FeinList is not affiliated with Valve. <a href="https://steamcommunity.com/dev/apiterms" data-source-provider="steam-terms">Steam Web API terms</a></p>`);
  showDialog(steamDialog);
  await steamAction(refreshSteamKey);
  if(steamDialog.open)steamDialog.querySelector("#steam-key-form:not([hidden]) input, #steam-profile")?.focus();
}

async function refreshSteamKey(){
  const settings=await callApi("get_settings"),host=steamDialog.querySelector("#steam-key-setup");
  settingsState.sources=settings.sources;if(!host)return;
  const saved=settings.sources.steam?.saved;
  host.innerHTML=`<p class="settings-hint">Steam Web API key: ${saved?"saved on this computer":"required for profile import"}. Keys are never shown or included in backups. The key is checked when you fetch games.</p><div class="settings-source-actions">${saved?'<button type="button" class="secondary-button" id="steam-key-change">Change key</button><button type="button" class="secondary-button delete-link" id="steam-key-remove">Disconnect</button>':''}<a href="#" data-source-provider="steam-keys">Get a Steam Web API key</a></div><form id="steam-key-form" ${saved?"hidden":""}><label class="field-label" for="steam-key">Steam Web API key</label><div class="import-bulk"><input id="steam-key" type="password" autocomplete="new-password" spellcheck="false" maxlength="4096" required><button type="submit" class="secondary-button">Save key</button></div></form>`;
  const fetch=steamDialog.querySelector("#steam-fetch");
  if(fetch){fetch.disabled=!saved;fetch.dataset.steamDisabled=String(!saved);}
}

document.addEventListener("click",event=>{
  if(event.target.closest("#steam-key-change")){const form=document.querySelector("#steam-key-form");form.hidden=!form.hidden;if(!form.hidden)form.querySelector("input").focus();}
  if(event.target.closest("#steam-key-remove"))void steamAction(async()=>{await callApi("save_api_key","steam",null,true);await refreshSteamKey();});
});
document.addEventListener("submit",event=>{
  if(event.target.id!=="steam-key-form")return;event.preventDefault();
  const input=document.querySelector("#steam-key"),value=input.value;
  void steamAction(async()=>{try{await callApi("save_api_key","steam",value);await refreshSteamKey();}finally{input.value="";}}).then(()=>{
    if(steamDialog.open&&steamDialog.querySelector("#steam-key-form[hidden]"))steamDialog.querySelector("#steam-profile")?.focus();
  });
});

function steamMatchOptions(row){
  if(row.state==="duplicate")return `<span class="import-row-state">Already present</span><small data-user-content>${escapeHTML(row.matches[0]?.title||"")}</small>`;
  const linked=row.link_id!==null;
  const candidates=row.matches.map(item=>`<option value="link:${item.id}" ${item.id===row.link_id?"selected":""}>Link: ${escapeHTML(item.title)}${item.release_year?` (${item.release_year})`:""}</option>`).join("");
  const selectedOutside=linked&&!row.matches.some(item=>item.id===row.link_id)?`<option value="link:${row.link_id}" selected>Link: ${escapeHTML(row.link_title)}</option>`:"";
  return `<select id="steam-match-${row.index}" data-steam-match="${row.index}" aria-label="Match for game ${row.index+1}">${row.state==="review"&&!row.decision?'<option value="pending" selected>Choose a match</option>':""}<option value="new" ${!linked&&(row.state==="new"||row.decision)?"selected":""}>${row.state==="review"?"Different game · add new":"Add new game"}</option>${candidates}${selectedOutside}<option value="search">Find existing game…</option></select>${row.state==="review"?`<small>${row.match_count} possible ${row.match_count===1?"match":"matches"}. Review before importing.</small>`:""}${linked?'<small>Existing fields and status will stay unchanged.</small>':""}`;
}

function renderSteamPreview(){
  const p=steamState.preview,c=p.counts;
  steamFrame(`<p class="settings-copy">Review games and link existing works. Steam playtime only suggests Played; it never means Completed.</p><div class="import-summary"><span>Total<strong>${p.total}</strong></span><span>New<strong>${c.new}</strong></span><span>Already present<strong>${c.duplicates}</strong></span><span>Need review<strong>${c.review}</strong></span><span>Selected<strong>${c.selected}</strong></span></div>${p.unavailable?`<p class="settings-hint">${p.unavailable} entries had no usable title and were omitted. Add unavailable games manually.</p>`:""}${!p.total?'<p class="settings-copy">Steam returned an empty accessible library. No games were added.</p>':""}<div class="import-pagination"><button type="button" class="secondary-button compact-button" data-steam-bulk="new">Select new games</button><button type="button" class="secondary-button compact-button" data-steam-bulk="none">Deselect all</button><button type="button" class="text-button" id="steam-refresh">Refresh matches</button></div><div class="import-table-wrap"><table class="import-table steam-table"><thead><tr><th>Import</th><th>Game</th><th>Steam AppID</th><th>Status</th><th>Match in FeinList</th></tr></thead><tbody>${p.rows.map(row=>`<tr data-steam-row="${row.index}"><td><input id="steam-include-${row.index}" type="checkbox" data-steam-include="${row.index}" aria-label="Include game ${row.index+1}" ${row.include?"checked":""} ${row.state==="duplicate"||(row.state==="review"&&!row.decision)?"disabled":""}></td><td class="import-work-title" data-user-content>${escapeHTML(row.title)}</td><td><a href="https://store.steampowered.com/app/${row.appid}/" data-source-provider="steam" data-source-id="${row.appid}">${row.appid}</a></td><td>${row.state==="duplicate"?escapeHTML(statusLabel(row.matches[0]?.status,"game")||text.noStatus):row.link_id!==null?escapeHTML(statusLabel(row.link_status,"game")||text.noStatus):`<select id="steam-status-${row.index}" data-steam-status="${row.index}" aria-label="Status for game ${row.index+1}">${statusOptions(row.status||"",false,"game")}</select>`}</td><td>${steamMatchOptions(row)}</td></tr>`).join("")}</tbody></table></div><div class="import-pagination"><button class="secondary-button compact-button" type="button" id="steam-previous" ${p.page===0?"disabled":""}>← Previous</button><span>${p.page+1} / ${p.pages}</span><button class="secondary-button compact-button" type="button" id="steam-next" ${p.page+1>=p.pages?"disabled":""}>Next →</button></div><label class="steam-images" ${preferences.automatic_completion!==false?"hidden":""}><input type="checkbox" id="steam-images" ${steamState.images?"checked":""}> Open vertical Steam poster finder after saving games</label><p class="settings-hint">Games are saved first. Poster checks and downloads are a separate, optional batch with progress and a Stop button. Start with 5–10 games; no artwork key is required.</p><div class="import-final"><p>To add: <strong>${c.selected-c.links}</strong> · To link: <strong>${c.links}</strong></p><div><button class="secondary-button" type="button" data-close="steam-dialog">Cancel</button><button class="primary-button" type="button" id="steam-confirm" ${c.selected?"":"disabled"}>Import ${c.selected} selected</button></div></div>`);
}

async function reviewSteam(changes=null,page=steamState.preview.page,bulk=null){
  await steamAction(async()=>{
    steamState.confirming=false;
    steamState.preview=await callApi("review_steam_import",steamState.preview.token,page,changes,bulk);
    renderSteamPreview();
  });
}

async function searchSteamLinks(index,page=0){
  await steamAction(async()=>{
    steamState.linkIndex=index;
    steamState.links=await callApi("steam_link_candidates",steamState.query,page);
    renderSteamLinks();
  });
}

function renderSteamLinks(){
  const p=steamState.links;
  steamFrame(`<button type="button" class="secondary-button" id="steam-link-back">← Back to preview</button><p class="settings-copy">Choose the existing game to attach this Steam AppID. All its fields stay unchanged.</p><form id="steam-link-form" class="steam-link-form"><input type="search" id="steam-link-query" maxlength="500" value="${escapeHTML(steamState.query)}" placeholder="Find in your games…" aria-label="Search existing games"><button type="submit" class="secondary-button">Search</button></form><div class="steam-link-results">${p.items.map(item=>`<button type="button" class="secondary-button" data-steam-link="${item.id}"><span data-user-content>${escapeHTML(item.title)}</span><small>${item.release_year||text.noYear} · ${escapeHTML(item.source_provider||"Manual")} · ${statusLabel(item.status,"game")||text.noStatus}</small></button>`).join("")||'<p class="settings-hint">No matching games in your local library.</p>'}</div><div class="import-pagination"><button type="button" class="secondary-button compact-button" id="steam-link-previous" ${p.page===0?"disabled":""}>← Previous</button><span>${p.page+1} / ${p.pages}</span><button type="button" class="secondary-button compact-button" id="steam-link-next" ${p.page+1>=p.pages?"disabled":""}>Next →</button></div>`);
}

async function confirmSteam(){
  if(steamState.busy||!steamState.preview)return;
  await steamAction(async()=>{
    const result=await callApi("confirm_steam_import",steamState.preview.token,steamState.preview.revision,true,steamState.images);
    steamState.preview=null;
    steamState.importedIds=result.item_ids;
    steamFrame(`<p class="settings-copy">Added: ${result.added}. Linked: ${result.linked}. Skipped: ${result.skipped}.</p><p class="settings-hint">Games have been saved. Automatic completion uses available sources after import when enabled. You can also use Complete information.</p><button type="button" class="primary-button" data-close="steam-dialog">Done</button>${result.item_ids.length?'<button type="button" class="secondary-button" id="enrich-steam">Complete information</button>':''}`);
    if(result.completion_job){steamDialog.close();await showImportedCollection(['game']);toast('Imported. Checking available sources for missing details and covers.');void refreshCompletion();}
    else {await loadItems();if(result.artwork_ids?.length)await openSteamArtwork(result.artwork_ids);}
  });
}

document.addEventListener("click",event=>{
  const target=event.target;
  if(target.closest("[data-open-steam-import]")){document.querySelector('#transfer-dialog').close();void openSteamImport();}
  if(!steamDialog.contains(target)||steamState.busy)return;
  const bulk=target.closest("[data-steam-bulk]");if(bulk)void reviewSteam(null,steamState.preview.page,bulk.dataset.steamBulk);
  if(target.closest("#steam-refresh"))void reviewSteam();
  if(target.closest("#steam-previous"))void reviewSteam(null,steamState.preview.page-1);
  if(target.closest("#steam-next"))void reviewSteam(null,steamState.preview.page+1);
  if(target.closest("#steam-confirm"))void confirmSteam();
  if(target.closest("#steam-link-back")){steamState.linkIndex=null;renderSteamPreview();}
  if(target.closest("#steam-link-previous"))void searchSteamLinks(steamState.linkIndex,steamState.links.page-1);
  if(target.closest("#steam-link-next"))void searchSteamLinks(steamState.linkIndex,steamState.links.page+1);
  const link=target.closest("[data-steam-link]");if(link)void reviewSteam([{index:steamState.linkIndex,link_id:Number(link.dataset.steamLink),include:true}]);
});

document.addEventListener("submit",event=>{
  if(event.target.id==="steam-profile-form"){
    event.preventDefault();const profile=document.querySelector("#steam-profile").value;
    void steamAction(async()=>{steamState.preview=await callApi("prepare_steam_import",profile);renderSteamPreview();});
  }
  if(event.target.id==="steam-link-form"){
    event.preventDefault();steamState.query=document.querySelector("#steam-link-query").value;void searchSteamLinks(steamState.linkIndex);
  }
});

document.addEventListener("change",event=>{
  const input=event.target;if(!steamDialog.contains(input)||steamState.busy)return;
  if(input.id==="steam-images"){steamState.images=input.checked;steamState.confirming=false;renderSteamPreview();}
  if(input.matches("[data-steam-include]"))void reviewSteam([{index:Number(input.dataset.steamInclude),include:input.checked}]);
  if(input.matches("[data-steam-status]"))void reviewSteam([{index:Number(input.dataset.steamStatus),status:input.value||null}]);
  if(input.matches("[data-steam-match]")){
    const index=Number(input.dataset.steamMatch);
    if(input.value==="search"){steamState.query="";void searchSteamLinks(index);}
    else if(input.value.startsWith("link:"))void reviewSteam([{index,link_id:Number(input.value.slice(5)),include:true}]);
    else if(input.value==="new")void reviewSteam([{index,link_id:null,separate:true,include:true}]);
  }
});
steamDialog.addEventListener("close",()=>{
  if(steamState.preview&&!steamState.busy)void callApi("discard_steam_import",steamState.preview.token);
  if(!steamState.busy){steamState.preview=null;steamState.query="";steamDialog.innerHTML="";}
});
