"use strict";

function importMethods(scope=null,shortcut=false){
  return `<div class="import-methods">${scope!=="game"?'<div class="library-method"><h5>Screen</h5><p>Kinopoisk, IMDb or another CSV / TSV list.</p><button type="button" class="secondary-button" data-import-library="screen_csv">Choose file</button></div>':""}${scope!=="screen"?`<div class="library-method"><h5>Games</h5><p>Playnite, GOG Galaxy or another CSV / TSV list.</p><div class="library-actions"><button type="button" class="secondary-button" data-import-library="game_csv">Choose file</button><button type="button" class="secondary-button" data-open-steam-import ${shortcut?'':'id="import-steam"'}>Steam library</button><button type="button" class="secondary-button" data-open-title-import ${shortcut?'':'id="import-titles"'}>Text list</button></div></div>`:""}</div>`;
}

function openLibraryImport(){
  const dialog=document.querySelector('#transfer-dialog');
  if(transferState.busy||dialog.open)return;
  transferState.preview=null;
  const scope=appState.route==='games'?'game':screenRoute()?'screen':null;
  const hints=[];
  if(scope!=='game'&&!settingsState.sources.omdb?.saved&&!settingsState.sources.tmdb?.saved)hints.push('Movie details need OMDb or TMDB. TV series can use TVmaze without a key.');
  if(scope!=='screen'&&!settingsState.sources.rawg?.saved)hints.push('Game details use saved Steam IDs; titles alone need RAWG.');
  dialog.innerHTML=importHeading('Import collection')+'<p class="settings-copy">Choose your list and review it once before importing.</p>'+importMethods(scope,true)+`<p class="settings-hint">${preferences.automatic_completion!==false?'Missing details and official covers are completed in the background using available sources. Uncertain matches stay for review.':'Automatic completion is off. You can fill missing details later from the collection.'}</p>${preferences.automatic_completion!==false&&hints.length?'<p class="settings-hint">'+hints.join(' ')+' Import itself works offline.</p>':''}<p id="import-error" class="form-error" role="alert"></p>`;
  showDialog(dialog);
}

async function showImportedCollection(categories){
  document.querySelector('#settings-dialog').close();
  const games=categories.every(value=>value==='game'),screen=categories.every(value=>value!=='game');
  const destination=games?'games':screen?'screen':'home';
  appState.query='';appState.status='all';appState.sort='added';
  history.replaceState(null,'','#'+destination);
  await route();
}

function transferSettings() {
  return `<h3>Library</h3><p class="settings-copy">Import works, complete their details and keep a backup.</p>
    <label class="steam-images"><input type="checkbox" id="automatic-completion-enabled" ${preferences.automatic_completion!==false?'checked':''}> Automatically complete missing details</label><p class="settings-hint">After importing or adding works, use available catalogs for missing details and official covers. Titles and saved IDs are sent to those sources. Your edits and poster choices stay protected.</p>
    <details class="transfer-operation library-section" name="library-section"><summary><span><h4>Import collection</h4><span>Bring works from a file or Steam.</span></span></summary>${importMethods()}<p>Review before importing. Existing works are kept.</p></details>
    <details class="transfer-operation library-section" name="library-section"><summary><span><h4>Complete information</h4><span>Fill missing years and covers; review uncertain matches.</span></span></summary><p>Choose works from your collection. Your saved information and edits stay protected.</p><div class="library-actions"><button type="button" class="secondary-button" data-enrich-scope="screen">Choose Screen works</button><button type="button" class="secondary-button" data-enrich-scope="game">Choose games</button></div><details class="library-more"><summary>Other tools</summary><div class="library-actions"><button type="button" class="secondary-button" id="match-screen">Find Screen metadata</button><button type="button" class="secondary-button" id="match-games">Find game metadata</button><button type="button" class="secondary-button" id="steam-posters">Steam artwork</button></div></details></details>
    <details class="transfer-operation library-section" name="library-section"><summary><span><h4>Backup & restore</h4><span>Keep a copy of your collection, including covers.</span></span></summary><p>ZIP includes local covers. Restoring adds missing works and keeps existing ones. API keys are excluded.</p><div class="library-actions"><button type="button" class="secondary-button" data-export-library="zip">Create ZIP backup</button><button type="button" class="secondary-button" data-import-library="zip">Restore ZIP</button></div><details class="library-more"><summary>JSON transfer · without cover files</summary><div class="library-actions"><button type="button" class="secondary-button" data-export-library="json">Export JSON</button><button type="button" class="secondary-button" data-import-library="json">Import JSON</button></div></details>${automaticBackupSettings()}</details><p id="transfer-notice" class="settings-source-result" role="status"></p>`;
}

const transferState={preview:null,busy:false,confirming:false};

function importHeading(title){return `<div class="settings-heading"><h2 id="transfer-title">${title}</h2><button type="button" class="icon-button" data-close="transfer-dialog" aria-label="Close">${icon("close")}</button></div>`;}

function openTitleImport(){
  if(transferState.busy)return;
  transferState.preview=null;
  document.querySelector("#transfer-dialog").innerHTML=importHeading("Import game titles")+`<form id="import-titles-form"><p class="settings-copy">Paste one game title per line. Review the list and choose a common status before saving. Missing details are completed after import when automatic completion is enabled.</p><label class="field-label" for="import-title-list">Game titles</label><textarea id="import-title-list" rows="12" maxlength="4000000" required placeholder="Portal 2&#10;Hades&#10;Disco Elysium"></textarea><p id="import-error" class="form-error" role="alert"></p><div class="workflow-footer"><button type="button" class="secondary-button" data-close="transfer-dialog">Cancel</button><button type="button" class="secondary-button" data-import-library="text">Open .txt file</button><div class="workflow-next"><button type="submit" class="primary-button">Continue</button></div></div></form>`;
  showDialog(document.querySelector("#transfer-dialog"));document.querySelector("#import-title-list").focus();
}

function columnOptions(columns,selected){return '<option value="">Do not import</option>'+columns.map((label,index)=>`<option value="${index}" ${selected===index?"selected":""}>${index+1}. ${escapeHTML(label||"Unnamed column")}</option>`).join("");}

function mappingOptions(){return {encoding:document.querySelector("#import-encoding").value,delimiter:document.querySelector("#import-delimiter").value};}

function renderColumnMapping(){
  const p=transferState.preview,game=p.info.scope==="game";
  const fields={title:"Title (required)",original_title:"Original title",release_year:"Release year / date",...(!game?{category:"Category"}:{}),...(game?{locations:"Store / platform"}:{}),source_id:"External ID",status:"Status (explicit meanings only)"};
  document.querySelector("#transfer-dialog").innerHTML=importHeading("Choose columns")+`<p class="transfer-filename" data-user-content>${escapeHTML(p.filename)}</p><p class="settings-copy">Match the file columns to your collection. Only a title is required.</p><details class="library-more" ${p.error?'open':''}><summary>File reading options</summary><div class="import-bulk"><label>Encoding<select id="import-encoding">${["auto","utf-8-sig","utf-16","utf-16-le","utf-16-be","cp1251","cp1252"].map(v=>`<option value="${v}" ${p.options.encoding===v?"selected":""}>${v}</option>`).join("")}</select></label><label>File separator<select id="import-delimiter">${[["auto","Auto"],[",","Comma"],[";","Semicolon"],["\t","Tab"],["|","Pipe"]].map(([v,label])=>`<option value="${v}" ${p.options.delimiter===v?"selected":""}>${label}</option>`).join("")}</select></label><button type="button" id="import-mapping-reload" class="secondary-button">Read file again</button></div></details><form id="import-mapping-form"><div class="import-bulk">${Object.entries(fields).map(([key,label])=>`<label>${label}<select data-column="${key}">${columnOptions(p.columns,p.mapping[key])}</select></label>`).join("")}${!game?`<label>Default category<select id="import-default-category">${Object.entries(singular).filter(([key])=>key!=="game").map(([key,label])=>`<option value="${key}">${label}</option>`).join("")}</select></label>`:""}<label>External ID type<select id="import-id-type"><option value="">No ID column</option>${(game?[["steam","Steam AppID"],["rawg","RAWG numeric ID"]]:[["omdb","IMDb ID (tt…)"],["tmdb","TMDB ID (movie:123 or tv:123)"],["tvmaze","TVmaze show ID"]]).map(([v,label])=>`<option value="${v}">${label}</option>`).join("")}</select></label>${game?`<label>Within a store/platform list<select id="import-location-separator"><option value=";">Semicolon</option><option value=",">Comma</option><option value="|">Pipe</option></select></label>`:""}</div><p class="settings-hint">Leave internal app IDs unmapped. Ratings and playtime are not imported. File statuses need an explicit meaning.</p><div id="import-status-meanings"></div><details class="library-more"><summary>Sample rows</summary><div class="import-table-wrap"><table class="import-table"><thead><tr>${p.columns.map(label=>`<th>${escapeHTML(label)}</th>`).join("")}</tr></thead><tbody>${p.sample.map(row=>`<tr>${row.map(value=>`<td data-user-content>${escapeHTML(value)}</td>`).join("")}</tr>`).join("")}</tbody></table></div></details><p id="import-error" class="form-error" role="alert">${escapeHTML(p.error||"")}</p><div class="workflow-footer"><button type="button" class="secondary-button" data-close="transfer-dialog">Cancel</button><button type="submit" class="primary-button">Continue to preview</button></div></form>`;
  for(const [id,value] of Object.entries({"import-default-category":p.config?.category,"import-id-type":p.config?.id_type,"import-location-separator":p.config?.location_separator}))if(value!=null&&document.getElementById(id))document.getElementById(id).value=value;
  if(p.mapping.status!=null)void loadColumnStatuses();
}

async function reloadColumnMapping(){
  if(transferState.busy)return;const options=mappingOptions();setTransferBusy(true);
  try{transferState.preview=await callApi("inspect_import_columns",transferState.preview.token,options);renderColumnMapping();}
  catch(error){document.querySelector("#import-error").textContent=error.message;}
  finally{setTransferBusy(false);}
}

async function loadColumnStatuses(){
  const column=document.querySelector('[data-column="status"]').value,host=document.querySelector("#import-status-meanings");
  host.innerHTML="";if(column===""||transferState.busy)return;
  const options=mappingOptions();setTransferBusy(true);
  try{
    const result=await callApi("inspect_import_columns",transferState.preview.token,options,Number(column));
    host.innerHTML='<p class="settings-hint">Choose what each file status means. No status ignores that value.</p><div class="import-bulk">'+result.status_values.map(value=>`<label data-user-content>${escapeHTML(value)}<select data-status-meaning="${escapeHTML(value)}">${statusOptions(transferState.preview.config?.status_map?.[value]||"",false,transferState.preview.info.scope==="game"?"game":null)}</select></label>`).join("")+'</div>';
  }catch(error){document.querySelector("#import-error").textContent=error.message;}
  finally{setTransferBusy(false);}
}

document.addEventListener("submit",async event=>{
  if(!event.target.matches("#import-titles-form,#import-mapping-form"))return;
  event.preventDefault();if(transferState.busy)return;
  const textValue=document.querySelector("#import-title-list")?.value;
  let config;
  if(event.target.id==="import-mapping-form"){
    config={...mappingOptions(),mapping:Object.fromEntries([...event.target.querySelectorAll("[data-column]")].map(input=>[input.dataset.column,input.value===""?null:Number(input.value)])),category:document.querySelector("#import-default-category")?.value||"game",id_type:document.querySelector("#import-id-type").value,location_separator:document.querySelector("#import-location-separator")?.value||";",status_map:Object.fromEntries([...event.target.querySelectorAll("[data-status-meaning]")].map(input=>[input.dataset.statusMeaning,input.value||null]))};
  }
  setTransferBusy(true);
  try{transferState.preview=await callApi(config?"map_import_columns":"prepare_title_import",...(config?[transferState.preview.token,config]:[textValue]));renderImportPreview();}
  catch(error){document.querySelector("#import-error").textContent=error.message;}
  finally{setTransferBusy(false);restoreImportDisabled();}
});

function setTransferBusy(busy) {
  transferState.busy=busy;
  for(const element of document.querySelectorAll("#transfer-dialog button,#transfer-dialog select,#transfer-dialog input,#transfer-dialog textarea,#settings-dialog button,#settings-dialog input"))element.disabled=busy;
  if(!busy)paintAutomaticBackups();
}

async function exportLibrary(kind) {
  if(transferState.busy)return;
  setTransferBusy(true);
  const notice=document.querySelector("#transfer-notice");notice.textContent=("Preparing file…");
  try {
    const result=await callApi("export_library",kind);
    notice.textContent=result ? `File saved: ${result.filename}. Works: ${result.records}. Covers: ${result.images}.${result.missing_images ? ` Unavailable covers: ${result.missing_images}.` : ""}` : ("Export canceled.");
  }catch(error){notice.textContent=error.message;}
  finally{setTransferBusy(false);if(transferState.preview)restoreImportDisabled();}
}

async function prepareImport(kind) {
  if(transferState.busy)return;
  setTransferBusy(true);
  try {
    const preview=await callApi("prepare_library_import",kind);
    if(!preview)return;
    transferState.preview=preview;transferState.confirming=false;
    if(preview.stage==="mapping")renderColumnMapping();else renderImportPreview();
    if(!document.querySelector("#transfer-dialog").open)showDialog(document.querySelector("#transfer-dialog"));
  }catch(error){(document.querySelector("#transfer-dialog[open] #import-error")||document.querySelector("#transfer-notice")).textContent=error.message;}
  finally{setTransferBusy(false);if(transferState.preview)restoreImportDisabled();}
}

function renderImportPreview() {
  const preview=transferState.preview;
  if(!preview)return;
  const counts=preview.counts;
  const dialog=document.querySelector("#transfer-dialog");
  dialog.innerHTML=`<div class="settings-heading"><div><h2 id="transfer-title">Review import</h2></div><button type="button" class="icon-button" data-close="transfer-dialog" aria-label="Close">${icon("close")}</button></div><p class="transfer-filename" data-user-content>${escapeHTML(preview.filename)}</p>${preview.info.profile?`<p class="settings-hint">Detected: ${escapeHTML(preview.info.profile)}. Check titles and categories below. Choose a common status or keep the listed values.</p>`:""}<div class="import-summary"><span>Total<strong>${preview.total}</strong></span><span>New<strong>${counts.new}</strong></span><span>Duplicates<strong>${counts.duplicates}</strong></span><span>Possible duplicates<strong>${counts.probable}</strong></span><span>Need review<strong>${counts.review}</strong></span></div><p class="settings-hint">${Object.entries(preview.categories).filter(([,count])=>count).map(([category,count])=>`${labels[category]||("Unassigned")}: ${count}`).join(" · ")}</p><p class="settings-hint">${preview.counts.probable||preview.counts.review?"Review possible duplicates below. Link an existing work or add it separately. Saved fields and statuses are kept.":"Existing works are kept. Nothing is changed until you import."}</p>${preview.collection_mode&&preview.counts.probable?'<button type="button" class="secondary-button" id="import-link-titles">Link matching titles</button>':""}<details class="library-more"><summary>Status, categories and duplicate options</summary><div class="import-bulk"><label>Common status<select id="import-status-all">${["csv","titles"].includes(preview.format) ? "" : `<option value="keep">From file</option>`}<option value="mixed">Individual statuses</option>${statusOptions("",false,Object.keys(preview.categories).filter(key=>preview.categories[key]).every(key=>key==="game")?"game":null)}</select></label><label>Category of selected works<select id="import-category-all"><option value="">Keep unchanged</option>${Object.entries(singular).map(([value,label])=>`<option value="${value}">${label}</option>`).join("")}</select></label><button type="button" class="secondary-button" id="import-apply-category">Apply category</button></div></details><div class="import-table-wrap"><table class="import-table"><thead><tr><th>Add</th><th>Title</th><th>Year</th><th>Category</th><th>Status</th><th>Review</th></tr></thead><tbody>${preview.rows.map(row=>`<tr data-import-row="${row.index}"><td><input type="checkbox" data-import-include="${row.index}" aria-label="Include work ${row.index+1}" ${row.include ? "checked":""} ${["duplicate","unresolved"].includes(row.state) ? "disabled":""}></td><td class="import-work-title" data-user-content title="${escapeHTML(row.original_title || row.title)}">${escapeHTML(row.title)}${row.original_title ? `<small>${escapeHTML(row.original_title)}</small>`:""}${row.collection?.locations.length?`<small>${row.collection.locations.map(escapeHTML).join(" · ")}</small>`:""}</td><td>${row.release_year || "—"}</td><td><select data-import-category="${row.index}" aria-label="Category ${row.index+1}" ${row.state==="duplicate" ? "disabled":""}>${!row.category ? `<option value="" disabled selected>Choose category</option>`:""}${Object.entries(singular).map(([value,label])=>`<option value="${value}" ${row.category===value ? "selected":""}>${label}</option>`).join("")}</select></td><td>${row.link_id!=null?`<span>${escapeHTML(statusLabel(row.link_status,row.category)||text.noStatus)} · kept</span>`:`<select data-import-status="${row.index}" aria-label="Status ${row.index+1}" ${row.state==="duplicate" ? "disabled":""}>${statusOptions(row.status||"",false,row.category)}</select>`}</td><td><span class="import-row-state state-${row.state}">${(row.state==="duplicate" ? "Already present":row.state==="unresolved" ? "Choose category":row.state==="review" ? "Review duplicate":row.state==="link"?"Link stores / IDs":"New")}</span>${row.warning?`<small>${escapeHTML(row.warning)}</small>`:""}${preview.collection_mode&&(row.matches?.length||row.batch_link!=null)&&row.state!=="duplicate"?`<select data-import-link="${row.index}" aria-label="Match ${row.index+1}"><option value="" disabled ${row.link_id==null&&!row.decision?"selected":""}>${row.batch_link!=null?`Combine with row ${row.batch_link+1}`:"Choose action…"}</option><option value="new" ${row.decision&&row.link_id==null?"selected":""}>Add separately</option>${row.matches.map(match=>`<option value="${match.id}" ${row.link_id===match.id?"selected":""}>Link: ${escapeHTML(match.title)}${match.release_year?` (${match.release_year})`:""}</option>`).join("")}</select>`:""}</td></tr>`).join("")}</tbody></table></div><div class="import-pagination" ${preview.pages===1?'hidden':''}><button type="button" class="secondary-button compact-button" id="import-previous" ${preview.page===0 ? "disabled":""}>← Previous</button><span>${preview.page+1} / ${preview.pages}</span><button type="button" class="secondary-button compact-button" id="import-next" ${preview.page+1>=preview.pages ? "disabled":""}>Next →</button><button type="button" class="text-button" id="import-refresh">Refresh preview</button></div><p id="import-error" class="form-error" role="alert"></p><div class="import-final workflow-footer"><p>To add: <strong>${counts.selected-(counts.links||0)}</strong>${counts.links?` · Link store / ID associations: ${counts.links}`:""}</p><div>${preview.can_map?'<button type="button" class="secondary-button" id="import-back-mapping">Back to columns</button>':""}<button type="button" class="secondary-button" data-close="transfer-dialog">Cancel</button><button type="button" class="primary-button" id="import-confirm" ${counts.selected ? "":"disabled"}>Import ${counts.selected} selected</button></div></div>`;
  document.querySelector("#import-status-all").value=preview.common_status??"";
}

async function reviewImport(changes=null,page=transferState.preview.page) {
  if(transferState.busy)return;
  setTransferBusy(true);transferState.confirming=false;
  try{transferState.preview=await callApi("review_library_import",transferState.preview.token,page,changes);renderImportPreview();}
  catch(error){document.querySelector("#import-error").textContent=error.message;}
  finally{setTransferBusy(false);restoreImportDisabled();}
}

function restoreImportDisabled() {
  const preview=transferState.preview;if(!preview||preview.stage==="mapping")return;
  for(const row of preview.rows)if(row.state==="duplicate")for(const input of document.querySelectorAll(`[data-import-row="${row.index}"] input,[data-import-row="${row.index}"] select`))input.disabled=true;
  for(const row of preview.rows)if(row.state==="unresolved")document.querySelector(`[data-import-include="${row.index}"]`).disabled=true;
  document.querySelector("#import-previous").disabled=preview.page===0;
  document.querySelector("#import-next").disabled=preview.page+1>=preview.pages;
  document.querySelector("#import-confirm").disabled=preview.counts.selected===0;
}

async function bulkImport(field,value,selectedOnly=false) {
  if(transferState.busy||value==="mixed"||(field!=="status"&&!value))return;
  setTransferBusy(true);transferState.confirming=false;
  const preview=transferState.preview;
  try{transferState.preview=await callApi("bulk_library_import",preview.token,field,value||null,selectedOnly,preview.page);renderImportPreview();}
  catch(error){document.querySelector("#import-error").textContent=error.message;}
  finally{setTransferBusy(false);restoreImportDisabled();}
}

async function confirmImport() {
  if(transferState.busy||!transferState.preview)return;
  const categories=Object.keys(transferState.preview.categories).filter(key=>transferState.preview.categories[key]);
  setTransferBusy(true);
  try {
    const result=await callApi("confirm_library_import",transferState.preview.token,transferState.preview.revision,true);
    transferState.importedIds=result.item_ids;
    transferState.preview=null;
    document.querySelector("#transfer-dialog").innerHTML=`<div class="settings-heading"><h2 id="transfer-title">Import complete</h2><button type="button" class="icon-button" data-close="transfer-dialog" aria-label="Close">${icon("close")}</button></div><p class="settings-copy">Added: ${result.added}. Linked: ${result.linked||0}. Skipped: ${result.skipped}. Without cover: ${result.without_images}.</p><p class="settings-hint">Existing works and user edits have been preserved.</p><div class="workflow-footer"><button type="button" class="secondary-button" data-close="transfer-dialog">Done</button>${result.item_ids.length?'<button type="button" class="secondary-button" id="enrich-imported">Complete information</button>':''}</div>`;
    if(result.completion_job){document.querySelector('#transfer-dialog').close();await showImportedCollection(categories);toast('Imported. Checking available sources for missing details and covers.');void refreshCompletion();}
    else await loadItems();
  }catch(error){document.querySelector("#import-error").textContent=error.message;transferState.confirming=false;}
  finally{setTransferBusy(false);if(transferState.preview)restoreImportDisabled();}
}

document.addEventListener("click",event=>{
  if(event.target.closest('[data-open-import]'))openLibraryImport();
  if(event.target.closest("#match-screen"))void openMatching(null,{category:"screen"});
  if(event.target.closest("#match-games"))void openMatching(null,{category:"game"});
  const exp=event.target.closest("[data-export-library]");if(exp)void exportLibrary(exp.dataset.exportLibrary);
  const imp=event.target.closest("[data-import-library]");if(imp)void prepareImport(imp.dataset.importLibrary);
  if(event.target.closest("#import-link-titles"))void bulkImport("link_titles",true);
  if(event.target.closest("[data-open-title-import]"))openTitleImport();
  if(event.target.closest("#import-mapping-reload"))void reloadColumnMapping();
  if(event.target.closest("#import-previous"))void reviewImport(null,transferState.preview.page-1);
  if(event.target.closest("#import-next"))void reviewImport(null,transferState.preview.page+1);
  if(event.target.closest("#import-refresh"))void reviewImport();
  if(event.target.closest("#import-confirm"))void confirmImport();
  if(event.target.closest("#import-back-mapping")&&!transferState.busy)void (async()=>{setTransferBusy(true);try{transferState.preview=await callApi("inspect_import_columns",transferState.preview.token);renderColumnMapping();}catch(error){document.querySelector("#import-error").textContent=error.message;}finally{setTransferBusy(false);if(transferState.preview.mapping?.status!=null)void loadColumnStatuses();}})();
  if(event.target.closest("#import-apply-category")){const value=document.querySelector("#import-category-all").value;if(value)void bulkImport("category",value,true);}
});
document.addEventListener("change",event=>{
  const input=event.target;
  if(input.matches("[data-import-link]")&&input.value)void reviewImport([{index:Number(input.dataset.importLink),link_id:input.value==="new"?null:Number(input.value)}]);
  if(input.matches('[data-column="status"]'))void loadColumnStatuses();
  if(input.matches("[data-import-include]"))void reviewImport([{index:Number(input.dataset.importInclude),include:input.checked}]);
  if(input.matches("[data-import-category]"))void reviewImport([{index:Number(input.dataset.importCategory),category:input.value}]);
  if(input.matches("[data-import-status]"))void reviewImport([{index:Number(input.dataset.importStatus),status:input.value||null}]);
  if(input.id==="import-status-all"&&input.value!=="mixed")void bulkImport("status",input.value);
});
document.querySelector("#transfer-dialog").addEventListener("close",()=>{if(document.querySelector("#transfer-dialog").open)return;if(transferState.preview&&!transferState.busy){void callApi("discard_library_import",transferState.preview.token);transferState.preview=null;}});

document.querySelector("#transfer-dialog").addEventListener("cancel",event=>{if(transferState.busy)event.preventDefault();});
