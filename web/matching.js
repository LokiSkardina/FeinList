"use strict";

const matchingState={batch:null,selection:new Set(),listing:null,options:null,preview:null,ordinal:null,index:null,busy:false,running:false,generation:0,limit:10,confirmRun:false,provider:"auto",purpose:"metadata",origin:null};
const matchingLabels={pending:"Ready",running:"Searching",ready:"Ready to apply",review:"Needs review",applied:"Saved",not_found:"Not found",missing:"Not found",not_supplied:"Information not supplied",error:"Could not finish",unavailable:"Source unavailable",not_configured:"Source not configured",rate_limited:"Source limit reached",download_error:"Cover download failed",enriched:"Updated",filled:"No changes needed",skipped:"Skipped"};
const matchingFailures=counts=>["error","unavailable","not_configured","rate_limited"].reduce((total,name)=>total+(counts[name]||0),0);
const matchingDialog=document.querySelector("#matching-dialog");
function matchingFrame(body){
  rememberMatchingReview();
  const active=matchingDialog.contains(document.activeElement)?document.activeElement.id:null;
  const scroll=matchingDialog.querySelector('.metadata-scroll')?.scrollTop||0;
  matchingDialog.innerHTML='<div class="settings-heading"><h2 id="matching-title">'+(matchingState.enrichment?'Complete information':matchingState.purpose==='cover'?'Find cover':'Find metadata')+'</h2><button class="icon-button" data-close="matching-dialog" aria-label="Close">'+icon('close')+'</button></div><div class="metadata-scroll">'+(matchingState.returnTo?'<button class="secondary-button" id="matching-return">← Back to Complete information</button>':'')+body+'</div><p id="matching-error" class="form-error" role="alert"></p>';
  const back=matchingDialog.querySelector('#matching-back,#matching-return');
  if(back){const navigation=document.createElement('div');navigation.className='metadata-navigation';navigation.append(back);matchingDialog.querySelector('.settings-heading').after(navigation);}
  const footer=matchingDialog.querySelector('.workflow-footer,.metadata-footer');
  if(footer)matchingDialog.append(footer);
  matchingDialog.querySelector('.metadata-scroll').scrollTop=matchingState.keepScroll?scroll:0;
  if(matchingDialog.open)(active&&document.getElementById(active)||matchingDialog.querySelector("button"))?.focus({preventScroll:true});
  if(matchingDialog.querySelector('.metadata-preview'))restoreMatchingReview();
}
function matchingBusy(busy){
  matchingState.busy=busy;
  for(const input of matchingDialog.querySelectorAll("button,input,select"))if(!input.matches("[data-close],#matching-stop")){
    if(busy){if(!("busyDisabled" in input.dataset))input.dataset.busyDisabled=String(input.disabled);input.disabled=true;}
    else if("busyDisabled" in input.dataset){input.disabled=input.dataset.busyDisabled==="true";delete input.dataset.busyDisabled;}
  }
}
async function matchingAction(action){
  if(matchingState.busy)return;
  matchingBusy(true);
  try{await action();}
  catch(error){const note=document.querySelector("#matching-error");if(note)note.textContent=error.message;}
  finally{matchingBusy(false);}
}
async function openMatching(ids=null,scope=null,enrichment=false,quick=false,purpose="metadata"){
  if(matchingDialog.open)return;
  if(matchingState.busy){toast("Finishing the current request. Try again in a moment.");return;}
  const generation=++matchingState.generation;
  Object.assign(matchingState,{batch:null,preview:null,reviewChoices:new Map(),selection:new Set(ids||[]),running:false,stopping:false,confirmRun:false,provider:"auto",enrichment,limit:enrichment?20000:10,stage:'select',selectionKey:null,historyOpen:false,returnTo:null,purpose,single:ids?.length===1&&!enrichment,singleQuery:null,origin:document.querySelector("#detail-dialog").open?document.querySelector("#detail-dialog").firstElementChild:null});
  matchingFrame('<p class="settings-copy">Loading your library…</p>');showDialog(matchingDialog);
  await matchingAction(async()=>{
    const filters=scope||(ids?.length?{ids}:{category:category()||(screenRoute()?"screen":undefined),query:appState.query,status:appState.status,sort:appState.sort});
    const [options,listing]=await Promise.all([callApi("matching_options"),callApi("matching_items",filters,0)]);
    if(generation!==matchingState.generation||!matchingDialog.open)return;
    Object.assign(matchingState,{options,listing,filters});
    if(enrichment){await prepareEnrichmentSelection(ids,filters);if(generation!==matchingState.generation||!matchingDialog.open)return;}
    if(ids?.length&&!enrichment&&(quick||matchingState.single)){
      matchingState.batch=await callApi("create_matching_job",ids,"auto",true,purpose);
      if(generation===matchingState.generation&&matchingDialog.open){
        renderMatchingBatch();
        if(matchingState.single)await runSingleMatching();
      }
    }else renderMatchingSelection();
  });
}
async function searchCover(){
  const generation=matchingState.generation;
  matchingState.limit=1;await runMatching();
  const row=matchingState.batch.rows[0];
  if(generation===matchingState.generation&&matchingDialog.open&&row?.state==="review"&&row.candidates.length===1)await matchingPreview(row.ordinal,0);
}
function renderMatchingSelection(){
  if(matchingState.enrichment){renderEnrichmentSelection();return;}
  const s=matchingState,list=s.listing;
  matchingFrame('<button class="text-button" id="enrichment-switch">Complete missing information →</button><p class="settings-copy">Choose works to match. Your titles, original titles, years and work types will be sent to the chosen catalog only after you confirm a search batch. Offline import remains available.</p>'+
    '<label class="field-label" for="matching-provider">Catalog</label><select id="matching-provider"><option value="auto">Auto · saved IDs first</option>'+
    metadataSources().map(source=>'<option value="'+source.provider+'" '+(s.options.providers[source.provider]?"":"disabled")+'>'+escapeHTML(source.name)+(source.builtin?' · no key':'')+(s.options.providers[source.provider]?"":" · add in Sources")+'</option>').join("")+'</select>'+
    '<p class="settings-hint">Known source identifiers take priority. Steam Store requires a saved AppID and has no title search. Its public JSON may change. Unavailable sources do not trigger hidden fallback requests. OMDb may miss translated titles.</p>'+
    '<div class="matching-actions"><button class="secondary-button compact-button" id="matching-select-all">Select all '+list.total+' filtered works</button><button class="secondary-button compact-button" id="matching-select-none">Clear selection</button><span id="matching-selected">'+s.selection.size+' selected</span></div>'+
    '<div class="import-table-wrap"><table class="import-table"><thead><tr><th>Select</th><th>Title / original title</th><th>Year</th><th>Category</th></tr></thead><tbody>'+
    list.items.map(item=>'<tr><td><input type="checkbox" data-match-select="'+item.id+'" aria-label="Select work '+item.id+'" '+(s.selection.has(item.id)?"checked":"")+'></td><td data-user-content>'+escapeHTML(item.title)+(item.original_title?'<small>'+escapeHTML(item.original_title)+'</small>':"")+'</td><td>'+(item.release_year||"—")+'</td><td>'+singular[item.category]+'</td></tr>').join("")+'</tbody></table></div>'+
    '<div class="import-pagination"><button class="secondary-button compact-button" data-match-selection-page="'+Math.max(0,list.page-1)+'" '+(!list.page?"disabled":"")+'>← Previous</button><span>'+(list.page+1)+' / '+list.pages+'</span><button class="secondary-button compact-button" data-match-selection-page="'+(list.page+1)+'" '+(list.page+1>=list.pages?"disabled":"")+'>Next →</button></div>'+
    '<button class="primary-button" id="matching-create" '+(!s.selection.size?"disabled":"")+'>'+(s.purpose==='cover'?'Find cover':s.selection.size===1?'Find metadata':'Continue')+'</button>'+
    matchingSavedSearches());
  if(s.provider!=="auto"&&!s.options.providers[s.provider])s.provider="auto";
  document.querySelector("#matching-provider").value=s.provider;
}
function renderMatchingBatch(){
  if(matchingState.batch?.provider==="enrich"){matchingState.enrichment=true;matchingState.single=false;renderEnrichmentBatch();return;}
  matchingState.enrichment=false;
  matchingState.purpose=matchingState.batch.purpose||"metadata";
  matchingState.single=matchingState.batch.total===1;
  if(matchingState.single){renderSingleMatching();return;}
  matchingState.limit=Math.min(25,Math.max(1,matchingState.limit));
  const s=matchingState,b=s.batch,c=b.counts,remaining=c.pending+c.running;
  matchingFrame('<p class="settings-copy">Search sends titles, years or saved IDs to '+escapeHTML(b.provider==='auto'?'the configured catalogs':providerNames[b.provider]||b.provider)+'. One work may require several requests. Review each candidate before saving changes. Completed searches are kept when you stop or restart FeinList.</p>'+
    '<p class="matching-progress" role="status">'+(b.total-c.pending-c.running)+' / '+b.total+' searched · '+c.review+' to review · '+c.applied+' applied · '+c.not_found+' not found · '+(c.not_supplied||0)+' without requested information · '+matchingFailures(c)+' failed · '+c.skipped+' skipped</p>'+
    '<div class="matching-actions"><label for="matching-limit">Works per run (1–25)</label><input id="matching-limit" type="number" min="1" max="25" value="'+s.limit+'"><button class="primary-button" id="matching-start" '+(!remaining||s.running||s.stopping?"disabled":"")+'>Search next '+Math.min(s.limit,remaining)+'</button><button class="secondary-button" id="matching-stop" '+(!s.running||s.stopping?'disabled':'')+'>Stop</button><button class="text-button" id="matching-retry-errors" '+(!matchingFailures(c)?"disabled":"")+'>Retry failed searches</button><button class="text-button" id="matching-new">' +(s.purpose==='cover'?'Change catalog':'Choose other works')+'</button></div>'+
    matchingResultRows(b)+matchingPagination(b));
  document.querySelector('#matching-error').textContent=b.pause_reason||'';
  if(s.running)matchingBusy(true);
}
async function runMatching(){
  const s=matchingState,generation=s.generation;
  s.batch=await callApi("resume_matching_job",s.batch.id,s.limit,true);
  s.confirmRun=false;s.running=true;s.resultFilter=null;renderMatchingBatch();
  try{
    while(s.running&&generation===s.generation&&s.batch.state==="active"&&s.batch.budget>0){
      const result=await callApi("next_matching_work",s.batch.id);
      s.batch=result.batch;
      if(generation!==s.generation||!matchingDialog.open)break;
      renderMatchingBatch();
      if(!result.processed)break;
    }
  }finally{
    s.running=false;s.stopping=false;s.batch=await callApi("pause_matching_job",s.batch.id);
    if(s.enrichment)s.stage='review';
    if(generation===s.generation&&matchingDialog.open)renderMatchingBatch();
    if(s.enrichment){await loadItems();await refreshEnrichmentResults();}
  }
}
function matchingField(field,label,current,proposed,protectedField,checked,reason='protected manual edit'){
  return '<div class="matching-field"><label><input type="checkbox" data-match-field="'+field+'" '+(checked?"checked":"")+' '+(protectedField?'disabled data-protected="true"':"")+'> '+label+(protectedField?' · '+reason:"")+'</label><div class="matching-comparison"><p data-user-content>'+escapeHTML(current||"—")+'</p><p data-user-content>'+escapeHTML(proposed||"—")+'</p></div></div>';
}
function matchingReviewKey(){
 const s=matchingState,p=s.preview;
 return p?JSON.stringify([s.batch.id,s.ordinal,s.index,p.candidate.source_provider,p.candidate.source_id,p.requested_fields??s.returnTo?.batch?.fields]):null;
}
function rememberMatchingReview(){
 const key=matchingDialog.dataset.reviewKey,button=matchingDialog.querySelector('#matching-apply');
 if(!key||!button||!matchingState.reviewChoices)return;
 matchingState.reviewChoices.set(key,{revision:matchingDialog.dataset.reviewRevision,checked:[...matchingDialog.querySelectorAll('[data-match-field]:checked')].map(e=>e.dataset.matchField),expanded:Boolean(matchingDialog.querySelector('.metadata-comparison')?.open),label:button.textContent});
 delete matchingDialog.dataset.reviewKey;
}
function restoreMatchingReview(){
 const s=matchingState,p=s.preview,key=matchingReviewKey(),saved=s.reviewChoices?.get(key);
 if(saved&&saved.revision===p.revision){
  for(const input of matchingDialog.querySelectorAll('[data-match-field]'))input.checked=!input.disabled&&saved.checked.includes(input.dataset.matchField);
  const comparison=matchingDialog.querySelector('.metadata-comparison');if(comparison)comparison.open=saved.expanded;
  document.querySelector('#matching-apply').textContent=saved.label;
 }
 matchingDialog.dataset.reviewKey=key;matchingDialog.dataset.reviewRevision=p.revision;
 refreshMatchingApply();
}
function matchingCandidateFacts(candidate,category,includeSource=true){
 const type=candidate.source_provider==='steam'?'Game':candidate.type_label||singular[category]||'';
 return '<span class="candidate-facts">'+[['candidate-year',candidate.release_year||'Year unavailable'],['candidate-type',type],['candidate-source',includeSource?(providerNames[candidate.source_provider]||candidate.source_provider):'']].filter(([,value])=>value).map(([className,value])=>'<span class="'+className+'">'+escapeHTML(value)+'</span>').join('')+'</span>';
}
function renderMatchingPreview(){
 const s=matchingState,p=s.preview,item=p.current,c=p.candidate,locked=p.protected,cover=p.purpose==='cover';s.showingHistory=false;s.keepScroll=false;
 const filling=s.enrichment||Boolean(s.returnTo);
 const requested=p.requested_fields??s.returnTo?.batch?.fields??['release_year','cover','description','genres','original_title'];
 const allowed=name=>name==='source'||requested.includes(name);
 const field=(name,label,current,proposed,checked)=>matchingField(name,label,current,proposed,!allowed(name)||locked.includes(name)||filling&&(name==='cover'?item.has_cover:Boolean(current)),allowed(name)&&checked,allowed(name)?'protected manual edit':'not requested');
 const year=allowed('release_year')&&!item.release_year&&c.release_year&&!locked.includes('release_year'),poster=allowed('cover')&&!item.has_cover&&p.cover_available&&!locked.includes('cover');
 const reason=c.evidence&&c.score!==100?c.evidence:c.warning&&!c.warning.includes('Public')?c.warning:'';
 const unavailable=!p.cover_available?'This source has no cover.':p.cover_token?'Loading cover preview…':'Cover preview unavailable.';
 const fields=cover?'':field('release_year','Release year',item.release_year,c.release_year,Boolean(year))+field('cover','Cover',item.has_cover?'Saved cover':'No cover',p.cover_available?'Available':'Unavailable',Boolean(poster))+
 field('description',p.description_confirmed?'English description':'Description · select to confirm English',item.description,c.description,!item.description&&Boolean(c.description)&&p.description_confirmed&&!locked.includes('description')&&requested.includes('description'))+
 field('genres','Genres',item.genres.join(', '),c.genres.join(', '),!item.genres.length&&Boolean(c.genres.length)&&!locked.includes('genres')&&requested.includes('genres'))+
 field('original_title','Original title',item.original_title,c.original_title,!item.original_title&&Boolean(c.original_title)&&!locked.includes('original_title')&&requested.includes('original_title'))+
 matchingField('source','Catalog link',item.source_url,c.source_url,false,!item.source_url)+
 matchingField('title','Replace title · explicit choice',item.title,c.title,filling,false);
 matchingFrame('<button class="secondary-button" id="matching-back">← Back to results</button>'+
 '<div class="metadata-preview"><div class="metadata-cover"><img id="matching-cover" src="assets/blank.svg" width="150" height="225" alt="Official cover preview"><p id="matching-cover-note" class="settings-hint">'+unavailable+'</p>'+(p.cover_token?'<button class="secondary-button" id="matching-cover-preview" hidden>Retry preview</button>':'')+'</div>'+
 '<div class="metadata-overview"><h3 data-user-content>'+escapeHTML(c.title)+'</h3>'+(item.title!==c.title?'<p class="settings-copy" data-user-content>In your library: '+escapeHTML(item.title)+'</p>':'')+
 '<div class="metadata-facts">'+matchingCandidateFacts(c,item.category,false)+'<a class="metadata-source-link" href="'+escapeHTML(c.source_url)+'" data-source-provider="'+c.source_provider+'" data-source-id="'+escapeHTML(c.source_id)+'">'+escapeHTML(providerNames[c.source_provider]||c.source_provider)+'</a></div>'+
 (reason?'<p class="review-reason">'+escapeHTML(reason)+'</p>':'')+
 '<p class="metadata-change-summary" id="matching-change-summary" role="status"></p>'+
 '<p class="settings-copy">'+(cover?'Other cover versions are kept.':'Only selected fields will change. Your status and category stay the same.')+'</p></div></div>'+
 '<details class="library-more metadata-comparison"><summary>'+ (cover?'Details':'Details & fields')+'</summary>'+
 (cover?'':'<p class="settings-copy">Your saved value is on the left; the catalog value is on the right. Existing values are not selected for replacement. Protected edits stay unchanged.</p>'+fields)+
 '<div class="matching-actions"><button class="secondary-button" data-match-history="'+item.id+'">Source history</button></div></details>'+
 '<div class="metadata-footer">'+(s.enrichment?'<button class="secondary-button" id="matching-another">Find a different match</button>':'')+
 ((s.enrichment||s.returnTo||s.batch.total>1)?'<button class="secondary-button" data-match-skip="'+s.ordinal+'">Skip this work</button>':'')+
 '<button class="primary-button" id="matching-apply" '+(cover&&!p.cover_available?'disabled':'')+'>'+(cover?'Save official cover':'Save details')+'</button></div>');
}
function refreshMatchingApply(){
 const button=document.querySelector('#matching-apply');if(!button||!matchingState.preview)return;
 const p=matchingState.preview,c=p.candidate,item=p.current,note=document.querySelector('#matching-change-summary');
 if(p.purpose==='cover'){
  button.disabled=!p.cover_available;
  if(note)note.textContent=p.cover_available?'Official cover ready to save.':'This source has no official cover for this work.';
  return;
 }
 const values={release_year:c.release_year,cover:p.cover_available,description:c.description,genres:c.genres?.length,original_title:c.original_title,title:c.title,source:c.source_url};
 const labels={release_year:'year',cover:'cover',description:'description',genres:'genres',original_title:'original title',title:'title',source:'source link'};
 const selected=[...matchingDialog.querySelectorAll('[data-match-field]:checked:not(:disabled)')].map(input=>input.dataset.matchField).filter(name=>values[name]);
 button.disabled=!selected.length;
 if(note){
  const saved=item.release_year&&item.has_cover?'Year and cover are already saved. ':'';
  note.textContent=selected.length?(selected.length===1&&selected[0]==='source'?saved+'Only the source link will be saved.':'Will save: '+selected.map(name=>labels[name]).join(', ')+'.'):saved+'No changes selected. You can review individual fields below.';
 }
}
async function openMatchingCandidates(ordinal){
 const s=matchingState,row=s.batch.rows.find(value=>value.ordinal===ordinal);if(!row)return;
 s.resultsScroll=matchingDialog.querySelector('.metadata-scroll')?.scrollTop||0;
 if(row.candidates.length===1){await matchingPreview(ordinal,0);return;}
 s.preview=null;s.reviewOrdinal=ordinal;s.keepScroll=false;
 matchingFrame('<button class="secondary-button" id="matching-back">← Back to results</button><h3 data-user-content>'+escapeHTML(row.title)+'</h3><p class="settings-copy">Choose the correct work and edition.</p>'+row.candidates.map((c,index)=>'<button class="single-candidate" data-match-preview="'+ordinal+'" data-candidate="'+index+'"><span><strong data-user-content>'+escapeHTML(c.title)+'</strong>'+matchingCandidateFacts(c,row.category)+'</span><span>Review →</span></button>').join(''));
}
async function matchingPreview(ordinal,index){
  const s=matchingState,generation=s.generation;
  const preview=await callApi("preview_matching_work",s.batch.id,ordinal,index);
  if(generation!==s.generation||!matchingDialog.open)return;
  s.preview=preview;s.ordinal=ordinal;s.index=index;renderMatchingPreview();refreshMatchingApply();
  if(s.busy)matchingBusy(true);
  if(preview.cover_token)await matchingCoverPreview();
}
async function matchingCoverPreview(){
  const p=matchingState.preview,image=document.querySelector("#matching-cover"),note=document.querySelector("#matching-cover-note"),retry=document.querySelector('#matching-cover-preview');
  if(retry)retry.hidden=true;
  if(note)note.textContent='Loading cover preview…';
  try{
    const value=await callApi("catalog_thumbnail",p.cover_token);
    if(matchingState.preview!==p||!image?.isConnected)return;
    if(value)image.src=value;else image.alt='Cover preview unavailable';
    if(note)note.textContent=value?'':'Cover preview unavailable. You can retry.';
    if(retry)retry.hidden=Boolean(value);
  }catch(error){if(matchingState.preview===p&&note?.isConnected){note.textContent=error.message;if(retry)retry.hidden=false;}else if(image?.isConnected)throw error;}
}
async function applyMatching(){
  const s=matchingState,p=s.preview,generation=s.generation,dialog=document.querySelector("#detail-dialog"),view=dialog.firstElementChild;
  const cover=p.purpose==="cover",fields=cover?["cover"]:[...matchingDialog.querySelectorAll("[data-match-field]:checked")].map(input=>input.dataset.matchField);
  const parent=s.returnTo?.batch?.provider==='enrich'?s.returnTo.batch:null,originRow=parent?.rows.find(row=>row.item_id===p.current.id);
  const result=await callApi("apply_matching_work",s.batch.id,s.ordinal,s.index,p.revision,fields,true,fields.includes("title")&&p.protected.includes("title"),cover&&p.protected.includes("cover"),originRow?{job:parent.id,ordinal:originRow.ordinal}:null);
  s.batch=result.batch;s.preview=null;
  await loadItems();
  const current=detailItem?.id===result.item.id&&dialog.open&&dialog.firstElementChild===view;
  if(current)renderDetail(result.item);
  if(generation!==s.generation||!matchingDialog.open)return;
  if(s.returnTo&&!result.warning){await returnToEnrichment();toast('Missing details saved');return;}
  if(s.single&&current&&s.origin===view&&!result.warning){matchingDialog.close();document.querySelector(cover?"#detail-cover-toggle":"#edit-item")?.focus();toast(cover?"Official cover saved":"Metadata saved");return;}
  if(s.enrichment)await refreshEnrichmentResults();else renderMatchingBatch();
  if(result.warning)document.querySelector("#matching-error").textContent=result.warning;
}
async function matchingHistory(id){
 const rows=await callApi('matching_provenance',Number(id));
 matchingState.historyScroll=matchingDialog.querySelector('.metadata-scroll')?.scrollTop||0;matchingState.showingHistory=true;matchingState.keepScroll=false;
 matchingFrame('<button class="secondary-button" id="matching-back">← Back to '+(matchingState.preview?'preview':'results')+'</button><h3>Source history</h3>'+(rows.length?rows.map(row=>'<article class="source-history-row"><h4 data-user-content>'+escapeHTML(row.title)+'</h4><p class="settings-copy">'+escapeHTML(providerNames[row.source_provider]||row.source_provider||'Saved information')+(row.source_id?' · '+escapeHTML(row.source_id):'')+' · '+(row.release_year||'No year')+'</p>'+(row.applied_fields?.length?'<p>Applied: '+row.applied_fields.map(name=>escapeHTML(enrichmentFields[name]||name)).join(', ')+'</p>':'')+(row.evidence?'<p class="settings-hint">'+escapeHTML(row.evidence)+'</p>':'')+'<details><summary>Saved details</summary><p data-user-content>'+escapeHTML(row.description||'No description')+'</p></details></article>').join(''):'<p class="settings-copy">No metadata has been replaced for this work.</p>'));
}
document.addEventListener("click",event=>{
  if(event.target.closest("#find-metadata"))void openEnrichment(collectionState.selected.size?[...collectionState.selected]:null);
  const item=event.target.closest("[data-match-item]");if(item)void openMatching([Number(item.dataset.matchItem)]);
  if(event.target.closest("#match-imported")){document.querySelector("#transfer-dialog").close();void openMatching(transferState.importedIds);}
  const history=event.target.closest("[data-match-history]");if(history)void matchingAction(()=>matchingHistory(history.dataset.matchHistory));
  if(!matchingDialog.open)return;
  const s=matchingState;
  if(event.target.closest("#matching-stop")){
    s.stopping=s.running;s.running=false;s.confirmRun=false;
    if(s.stopping){const button=document.querySelector("#matching-stop");button.disabled=true;button.textContent="Stopping…";const progress=document.querySelector(".matching-progress");if(progress)progress.textContent="Finishing the current request. Your progress is saved.";}
    if(s.batch)void callApi("pause_matching_job",s.batch.id).then(batch=>{s.batch=batch;if(matchingDialog.open&&!s.busy)renderMatchingBatch();}).catch(error=>toast(error.message));
    return;
  }
  if(s.busy||s.running)return;
  if(event.target.closest("#matching-select-all")){s.selection=new Set(s.listing.ids);renderMatchingSelection();}
  if(event.target.closest("#matching-select-none")){s.selection.clear();renderMatchingSelection();}
  if(event.target.closest("#matching-create"))void matchingAction(async()=>{
    const key=[...s.selection].sort((a,b)=>a-b).join(',')+(s.enrichment?JSON.stringify([s.fillFields,s.fillProvider]):'');
    if(!s.enrichment||!s.batch||s.selectionKey!==key)s.batch=s.enrichment?await callApi("create_enrichment_job",[...s.selection],true,false,{fields:s.fillFields||['release_year','cover'],provider:s.fillProvider||'auto'}):await callApi("create_matching_job",[...s.selection],document.querySelector("#matching-provider").value,true,s.purpose);
    s.selectionKey=key;s.resultFilter=null;s.stage='search';renderMatchingBatch();if(s.enrichment)await runMatching();else if(s.single)await runSingleMatching();else if(s.purpose==="cover")await searchCover();
  });
  const job=event.target.closest("[data-matching-job]");if(job)void matchingAction(async()=>{
    s.batch=await callApi("get_matching_job",job.dataset.matchingJob,0,true);s.selection=new Set(s.batch.selection_ids);s.selectionKey=[...s.selection].sort((a,b)=>a-b).join(',');s.singleQuery=null;s.provider=s.batch.provider;
    s.filters={ids:[...s.selection]};s.listing=await callApi('matching_items',s.filters,0);s.stage=s.batch.total===s.batch.counts.pending+s.batch.counts.running?'search':'review';renderMatchingBatch();
  });
  const historyPage=event.target.closest("[data-matching-history-page]");if(historyPage)void matchingAction(async()=>{s.options=await callApi("matching_options",Number(historyPage.dataset.matchingHistoryPage));renderMatchingSelection();});
  const selectionPage=event.target.closest("[data-match-selection-page]");if(selectionPage)void matchingAction(async()=>{s.listing=await callApi("matching_items",s.filters,Number(selectionPage.dataset.matchSelectionPage));renderMatchingSelection();});
  const page=event.target.closest("[data-match-page]");if(page)void matchingAction(async()=>{s.batch=await callApi("get_matching_job",s.batch.id,Number(page.dataset.matchPage),false,s.resultFilter||null);renderMatchingBatch();});
  if(event.target.closest("#matching-start"))void matchingAction(runMatching);
  if(event.target.closest("#matching-retry-errors"))void matchingAction(async()=>{s.batch=await callApi("retry_matching_errors",s.batch.id);if(s.enrichment){s.stage='search';s.resultFilter=null;}renderMatchingBatch();});
  if(event.target.closest("#matching-new"))void matchingAction(async()=>{
    if(s.enrichment){
      const fields=s.fillFields,provider=s.fillProvider,selected=new Set(s.selection),choice=s.scopeChoice;
      s.stage='select';s.options=await callApi('matching_options');
      await prepareEnrichmentSelection(s.scopeFilters?.selected?.ids||null,s.scopeFilters?.current||{category:category()||(screenRoute()?'screen':undefined)},fields);
      if(choice&&s.scopeListings[choice]){s.scopeChoice=choice;s.listing=s.scopeListings[choice];s.filters=enrichmentSelectionFilters(s.scopeFilters[choice]);}
      if(fields)s.fillFields=fields;if(provider)s.fillProvider=provider;
      s.selection=new Set(s.listing.ids.filter(id=>selected.has(id)));renderMatchingSelection();return;
    }
    const cover=s.purpose==="cover";
    s.selection=new Set(cover?s.batch.rows.map(row=>row.item_id):[]);
    s.batch=null;s.preview=null;s.confirmRun=false;
    s.filters=cover?{ids:[...s.selection]}:{...s.filters};if(!cover)delete s.filters.ids;
    s.options=await callApi("matching_options");s.listing=await callApi("matching_items",s.filters,0);renderMatchingSelection();
  });
  const preview=event.target.closest("[data-match-preview]");if(preview)void matchingAction(()=>matchingPreview(Number(preview.dataset.matchPreview),Number(preview.dataset.candidate)));
  const retry=event.target.closest("[data-match-retry]");if(retry)void matchingAction(async()=>{const ordinal=Number(retry.dataset.matchRetry),input=matchingDialog.querySelector('[data-match-query="'+ordinal+'"]');s.batch=await callApi("retry_matching_work",s.batch.id,ordinal,input.value.trim()||null);renderMatchingBatch();});
  const skip=event.target.closest("[data-match-skip]");if(skip)void matchingAction(async()=>{s.batch=await callApi("skip_matching_work",s.batch.id,Number(skip.dataset.matchSkip));s.preview=null;if(s.enrichment)await refreshEnrichmentResults();else renderMatchingBatch();});
  if(event.target.closest("#matching-back")){
    if(s.showingHistory){s.showingHistory=false;if(s.preview){renderMatchingPreview();matchingDialog.querySelector('.metadata-scroll').scrollTop=s.historyScroll||0;if(s.preview.cover_token)void matchingAction(matchingCoverPreview);}else if(s.batch)renderMatchingBatch();else renderMatchingSelection();}
    else{s.preview=null;renderMatchingBatch();const body=matchingDialog.querySelector('.metadata-scroll');if(body)body.scrollTop=s.resultsScroll||0;}
  }
  if(event.target.closest('#matching-another')){
    if(s.enrichment)void matchingAction(()=>openManualMetadata(s.preview.current.id));
    else{s.preview=null;renderMatchingBatch();document.querySelector('#single-query')?.focus();}
  }
  if(event.target.closest("#matching-cover-preview"))void matchingAction(matchingCoverPreview);
  if(event.target.closest("#matching-apply"))void matchingAction(applyMatching);
});
document.addEventListener("change",event=>{
  const s=matchingState;
  if(event.target.matches("[data-match-field]"))refreshMatchingApply();
  if(event.target.id==="matching-provider")s.provider=event.target.value;
  if(event.target.matches("[data-match-select]")){
    const id=Number(event.target.dataset.matchSelect);if(event.target.checked)s.selection.add(id);else s.selection.delete(id);
    document.querySelector("#matching-selected").textContent=s.selection.size+" selected";
    document.querySelector("#matching-create").disabled=!s.selection.size;
    if(!s.enrichment)document.querySelector("#matching-create").textContent=s.purpose==='cover'?'Find cover':s.selection.size===1?'Find metadata':'Continue';
    else {refreshEnrichmentProvider();document.querySelector('#matching-create').disabled=!s.selection.size||!s.fillFields.length;}
  }
  if(event.target.id==="matching-limit"){s.limit=Math.min(s.enrichment?20000:25,Math.max(1,Number(event.target.value)||10));s.confirmRun=false;renderMatchingBatch();}
});
matchingDialog.addEventListener("close",()=>{
  // A queued close event must not cancel a search opened since that close.
  if(matchingDialog.open)return;
  const wasRunning=matchingState.running;
  matchingState.generation++;matchingState.running=false;
  // Viewing a background job is read-only. Only Stop or closing a manually
  // started search should pause its worker.
  const batch=matchingState.batch;
  if(batch&&(wasRunning||!batch.automatic_state||batch.automatic_state==='manual'))void callApi("pause_matching_job",batch.id).catch(()=>{});
});
