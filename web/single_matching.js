"use strict";

// A one-work view over the existing resumable matching job. No new worker/cache.
function singleProviders(row){
  return '<option value="auto">Auto</option>'+metadataSources(row.category).map(source=>'<option value="'+source.provider+'" '+(!matchingState.options?.providers[source.provider]?'disabled':'')+'>'+escapeHTML(source.name)+(source.builtin?' · no key':'')+(!matchingState.options?.providers[source.provider]?' · add in Sources':'')+'</option>').join('');
}
function renderSingleMatching(){
  const s=matchingState,b=s.batch,row=b.rows[0],cover=s.purpose==='cover';
  s.single=true;s.provider=b.provider;
  const searching=s.running,resumable=!searching&&row.state==='running',defaultQuery=row.original_title||row.title;
  const query=s.singleQuery??row.query??defaultQuery;
  const message=searching?'Searching…':resumable?'This search has not finished. Resume when you are ready.':row.state==='pending'?'Ready to search.':row.state==='review'&&row.candidates.length?'Choose the correct work and edition.':row.message;
  matchingFrame('<p class="single-work" data-user-content>'+escapeHTML(row.title)+'</p><p class="settings-hint">'+singular[row.category]+' · '+(row.release_year||'No year')+'</p>'+
    '<form id="single-search" class="single-search"><div><label class="field-label" for="single-query">'+(row.category==='game'?'Title':'Title or IMDb ID')+'</label><input id="single-query" maxlength="300" value="'+escapeHTML(query)+'" autocomplete="off"></div><div><label class="field-label" for="single-provider">Source</label><select id="single-provider">'+singleProviders(row)+'</select></div><button type="submit" class="primary-button" '+(searching?'disabled':'')+'>'+(resumable?'Resume search':'Search')+'</button></form>'+
    '<p class="settings-hint">'+(row.category==='game'?'Steam finds the game linked to this work. For title search, connect RAWG in Settings.':'Auto checks your saved source first. Refine the title or enter an IMDb ID to try another match.')+'</p>'+
    '<section class="single-results" aria-live="polite" aria-busy="'+searching+'"><h3>'+escapeHTML(searching?'Searching':resumable?'Ready to resume':matchingLabels[row.state]||row.state)+'</h3><p class="settings-copy">'+escapeHTML(message)+'</p>'+
    (row.state==='review'?row.candidates.map((c,index)=>'<button class="single-candidate" data-match-preview="'+row.ordinal+'" data-candidate="'+index+'"><span><strong data-user-content>'+escapeHTML(c.title)+'</strong>'+matchingCandidateFacts(c,row.category)+'</span><span>'+(cover?'View cover':'Review details')+' →</span></button>').join(''):'')+
    (row.state==='not_configured'?'<button class="secondary-button" id="single-sources">Add a source in Settings</button>':'')+'</section>');
  const provider=s.provider!=='auto'&&s.options?.providers[s.provider]?s.provider:'auto';
  document.querySelector('#single-provider').value=provider;
  if(s.busy)matchingBusy(true);
}
async function runSingleMatching(autoPreview=true){
  const s=matchingState,generation=s.generation;
  s.limit=1;await runMatching();
  const row=s.batch.rows[0];
  if(generation!==s.generation||!matchingDialog.open)return;
  if(autoPreview&&row.state==='review'&&row.candidates.length===1)await matchingPreview(row.ordinal,0);
}
async function searchSingle(){
  const s=matchingState,row=s.batch.rows[0],generation=s.generation;
  const selected=document.querySelector('#single-provider').value,value=document.querySelector('#single-query').value.trim();
  const query=value&&(value!==(row.original_title||row.title)||row.query)?value:null;
  s.singleQuery=value;s.provider=selected;s.preview=null;
  s.options=await callApi('matching_options');
  if(generation!==s.generation||!matchingDialog.open)return;
  if(selected!==s.batch.provider||['applied','skipped'].includes(row.state)){
    s.batch=await callApi('create_matching_job',[row.item_id],selected,true,s.purpose);
  }
  s.batch=await callApi('retry_matching_work',s.batch.id,0,query);
  if(generation===s.generation&&matchingDialog.open)await runSingleMatching();
}
document.addEventListener('submit',event=>{
  if(event.target.id==='single-search'){event.preventDefault();void matchingAction(searchSingle);}
});
document.addEventListener('input',event=>{if(event.target.id==='single-query')matchingState.singleQuery=event.target.value;});
document.addEventListener('click',event=>{
  if(event.target.closest('#single-sources')){settingsState.tab='sources';void openSettings();}
});
document.querySelector('#settings-dialog').addEventListener('close',()=>{
  const s=matchingState,generation=s.generation;
  if(matchingDialog.open&&s.single&&!s.busy&&!s.preview)void matchingAction(async()=>{
    s.options=await callApi('matching_options');
    if(generation===s.generation&&matchingDialog.open&&!s.preview)renderSingleMatching();
  });
});

function editorHasChanges(){
  if(editingId===null||!detailItem)return false;
  return document.querySelector('#add-name').value.trim()!==detailItem.title||
    document.querySelector('#add-year').value!==String(detailItem.release_year??'')||
    document.querySelector('#edit-category').value!==detailItem.category||
    (document.querySelector('#add-status').value||null)!==detailItem.status||
    document.querySelector('#edit-description').value!==(detailItem.description||'');
}
function refreshEditorMetadataAction(){
  const button=document.querySelector('#editor-find-metadata'),note=document.querySelector('#editor-metadata-note');
  button.parentElement.hidden=editingId===null;
  button.hidden=editingId===null;note.hidden=editingId===null||!editorHasChanges();
  button.textContent=editorHasChanges()?'Save & find metadata':'Find metadata';
  note.textContent='Your edits will be saved before searching.';
}
document.querySelector('#add-form').addEventListener('input',refreshEditorMetadataAction);
document.querySelector('#add-form').addEventListener('change',refreshEditorMetadataAction);
document.querySelector('#editor-find-metadata').addEventListener('click',async()=>{
  if(saving||editingId===null)return;
  sanitizeYear();
  if(!document.querySelector('#add-form').reportValidity())return;
  const id=editingId;
  if(editorHasChanges())await saveForm();else document.querySelector('#add-dialog').close();
  if(!document.querySelector('#add-dialog').open)await openMatching([id]);
});
