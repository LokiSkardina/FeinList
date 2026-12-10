"use strict";

const preferences={status_display:"full"};
const settingsState={tab:"interface",sources:{},version:"",busy:false,results:{},adding:null,expanded:new Set()};

function applyPreferences(value) {
  Object.assign(preferences,value);
  document.body.dataset.statusDisplay=preferences.status_display;
}

async function initializePreferences() {
  try {
    const settings=await callApi("get_settings");
    applySourceRegistry(settings.registry);
    applyPreferences(settings.preferences);
    settingsState.sources=settings.sources;settingsState.version=settings.version;
    automaticBackupState.value=settings.automatic_backups;
  } catch(error) { toast(error.message); }
}

function interfaceSettings() {
  return '<h3>Interface</h3><p class="settings-copy">Small choices that make your collection feel like home.</p><label class="field-label" for="status-display">Status on covers</label><select id="status-display"><option value="full">Full label</option><option value="dot">Colored dot</option><option value="hidden">Hidden</option></select><p class="settings-hint">Statuses stay in your library and remain available in details and filters.</p>';
}

function sourceConnection(state,keyless) {
  const kind=state.failed?'failed':state.verified?'verified':!keyless&&state.saved?'saved':'empty';
  return {
    kind,
    label:{failed:'Connection failed',verified:'Verified this session',saved:'Key saved',empty:keyless?'No key needed':'Not connected'}[kind],
    mark:kind==='verified'?'<span class="connection-state-icon" aria-hidden="true">✓</span>':'',
  };
}

function paintSourceResult(row) {
  const note=row.querySelector(".settings-source-result");
  const result=settingsState.results[row.dataset.provider];
  note.textContent=result?.message??"";
  note.classList.toggle("collection-sr-only",Boolean(result?.announceOnly));
}

function sourceSettings() {
  const supported=sourceRegistry.filter(source=>source.enabled&&!source.capabilities.includes("library_import")),available=supported.filter(source=>!source.builtin&&!settingsState.sources[source.id]?.saved);
  const visible=supported.filter(source=>source.builtin||settingsState.sources[source.id]?.saved);
  const pending=available.find(source=>source.id===settingsState.adding);
  if(pending)visible.unshift(pending);
  return '<div class="sources-heading"><div><h3>Sources</h3><p class="settings-copy">Steam Store, Steam Artwork and TVmaze work without a key. Importing games from a Steam profile requires a Steam Web API key.</p></div><button type="button" class="secondary-button" id="source-add" aria-controls="source-picker" aria-expanded="false" '+(!available.length?'disabled':'')+'>Add source</button></div>'+
    '<div id="source-picker" class="source-picker" role="group" aria-label="Available sources" hidden>'+available.map(source=>'<button type="button" class="secondary-button" data-source-add="'+source.id+'"><span class="source-picker-name">'+escapeHTML(source.name)+'</span><small>'+escapeHTML(source.description)+'</small></button>').join('')+'</div>'+
    visible.map(source=>{
      const provider=source.id,state=settingsState.sources[provider]||{},keyless=source.builtin,adding=settingsState.adding===provider;
      const connection=sourceConnection(state,keyless);
      const probeId='source-probe-'+provider;
      const check=source.check_supported&&(keyless||state.saved)?
        `<div class="settings-source-check"><button type="button" class="secondary-button" data-key-check="${provider}" aria-describedby="${probeId}">${keyless?'Test availability':'Test connection'}</button><p class="settings-hint" id="${probeId}">${escapeHTML(source.probe_hint)}</p></div>`:'';
      const credentialsLink=source.keys_url?`<a href="#" class="settings-key-link" data-source-provider="${provider}-keys">Get ${escapeHTML(source.name)} credentials</a>`:'';
      return '<details class="settings-source" data-provider="'+provider+'" '+(adding||settingsState.expanded.has(provider)?'open':'')+'><summary class="settings-source-heading"><h4>'+escapeHTML(source.name)+'</h4><span class="connection-state" data-state="'+connection.kind+'">'+connection.mark+connection.label+'</span></summary><p class="settings-hint">'+escapeHTML(source.description)+'</p>'+
        check+
        (!keyless&&state.saved?'<div class="settings-source-actions"><button class="secondary-button" data-key-edit="'+provider+'">Change key</button><button class="secondary-button delete-link" data-key-remove="'+provider+'">Disconnect</button>'+credentialsLink+'</div>':'')+
        (keyless?'':'<form class="settings-key-form" data-key-form="'+provider+'" '+(adding?'':'hidden')+'>'+source.credentials.map((field,index)=>{
          const id='key-'+provider+(index?'-'+index:'');
          return '<div class="settings-key-field"><label class="field-label" for="'+id+'">'+escapeHTML(field.label)+'</label><input id="'+id+'" name="'+field.field+'" type="'+field.kind+'" maxlength="4096" required autocomplete="new-password" spellcheck="false" aria-label="'+escapeHTML(source.name+' '+field.label)+'"></div>';
        }).join('')+'<div class="settings-key-actions">'+(adding?credentialsLink:'')+'<div class="settings-key-buttons">'+
        (adding?'<button type="button" class="secondary-button" id="source-add-cancel">Cancel</button>':'')+'<button class="primary-button" type="submit">Save</button></div></div></form>')+
        '<p class="settings-source-result" role="status"></p></details>';
    }).join('')+'<p class="settings-hint">Keys stay on this computer. Disconnecting removes the local key, not your saved works. Opening Sources makes no requests.</p>';
}

function aboutSettings() {
  return `<h3>FeinList <span class="muted">${escapeHTML(settingsState.version)}</span></h3><p class="settings-copy">A personal home for movies, series, anime, animation and games.</p><p class="settings-copy">Your library stays local. No account or cloud required.</p><details class="library-more settings-credits"><summary>Catalog credits</summary><div class="settings-credits-content">${document.querySelector('#catalog-credits-content').innerHTML}</div><p class="settings-hint">${escapeHTML(document.querySelector('#credits-dialog>.muted').textContent)}</p></details><p class="settings-hint">A public repository address has not been provided yet.</p>`;
}

function renderSettings() {
  const panel=document.querySelector("#settings-content");
  for(const row of panel.querySelectorAll("details[data-provider]")){if(row.open)settingsState.expanded.add(row.dataset.provider);else settingsState.expanded.delete(row.dataset.provider);}
  for(const button of document.querySelectorAll("[data-settings-tab]"))button.setAttribute("aria-selected",String(button.dataset.settingsTab===settingsState.tab));
  panel.innerHTML=settingsState.tab==="interface" ? interfaceSettings():settingsState.tab==="sources" ? sourceSettings():settingsState.tab==="transfer" ? transferSettings()+posterSettings():aboutSettings();
  if(settingsState.tab==="interface"){
    document.querySelector("#status-display").value=preferences.status_display;
  }
  if(settingsState.tab==="transfer"){
    document.querySelector("#poster-default").value=preferences.cover_preference||"official";
    paintAutomaticBackups();void refreshAutomaticBackups();
  }
  if(settingsState.tab==="sources")panel.querySelectorAll("[data-provider]").forEach(paintSourceResult);
  if(settingsState.tab==="sources"&&settingsState.busy)for(const input of panel.querySelectorAll("button,input"))input.disabled=true;
  document.querySelector("#settings-error").textContent="";

}

async function openSettings() {
  const dialog=document.querySelector("#settings-dialog");
  if(dialog.open){renderSettings();dialog.close();showDialog(dialog);return;}
  try {
    const value=await callApi("get_settings");
    applyPreferences(value.preferences);
    applySourceRegistry(value.registry);
    Object.assign(settingsState,{sources:value.sources,version:value.version});
    automaticBackupState.value=value.automatic_backups;
    renderSettings();showDialog(dialog);void refreshAutomaticBackups();
  }catch(error){toast(error.message);}
}

let preferenceQueue=Promise.resolve();
function changePreference(changes) {
  preferenceQueue=preferenceQueue.then(async()=>{
    try {
      const value=await callApi("save_settings",changes);
      applyPreferences(value);
      document.querySelector("#settings-error").textContent="";
    }catch(error){document.querySelector("#settings-error").textContent=error.message;}
    finally{
      // Controls must reflect the last saved preferences, including after a failed write.
      for(const [id,key] of [["status-display","status_display"],["poster-default","cover_preference"]]){
        const field=document.getElementById(id);if(field)field.value=preferences[key];
      }
      const completion=document.querySelector('#automatic-completion-enabled');
      if(completion)completion.checked=preferences.automatic_completion;
    }
  });
  return preferenceQueue;
}

async function manageKey(provider,action,value=null) {
  if(settingsState.busy)return;
  settingsState.busy=true;
  const row=document.querySelector(`[data-provider="${provider}"]`);
  const focusInRow=row.contains(document.activeElement);
  const source=sourceRegistry.find(source=>source.id===provider);
  const controls=[...document.querySelectorAll("#settings-content button,#settings-content input")].map(input=>[input,input.disabled]);
  for(const [input] of controls)input.disabled=true;
  settingsState.results[provider]={message:action==="check"?"Testing connection…":"Saving…"};
  paintSourceResult(row);
  let credentialsChanged=false;
  try {
    if(action==="check"){
      const result=await callApi("check_source",provider);
      settingsState.sources[provider]={...settingsState.sources[provider],verified:result.verified,failed:false};
    }else{
      const method=source.credentials.length===1?"save_api_key":"save_source_credentials";
      const result=await callApi(method,provider,value,action==="remove");
      settingsState.sources[provider]={saved:result.saved,verified:false};
      credentialsChanged=true;
      if(settingsState.adding===provider)settingsState.adding=null;
      for(const input of row.querySelectorAll("input"))input.value="";
    }
    if(action==="remove")toast("Source disconnected. Saved works are unchanged.");
    settingsState.results[provider]={
      message:action==="check" ? "Connection successful.":action==="remove" ? "Key removed.":"Key saved.",
      announceOnly:action==="check"&&settingsState.sources[provider]?.verified,
    };
  }catch(error){
    if(action==="check")settingsState.sources[provider]={...settingsState.sources[provider],verified:false,failed:true};
    settingsState.results[provider]={message:error.message};
  }finally{
    settingsState.busy=false;
    for(const [input,disabled] of controls)if(input.isConnected)input.disabled=disabled;
    if(document.querySelector("#settings-dialog").open&&settingsState.tab==="sources"){
      if(credentialsChanged||!row.isConnected){
        renderSettings();
        if(focusInRow&&document.activeElement===document.body)(document.querySelector(`[data-provider="${provider}"] summary`)||document.querySelector('#source-add'))?.focus();
      }else{
        const status=row.querySelector(".connection-state");
        const connection=sourceConnection(settingsState.sources[provider]||{},source.builtin);
        status.dataset.state=connection.kind;
        status.innerHTML=connection.mark+connection.label;
        paintSourceResult(row);
        if(focusInRow&&document.activeElement===document.body){
          const field=action==="save"?row.querySelector("input"):row.querySelector("[data-key-check]");
          field?.focus();
        }
      }
    }
  }
}

document.querySelector(".brand").addEventListener("contextmenu",event=>{event.preventDefault();void openSettings();});
document.addEventListener("keydown",event=>{
  // Some native Windows input paths omit code and return U+0431 for VK_OEM_COMMA.
  const comma=event.code==="Comma"||event.key===","||(!event.code&&event.keyCode===188);
  if(event.ctrlKey&&!event.altKey&&comma){event.preventDefault();void openSettings();}
});
document.addEventListener("click",event=>{
  const tab=event.target.closest("[data-settings-tab]");
  if(tab){settingsState.tab=tab.dataset.settingsTab;renderSettings();}
  const toggle=event.target.closest("#source-add");
  if(toggle){
    const picker=document.querySelector("#source-picker");picker.hidden=!picker.hidden;
    toggle.setAttribute("aria-expanded",String(!picker.hidden));
    toggle.textContent=picker.hidden?"Add source":"Hide sources";
    if(!picker.hidden)picker.querySelector("button")?.focus();
  }
  const add=event.target.closest("[data-source-add]");
  if(add&&!settingsState.busy){settingsState.adding=add.dataset.sourceAdd;renderSettings();document.querySelector("#key-"+settingsState.adding)?.focus();}
  if(event.target.closest("#source-add-cancel")){settingsState.adding=null;renderSettings();document.querySelector("#source-add")?.focus();}
  const edit=event.target.closest("[data-key-edit]");
  if(edit){const form=document.querySelector(`[data-key-form="${edit.dataset.keyEdit}"]`);form.hidden=!form.hidden;if(!form.hidden)form.querySelector("input").focus();}
  const check=event.target.closest("[data-key-check]");if(check)void manageKey(check.dataset.keyCheck,"check");
  const remove=event.target.closest("[data-key-remove]");if(remove)void manageKey(remove.dataset.keyRemove,"remove");
});
document.addEventListener("submit",event=>{if(event.target.matches("[data-key-form]")){event.preventDefault();const form=event.target,values=Object.fromEntries(new FormData(form));void manageKey(form.dataset.keyForm,"save",Object.keys(values).length===1?Object.values(values)[0]:values);}});
document.addEventListener("change",event=>{
  if(event.target.id==='automatic-completion-enabled')void changePreference({automatic_completion:event.target.checked}).then(()=>{event.target.checked=preferences.automatic_completion;void refreshCompletion();});
  if(event.target.id==="status-display")void changePreference({status_display:event.target.value});
});

document.querySelector(".settings-nav").addEventListener("keydown",event=>{
  if(!["ArrowDown","ArrowUp","Home","End"].includes(event.key))return;
  const buttons=[...document.querySelectorAll("[data-settings-tab]")],index=buttons.indexOf(document.activeElement);
  if(index<0)return;event.preventDefault();
  const next=event.key==="Home"?0:event.key==="End"?buttons.length-1:(index+(event.key==="ArrowDown"?1:-1)+buttons.length)%buttons.length;
  buttons[next].click();buttons[next].focus();
});
