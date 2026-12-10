(async()=>{
  const $=s=>document.querySelector(s),checks=[],wait=()=>new Promise(r=>setTimeout(r,25));const assert=(v,s)=>{if(!v)throw Error(s);checks.push(s);};
  const until=async(fn,label)=>{for(let i=0;i<800;i++){if(fn())return;await wait();}throw Error('Timed out: '+label);};
  try{
    const games=(await callApi('get_library')).items.filter(i=>i.title.startsWith('Restart fill '));assert(games.length===3&&games.every(i=>i.status==='paused'),'Actual process restart retains all in-flight batch records and statuses');assert(await pywebview.api.journey_request_count()===0,'Restart performs no hidden source requests');
    await openMatching();const job=matchingState.options.jobs.find(j=>j.provider==='enrich'&&j.total===3);assert(job&&$(`[data-matching-job="${job.id}"]`),'Saved batch is visible after process restart');$(`[data-matching-job="${job.id}"]`).click();await until(()=>!matchingState.busy,'load persisted batch');
    const pending=matchingState.batch.counts.pending+matchingState.batch.counts.running;
    assert(pending>0,'Unfinished work remains available instead of being lost');$('#enrichment-run-all').click();await until(()=>!matchingState.busy&&!matchingState.running,'resume after restart');assert(matchingState.batch.counts.pending===0&&matchingState.batch.counts.running===0,'Explicit resume completes the unfinished records');
    assert((await callApi('get_library')).items.filter(i=>i.title.startsWith('Restart fill ')).every(i=>i.status==='paused'),'Resumed fill retains all chosen statuses');return {ok:true,checks,pending_at_restart:pending};
  }catch(e){return {ok:false,checks,error:e.stack||String(e),ui:$('#matching-error')?.textContent};}
})();
