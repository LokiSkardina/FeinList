(async()=>{
  const $=s=>document.querySelector(s),checks=[],timings=[],wait=(ms=25)=>new Promise(r=>setTimeout(r,ms));
  const assert=(v,label)=>{if(!v)throw Error(label);checks.push(label);};
  const until=async(fn,label)=>{for(let i=0;i<800;i++){if(fn())return;await wait();}throw Error('Timed out: '+label);};
  async function close(){for(const d of document.querySelectorAll('dialog[open]'))d.close();await wait(100);}
  const changed=(s,v)=>{$(s).value=v;$(s).dispatchEvent(new Event('change',{bubbles:true}));};
  const elapsed=(op,t)=>timings.push({operation:op,seconds:Math.round((performance.now()-t)/10)/100});
  async function pick(name,kind){await pywebview.api.journey_backup_target(name);$(`[data-import-library="${kind}"]`).click();await until(()=>!transferState.busy&&transferState.preview,'file preview');}
  async function mapping(){ $('#import-mapping-form').requestSubmit();await until(()=>!transferState.busy&&transferState.preview?.stage!=='mapping','mapped preview');}
  async function commit(){ $('#import-confirm').click();$('#import-confirm')?.click();await until(()=>!transferState.busy&&!transferState.preview,'import commit');}
  try{
    const files=await pywebview.api.journey_prepare_files();settingsState.tab='transfer';await openSettings();
    assert($('#import-titles')&&$('[data-import-library=screen_csv]')&&$('#import-steam'),'Import methods are grouped by Screen and Games');
    let t=performance.now();await pick('imdb.csv','screen_csv');
    changed('[data-column=category]','4');changed('[data-column=source_id]','0');changed('#import-id-type','omdb');await mapping();
    assert(transferState.preview.rows[2].category==='series','IMDb tvSeries maps to Series without per-row category correction');
    assert(transferState.preview.rows[0].title==='История игрушек'&&transferState.preview.rows[0].original_title==='Toy Story'&&transferState.preview.rows[0].release_year===1995,'IMDb mixed-language title, original title and year are retained');
    assert(transferState.preview.rows[0].collection.identifiers[0].source_id==='tt0114709'&&transferState.preview.rows.every(r=>r.status===null),'Explicit IMDb ID is retained and ratings are ignored');
    await commit();elapsed('Map and import IMDb (3 rows)',t);await close();
    await pick('imdb.csv','screen_csv');changed('[data-column=category]','4');changed('[data-column=source_id]','0');changed('#import-id-type','omdb');await mapping();
    assert(transferState.preview.counts.duplicates===3&&!transferState.preview.counts.selected,'Repeated IMDb import adds no duplicate cards');await close();
    await pick('kinopoisk.csv','csv');assert(transferState.preview.rows[0].category==='anime'&&transferState.preview.rows[1].release_year===2008,'Kinopoisk UTF-16/TSV preserves anime category and year');await commit();await close();
    t=performance.now();await pick('playnite.csv','game_csv');assert(transferState.preview.info.profile.includes('Playnite')&&$('[data-column=source_id]').value==='','Playnite profile avoids plugin-specific GameId and UUID');await mapping();
    assert(transferState.preview.total===312&&transferState.preview.counts.new===310&&transferState.preview.counts.links===2,'A 312-row collection groups two extra stores into existing batch games');
    await commit();elapsed('Import 312 Playnite rows to visible result',t);await close();
    const all=(await callApi('get_library')).items,hades=all.find(i=>i.title==='Hades'),old=(await callApi('get_item',hades.id));
    assert(all.filter(i=>i.title==='Hades').length===1&&hades.status===null,'One Hades card has No status regardless of store ownership');
    const stores=await callApi('item_collection',hades.id);assert(['Steam','PlayStation','Xbox'].every(s=>stores.locations.includes(s)),'Steam, PlayStation and Xbox associations survive a single batch import');
    await pick('galaxy.csv','game_csv');assert(transferState.preview.info.profile.includes('GOG Galaxy'),'GOG Galaxy exporter is recognized');await mapping();
    assert(transferState.preview.counts.selected===0,'Same-title games from another file are not silently merged');$('#import-link-titles').click();await until(()=>!transferState.busy,'bulk link');await commit();await close();
    assert(JSON.stringify(await callApi('get_item',hades.id))===JSON.stringify(old),'Linking a Galaxy export preserves every existing field');
    assert((await callApi('item_collection',hades.id)).locations.includes('GOG'),'A second export adds store associations to the original card');
    $('#import-titles').click();$('#import-title-list').value='Ghost of Tsushima\nForza Horizon 5\nBloodborne\nBloodborne';$('#import-titles-form').requestSubmit();await until(()=>!transferState.busy&&transferState.preview,'console title preview');
    assert(transferState.preview.counts.duplicates===1&&transferState.preview.counts.probable===2,'Console title lists expose repeated titles and possible library matches');await commit();await close();
    const before=(await callApi('get_library')).total;await pick('broken.csv','game_csv');assert(transferState.preview.error&&$('#import-mapping-form'),'Malformed CSV remains recoverable in the mapping view');await close();assert((await callApi('get_library')).total===before,'A damaged file changes no saved records');
    await pywebview.api.test_steam_fixture('basic');await openSteamImport();$('#steam-profile').value='steamcommunity.com/id/test-profile';$('#steam-profile-form').requestSubmit();await until(()=>!steamState.busy&&steamState.preview,'Steam profile fixture');
    assert(steamState.preview.total>0,'Steam profile import produces its existing confirmation preview');$('#steam-confirm').click();await until(()=>!steamState.busy&&!steamState.preview,'Steam save');steamDialog.close();await wait(100);
    await pywebview.api.journey_transport('fixtures');await callApi('save_api_key','omdb','fixture-valid');
    const toy=(await callApi('get_library')).items.find(i=>i.title==='История игрушек');await openMatching([toy.id]);await until(()=>!matchingState.busy,'metadata preview');
    assert(matchingState.preview?.candidate.source_id==='tt0114709','Find metadata uses imported IMDb ID to resolve the correct work');
    $('[data-match-field=description]').checked=true;$('#matching-apply').click();await until(()=>!matchingState.busy&&!matchingState.preview,'apply imported metadata');assert((await callApi('get_item',toy.id)).description.length>40,'Imported work can be completed through existing metadata UI');
    await close();settingsState.tab='transfer';await openSettings();await pywebview.api.journey_backup_target('collection-backup.zip');$('[data-export-library=zip]').click();await until(()=>!transferState.busy,'ZIP export');
    assert($('#transfer-notice').textContent.includes('File saved'),'ZIP backup reports a visible saved result');
    await pywebview.api.journey_snapshot('collection-complete');
    assert(!window.feinlistErrors.length,'Collection journeys have no unhandled JavaScript errors');
    return {ok:true,checks,timings,records:(await callApi('get_library')).total,backup:files.directory+'/collection-backup.zip'};
  }catch(error){return {ok:false,checks,timings,error:error.stack||String(error),preview:transferState.preview,js_errors:window.feinlistErrors};}
})();
