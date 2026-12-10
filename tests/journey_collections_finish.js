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
    const files=await pywebview.api.journey_prepare_files();
    const toy=(await callApi('get_library')).items.find(i=>i.title==='История игрушек');
    assert((await callApi('get_item',toy.id)).description.length>40,'Imported IMDb work was completed through the existing metadata UI');
    assert((await callApi('get_item',toy.id)).title==='История игрушек','Metadata confirmation retained the imported user title');
    settingsState.tab='transfer';await openSettings();
    await pywebview.api.test_steam_fixture('basic');await openSteamImport();$('#steam-profile').value='steamcommunity.com/id/test-profile';$('#steam-profile-form').requestSubmit();await until(()=>!steamState.busy&&steamState.preview,'Steam preview');
    const selected=steamState.preview.counts.selected;$('#steam-confirm').click();await until(()=>!steamState.busy&&!steamState.preview,'Steam save');
    assert(selected>0&&(await callApi('get_library')).items.some(i=>i.title==='Steam fresh game'&&i.source_id==='10'),'Steam confirmed preview saves game names and AppIDs');steamDialog.close();await wait(100);
    await pywebview.api.journey_backup_target('collection-backup.zip');$('[data-export-library=zip]').click();await until(()=>!transferState.busy,'ZIP export');
    assert($('#transfer-notice').textContent.includes('File saved'),'ZIP export visibly reports the saved backup');
    await pywebview.api.journey_snapshot('collection-complete');
    return {ok:true,checks,records:(await callApi('get_library')).total,backup:files.directory+'/collection-backup.zip'};
  }catch(error){return {ok:false,checks,error:error.stack||String(error),ui:$('#matching-error')?.textContent};}
})();
