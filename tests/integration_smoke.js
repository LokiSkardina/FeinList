(async()=>{
  const checks=[],$=s=>document.querySelector(s),wait=(ms=25)=>new Promise(r=>setTimeout(r,ms));
  const assert=(value,message)=>{if(!value)throw new Error(message);checks.push(message);};
  async function until(test,label){const end=Date.now()+8000;while(Date.now()<end){if(test())return;await wait();}throw new Error('Timed out: '+label);}
  const originalApi=callApi,before=(await callApi('get_library')).items;
  let items=[],fixture=false;
  async function closeMatching(){if(matchingDialog.open)matchingDialog.close();await wait();}
  async function findCover(){
    $('#detail-cover-toggle').click();$('#detail-cover-find').click();
    await until(()=>matchingDialog.open&&!matchingState.busy,'cover search');
  }
  try{
    items=await pywebview.api.test_integration_fixture();fixture=true;
    await originalApi('set_cover',items[0].id,null,true);
    await openDetail(items[0].id);
    const initial=await originalApi('get_item',items[0].id),calls=await pywebview.api.test_catalog_call_count();
    assert($('#detail-cover-toggle').getAttribute('aria-haspopup')==='menu','A missing cover offers both local and catalog actions');
    assert(!$('#retry-catalog-cover')&&!$('.detail-source [data-credits]'),'Detail has no duplicate cover downloader or global credits action');
    await findCover();
    assert($('#matching-title').textContent==='Find cover'&&$('#matching-apply'),'Find cover opens a preview directly for a known identifier');
    assert([1,2].includes((await pywebview.api.test_catalog_call_count())-calls),'Known ID uses one detail request and at most one image request; a cached preview is reused');
    assert(!matchingDialog.querySelector('[data-match-field]'),'Cover selection cannot silently replace other metadata');
    assert(matchingDialog.textContent.includes('Toy Story')&&matchingDialog.textContent.includes('1995'),'Preview identifies the candidate and year before confirmation');
    assert(matchingDialog.textContent.includes('protected'),'Intentional cover removal is explicitly protected');
    assert((await originalApi('get_item',items[0].id)).cover_mode==='none','Searching and previewing never replaces an intentionally removed cover');
    await $('#matching-cover').decode();
    assert($('#matching-cover').naturalWidth>0,'Catalog preview decodes in the real WebView');
    $('#matching-apply').click();await until(()=>!matchingState.busy&&!matchingDialog.open,'cover applied');
    const saved=await originalApi('get_item',items[0].id);
    assert(saved.has_cover&&saved.cover_mode==='user','Explicit cover selection saves a protected local file');
    for(const field of ['title','original_title','release_year','status','category','description','genres','source_provider','source_id','source_url'])assert(JSON.stringify(saved[field])===JSON.stringify(initial[field]),'Cover search preserves '+field);
    assert($('#detail-dialog').open&&detailItem.id===saved.id&&detailItem.has_cover,'Successful selection returns to the originating detail with the new cover');
    await $('.detail-cover').decode();
    await findCover();
    assert($('#matching-apply').textContent==='Replace my cover','Replacing a saved image is an explicit single action');
    await closeMatching();
    assert((await originalApi('get_item',items[0].id)).cover_path===saved.cover_path,'Canceling replacement preserves the manual cover');
    $('#detail-dialog').close();await wait();await openDetail(items[1].id);await findCover();
    assert(matchingState.batch.counts.not_supplied===1&&matchingDialog.textContent.includes('source provides no cover'),'A found work without an image is not reported as missing or unavailable');
    assert(!matchingDialog.querySelector('#matching-apply'),'A known work without artwork cannot be applied');
    const noCoverJob=matchingState.batch.id;await closeMatching();
    await originalApi('save_api_key','omdb',null,true);await findCover();
    assert(matchingState.batch.counts.not_configured===1&&matchingDialog.textContent.includes('Source not configured'),'Missing key has its own result and explanation');
    assert($('#single-sources')&&$('#single-search')&&!$('#matching-retry-errors'),'Missing-key work offers source configuration and a simple search');
    await originalApi('save_api_key','omdb','fixture-only',false);
    $('#single-search').requestSubmit();await until(()=>!matchingState.busy,'retry source');
    assert(matchingState.batch.counts.not_supplied===1,'Retrying after configuration reaches the actual no-image result');
    assert(matchingState.batch.rows[0].item_id===items[1].id&&$('#single-provider'),'Source selection stays with the current work');
    assert(!$('#matching-create')&&!$('#matching-limit'),'One-work results do not expose batch creation or run limits');
    await closeMatching();$('#detail-dialog').close();await wait();
    await openMatching();
    const job=[...matchingDialog.querySelectorAll('[data-matching-job]')].find(b=>b.dataset.matchingJob===noCoverJob);
    assert(job?.textContent.includes('Find cover'),'Saved batch names distinguish cover searches from metadata jobs');
    job.click();await until(()=>!matchingState.busy,'saved cover batch');
    assert($('#matching-title').textContent==='Find cover','Saved cover jobs retain their purpose');
    await closeMatching();
    settingsState.tab='sources';await openSettings();
    assert($('#settings-content h3').textContent==='Sources','Settings separates source management from credits');
    $('[data-provider=omdb]').open=true;
    let finish;
    callApi=(method,...args)=>method==='check_source'?new Promise(resolve=>{finish=resolve;}):originalApi(method,...args);
    $('[data-key-check=omdb]').click();await until(()=>settingsState.busy,'pending source check');
    $('[data-settings-tab=about]').click();
    assert(settingsState.tab==='about','A slow connection check does not block navigation to other settings');
    $('#settings-dialog').close();await openSettings();
    finish({});await until(()=>!settingsState.busy,'late connection success');
    assert(settingsState.tab==='about'&&$('#settings-content h3').textContent.includes('FeinList'),'Finishing a connection check does not replace a reopened settings tab');
    $('[data-settings-tab=sources]').click();
    assert($('[data-provider=omdb] .settings-source-result').textContent.includes('Connection successful'),'Connection result remains available on returning to Connections');
    callApi=originalApi;
    $('[data-settings-tab=about]').click();$('.settings-credits>summary').click();
    assert($('.settings-credits>summary').textContent==='Catalog credits'&&$('.settings-credits').textContent.includes('not endorsed or certified by TMDB'),'Central credits retain required catalog attribution');
    $('#settings-dialog').close();
    for(const item of items)await originalApi('delete_item',item.id,true);items=[];
    await pywebview.api.test_integration_fixture(true);fixture=false;await loadItems();
    assert(JSON.stringify((await originalApi('get_library')).items)===JSON.stringify(before),'All pre-existing isolated records survive the integrated scenarios unchanged');
    assert(window.feinlistErrors.length===0,'Integration scenarios produce no unhandled JavaScript errors');
    return {ok:true,checks,restart_expected:(await originalApi('get_library')).items};
  }catch(error){return {ok:false,checks,error:String(error),matching_error:$('#matching-error')?.textContent,matching_view:matchingDialog.textContent.slice(0,1500),matching_job:matchingState.batch?.id,matching_running:matchingState.running,js_errors:window.feinlistErrors};}
  finally{
    callApi=originalApi;await closeMatching();
    for(const id of ['detail-dialog','settings-dialog','credits-dialog'])if($('#'+id).open)$('#'+id).close();
    for(const item of items)await originalApi('delete_item',item.id,true);
    if(fixture)await pywebview.api.test_integration_fixture(true);
  }
})();
