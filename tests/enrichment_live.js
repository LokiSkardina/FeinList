(async()=>{
  const checks=[],$=s=>document.querySelector(s),wait=(ms=40)=>new Promise(resolve=>setTimeout(resolve,ms));
  const assert=(value,label)=>{if(!value)throw new Error(label);checks.push(label);};
  async function until(test,label){const end=Date.now()+120000;while(Date.now()<end){if(test())return;await wait();}throw new Error('Timed out: '+label);}
  try{
    const samples=[[10,'Counter-Strike'],[620,'Portal 2'],[570,'Dota 2'],[730,'Counter-Strike 2'],[1030300,'Hollow Knight: Silksong']],items=[];
    for(const [appid,title] of samples)items.push(await callApi('add_item',{category:'game',title,source_provider:'steam',source_id:String(appid),source_url:`https://store.steampowered.com/app/${appid}/`,status:'paused'}));
    // Exercise the exact old user-reported chain using actual Steam responses.
    await openMatching([items[1].id]);await until(()=>!matchingState.busy,'Real Find metadata');
    if(!matchingState.preview){$('[data-match-preview="0"]').click();await until(()=>matchingState.preview&&!matchingState.busy,'Real preview');}
    assert(matchingState.preview.candidate.source_id==='620','Real preview identifies the requested Steam edition');
    assert(matchingState.preview.candidate.description&&matchingState.preview.candidate.release_year,'Portal 2 supplies a description and Steam release year');
    $('[data-match-field="description"]').checked=true;
    $('#matching-apply').click();await until(()=>!matchingState.preview&&!matchingState.busy,'Real metadata applied');
    const manual=await callApi('get_item',items[1].id);
    assert(manual.has_cover&&manual.description&&manual.release_year&&manual.title==='Portal 2','Real Find metadata saves text, year and a decoded local vertical poster without replacing the title');
    matchingDialog.close();await wait();renderDetail(manual);
    assert($('.detail-description').textContent===manual.description&&$('#detail-title').textContent===manual.title,'Reopened real details display the persisted metadata');
    $('#detail-dialog').close();await wait();
    await openEnrichment(items.map(item=>item.id));$('#matching-create').click();await until(()=>matchingState.batch&&!matchingState.busy,'Check five public AppIDs');
    assert(matchingState.batch.total===5&&Object.keys(matchingState.batch.sources).join(',')==='steam','Five public AppIDs use only keyless Steam sources');
    $('#matching-start').click();await until(()=>!matchingState.busy&&!matchingState.running,'Real enrichment search');$('#enrichment-apply')?.click();await until(()=>!matchingState.busy,'Apply real found information');
    const batch=matchingState.batch,rows=[];
    for(const item of items){const saved=await callApi('get_item',item.id);rows.push({appid:saved.source_id,title:saved.title,year:saved.release_year,description_available:Boolean(saved.description),has_cover:saved.has_cover,cover_path:saved.cover_path,status:saved.status});}
    assert(rows.every(row=>row.year&&row.status==='paused'),'Real enrichment saves available Steam years and preserves every status');
    assert(rows.every(row=>row.has_cover),'All five public samples have decoded local vertical posters');
    assert(rows.find(row=>row.appid==='620').description_available,'Portal 2 retains its previously saved description');
    assert(batch.counts.pending===0&&!batch.counts.error&&!batch.counts.unavailable&&!batch.counts.download_error&&!batch.counts.rate_limited,'Public enrichment finishes without transport or download failures');
    await pywebview.api.test_capture('enrichment-results');
    assert(window.feinlistErrors.length===0,'Real manual and bulk flows have no unhandled JavaScript errors');
    return {ok:true,checks,rows,counts:batch.counts,messages:batch.rows.map(row=>({title:row.title,state:row.state,message:row.message})),network_scope:'Five fixed public Steam AppIDs; no profile, keys or user library'};
  }catch(error){return {ok:false,checks,error:String(error),ui_error:$('#matching-error')?.textContent,js_errors:window.feinlistErrors};}
})();
