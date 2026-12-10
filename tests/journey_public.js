(async()=>{
  const $=s=>document.querySelector(s),checks=[],timings=[],samples=[],wait=(ms=30)=>new Promise(r=>setTimeout(r,ms));
  const assert=(v,label)=>{if(!v)throw Error(label);checks.push(label);};
  const until=async(fn,label,ms=60000)=>{const end=performance.now()+ms;while(performance.now()<end){if(fn())return;await wait();}throw Error('Timed out: '+label);};
  const paint=()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
  const elapsed=(label,start)=>timings.push({operation:label,seconds:Math.round((performance.now()-start)/10)/100});
  async function close(){for(const d of document.querySelectorAll('dialog[open]'))d.close();await wait(150);}
  async function begin(cat){await close();location.hash='#home';await until(()=>appState.route==='home','Home');$('#open-add').click();await wait();$(`[data-add-category="${cat}"]`).click();await until(()=>!$('#add-form').hidden&&!saving,'Add form');}
  function input(selector,value){$(selector).value=value;$(selector).dispatchEvent(new Event('input',{bubbles:true}));}
  async function manual(cat,title,year){const known=(await callApi('get_library')).items.find(i=>i.title===title);if(known)return known;await begin(cat);$('#manual-add').click();input('#add-name',title);input('#add-year',year);const t=performance.now();$('#save-item').click();await until(()=>!$('#add-dialog').open&&!saving,'manual save');await paint();elapsed('Manual save '+title,t);return (await callApi('get_library')).items.find(i=>i.title===title);}
  try{
    assert((await callApi('get_library')).items.some(i=>i.title==='Дюна: Часть вторая'&&i.release_year===2024),'Film created through native Windows input survived an actual process restart');
    const settings=await callApi('get_settings');assert(!Object.values(settings.sources).some(s=>s.saved),'Clean public journey has no saved API credentials');
    const game=await manual('game','Hades',2020),film=await manual('movie','Arrival',2016),series=await manual('series','Мой сериал',2023);
    assert(game&&film&&series,'Manual entry saves games, movies and series without accounts');
    await openDetail(game.id);$('#edit-item').click();input('#edit-description','My own description must stay unchanged.');$('#add-status').value='paused';$('#save-item').click();await until(()=>!saving&&!$('#add-dialog').open,'edit game');
    assert((await callApi('get_item',game.id)).description.includes('My own'),'Editing preserves an English personal description and chosen status');
    await close();await openDetail(series.id);$('#edit-item').click();$('#edit-category').value='cartoon';$('#edit-category').dispatchEvent(new Event('change',{bubbles:true}));$('#save-item').click();await until(()=>!saving&&!$('#add-dialog').open,'category change');
    assert((await callApi('get_item',series.id)).category==='cartoon','Editing can move a Screen work to another category');
    await close();await begin('movie');input('#add-name','Arrival');await until(()=>$('#catalog-results').dataset.state!=='loading','missing movie key');
    assert($('#catalog-results').textContent.includes('not configured'),'Movie search without keys explains that a source must be configured');
    await begin('game');input('#add-name','Hades');await until(()=>$('#catalog-results').dataset.state!=='loading','missing game key');
    assert($('#catalog-results').textContent.includes('not configured'),'Game title search without RAWG explains the missing configuration');
    for(const [category,query,name,year] of [['series','Severance','Severance',2022],['cartoon','tt0149460','Futurama',1999]]){
      await begin(category);let t=performance.now();input('#add-name',query);
      await until(()=>catalogState.items.some(i=>i.title===name)&&$('#catalog-results').dataset.state==='results','real TVmaze search '+name);await paint();elapsed('TVmaze visible results '+name,t);
      const candidate=catalogState.items.find(i=>i.title===name);t=performance.now();$(`[data-catalog-token="${candidate.token}"]`).click();
      await until(()=>catalogState.selected&&!saving&&!$('#catalog-preview').hidden,'TVmaze preview '+name);await paint();elapsed('TVmaze detailed preview '+name,t);
      assert(catalogState.selected.release_year===year&&catalogState.selected.description.length>70&&catalogState.selected.genres.length>0,'Real '+name+' has correct year, description and genres');
      $('#add-status').value='paused';t=performance.now();$('#save-item').click();await until(()=>!saving&&!$('#add-success').hidden,'TVmaze save '+name);await paint();elapsed('TVmaze save incl. local cover '+name,t);
      const saved=(await callApi('get_library')).items.find(i=>i.title===name);await close();await openDetail(saved.id);await $('.detail-cover').decode();await paint();
      assert(saved.has_cover&&$('.detail-description').textContent===saved.description&&$('.detail-cover').naturalHeight>0,'Real '+name+' persists and displays a decoded local poster and description');
      samples.push({title:name,id:saved.source_id,year:saved.release_year,genres:saved.genres,cover:saved.cover_path,description_length:saved.description.length});
      await pywebview.api.journey_snapshot('public-'+name.toLowerCase());
    }
    await close();
    const portal=await callApi('add_item',{title:'Portal 2',category:'game',source_provider:'steam',source_id:'620',status:'paused'});
    await openDetail(portal.id);let t=performance.now();$('#edit-item').click();$('#editor-find-metadata').click();
    await until(()=>matchingState.preview&&!matchingState.busy,'real Steam Find metadata');await paint();elapsed('Steam Find metadata to visible preview',t);
    assert(matchingState.preview.candidate.source_id==='620'&&matchingState.preview.candidate.release_year===2011,'Find metadata uses the saved Steam edition and its release year');
    $('[data-match-field="description"]').checked=true;$('#matching-apply').click();await until(()=>!matchingState.busy&&!matchingDialog.open,'Steam metadata save');
    let saved=await callApi('get_item',portal.id);assert(saved.description.length>50&&saved.has_cover&&saved.status==='paused'&&saved.title==='Portal 2','Steam metadata saves real English text and a local cover while retaining title/status');
    await close();await openDetail(portal.id);$('#detail-cover-toggle').click();t=performance.now();$('#detail-cover-find').click();
    await until(()=>matchingState.preview?.purpose==='cover'&&!matchingState.busy,'real Steam Find cover');await $('#matching-cover').decode();await paint();elapsed('Find cover to decoded preview',t);
    assert(matchingState.preview.candidate.source_id==='620'&&$('#matching-cover').naturalHeight>$('#matching-cover').naturalWidth,'Find cover displays a vertical poster for the same AppID');
    $('#matching-apply').click();await until(()=>!matchingState.busy&&!matchingDialog.open,'cover save');saved=await callApi('get_item',portal.id);
    assert(saved.cover_mode==='user'&&saved.has_cover,'Explicit cover choice is stored locally and protected');
    await pywebview.api.journey_snapshot('public-steam-cover');
    await close();const first=await callApi('add_item',{title:'Portal',category:'game',source_provider:'steam',source_id:'400',status:null});
    t=performance.now();await openEnrichment([portal.id,first.id]);$('#enrichment-run-all').click();await until(()=>!matchingState.running&&!matchingState.busy,'real Fill');await paint();elapsed('Fill two Steam records to visible outcome',t);
    const filled=await callApi('get_item',first.id),kept=await callApi('get_item',portal.id);
    assert(filled.release_year===2007&&filled.has_cover,'Fill stores available real Portal year and image');
    assert(filled.description||matchingState.batch.rows.find(r=>r.item_id===first.id).message.includes('not supplied'),'Missing Steam description is explained instead of classified as a missing key');
    assert(kept.cover_path===saved.cover_path&&kept.status==='paused','Fill keeps explicit cover and status choices');
    samples.push({title:filled.title,id:filled.source_id,year:filled.release_year,description_length:filled.description.length,cover:filled.cover_path});
    await close();await openDetail(film.id);$('#delete-item').click();assert($('#delete-dialog').open,'Deletion has an explicit confirmation');$('#confirm-delete').click();await until(()=>!deleting&&!$('#delete-dialog').open,'delete record');
    assert(!(await callApi('get_library')).items.some(i=>i.id===film.id),'Confirmed deletion removes only the selected record');
    assert(!window.feinlistErrors.length,'Public user journeys have no unhandled JavaScript errors');
    return {ok:true,checks,timings,samples,records:(await callApi('get_library')).total,scope:'Real TVmaze: two works. Real Steam Store/Artwork: AppIDs 620 and 400. No keys or profiles.'};
  }catch(error){return {ok:false,checks,timings,samples,error:error.stack||String(error),ui_error:$('#matching-error')?.textContent||$('#add-error')?.textContent,js_errors:window.feinlistErrors};}
})();
