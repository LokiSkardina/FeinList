(async()=>{
 const $=s=>document.querySelector(s),checks=[],wait=()=>new Promise(r=>setTimeout(r,25));
 const assert=(v,label)=>{if(!v)throw Error(label);checks.push(label);};
 const until=async(fn,label)=>{for(let i=0;i<1000;i++){if(fn())return;await wait();}throw Error('Timed out: '+label);};
 try{
  await openEnrichment(null,{category:'game'});const saved=matchingState.options.jobs.find(j=>j.title==='UX staged 4444'&&j.remaining===1);
  assert(saved,'Saved search remains available after the process exits');
  assert(await pywebview.api.journey_request_count()===0,'Restart performs no hidden metadata requests');
  $('.matching-saved').open=true;$(`[data-matching-job="${saved.id}"]`).click();await until(()=>!matchingState.busy,'open saved search');
  assert(matchingState.batch.ready_to_apply===1&&matchingState.batch.counts.pending===1,'Unapplied found information and unfinished work both survive restart');
  const first=matchingState.batch.rows[0].item_id;assert((await callApi('get_item',first)).release_year===null,'Unapplied information is absent from the library after restart');
  await pywebview.api.journey_snapshot('resumed-review');
  $('#enrichment-search-step')?.click();$('#matching-start').click();await until(()=>!matchingState.busy&&!matchingState.running,'resume after restart');
  assert(matchingState.batch.ready_to_apply===2,'Explicit Resume retains the earlier result and finds the remaining work');
  $('#enrichment-apply').click();await until(()=>!matchingState.busy,'apply resumed results');
  const item=await callApi('get_item',first);assert(item.release_year===2011&&item.description==='Personal notes kept.'&&item.status==='completed','Apply after restart preserves notes and status');
  matchingDialog.close();await new Promise(r=>setTimeout(r,120));await openMatching([first],null,false,true,'cover');
  assert(matchingState.single&&!$('.workflow-steps')&&!$('#matching-limit'),'Find cover does not expose the batch interface');
  matchingDialog.close();await new Promise(r=>setTimeout(r,120));settingsState.tab='transfer';await openSettings();
  const section=[...document.querySelectorAll('.library-section')].find(d=>d.querySelector('h4').textContent==='Backup & restore');section.open=true;
  await pywebview.api.journey_backup_target('library-ux-resumed.zip');$('[data-export-library=zip]').click();await until(()=>!transferState.busy,'backup');
  assert($('#transfer-notice').textContent.includes('File saved'),'Backup creation finishes with visible feedback');
  await pywebview.api.journey_snapshot('library-backup');
  assert(!window.feinlistErrors.length,'No unhandled JavaScript errors after restart');
  return {ok:true,checks,records:(await callApi('get_library')).total};
 }catch(error){return {ok:false,checks,error:error.stack||String(error),notice:$('#transfer-notice')?.textContent,js_errors:window.feinlistErrors};}
})();
