(async()=>{
 const $=s=>document.querySelector(s),checks=[],wait=(ms=25)=>new Promise(r=>setTimeout(r,ms));
 const assert=(v,label)=>{if(!v)throw Error(label);checks.push(label);};
 const until=async(fn,label)=>{for(let i=0;i<1000;i++){if(fn())return;await wait();}throw Error('Timed out: '+label);};
 const click=async s=>{assert(Boolean($(s)),'Control available: '+s);$(s).click();await wait();};
 async function close(){for(const d of [...document.querySelectorAll('dialog[open]')].reverse())d.close();await wait(150);}
 async function idle(){await until(()=>!matchingState.busy&&!matchingState.running,'metadata idle');}
 try{
  await close();await pywebview.api.journey_prepare_files();settingsState.tab='transfer';await openSettings();
  const size=()=>{const r=$('#settings-dialog').getBoundingClientRect();return [r.width,r.height];},before=size();
  assert($('.library-section')&&document.querySelectorAll('.library-section').length===3,'Library has three compact sections');
  assert(!$('[data-import-library=csv]'),'Kinopoisk has no duplicate import action');
  const sections=[...document.querySelectorAll('.library-section')];for(const d of sections){d.open=true;assert(JSON.stringify(before)===JSON.stringify(size()),'Settings size stays stable: '+d.querySelector('h4').textContent);}
  assert($('[data-import-library=zip]').className===$('[data-export-library=zip]').className,'ZIP backup and restore have equal button hierarchy');
  await pywebview.api.journey_backup_target('imdb.csv');await prepareImport('screen_csv');
  assert(transferState.preview.info.profile==='IMDb'&&!$('#import-mapping-form'),'IMDb skips manual column mapping');
  await click('#import-back-mapping');await until(()=>!transferState.busy,'back to columns');
  assert($('#import-id-type').value==='omdb'&&$('[data-column=source_id]').value==='0','Back to columns preserves the detected IMDb identifier');
  $('#import-mapping-form').requestSubmit();await until(()=>!transferState.busy&&transferState.preview?.stage!=='mapping','CSV preview');
  if(transferState.preview.counts.selected){await click('#import-confirm');await until(()=>!transferState.busy&&!transferState.preview,'CSV import');}
  else assert(transferState.preview.counts.duplicates===3,'Repeated CSV import is safely skipped');
  await close();
  const all=(await callApi('get_library')).items,toy=all.find(i=>i.original_title==='Toy Story');
  const dune=all.find(i=>i.title==='Dune')||await callApi('add_item',{title:'Dune',category:'movie',status:'paused',description:'My own notes.'});
  await callApi('save_api_key','omdb','fixture-valid');
  await openEnrichment([toy.id,dune.id]);assert(matchingState.stage==='select'&&matchingState.selection.size===2,'Complete information starts with the selected works');
  const requests=await pywebview.api.journey_request_count();await click('#matching-create');await idle();const job=matchingState.batch.id;
  assert(matchingState.stage==='search'&&matchingState.batch.total===2,'Continue shows the selected works, missing fields and sources');
  assert(await pywebview.api.journey_request_count()===requests,'Selection check makes no network requests');
  await click('#matching-new');await idle();assert(matchingState.selection.size===2,'Back keeps the selection');
  await click('#matching-create');await idle();assert(matchingState.batch.id===job,'Continue reuses the saved search when selection is unchanged');
  const original=await callApi('get_item',toy.id);await click('#matching-start');await idle();
  assert(matchingState.stage==='review'&&matchingState.batch.ready_to_apply===1,'Search leads to review with one verified work ready to apply');
  assert(JSON.stringify(await callApi('get_item',toy.id))===JSON.stringify(original),'Searching leaves the saved work unchanged until Apply');
  assert(matchingState.batch.counts.review===1,'Ambiguous matches are held for explicit review');
  const row=matchingState.batch.rows.find(r=>r.item_id===dune.id),index=row.candidates.findIndex(c=>c.source_id==='tt15239678');
  await click(`[data-match-preview="${row.ordinal}"][data-candidate="${index}"]`);await idle();
  assert(matchingState.preview&&!$('[data-match-field=title]').checked&&!$('[data-match-field=description]').checked,'Preview protects the saved title and personal description');
  await click('#matching-back');assert(matchingState.stage==='review'&&!matchingState.preview&&matchingState.batch.id===job,'Back returns from the candidate without losing results');
  await click('#enrichment-search-step');assert(matchingState.stage==='search','Back returns to the search summary without new requests');
  await click('#matching-new');await idle();assert(matchingState.selection.size===2,'Back from results keeps the original selection');
  await click('#matching-create');await idle();await click('#enrichment-review-step');
  const count=await pywebview.api.journey_request_count();await click('#enrichment-apply');await idle();
  assert((await callApi('get_item',toy.id)).description.length>30&&await pywebview.api.journey_request_count()===count,'Apply saves verified details without further requests');
  assert((await callApi('get_item',dune.id)).description==='My own notes.','Ambiguous work and user notes are unchanged by bulk Apply');
  await click(`[data-enrichment-manual="${dune.id}"]`);await idle();assert($('#single-search')&&!$('.workflow-steps'),'One-work search stays simple');
  await click('#matching-return');await idle();assert(matchingState.enrichment&&matchingState.batch.id===job&&matchingState.stage==='review','One-work search has a return route to the original results');
  const correct=matchingState.batch.rows.find(r=>r.item_id===dune.id),ci=correct.candidates.findIndex(c=>c.source_id==='tt15239678');
  await click(`[data-match-preview="${correct.ordinal}"][data-candidate="${ci}"]`);await idle();await click('#matching-apply');await idle();
  assert((await callApi('get_item',dune.id)).source_id==='tt15239678'&&(await callApi('get_item',dune.id)).description==='My own notes.','Explicit candidate Apply saves only the chosen information');
  await pywebview.api.journey_snapshot('review-complete');await close();
  const games=[];for(const [source_id,title] of [['620','Portal 2'],['400','Portal'],['292030','The Witcher 3: Wild Hunt']])games.push(await callApi('add_item',{title,category:'game',source_provider:'steam',source_id,status:'paused'}));
  await pywebview.api.journey_mode('slow');await openEnrichment(games.map(i=>i.id));await click('#matching-create');await idle();
  await click('#matching-start');await until(()=>matchingState.running,'search started');const stoppedJob=matchingState.batch.id;await click('#matching-stop');await idle();
  assert(matchingState.batch.counts.pending>0&&!matchingState.batch.counts.running,'Stop saves remaining works for later');
  const checkpoint=matchingState.batch.counts.pending,beforeClose=await pywebview.api.journey_request_count();await close();await openEnrichment(null,{category:'game'});
  assert(await pywebview.api.journey_request_count()===beforeClose&&!$('.matching-saved').open,'History is compact and opening it makes no requests');
  $('.matching-saved').open=true;await click(`[data-matching-job="${stoppedJob}"]`);await idle();
  assert(matchingState.batch.counts.pending===checkpoint,'Reopened saved search retains unfinished works');
  if(matchingState.stage==='review')await click('#enrichment-search-step');await pywebview.api.journey_mode('normal');await click('#matching-start');await idle();
  assert(!matchingState.batch.counts.pending&&matchingState.batch.ready_to_apply===3,'Resume finds the remaining works and retains earlier proposals');
  await click('#enrichment-apply');await idle();assert((await callApi('get_item',games[0].id)).status==='paused','Apply preserves game status');
  await close();await callApi('save_api_key','omdb',null,true);
  const missing=await callApi('add_item',{title:'Unconnected movie',category:'movie'});settingsState.tab='transfer';await openSettings();await openEnrichment([missing.id]);await click('#matching-create');await idle();
  assert($('#enrichment-sources')&&$('#matching-start').disabled,'Missing credentials explain the required action before searching');await click('#enrichment-sources');await wait(150);
  assert($('#settings-dialog').matches(':modal')&&settingsState.tab==='sources'&&!$('#settings-content').querySelector('input')?.value,'Sources can open above the existing Settings window');
  $('#settings-dialog').close();await wait(150);assert(matchingDialog.open,'Closing Sources returns to Complete information');await close();
  settingsState.tab='transfer';await openSettings();await pywebview.api.journey_backup_target('library-ux.zip');await exportLibrary('zip');
  assert($('#transfer-notice').textContent.includes('File saved'),'ZIP backup has a visible saved result');
  assert(!window.feinlistErrors.length,'No unhandled JavaScript errors');
  return {ok:true,checks,records:(await callApi('get_library')).total,stoppedJob};
 }catch(error){return {ok:false,checks,error:error.stack||String(error),stage:matchingState.stage,batch:matchingState.batch,js_errors:window.feinlistErrors};}
})();
