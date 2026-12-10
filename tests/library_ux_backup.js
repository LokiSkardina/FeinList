(async()=>{
 const $=s=>document.querySelector(s),checks=[],assert=(v,label)=>{if(!v)throw Error(label);checks.push(label);};
 try{settingsState.tab='transfer';await openSettings();const section=[...document.querySelectorAll('.library-section')].find(d=>d.querySelector('h4').textContent==='Backup & restore');section.open=true;
  await pywebview.api.journey_backup_target('library-ux-resumed.zip');await exportLibrary('zip');
  assert($('#transfer-notice').textContent.includes('File saved'),'ZIP backup with a new filename has visible saved feedback');
  const data=await callApi('get_library');assert(data.total===10,'Backup contains the full test library after resumed Apply');
  assert(!window.feinlistErrors.length,'Backup has no unhandled JavaScript errors');await pywebview.api.journey_snapshot('library-backup');return {ok:true,checks,records:data.total};
 }catch(error){return {ok:false,checks,error:error.stack||String(error),notice:$('#transfer-notice')?.textContent,js_errors:window.feinlistErrors};}
})();
