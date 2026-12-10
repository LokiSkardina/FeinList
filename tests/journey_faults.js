(async()=>{
  const $=s=>document.querySelector(s),checks=[],timings=[],wait=(ms=25)=>new Promise(r=>setTimeout(r,ms));
  const assert=(v,label)=>{if(!v)throw Error(label);checks.push(label);};
  const until=async(fn,label)=>{for(let i=0;i<600;i++){if(fn())return;await wait();}throw Error('Timed out: '+label);};
  async function close(){for(const d of document.querySelectorAll('dialog[open]'))d.close();await wait(120);}
  async function addSource(provider,value){
    if(!$(`[data-provider="${provider}"]`)){$('#source-add').click();$(`[data-source-add="${provider}"]`).click();}
    else {const row=$(`[data-provider="${provider}"]`);row.open=true;$(`[data-key-edit="${provider}"]`).click();}
    $(`#key-${provider}`).value=value;$(`[data-key-form="${provider}"]`).requestSubmit();await until(()=>!settingsState.busy,'save credential');
  }
  async function check(provider){$(`[data-provider="${provider}"]`).open=true;$(`[data-key-check="${provider}"]`).click();await until(()=>!settingsState.busy,'check source');}
  try{
    settingsState.tab='sources';await openSettings();$('#source-add').click();$('[data-source-add=omdb]').click();
    $('#key-omdb').value='';$('[data-key-form=omdb]').requestSubmit();await wait();assert(!settingsState.sources.omdb.saved&&!$('#key-omdb').checkValidity(),'Empty credential is rejected before any connection claim');
    $('#key-omdb').value='arbitrary words';$('[data-key-form=omdb]').requestSubmit();await until(()=>!settingsState.busy,'save arbitrary string');
    assert(settingsState.sources.omdb.saved&&!settingsState.sources.omdb.verified,'Saving an arbitrary string is labelled saved, never verified');
    await check('omdb');assert(!settingsState.sources.omdb.verified&&$('[data-provider=omdb] .settings-source-result').textContent.includes('rejected'),'Rejected key produces visible instructions without claiming success');
    const malformed=await pywebview.api.save_api_key('omdb','bad\ncredential');assert(!malformed.ok,'Malformed credentials are rejected at the backend boundary');
    await addSource('omdb','fixture-valid');await check('omdb');assert(settingsState.sources.omdb.verified&&!$('#key-omdb').value,'Valid mocked OMDb connection verifies and clears its secret input');
    for(const provider of ['tmdb','rawg']){await addSource(provider,'fixture-valid');await check(provider);assert(settingsState.sources[provider].verified,provider+' controlled authorization succeeds');$(`[data-key-remove="${provider}"]`).click();await until(()=>!settingsState.busy,'disconnect '+provider);}
    await pywebview.api.journey_mode('offline');await check('omdb');assert(!settingsState.sources.omdb.verified&&$('[data-provider=omdb] .settings-source-result').textContent.includes('connect'),'Unavailable source revokes session verification and reports the connection problem');
    await pywebview.api.journey_mode('normal');await check('omdb');assert(settingsState.sources.omdb.verified,'Reconnection succeeds after availability returns');
    $('[data-key-remove=omdb]').click();await until(()=>!settingsState.busy,'disconnect OMDb');assert(!settingsState.sources.omdb.saved&&!$('[data-provider=omdb]'),'Disconnect removes the optional connection');
    await addSource('omdb','fixture-valid');assert(!settingsState.sources.omdb.verified,'Reconnect does not falsely reuse an earlier verified state');
    assert(!$('#settings-dialog').textContent.includes('fixture-valid')&&![...$('#settings-dialog').querySelectorAll('input[type=password]')].some(i=>i.value),'Saved secrets are absent from text and input values');
    await close();
    const ambiguous=await callApi('add_item',{title:'Dune',category:'movie',status:'paused',description:'My notes must be retained.'});await openMatching([ambiguous.id]);await until(()=>!matchingState.busy,'ambiguous search');
    assert(matchingState.batch.rows[0].candidates.length===2&&!matchingState.preview,'Ambiguous title waits for explicit candidate selection');
    const correct=matchingState.batch.rows[0].candidates.findIndex(c=>c.source_id==='tt15239678');$(`[data-match-preview="0"][data-candidate="${correct}"]`).click();await until(()=>!matchingState.busy&&matchingState.preview,'ambiguous preview');
    assert(!$('[data-match-field=description]').checked&&(await callApi('get_item',ambiguous.id)).description===ambiguous.description,'Candidate preview preserves user description and does not select replacement');
    $('#matching-back').click();await wait();assert($('#single-search')&&!matchingState.preview,'Back returns to the existing search results');
    await close();await openDetail(ambiguous.id);$('#detail-cover-toggle').click();$('#detail-cover-find').click();await until(()=>!matchingState.busy,'missing poster search');
    if(!matchingState.preview){$(`[data-match-preview="0"][data-candidate="${correct}"]`).click();await until(()=>!matchingState.busy&&matchingState.preview,'missing poster candidate');}
    assert(!matchingState.preview.cover_available&&$('#matching-apply').disabled&&$('#matching-cover-note').textContent.includes('no cover'),'Absent poster explains the limitation and disables saving an empty image');
    await close();const noresult=await callApi('add_item',{title:'No such work',category:'movie'});await openMatching([noresult.id]);await until(()=>!matchingState.busy,'not found');assert(matchingState.batch.rows[0].state==='not_found'&&$('#single-search'),'No result leaves a usable search form');
    await close();const drop=await callApi('add_item',{title:'Toy Story',category:'cartoon'});await pywebview.api.journey_mode('slow');const started=performance.now();void openMatching([drop.id]);await until(()=>matchingState.running,'search begins');await pywebview.api.journey_mode('offline');await until(()=>!matchingState.busy&&!matchingState.running,'disconnect during request');
    timings.push({operation:'Failed request to visible connection feedback',seconds:Math.round((performance.now()-started)/10)/100});
    assert(matchingState.batch.rows[0].state==='unavailable'&&$('#single-search'),'Connection loss during search leaves visible feedback and retry controls');
    await pywebview.api.journey_mode('normal');$('#single-search').requestSubmit();await until(()=>!matchingState.busy,'retry after disconnect');assert(matchingState.preview?.candidate.source_id==='tt0114709','Retry after reconnect resumes the requested work');
    await close();const rate=await callApi('add_item',{title:'Rate sample',category:'movie'});await pywebview.api.journey_mode('limit');await openMatching([rate.id]);assert(matchingState.batch.rows[0].state==='rate_limited','Rate limiting is distinguished from an absent key');
    await close();await pywebview.api.journey_mode('normal');
    const games=[];for(const [source_id,title] of [['620','Portal 2'],['400','Portal'],['292030','The Witcher 3: Wild Hunt']])games.push(await callApi('add_item',{title,category:'game',source_provider:'steam',source_id,status:'paused'}));
    await pywebview.api.journey_mode('slow');await openEnrichment(games.map(i=>i.id));$('#enrichment-run-all').click();await until(()=>matchingState.running,'fill starts');const job=matchingState.batch.id;$('#matching-stop').click();await until(()=>!matchingState.busy&&!matchingState.running,'stop finishes current request');
    assert(matchingState.batch.counts.pending>0&&matchingState.batch.counts.running===0,'Stop retains pending work after the current request');
    const before=await pywebview.api.journey_request_count();await close();await openMatching();assert(await pywebview.api.journey_request_count()===before&&$(`[data-matching-job="${job}"]`),'Reopening saved progress performs no hidden network requests');
    $(`[data-matching-job="${job}"]`).click();await until(()=>!matchingState.busy,'open saved fill');await pywebview.api.journey_mode('normal');$('#enrichment-run-all').click();await until(()=>!matchingState.busy&&!matchingState.running,'resume fill');assert(matchingState.batch.counts.pending===0,'Saved fill resumes and finishes remaining records');
    assert((await callApi('get_item',ambiguous.id)).description===ambiguous.description,'Errors, cancellation and retries never overwrite saved notes');
    assert(!window.feinlistErrors.length,'Fault and settings journeys have no unhandled JavaScript errors');
    await pywebview.api.journey_snapshot('faults-completed');
    return {ok:true,checks,timings,resumable_job:job,records:(await callApi('get_library')).total};
  }catch(error){return {ok:false,checks,timings,error:error.stack||String(error),ui_error:$('#matching-error')?.textContent,js_errors:window.feinlistErrors};}
})();
