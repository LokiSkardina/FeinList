(async()=>{
  const checks=[],$=s=>document.querySelector(s),wait=(ms=30)=>new Promise(resolve=>setTimeout(resolve,ms));
  const assert=(value,label)=>{if(!value)throw new Error(label);checks.push(label);};
  async function until(test,label){const end=Date.now()+10000;while(Date.now()<end){if(test())return;await wait();}throw new Error("Timed out: "+label);}
  const before=(await callApi("get_library")).items;
  let fixture=null,keep=false;
  try{
    await pywebview.api.test_metadata_fixture();
    await openSettings();settingsState.tab="sources";renderSettings();
    assert(await pywebview.api.test_catalog_call_count()===0,"Opening source settings makes no requests");
    assert($('[data-provider="steam_store"] .connection-state').textContent==="No key needed","Keyless Store availability is not claimed before testing");
    $('[data-provider="steam_store"]').open=true;$('[data-provider="steam_posters"]').open=true;
    $('[data-key-check="steam_store"]').click();await until(()=>!settingsState.busy,"Store availability check");
    assert(settingsState.sources.steam_store.verified&&await pywebview.api.test_catalog_call_count()===1,"Store availability check performs one metadata request");
    $('[data-key-check="steam_posters"]').click();await until(()=>!settingsState.busy,"Poster availability check");
    assert(settingsState.sources.steam_posters.verified&&await pywebview.api.test_catalog_call_count()===3,"Poster availability check uses metadata and HEAD without a download");
    await pywebview.api.test_resize(980,720);await wait(140);
    const settings=$("#settings-dialog");
    assert(settings.scrollWidth<=settings.clientWidth,"Source capabilities fit the narrow settings window");
    $('[data-provider="steam_store"]').scrollIntoView({block:"center"});await wait(80);
    await pywebview.api.test_capture("metadata-sources");
    settings.close();await wait();
    fixture=await callApi("add_item",{title:"Store fixture 990010",category:"game",source_provider:"steam",source_id:"990010",status:"played"});
    await openSettings();settingsState.tab="transfer";renderSettings();
    $("#match-games").click();await until(()=>matchingDialog.open&&!matchingState.busy,"Games matching action");
    assert(matchingState.listing.items.every(item=>item.category==="game")&&matchingState.filters.category==="game","Games settings opens the existing matching flow scoped to games");
    matchingState.selection=new Set([fixture.id]);renderMatchingSelection();
    assert(!$("#matching-provider option[value=steam]").disabled,"Find metadata offers keyless Steam Store for saved AppIDs");
    assert($("#matching-create").textContent==='Find metadata',"Selecting one work offers search rather than batch creation");
    $("#matching-create").click();await until(()=>matchingState.batch&&!matchingState.busy,"Single Store search");
    assert(matchingState.batch.counts.review===1&&await pywebview.api.test_catalog_call_count()===4,"Auto resolves saved AppID with exactly one metadata request");
    await until(()=>matchingState.preview&&!matchingState.busy,"Store preview");
    assert(matchingState.preview.candidate.source_id==="990010"&&matchingState.preview.candidate.release_year===2011,"Preview displays the exact Store identity and release year");
    assert(await pywebview.api.test_catalog_call_count()===4,"Opening a detailed Store candidate does not repeat metadata requests");
    assert(!$('[data-match-field="description"]').checked&&$('[data-match-field="release_year"]').checked&&!$('[data-match-field="genres"]').checked,"English text requires review, missing year is selected and unavailable genres are not selected");
    assert(!$('[data-match-field="title"]').checked&&$('[data-match-field="cover"]').checked,"A saved manual title stays unchecked and a missing cover can be filled");
    assert(matchingDialog.scrollWidth<=matchingDialog.clientWidth,"Store preview keeps the existing narrow layout without overflow");
    await pywebview.api.test_capture("metadata-preview");
    $('[data-match-field="description"]').click();$("#matching-apply").click();await until(()=>!matchingState.preview&&!matchingState.busy,"Store metadata saved");
    const saved=await callApi("get_item",fixture.id);
    assert(saved.description==="A short English description."&&saved.release_year===2011&&saved.status==="played"&&saved.category==="game","Confirmed Store metadata fills fields and preserves game status/category");
    assert(saved.has_cover&&saved.source_provider==="steam"&&saved.source_id==="990010","Validated vertical Store poster and AppID are stored locally");
    assert(await pywebview.api.test_catalog_call_count()===5,"Applying downloads just one poster without repeating metadata");
    assert(matchingState.batch.counts.applied===1,"Matching result reports completion when the saved title was retained");
    matchingDialog.close();await wait();renderDetail(saved);
    assert($("#detail-title").textContent===fixture.title&&$(".detail-description").textContent===saved.description,"Reopening details shows the saved Store metadata");
    $("#detail-dialog").close();await wait();
    const after=(await callApi("get_library")).items;
    assert(JSON.stringify(after.filter(item=>item.id!==fixture.id))===JSON.stringify(before),"Metadata UI leaves all pre-existing isolated records unchanged");
    assert(window.feinlistErrors.length===0,"Source settings and Store matching have no unhandled JavaScript errors");
    keep=true;
    return {ok:true,checks,restart_expected:after};
  }catch(error){return {ok:false,checks,error:String(error),ui_error:$("#matching-error")?.textContent,js_errors:window.feinlistErrors};}
  finally{
    if(matchingDialog.open)matchingDialog.close();
    if($("#settings-dialog").open)$("#settings-dialog").close();
    if($("#detail-dialog").open)$("#detail-dialog").close();
    if(fixture&&!keep)await callApi("delete_item",fixture.id,true);
    await pywebview.api.test_metadata_fixture(true);
    await pywebview.api.test_resize(1360,940);await loadItems();
  }
})();
