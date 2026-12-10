(async()=>{
 const $=s=>document.querySelector(s),checks=[],wait=(ms=25)=>new Promise(r=>setTimeout(r,ms)),assert=(v,label)=>{if(!v)throw Error(label);checks.push(label);};
 const until=async(fn,label)=>{for(let i=0;i<600;i++){if(fn())return;await wait();}throw Error('Timed out: '+label);};
 try{
  assert((await callApi('get_library')).total===0,'Restore begins with an empty isolated library');settingsState.tab='transfer';await openSettings();
  const section=[...document.querySelectorAll('.library-section')].find(d=>d.querySelector('h4').textContent==='Backup & restore');section.open=true;
  await pywebview.api.journey_backup_target('library-ux-resumed.zip');$('[data-import-library=zip]').click();await until(()=>!transferState.busy&&transferState.preview,'restore preview');
  assert(transferState.preview.total===10&&transferState.preview.counts.selected===10,'Restore presents all ten works before making changes');
  assert((await callApi('get_library')).total===0,'Restore preview does not write to the library');
  $('#transfer-dialog [data-close=transfer-dialog]').click();await wait(120);assert((await callApi('get_library')).total===0,'Cancel leaves the isolated library empty');
  await pywebview.api.journey_backup_target('library-ux-resumed.zip');await prepareImport('zip');$('#import-confirm').click();await until(()=>!transferState.busy&&!transferState.preview,'restore save');
  const data=await callApi('get_library');assert(data.total===10&&$('#transfer-title').textContent==='Import complete','Restore completes with visible feedback');
  assert(data.items.some(i=>i.title==='UX staged 4444'&&i.status==='completed'),'Restored works retain their statuses');
  for(const d of [...document.querySelectorAll('dialog[open]')].reverse())d.close();await wait(120);
  const covered=data.items.find(i=>i.has_cover);await openDetail(covered.id);await until(()=>$('.detail-cover').complete&&$('.detail-cover').naturalWidth>0,'restored cover decode');
  assert($('.detail-cover').naturalWidth>0,'Restored local cover displays in the actual WebView2');
  $('#detail-dialog').close();await wait(120);await openSettings();await pywebview.api.journey_backup_target('library-ux-resumed.zip');await prepareImport('zip');
  assert(transferState.preview.counts.selected===0&&transferState.preview.counts.duplicates===10,'Repeating restore adds no duplicates');
  const settings=await callApi('get_settings');assert(['omdb','tmdb','rawg','steam'].every(p=>!settings.sources[p]?.saved),'Restoring does not import API credentials');
  assert(!window.feinlistErrors.length,'Restore has no unhandled JavaScript errors');
  return {ok:true,checks,records:data.total,covers:data.items.filter(i=>i.has_cover).length};
 }catch(error){return {ok:false,checks,error:error.stack||String(error),note:$('#import-error')?.textContent,js_errors:window.feinlistErrors};}
})();
