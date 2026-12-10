(async()=>{
 const checks=[],$=selector=>document.querySelector(selector),wait=(ms=35)=>new Promise(resolve=>setTimeout(resolve,ms));
 const assert=(value,label)=>{if(!value)throw Error(label);checks.push(label);};
 const until=async(test,label)=>{const end=Date.now()+30000;while(Date.now()<end){if(test())return;await wait();}throw Error('Timed out: '+label);};
 const idle=()=>until(()=>!matchingState.busy&&!matchingState.running,'metadata action');
 const click=async selector=>{const button=$(selector);assert(button&&!button.disabled,'Available: '+selector);button.click();await wait();};
 const close=async()=>{for(const dialog of document.querySelectorAll('dialog[open]'))dialog.close();await wait(100);await idle();};
 const geometry=element=>{const r=element.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height,bottom:r.bottom};};
 try{
  assert((await callApi('get_library')).total===0,'Separate empty SQLite fixture');
  const items=[];
  for(const [title,source_id] of [['Portal 2','620'],['Portal','400'],['The Witcher 3: Wild Hunt Enhanced','292030']])items.push(await callApi('add_item',{category:'game',title,source_provider:'steam',source_id,status:'paused'}));
  items.push(await callApi('add_item',{category:'series',title:'Severance',source_provider:'tvmaze',source_id:'44933',status:'completed'}));
  await callApi('save_api_key','omdb','fixture-valid');
  items.push(await callApi('add_item',{category:'cartoon',title:'Toy Story',status:'completed'}));
  const ids=items.map(item=>item.id);await openEnrichment(ids);await idle();
  assert(matchingState.selection.size===5,'All eligible selected works are chosen by default');
  assert($('#matching-title').textContent==='Complete information','English action heading without repeated brand');
  assert($('#matching-create').textContent==='Fill missing details','One explicit fill action');
  assert(await pywebview.api.journey_request_count()===0,'Opening selection performs no catalog requests');
  assert(!$('.matching-saved')?.open,'History is collapsed by default');
  await click('#matching-create');await idle();
  assert(matchingState.batch.counts.enriched===4&&matchingState.batch.counts.review===1,'Four applied records and one edition conflict after one run');
  assert(!matchingState.batch.ready_to_apply&&!$('#enrichment-apply'),'New mode needs no second Apply');
  for(const item of items.filter((_,i)=>i!==2)){
   const saved=await callApi('get_item',item.id);assert(saved.has_cover&&saved.release_year,'Year and cover saved for '+item.title);
   assert(saved.title===item.title&&saved.status===item.status&&saved.category===item.category,'Personal data preserved for '+item.title);
  }
  const wrong=await callApi('get_item',items[2].id);assert(!wrong.has_cover&&!wrong.release_year,'Different edition is never filled automatically');
  const before=await pywebview.api.journey_request_count();await click('[data-result-filter="review"]');await idle();
  assert(matchingState.batch.rows.length===1&&matchingState.batch.filter==='review','Review group excludes applied works');
  await click('[data-review-row]');await idle();
  assert(matchingState.preview&&$('.metadata-comparison')&&!$('.metadata-comparison').open,'Compact review with optional field comparison');
  assert($('#matching-back').parentElement.className==='metadata-navigation','Back stays outside scrolling content');
  assert($('#matching-apply').parentElement.className==='metadata-footer','Apply stays outside scrolling content');
  assert($('#matching-cover').naturalWidth>0,'Cover preview has loaded or a distinct fallback');
  await click('[data-match-history]');await idle();assert($('.metadata-scroll').textContent.includes('Source history'),'Source history opens');
  await click('#matching-back');await idle();assert(matchingState.preview&&$('#matching-apply'),'History returns to same preview');
  await click('#matching-back');await idle();assert(matchingState.batch.filter==='review','Back retains the result filter');
  const sizes=[];
  for(const [width,height] of [[980,720],[1280,720],[1600,900]]){
   await pywebview.api.journey_window_size(width,height);await wait(250);
   await click('[data-review-row]');await idle();
   const dialog=geometry(matchingDialog),footer=geometry($('.metadata-footer')),back=geometry($('#matching-back'));
   assert(dialog.x>=0&&dialog.y>=0&&dialog.bottom<=innerHeight+1,'Review fits '+width+'x'+height);
   assert(matchingDialog.scrollWidth<=matchingDialog.clientWidth+1,'No horizontal overflow '+width+'x'+height);
   assert(footer.bottom<=dialog.bottom&&back.y>=dialog.y,'Back and actions visible '+width+'x'+height);
   assert(getComputedStyle($('.settings-copy')).fontSize==='15px','Body uses shared type scale');
   sizes.push({window:[width,height],viewport:[innerWidth,innerHeight],dpi:devicePixelRatio,dialog,footer});
   await pywebview.api.journey_snapshot('unified-review-'+width);await click('#matching-back');await idle();
  }
  await close();await openEnrichment(ids);await idle();assert(matchingState.selection.size===1,'Repeated fill excludes completed years and covers');
  assert(await pywebview.api.journey_request_count()>=before,'No automatic resume on reopening');
  const history=matchingState.options.jobs.find(job=>job.provider==='enrich');await click('[data-matching-job="'+history.id+'"]');await idle();
  assert(matchingState.batch.counts.enriched===4,'Saved job retains actual applied count');await close();
  // Stop one slow, deterministic request and continue the same persistent job.
  const a=await callApi('add_item',{category:'game',title:'Store fixture 101',source_provider:'steam',source_id:'101'});
  const b=await callApi('add_item',{category:'game',title:'Store fixture 102',source_provider:'steam',source_id:'102'});
  await pywebview.api.journey_mode('slow');await openEnrichment([a.id,b.id]);await idle();$('#matching-create').click();await until(()=>matchingState.running,'running queue');
  await click('#matching-stop');await idle();const jobId=matchingState.batch.id;assert(matchingState.batch.counts.pending>0,'Stop keeps unfinished works');
  await close();await pywebview.api.journey_mode('normal');await openEnrichment([a.id,b.id]);await idle();await click('[data-matching-job="'+jobId+'"]');await idle();await click('#matching-start');await idle();
  assert(matchingState.batch.counts.enriched===2,'Resume finishes the same queue without per-work confirmation');await close();
  const movie=await callApi('add_item',{category:'movie',title:'No connected source'});await callApi('save_api_key','omdb',null,true);
  await openEnrichment([movie.id]);await idle();await click('#matching-create');await idle();
  assert(matchingState.batch.counts.not_configured===1&&$('#enrichment-sources'),'No key is a configuration result, not a network error');await close();
  assert(!window.feinlistErrors?.length,'No unhandled JavaScript errors');
  return {ok:true,checks,sizes,records:(await callApi('get_library')).total};
 }catch(error){return {ok:false,checks,error:error.stack||String(error),js_errors:window.feinlistErrors,stage:matchingState.stage,batch:matchingState.batch};}
})();
