(async()=>{
  const checks=[],$=s=>document.querySelector(s),wait=()=>new Promise(r=>setTimeout(r,25));
  const assert=(v,s)=>{if(!v)throw Error(s);checks.push(s);};
  const until=async(fn,label)=>{for(let i=0;i<800;i++){if(fn())return;await wait();}throw Error('Timed out: '+label);};
  try{
    const before=(await callApi('get_library')).total;assert(before===0,'Restore starts in an empty isolated library');settingsState.tab='transfer';await openSettings();await pywebview.api.journey_restore_file();$('[data-import-library=zip]').click();await until(()=>!transferState.busy&&transferState.preview,'ZIP preview');
    assert(transferState.preview.counts.selected===321,'ZIP restore previews all 321 exported works');const t=performance.now();$('#import-confirm').click();await until(()=>!transferState.busy&&!transferState.preview,'ZIP confirmation');
    const elapsed=Math.round((performance.now()-t)/10)/100,all=(await callApi('get_library')).items,toy=all.find(i=>i.title==='История игрушек'),hades=all.find(i=>i.title==='Hades');
    assert(all.length===321&&toy.description.length>40&&toy.has_cover,'ZIP restores work count, completed metadata and local image');
    const stores=await callApi('item_collection',hades.id);assert(['Steam','GOG','Epic Games','PlayStation','Xbox'].every(s=>stores.locations.includes(s)),'ZIP restores all five Hades store associations');
    $('#transfer-dialog').close();await new Promise(r=>setTimeout(r,100));await openDetail(toy.id);await $('.detail-cover').decode();assert($('.detail-cover').naturalHeight>0&&$('.detail-description').textContent===toy.description,'Restored cover and text actually render in WebView2');
    const settings=await callApi('get_settings');assert(!Object.values(settings.sources).some(s=>s.saved),'Backup restoration never imports source credentials');
    $('#detail-dialog').close();await new Promise(r=>setTimeout(r,100));await pywebview.api.journey_restore_file();$('[data-import-library=zip]').click();await until(()=>!transferState.busy&&transferState.preview,'repeated restore');assert(transferState.preview.counts.duplicates===321&&!transferState.preview.counts.selected,'Repeated ZIP restoration skips all existing works');
    assert(!window.feinlistErrors.length,'Restore has no unhandled JavaScript errors');return {ok:true,checks,restore_seconds:elapsed,records:all.length};
  }catch(e){return {ok:false,checks,error:e.stack||String(e)};}
})();
