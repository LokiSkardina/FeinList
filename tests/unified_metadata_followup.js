(async()=>{
 const checks=[],$=s=>document.querySelector(s),wait=(ms=40)=>new Promise(r=>setTimeout(r,ms));
 const assert=(value,label)=>{if(!value)throw Error(label);checks.push(label);};
 const until=async(test,label)=>{for(let i=0;i<600;i++){if(test())return;await wait();}throw Error('Timeout: '+label);};
 const idle=()=>until(()=>!matchingState.busy&&!matchingState.running,'metadata action');
 const click=async selector=>{const e=$(selector);assert(e&&!e.disabled,'Available: '+selector);e.click();await wait();};
 const close=async()=>{for(const d of document.querySelectorAll('dialog[open]'))d.close();await wait(100);};
 const point=(x,y)=>document.elementFromPoint(x,y)||document.body;
 function pointer(type,x,y,id=801){point(x,y).dispatchEvent(new PointerEvent(type,{bubbles:true,cancelable:true,pointerId:id,clientX:x,clientY:y,button:0,buttons:type==='pointerup'?0:1,pointerType:'mouse',isPrimary:true}));}
 try{
  location.hash='#games';await wait(200);await loadItems();window.scrollTo(0,0);await wait(150);
  assert(appState.items.length>2100&&virtualCollection,'Large collection uses existing virtualization');
  assert($('#collection-grid').querySelectorAll('.media-card').length<100,'Mounted card count is bounded');
  let grid=$('#collection-grid'),bounds=grid.getBoundingClientRect(),card=grid.querySelector('.media-card').getBoundingClientRect();
  for(const [label,x,y,endX,endY] of [['left',bounds.left-12,card.top+35,card.right+30,card.top+130],['right',bounds.right+12,card.top+35,bounds.right-card.width-30,card.top+130],['top',bounds.left+20,bounds.top-10,bounds.left+card.width+30,card.top+130]]){
   clearCollectionSelection();pointer('pointerdown',x,y);assert(Boolean(collectionGesture.pointer),'Rectangle starts from '+label);
   pointer('pointermove',endX,endY);await wait(70);assert(collectionGesture.box&&collectionState.selected.size>0,'Rectangle selects cards from '+label);pointer('pointerup',endX,endY);await wait();
  }
  clearCollectionSelection();for(const element of [$('.collection-top'),$('.app-header'),$('#search'),$('#status-filter'),grid.querySelector('.media-card')]){
   const r=element.getBoundingClientRect();pointer('pointerdown',r.left+5,r.top+5);assert(!collectionGesture.pointer,'No rectangle from '+element.className);
  }
  const first=appState.items[0].id,last=appState.items.at(-1).id;selectCollectionCard(first,false,false);selectCollectionCard(last,true,false);
  assert(collectionState.selected.size===appState.items.length,'Shift range includes unmounted cards');
  pointer('pointerdown',bounds.left-12,card.top+35);pointer('pointermove',card.right+20,card.top+130);await wait(70);await openSettings();
  assert(!collectionGesture.pointer&&!collectionGesture.box,'Opening a modal cancels the active gesture');
  assert(collectionState.selected.size===appState.items.length,'Modal cancellation restores the previous selection');await close();clearCollectionSelection();
  pointer('pointerdown',bounds.left-12,card.top+35);pointer('pointermove',card.right+20,card.top+130);await wait(70);
  await pywebview.api.journey_window_size(1280,720);await wait(180);assert(!collectionGesture.pointer,'Resize cancels stale geometry');
  appState.query='Unified selection 000';await loadItems();assert(!collectionState.selected.size&&appState.items.length===10,'Filter change resets selection and geometry');
  appState.query='';await loadItems();window.scrollTo(0,650);await wait(160);bounds=grid.getBoundingClientRect();const area=collectionRectangleBounds(grid);
  pointer('pointerdown',bounds.left-12,area.top+50);assert(Boolean(collectionGesture.pointer),'Side margin starts a rectangle after scrolling');cancelCollectionGesture(true);window.scrollTo(0,0);
  settingsState.tab='sources';await openSettings();assert(getComputedStyle($('.connection-state'),'::before').content==='none','Connection status has text without an unexplained dot');
  const steamSource=$('details[data-provider="steam_store"]');
  assert(steamSource,'Steam Store is listed in Sources');
  if(!steamSource.open)await click('details[data-provider="steam_store"] > summary');
  const probeButton=$('.settings-source-check [data-key-check="steam_store"]');
  const probeHint=$('.settings-source-check p.settings-hint#source-probe-steam_store');
  assert(probeButton&&probeHint&&probeHint.offsetWidth>0&&probeHint.textContent.trim()&&probeButton.getAttribute('aria-describedby')===probeHint.id&&!$('.source-diagnostics'),'The connection test has a visible note in its action row');
  await pywebview.api.journey_mode('offline');await manageKey('steam_store','check');
  assert($('#settings-content').textContent.includes('Connection failed'),'A failed connection check has an explicit status');await pywebview.api.journey_mode('normal');await close();
  await callApi('save_api_key','omdb','fixture-valid');const item=await callApi('add_item',{category:'movie',title:'Personal saved title',description:'Keep my notes',status:'paused'});
  await openEnrichment([item.id]);await idle();await click('#matching-create');await idle();assert(matchingState.batch.counts.missing===1,'No matching title is distinct from a source failure');
  const originalJob=matchingState.batch.id;await click('[data-enrichment-manual]');await idle();assert($('#single-query'),'Alternative search stays a single-work view');
  $('#single-query').value='Dune: Part Two';$('#single-query').dispatchEvent(new Event('input',{bubbles:true}));$('#single-search').dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}));await idle();
  assert(matchingState.preview&&$('#matching-return'),'Manual candidate retains a route to the original queue');
  assert($('[data-match-field="title"]').disabled,'A bulk review cannot overwrite the saved title');await click('#matching-apply');await idle();
  assert(matchingState.batch.id===originalJob&&matchingState.batch.counts.applied===1,'Applying alternative match resolves the original queue');
  const saved=await callApi('get_item',item.id);assert(saved.title===item.title&&saved.description===item.description&&saved.status===item.status&&saved.release_year===2024,'Review fills only missing fields');await close();
  const old=await callApi('add_item',{category:'game',title:'Store fixture 202',source_provider:'steam',source_id:'202'});
  let legacy=await callApi('create_enrichment_job',[old.id],true,true);await callApi('resume_matching_job',legacy.id,1,true);legacy=(await callApi('next_matching_work',legacy.id)).batch;
  assert(legacy.ready_to_apply===1,'Earlier review-first job retains its persisted proposal');
  await openEnrichment([old.id]);await idle();await click('[data-matching-job="'+legacy.id+'"]');await idle();assert($('.metadata-scroll').textContent.includes('earlier fill mode'),'Earlier jobs explain their original semantics');
  await click('#enrichment-apply');await idle();assert((await callApi('get_item',old.id)).has_cover,'Earlier staged result can still be applied');await close();
  assert(!window.feinlistErrors.length,'No unhandled JavaScript errors after virtualized and manual flows');
  return {ok:true,checks,dpi:devicePixelRatio,records:(await callApi('get_library')).total};
 }catch(error){return {ok:false,checks,error:error.stack||String(error),js_errors:window.feinlistErrors,batch:matchingState.batch};}
})();
