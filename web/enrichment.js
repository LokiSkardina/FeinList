"use strict";
const enrichmentLabels={...matchingLabels,not_configured:'No available source',enriched:'Applied',applied:'Applied',filled:'Already complete',download_error:'Image unavailable'};
const enrichmentFields={release_year:'Year',description:'English description',genres:'Genres',original_title:'Original title',cover:'Cover',source:'Source link'};
function openEnrichment(ids=null,scope=null){return openMatching(ids,scope,true);}
function enrichmentFooter(body,back=null){return '<div class="workflow-footer">'+(back?'<button class="secondary-button" id="'+back+'">Back to selection</button>':'')+'<div class="workflow-next">'+body+'</div></div>';}
function matchingPagination(b,attribute='data-match-page'){
 if(b.pages<=1)return '';
 return '<div class="import-pagination"><button class="secondary-button compact-button" '+attribute+'="'+Math.max(0,b.page-1)+'" '+(!b.page?'disabled':'')+'>← Previous</button><span>'+(b.page+1)+' / '+b.pages+'</span><button class="secondary-button compact-button" '+attribute+'="'+(b.page+1)+'" '+(b.page+1>=b.pages?'disabled':'')+'>Next →</button></div>';
}
function matchingSavedSearches(){
 const s=matchingState,o=s.options;if(!o?.jobs.length)return '';
 return '<details class="library-more matching-saved" '+(s.historyOpen?'open':'')+'><summary>Saved searches & history</summary><div class="matching-history">'+o.jobs.map(job=>'<button class="secondary-button" data-matching-job="'+job.id+'"><span>'+escapeHTML(job.purpose==='cover'?'Find cover':job.provider==='enrich'?'Complete information':'Find metadata')+' · '+job.total+' works</span><small>'+escapeHTML(job.title||'Your collection')+' · '+(job.remaining?job.remaining+' remaining':job.review?job.review+' to review':'Finished')+'</small></button>').join('')+'</div>'+(o.jobs_pages>1?'<div class="import-pagination"><button class="secondary-button compact-button" data-matching-history-page="'+Math.max(0,o.jobs_page-1)+'" '+(!o.jobs_page?'disabled':'')+'>Newer</button><span>'+(o.jobs_page+1)+' / '+o.jobs_pages+'</span><button class="secondary-button compact-button" data-matching-history-page="'+(o.jobs_page+1)+'" '+(o.jobs_page+1>=o.jobs_pages?'disabled':'')+'>Older</button></div>':'')+'</details>';
}
function enrichmentSelectionFilters(scope){return {...scope,missing_metadata:true,missing_fields:[...matchingState.fillFields]};}
async function refreshEnrichmentSelection(preserveSelection=true){
 const s=matchingState,generation=s.generation,previousIds=new Set(s.listing?.ids||[]),selected=new Set(s.selection);
 const entries=await Promise.all(Object.entries(s.scopeFilters).map(async([name,scope])=>[name,scope?(await callApi('matching_items',enrichmentSelectionFilters(scope),0)):null]));
 if(generation!==s.generation||!matchingDialog.open)return false;
 s.scopeListings=Object.fromEntries(entries);s.listing=s.scopeListings[s.scopeChoice];s.filters=enrichmentSelectionFilters(s.scopeFilters[s.scopeChoice]);
 s.selection=new Set(s.listing.ids.filter(id=>!preserveSelection||selected.has(id)||!previousIds.has(id)));
 return true;
}
async function prepareEnrichmentSelection(ids,filters,fields=['release_year','cover']){
 const s=matchingState;s.fillFields=[...fields];s.fillProvider='auto';s.resultFilter=null;s.keepScroll=false;
 const current=filters.ids?{category:category()||(screenRoute()?'screen':appState.route==='games'?'game':undefined),query:appState.query,status:appState.status,sort:appState.sort}:{...filters};delete current.ids;
 const section={category:current.category?(current.category==='game'?'game':'screen'):appState.route==='games'?'game':screenRoute()?'screen':undefined};
 s.scopeFilters={selected:ids?.length?{ids}:null,current,section};s.scopeChoice=ids?.length?'selected':'current';
 await refreshEnrichmentSelection(false);
}
function renderEnrichmentSelection(preserveScroll=false){
 const s=matchingState,list=s.listing;s.stage='select';s.keepScroll=preserveScroll;
 const configureOpen=matchingDialog.querySelector('#enrichment-configure')?.open,worksOpen=matchingDialog.querySelector('#enrichment-works')?.open;
 const sources=enrichmentSources();
 if(s.fillProvider!=='auto'&&!sources.some(source=>source.provider===s.fillProvider))s.fillProvider='auto';
 matchingFrame('<p class="settings-copy">Fill empty fields automatically. Uncertain matches stay for your review.</p><label class="field-label" for="enrichment-scope">Works to complete</label><div class="enrichment-scope-row"><select id="enrichment-scope">'+[['selected','Selected'],['current','Current filter'],['section','All in section']].map(([value,label])=>'<option value="'+value+'" '+(s.scopeChoice===value?'selected':'')+' '+(!s.scopeListings?.[value]?'disabled':'')+'>'+label+' · '+(s.scopeListings?.[value]?.total||0)+'</option>').join('')+'</select><span class="matching-progress" id="matching-selected" role="status">'+s.selection.size+' selected</span></div>'+'<p class="enrichment-fill-summary">Fill: '+(s.fillFields.length?s.fillFields.map(name=>escapeHTML(enrichmentFields[name])).join(', '):'No fields selected')+'. Saved information stays unchanged.</p>'+(!list.total?'<p class="settings-copy">No works need these fields filled. Choose other fields or another group of works.</p>':'')+
 '<details class="library-more" id="enrichment-configure" '+(configureOpen?'open':'')+'><summary>Search options</summary><div class="metadata-options"><label class="field-label" for="enrichment-provider">Source</label><select id="enrichment-provider"><option value="auto">Available sources</option>'+sources.map(source=>'<option value="'+source.provider+'" '+(!s.options.providers[source.provider]?'disabled':'')+'>'+escapeHTML(source.name)+(!s.options.providers[source.provider]?' · not configured':'')+'</option>').join('')+'</select><fieldset class="metadata-fields"><legend class="field-label">Fill empty fields only</legend><div class="metadata-field-options">'+Object.entries(enrichmentFields).filter(([name])=>name!=='source').map(([name,label])=>'<label><input type="checkbox" id="enrichment-field-'+name+'" data-fill-field="'+name+'" '+(s.fillFields.includes(name)?'checked':'')+'> '+label+'</label>').join('')+'</div></fieldset><p class="settings-hint">Only connected sources are used. Source links are saved with the information. Closing this window stops this search and keeps its progress.</p></div></details>'+
 '<details class="library-more" id="enrichment-works" '+(worksOpen?'open':'')+'><summary>Choose individual works ('+list.total+')</summary><div class="matching-actions"><button class="secondary-button compact-button" id="matching-select-all">Select all</button><button class="secondary-button compact-button" id="matching-select-none">Clear selection</button></div><div class="import-table-wrap"><table class="import-table enrichment-work-table"><thead><tr><th>Select</th><th>Title</th><th>Year</th><th>Category</th></tr></thead><tbody>'+list.items.map(item=>'<tr><td><input type="checkbox" data-match-select="'+item.id+'" aria-label="Select '+escapeHTML(item.title)+'" '+(s.selection.has(item.id)?'checked':'')+'></td><td data-user-content>'+escapeHTML(item.title)+'</td><td>'+(item.release_year||'No year')+'</td><td>'+singular[item.category]+'</td></tr>').join('')+'</tbody></table></div>'+matchingPagination(list,'data-match-selection-page')+'</details>'+matchingSavedSearches()+enrichmentFooter('<button class="secondary-button" data-close="matching-dialog">Cancel</button><button class="primary-button" id="matching-create" '+(!s.selection.size||!s.fillFields.length?'disabled':'')+'>Fill missing details</button>'));
 document.querySelector('#enrichment-provider').value=s.fillProvider;
}
function enrichmentSources(){
 const s=matchingState,groups=s.listing.category_ids;
 const categories=Object.entries(groups).filter(([,ids])=>ids.some(id=>s.selection.has(id))).map(([category])=>category);
 return categories.length?metadataSources(null,'fill').filter(source=>categories.every(category=>source.categories.includes(category))):[];
}
function refreshEnrichmentProvider(){
 const s=matchingState,select=document.querySelector('#enrichment-provider'),sources=enrichmentSources();
 if(s.fillProvider!=='auto'&&!sources.some(source=>source.provider===s.fillProvider))s.fillProvider='auto';
 select.innerHTML='<option value="auto">Available sources</option>'+sources.map(source=>'<option value="'+source.provider+'" '+(!s.options.providers[source.provider]?'disabled':'')+'>'+escapeHTML(source.name)+(!s.options.providers[source.provider]?' · not configured':'')+'</option>').join('');
 select.value=s.fillProvider;
}
function matchingResultRows(batch,enrichment=false){
 return '<div class="metadata-results">'+(batch.rows.length?batch.rows.map(row=>{
  const problem=['error','unavailable','not_configured','rate_limited','download_error'].includes(row.state),candidates=row.state==='review'&&row.candidates.length;
  const action=candidates?'<button class="secondary-button" data-review-row="'+row.ordinal+'">Review</button>':problem?'<button class="secondary-button" data-result-retry="'+row.ordinal+'">Retry</button>':['review','missing','not_found','not_supplied'].includes(row.state)?'<button class="secondary-button" '+(enrichment?'data-enrichment-manual="'+row.item_id:'data-result-retry="'+row.ordinal)+'">'+(enrichment?'Find match':'Search again')+'</button>':'';
  return '<article class="metadata-result" data-result-row="'+row.ordinal+'"><img src="'+escapeHTML(row.cover_url||'assets/blank.svg')+'" width="44" height="66" alt="" loading="lazy"><div><h3 data-user-content>'+escapeHTML(row.title)+'</h3><p class="settings-hint">'+(row.release_year||'No year')+' · '+singular[row.category]+'</p><p class="result-status" data-state="'+row.state+'">'+escapeHTML((enrichment?enrichmentLabels:matchingLabels)[row.state]||row.state)+'</p>'+(row.message||row.proposed_fields?.length?'<details class="result-details"><summary>Details</summary><p data-user-content>'+escapeHTML(row.message)+'</p>'+(row.proposed_fields?.length?'<p>Found: '+row.proposed_fields.map(name=>escapeHTML(enrichmentFields[name])).join(', ')+'</p>':'')+'</details>':'')+'</div><div class="result-action">'+action+'</div></article>';
 }).join(''):'<p class="settings-copy">No works in this result group.</p>')+'</div>';
}
async function refreshEnrichmentResults(){
 const s=matchingState;if(!s.batch||s.batch.provider!=='enrich')return;
 s.batch=await callApi('get_matching_job',s.batch.id,s.batch.page,false,s.resultFilter||null);if(matchingDialog.open)renderEnrichmentBatch();
}
function renderEnrichmentBatch(){
 const s=matchingState,b=s.batch,c=b.counts;s.enrichment=true;s.keepScroll=true;if(s.stage==='select'){renderEnrichmentSelection();return;}
 const remaining=c.pending+c.running,errors=matchingFailures(c)+c.download_error,saved=c.enriched+c.applied,missing=c.missing+c.not_found+c.not_supplied;
 const background=b.automatic_state==='queued',running=s.running||background;
 const summaries=[['Processed',b.total-remaining],['Filled',saved],['Needs review',c.review],['Not found',missing],['Errors',errors],['Already complete',c.filled],['Skipped',c.skipped]];
 const notice=b.autofill?'Only empty, unprotected fields are filled.':'This saved search uses an earlier fill mode. '+(b.review_first?'Found information still needs Apply.':'Verified matches are saved during the search.');
 matchingFrame('<p class="matching-progress" role="status">'+(s.stopping?'Finishing the current request…':background?'Completing in background · '+(b.total-remaining)+' of '+b.total:s.running?'Searching · '+(b.total-remaining)+' of '+b.total:remaining?'Search paused · '+remaining+' remaining':'Search finished')+'</p><div class="metadata-summary">'+summaries.filter(([label,count])=>label==='Processed'||count>0).map(([label,count])=>'<span>'+label+'<strong>'+count+'</strong></span>').join('')+'</div><progress class="metadata-progress" value="'+(b.total-remaining)+'" max="'+Math.max(1,b.total)+'" aria-label="Works processed"></progress><p class="settings-hint">'+notice+' Progress is kept when you close this window.</p><div class="matching-actions">'+(c.review?'<button class="secondary-button" data-result-filter="review">Review matches ('+c.review+')</button>':'')+(errors?'<button class="secondary-button" id="matching-retry-errors">Retry errors ('+errors+')</button>':'')+(c.not_configured?'<button class="secondary-button" id="enrichment-sources">Connect sources</button>':'')+'</div><label class="field-label" for="enrichment-result-filter">Show results</label><select id="enrichment-result-filter">'+[['','All results'],['review','Needs review'],['errors','Errors'],['missing','Not found / unavailable information'],['saved','Applied'],['pending','Remaining'],...(b.ready_to_apply?[['ready','Ready to apply']]:[])].map(([name,label])=>'<option value="'+name+'" '+((s.resultFilter||'')===name?'selected':'')+'>'+label+'</option>').join('')+'</select>'+matchingResultRows(b,true)+matchingPagination(b)+enrichmentFooter((running?'<button class="secondary-button" id="matching-stop" '+(s.stopping?'disabled':'')+'>Stop</button>':(remaining?'<button class="primary-button" id="matching-start">Resume search ('+remaining+')</button>':'')+(b.ready_to_apply?'<button class="primary-button" id="enrichment-apply">Apply found information ('+b.ready_to_apply+')</button>':'')+'<button class="secondary-button" data-close="matching-dialog">Done</button>'),'matching-new'));
 document.querySelector('#matching-error').textContent=b.pause_reason||'';
 if(s.running)matchingBusy(true);
}
async function returnToEnrichment(){const saved=matchingState.returnTo;if(!saved)return;Object.assign(matchingState,saved,{returnTo:null,preview:null,single:false,showingHistory:false,busy:true});await refreshEnrichmentResults();}
async function openManualMetadata(id){
 const s=matchingState,saved={...s,selection:new Set(s.selection),returnTo:null,preview:null,busy:false,running:false};
 s.returnTo=saved;s.enrichment=false;s.single=true;s.preview=null;s.singleQuery=null;s.purpose='metadata';s.origin=null;
 s.batch=await callApi('create_matching_job',[Number(id)],'auto',true);renderMatchingBatch();await runSingleMatching(false);
}
 document.addEventListener('toggle',event=>{if(event.target.matches?.('.matching-saved'))matchingState.historyOpen=event.target.open;},true);
 document.addEventListener('change',event=>{
 const s=matchingState;
 if(event.target.id==='enrichment-scope'){s.scopeChoice=event.target.value;s.filters=enrichmentSelectionFilters(s.scopeFilters[s.scopeChoice]);s.listing=s.scopeListings[s.scopeChoice];s.selection=new Set(s.listing.ids);s.batch=null;renderEnrichmentSelection();}
 if(event.target.id==='enrichment-provider')s.fillProvider=event.target.value;
 if(event.target.matches('[data-fill-field]')&&!s.busy){
  const previous=s.fillFields,fieldId=event.target.id,fields=[...matchingDialog.querySelectorAll('[data-fill-field]:checked')].map(input=>input.dataset.fillField);
  void matchingAction(async()=>{
   s.fillFields=fields;
   try{if(await refreshEnrichmentSelection()){s.batch=null;renderEnrichmentSelection(true);}}
   catch(error){s.fillFields=previous;if(matchingDialog.open)renderEnrichmentSelection(true);throw error;}
   finally{if(matchingDialog.open)document.getElementById(fieldId)?.focus({preventScroll:true});}
  });
 }
 if(event.target.id==='enrichment-result-filter')void matchingAction(async()=>{s.resultFilter=event.target.value||null;s.batch=await callApi('get_matching_job',s.batch.id,0,false,s.resultFilter);renderMatchingBatch();});
});
 document.addEventListener('click',event=>{
 const target=event.target,s=matchingState,scoped=target.closest?.('[data-enrich-scope]');if(scoped)void openEnrichment(null,{category:scoped.dataset.enrichScope});
 if(target.closest?.('#enrich-imported')){document.querySelector('#transfer-dialog').close();void openEnrichment(transferState.importedIds);}
 if(target.closest?.('#enrich-steam')){steamDialog.close();void openEnrichment(steamState.importedIds);}
 if(!matchingDialog.open||s.busy||s.running)return;
 if(target.closest?.('#enrichment-switch'))void matchingAction(async()=>{s.enrichment=true;s.purpose='metadata';s.batch=null;await prepareEnrichmentSelection([...s.selection],s.filters);renderEnrichmentSelection();});
 if(target.closest?.('#enrichment-apply'))void matchingAction(async()=>{const result=await callApi('apply_enrichment_job',s.batch.id,true);s.batch=result.batch;await loadItems();await refreshEnrichmentResults();toast(result.applied+' works updated');});
 if(target.closest?.('#enrichment-sources')){settingsState.tab='sources';void openSettings();}
 if(target.closest?.('#matching-return'))void matchingAction(returnToEnrichment);
 const filtered=target.closest?.('[data-result-filter]');if(filtered)void matchingAction(async()=>{s.resultFilter=filtered.dataset.resultFilter;s.batch=await callApi('get_matching_job',s.batch.id,0,false,s.resultFilter);renderMatchingBatch();});
 const retry=target.closest?.('[data-result-retry]');if(retry)void matchingAction(async()=>{s.batch=await callApi('retry_matching_work',s.batch.id,Number(retry.dataset.resultRetry));s.resultFilter=null;renderMatchingBatch();});
 const manual=target.closest?.('[data-enrichment-manual]');if(manual)void matchingAction(()=>openManualMetadata(manual.dataset.enrichmentManual));
 const review=target.closest?.('[data-review-row]');if(review)void matchingAction(()=>openMatchingCandidates(Number(review.dataset.reviewRow)));
});
