"use strict";
const completionState={value:null,revision:null,paintRevision:null,busy:false};
function paintCompletion(value){
 const panel=document.querySelector('#automatic-completion');if(!panel)return;
 completionState.value=value;
 panel.hidden=!value.job&&!value.error;
 if(panel.hidden)return;
 const running=value.enabled&&value.state==='queued';
 const needsSource=value.counts?.not_configured||0;
 const retryable=['error','unavailable','not_configured','rate_limited','download_error'].some(state=>value.counts?.[state]);
 const totals=[[value.completed,'completed'],[value.partial,'partial'],[value.review,'need review'],[needsSource,needsSource===1?'work needs a connected source':'works need a connected source'],[value.unavailable-needsSource,'unavailable'],[value.missing,'not found']].filter(([count])=>count>0).map(([count,label])=>count+' '+label).join(' · ');
 const summary=value.job?(running?'Completing library · '+value.processed+' / '+value.total:value.remaining?'Completion paused · '+value.processed+' / '+value.total:totals||'No missing details found.'):'Completion could not start';
 const hint=value.error||(needsSource?'Your works are saved. Connect a source, then retry missing details.':'');
 const actions=[
  value.job?'<button type="button" class="secondary-button compact-button" data-completion-history aria-haspopup="dialog">View results</button>':'',
  needsSource?'<button type="button" class="secondary-button compact-button" data-completion-sources aria-haspopup="dialog">Connect source</button>':'',
  running?'<button type="button" class="secondary-button compact-button" data-completion-stop>Stop</button>':'',
  !running&&value.enabled&&(value.remaining||value.error||retryable)?'<button type="button" class="secondary-button compact-button" data-completion-resume>'+(value.remaining||value.error?'Resume':'Retry')+'</button>':''
 ].join('');
 panel.innerHTML=`<div class="completion-heading"><span role="status">${escapeHTML(summary)}</span><button type="button" class="icon-button" data-completion-dismiss aria-label="Hide completion summary" title="Hide summary">${icon('close')}</button></div>${hint?`<p class="settings-hint">${escapeHTML(hint)}</p>`:''}${actions?`<div class="completion-actions">${actions}</div>`:''}`;
}
async function refreshCompletion(){
 if(completionState.busy||!window.feinlistReady)return;
 completionState.busy=true;
 try{
  const value=await callApi('automatic_completion_status');
  const revision=JSON.stringify([value.job,value.revision]);
  const changed=completionState.revision!==revision;
  const paintRevision=JSON.stringify([revision,value.state,value.enabled,value.error]);
  if(completionState.paintRevision!==paintRevision){paintCompletion(value);completionState.paintRevision=paintRevision;}
  if(changed&&value.job&&!appState.pending&&!document.querySelector('dialog[open]')&&!collectionState.selected.size){
   const request=appState.request;
   const data=await callApi('get_library',libraryViewFilters());
   if(request===appState.request&&!appState.pending&&!document.querySelector('dialog[open]')&&!collectionState.selected.size){
    applyLibraryView(data);updateGrid();completionState.revision=revision;
   }
  }else if(!value.job)completionState.revision=revision;
  const results=matchingDialog.querySelector('.metadata-results'),displayed=matchingState.batch;
  if(results&&matchingDialog.open&&displayed?.id===value.job&&!matchingState.busy&&!matchingState.running&&!matchingState.preview&&!matchingState.showingHistory){
   const generation=matchingState.generation;
   const batch=await callApi('get_matching_job',value.job,displayed.page,false,matchingState.resultFilter||null);
   // Only update the same results view. A delayed poll must not replace a
   // candidate picker, preview, different page or a newer user action.
   if(generation===matchingState.generation&&matchingDialog.open&&results.isConnected&&matchingState.batch===displayed&&!matchingState.busy&&!matchingState.running&&!matchingState.preview&&!matchingState.showingHistory&&JSON.stringify(batch)!==JSON.stringify(displayed)){
    const scroll=matchingDialog.querySelector('.metadata-scroll')?.scrollTop||0;
    const expanded=[...results.querySelectorAll('[data-result-row]')].filter(row=>row.querySelector('.result-details')?.open).map(row=>row.dataset.resultRow);
    const active=document.activeElement,focusedRow=active.closest('[data-result-row]')?.dataset.resultRow;
    const focusSelector=['.result-details>summary','[data-review-row]','[data-result-retry]','[data-enrichment-manual]'].find(selector=>active.matches(selector));
    matchingState.batch=batch;renderMatchingBatch();
    for(const ordinal of expanded){const details=matchingDialog.querySelector('[data-result-row="'+ordinal+'"] .result-details');if(details)details.open=true;}
    if(focusedRow!==undefined&&focusSelector)matchingDialog.querySelector('[data-result-row="'+focusedRow+'"] '+focusSelector)?.focus({preventScroll:true});
    matchingDialog.querySelector('.metadata-scroll').scrollTop=scroll;
   }
  }
 }catch(error){/* Import and offline browsing remain available. */}
 finally{completionState.busy=false;}
}
document.addEventListener('click',event=>{
 const target=event.target;
 if(target.closest('[data-completion-dismiss]'))document.querySelector('#automatic-completion').hidden=true;
 if(target.closest('[data-completion-sources]')){settingsState.tab='sources';void openSettings();}
 if(target.closest('[data-completion-stop],[data-completion-resume]'))void callApi('control_automatic_completion',Boolean(target.closest('[data-completion-resume]'))).then(paintCompletion).catch(error=>toast(error.message));
 if(target.closest('[data-completion-history]'))void (async()=>{
  const job=completionState.value?.job;if(!job||matchingDialog.open)return;
  await openEnrichment();
  if(!matchingDialog.open)return;
  await matchingAction(async()=>{matchingState.batch=await callApi('get_matching_job',job,0,true);matchingState.stage='review';renderMatchingBatch();});
 })().catch(error=>toast(error.message));
});
setInterval(()=>{void refreshCompletion();},2000);
