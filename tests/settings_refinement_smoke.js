(async()=>{
  const checks=[],$=s=>document.querySelector(s),wait=(ms=30)=>new Promise(r=>setTimeout(r,ms));
  const assert=(value,label)=>{if(!value)throw new Error(label);checks.push(label);};
  async function until(test,label){const end=Date.now()+8000;while(Date.now()<end){if(test())return;await wait();}throw new Error('Timed out: '+label);}
  function input(selector,value){$(selector).value=value;$(selector).dispatchEvent(new Event('input',{bubbles:true}));}
  const before=(await callApi('get_library')).items;let fixture=false,items=[];
  try{
    items=await pywebview.api.test_integration_fixture();fixture=true;
    await callApi('save_api_key','omdb',null,true);
    settingsState.tab='sources';settingsState.expanded.clear();await openSettings();
    const calls=await pywebview.api.test_catalog_call_count();
    assert(document.querySelectorAll('.settings-source').length===3,'Without keys Sources shows the three usable built-in services');
    assert(!$('#settings-content').textContent.includes('AniList'),'Disabled integrations are not offered as working sources');
    $('#source-add').click();
    assert(!$('#source-picker').hidden&&document.querySelectorAll('[data-source-add]').length===3,'Add source offers exactly the three supported keyed metadata catalogs');
    $('[data-source-add=omdb]').click();
    assert(document.activeElement===$('#key-omdb')&&$('#key-omdb').type==='password','Adding a source focuses an empty password input');
    $('#source-add-cancel').click();
    assert(!settingsState.sources.omdb.saved&&!$('[data-provider=omdb]'),'Canceling source setup adds no connection');
    $('#source-add').click();$('[data-source-add=omdb]').click();$('#key-omdb').value='fixture-only';
    $('[data-key-form=omdb]').requestSubmit();await until(()=>!settingsState.busy,'add source');
    assert(settingsState.sources.omdb.saved&&!settingsState.sources.omdb.verified&&$('#key-omdb').value==='','Saved keys are cleared from the input and never assumed verified');
    assert(await pywebview.api.test_catalog_call_count()===calls,'Opening and configuring Sources does not silently test catalogs');
    $('#source-add').click();assert(!$('[data-source-add=omdb]'),'A saved source cannot be added twice');
    for(const size of [[1360,940],[980,720]]){
      await pywebview.api.test_resize(...size);await wait(150);
      let first;
      for(const tab of ['interface','sources','transfer','about']){
        $('[data-settings-tab='+tab+']').click();
        const r=$('#settings-dialog').getBoundingClientRect();first??=r;
        assert(Math.abs(r.height-first.height)<1&&Math.abs(r.width-first.width)<1&&Math.abs(r.top-first.top)<1,'Settings keeps its outer rectangle on '+tab+' at '+size.join('×'));
      }
      $('[data-settings-tab=sources]').click();for(const row of document.querySelectorAll('.settings-source'))row.open=true;
      const panel=$('#settings-content'),dialog=$('#settings-dialog');
      panel.scrollTop=panel.scrollHeight;
      assert(panel.scrollTop>0&&dialog.scrollTop===0&&dialog.scrollHeight<=dialog.clientHeight+1,'Long Sources scrolls inside the content panel at '+size.join('×'));
      assert(dialog.scrollWidth<=dialog.clientWidth,'Expanded Sources has no horizontal overflow at '+size.join('×'));
    }
    $('[data-settings-tab=interface]').focus();
    document.activeElement.dispatchEvent(new KeyboardEvent('keydown',{key:'End',bubbles:true,cancelable:true}));
    assert(settingsState.tab==='about'&&document.activeElement.dataset.settingsTab==='about','Settings sections support keyboard End navigation');
    $('[data-settings-tab=sources]').click();for(const row of document.querySelectorAll('.settings-source'))row.open=false;
    assert([...document.querySelectorAll('.settings-source')].every(row=>row.getBoundingClientRect().height<70),'Collapsed source rows stay compact');
    $('#settings-content').scrollTop=0;await pywebview.api.test_capture('refinement-sources');
    $('#settings-dialog').close();await wait();
    const work=await callApi('add_item',{title:'The Office',original_title:'The Office',category:'series',description:'My personal description',cover_mode:'none'});items.push(work);
    await openDetail(work.id);
    assert(!$('.original-title'),'An identical original title is not repeated in details');
    assert(!$('.detail-edit-actions [data-match-item]'),'Metadata search is not duplicated in details');
    $('#edit-item').click();
    const beforeInvalid=JSON.stringify(await callApi('get_item',work.id)),beforeInvalidCalls=await pywebview.api.test_catalog_call_count();
    for(const year of ['0','0000']){
      input('#add-year',year);
      assert($('#editor-find-metadata').textContent==='Save & find metadata','A zero year differs from a saved empty year: '+year);
      $('#editor-find-metadata').click();await wait(120);
      assert($('#add-dialog').open&&!matchingDialog.open&&$('#add-year').value===year,'An invalid zero year remains in the editor for correction: '+year);
      assert(JSON.stringify(await callApi('get_item',work.id))===beforeInvalid&&await pywebview.api.test_catalog_call_count()===beforeInvalidCalls,'A zero year triggers neither saving nor catalog requests: '+year);
    }
    input('#add-year','');$('#editor-find-metadata').click();
    await until(()=>matchingDialog.open&&!matchingState.busy,'search with unchanged blank year');
    assert(!$('#add-dialog').open,'A valid unchanged blank year can still search directly');
    assert(document.querySelectorAll('.single-candidate').length===2&&!$('#matching-limit')&&!$('.matching-table'),'An ambiguous single work shows two candidates without batch controls');
    const queryRect=$('#single-query').getBoundingClientRect(),sourceRect=$('#single-provider').getBoundingClientRect(),searchRect=$('#single-search button').getBoundingClientRect();
    assert(queryRect.right<sourceRect.left&&sourceRect.right<searchRect.left&&queryRect.width>300,'Single search fields fill their columns without overlapping the Search button');
    assert((await callApi('get_item',work.id)).source_provider===null,'Candidates are not saved without a selection');
    await pywebview.api.test_capture('refinement-candidates');
    input('#single-query','tt1000011');$('#single-search').requestSubmit();await until(()=>!matchingState.busy&&matchingState.preview,'refined IMDb search');
    assert(matchingState.preview.candidate.release_year===2005,'An explicit IMDb ID resolves the intended edition for review');
    assert(!$('[data-match-field=description]').checked&&!$('[data-match-field=cover]').checked,'Single preview keeps personal description and removed cover protected');
    $('#matching-back').click();assert($('#single-query').value==='tt1000011','Returning from preview retains the refined query');
    $('[data-match-preview]').click();await until(()=>!matchingState.busy&&matchingState.preview,'reopen chosen candidate');
    $('#matching-apply').click();await until(()=>!matchingState.busy&&!matchingDialog.open,'apply single metadata');
    const saved=await callApi('get_item',work.id);
    assert(saved.release_year===2005&&saved.description===work.description&&saved.cover_mode==='none'&&saved.title===work.title,'Confirmed metadata fills the year and preserves personal title, description and cover choice');
    assert($('#detail-dialog').open&&detailItem.id===work.id,'A successful single update returns to its detail');
    await pywebview.api.test_capture('refinement-detail');
    $('#edit-item').click();assert($('#editor-find-metadata').textContent==='Find metadata','An unchanged editor can search directly');
    input('#add-year','1');$('#editor-find-metadata').click();await wait(120);
    assert($('#add-dialog').open&&!matchingDialog.open&&(await callApi('get_item',work.id)).release_year===2005,'Invalid edits block search without writing or discarding them');
    input('#add-year','2005');input('#edit-description','Edited personal description');
    assert($('#editor-find-metadata').textContent==='Save & find metadata'&&!$('#editor-metadata-note').hidden,'Unsaved edits explicitly show Save & find metadata');
    $('#editor-find-metadata').click();await until(()=>matchingDialog.open&&!matchingState.busy,'search from edited work');
    assert((await callApi('get_item',work.id)).description==='Edited personal description','Editor changes are saved before searching');
    assert(matchingState.preview&&!$('[data-match-field=description]').checked,'The newly edited description stays protected in the returned candidate');
    matchingDialog.close();await wait();
    assert((await callApi('get_item',work.id)).description==='Edited personal description','Canceling the search retains the explicitly saved edit');
    $('#detail-dialog').close();await wait();
    async function reopenSaved(job){
      await openMatching();
      $('[data-matching-job="'+job.id+'"]').click();
      await until(()=>!matchingState.busy&&matchingState.batch?.id===job.id,'restore interrupted job');
    }
    const single=await callApi('create_matching_job',[work.id],'omdb',true),beforeResume=JSON.stringify(await callApi('get_item',work.id));
    await pywebview.api.test_interrupt_matching_work(single.id,0);
    const beforeSingleCalls=await pywebview.api.test_catalog_call_count();
    await reopenSaved(single);
    assert(!$('#single-search button').disabled&&$('#single-search button').textContent==='Resume search'&&$('.single-results').getAttribute('aria-busy')==='false','A persisted running single search offers an enabled Resume search action');
    assert(await pywebview.api.test_catalog_call_count()===beforeSingleCalls,'Opening an interrupted single search makes no automatic request');
    input('#single-query','tt1000010');$('#single-search').requestSubmit();
    await until(()=>!matchingState.busy&&matchingState.preview,'resume interrupted single search');
    assert(matchingState.batch.id===single.id&&matchingState.preview.candidate.release_year===2001,'An interrupted single search resumes with an edited query in the same job');
    assert(JSON.stringify(await callApi('get_item',work.id))===beforeResume,'Resuming search does not save the candidate without confirmation');
    matchingDialog.close();await wait();
    const batch=await callApi('create_matching_job',items.slice(0,2).map(item=>item.id),'omdb',true);
    await callApi('resume_matching_job',batch.id,1,true);
    const first=await callApi('next_matching_work',batch.id),cached=JSON.stringify(first.batch.rows[0].candidates);
    await pywebview.api.test_interrupt_matching_work(batch.id,1);
    const beforeBatchCalls=await pywebview.api.test_catalog_call_count();
    await reopenSaved(batch);
    assert(matchingState.batch.counts.pending===0&&matchingState.batch.counts.running===1&&!$('#matching-start').disabled&&$('#matching-start').textContent==='Search next 1','A batch with only its interrupted last row remaining can continue');
    assert(await pywebview.api.test_catalog_call_count()===beforeBatchCalls,'Opening an interrupted batch makes no automatic request');
    $('#matching-start').click();await until(()=>!matchingState.busy&&matchingState.batch.counts.review===2,'resume last row');
    assert(JSON.stringify(matchingState.batch.rows[0].candidates)===cached&&await pywebview.api.test_catalog_call_count()===beforeBatchCalls+1,'Batch recovery searches only the interrupted row and preserves earlier results');
    matchingDialog.close();await wait();
    await openMatching();matchingDialog.close();await openMatching();
    assert(matchingDialog.open&&$('#matching-selected')&&!matchingState.busy,'An immediate close and reopen cannot leave metadata search stuck loading');
    matchingDialog.close();await wait();
    for(const item of items)await callApi('delete_item',item.id,true);items=[];
    await pywebview.api.test_integration_fixture(true);fixture=false;await loadItems();
    assert(JSON.stringify((await callApi('get_library')).items)===JSON.stringify(before),'Refinement tests leave all earlier isolated records unchanged');
    assert(window.feinlistErrors.length===0,'Refinement flows have no unhandled JavaScript errors');
    return {ok:true,checks,restart_expected:before};
  }catch(error){return {ok:false,checks,error:String(error),ui_error:$('#matching-error')?.textContent,js_errors:window.feinlistErrors};}
  finally{
    for(const id of ['matching-dialog','add-dialog','detail-dialog','settings-dialog'])if($('#'+id).open)$('#'+id).close();
    for(const item of items)await callApi('delete_item',item.id,true);
    if(fixture)await pywebview.api.test_integration_fixture(true);
    await pywebview.api.test_resize(1360,940);
  }
})();
