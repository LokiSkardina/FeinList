(async()=>{
  const $=s=>document.querySelector(s),checks=[],wait=(ms=25)=>new Promise(r=>setTimeout(r,ms));
  const assert=(v,s)=>{if(!v)throw Error(s);checks.push(s);};
  const until=async(fn,label)=>{for(let i=0;i<600;i++){if(fn())return;await wait();}throw Error('Timed out: '+label);};
  try{
    await callApi('save_api_key','rawg','fixture-valid');
    const edition=await callApi('add_item',{title:'Ведьмак 3',original_title:'The Witcher 3: Wild Hunt',category:'game',status:'completed'});await openEnrichment([edition.id]);$('#enrichment-run-all').click();await until(()=>!matchingState.busy&&!matchingState.running,'edition search');
    assert(matchingState.batch.counts.review===1&&matchingState.batch.rows[0].candidates.length===2,'RAWG editions remain separate candidates and require manual choice');
    const index=matchingState.batch.rows[0].candidates.findIndex(c=>c.source_id==='3328');$(`[data-match-preview="0"][data-candidate="${index}"]`).click();await until(()=>!matchingState.busy&&matchingState.preview,'edition preview');$('[data-match-field=description]').checked=true;$('#matching-apply').click();await until(()=>!matchingState.busy&&!matchingState.preview,'edition save');
    const saved=await callApi('get_item',edition.id);assert(saved.source_id==='3328'&&saved.status==='completed'&&saved.title==='Ведьмак 3','Explicit edition confirmation preserves the chosen title and status');matchingDialog.close();await wait(120);
    const item=await callApi('add_item',{title:'Network loss probe',original_title:'Toy Story',category:'cartoon'});await pywebview.api.journey_mode('slow');const count=await pywebview.api.journey_request_count(),t=performance.now();void openMatching([item.id]);
    for(let i=0;i<200;i++){if(await pywebview.api.journey_request_count()>count)break;await wait();}
    await pywebview.api.journey_mode('offline');await until(()=>!matchingState.busy&&!matchingState.running,'disconnect in flight');assert(matchingState.batch.rows[0].state==='unavailable','A source connection lost while its request is in flight is recoverable');const seconds=Math.round((performance.now()-t)/10)/100;
    matchingDialog.close();await wait(120);await pywebview.api.journey_mode('normal');
    const games=[];for(let i=0;i<3;i++)games.push(await callApi('add_item',{title:'Restart fill '+i,category:'game',source_provider:'steam',source_id:String(998100+i),status:'paused'}));
    await pywebview.api.journey_mode('slow');const calls=await pywebview.api.journey_request_count();await openEnrichment(games.map(i=>i.id));$('#enrichment-run-all').click();for(let i=0;i<200;i++){if(await pywebview.api.journey_request_count()>calls)break;await wait();}
    assert(matchingState.running,'Application restart checkpoint is taken during an active request');
    return {ok:true,checks,in_flight_failure_seconds:seconds,job:matchingState.batch.id,ids:games.map(i=>i.id)};
  }catch(e){return {ok:false,checks,error:e.stack||String(e),ui:$('#matching-error')?.textContent};}
})();
