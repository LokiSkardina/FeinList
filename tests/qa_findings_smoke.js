(async()=>{
 const $=s=>document.querySelector(s),wait=(ms=60)=>new Promise(r=>setTimeout(r,ms)),results={};
 const assert=(v,label)=>{if(!v)throw Error(label);};
 const idle=async()=>{for(let i=0;i<700;i++){if(!matchingState.busy&&!matchingState.running)return;await wait(30);}throw Error('Metadata timeout');};
 const close=async()=>{for(const d of document.querySelectorAll('dialog[open]'))d.close();await wait(130);};
 const click=async s=>{assert($(s),'Missing '+s);$(s).click();await wait();await idle();};
 const group=async(name,f)=>{await close();try{results[name]={ok:true,...await f()};}catch(e){results[name]={ok:false,error:e.stack};}await close();};
 const check=()=>[...matchingDialog.querySelectorAll('[data-match-field]:checked:not([data-protected])')].map(e=>e.dataset.matchField).sort();
 const game=await callApi('add_item',{category:'game',title:'The Witcher 3: Wild Hunt Enhanced',source_provider:'steam',source_id:'292030',status:'paused'});
 await group('QA-01',async()=>{
  await openMatching([game.id]);await idle();$('.metadata-comparison').open=true;
  $('[data-match-field=release_year]').click();const selected=check(),label=$('#matching-apply').textContent,index=matchingState.index;
  await click('[data-match-history]');await click('#matching-back');
  assert(JSON.stringify(check())===JSON.stringify(selected),'History changed selected fields');
  assert($('.metadata-comparison').open&&matchingState.index===index,'History lost expanded comparison or candidate');
  assert($('#matching-apply').textContent===label,'History changed Apply label');
  await click('#matching-back');await click('[data-match-preview]');
  assert(JSON.stringify(check())===JSON.stringify(selected)&&$('.metadata-comparison').open,'Reopening preview lost the decision');
  await pywebview.api.journey_snapshot('history-preserved');return {selected,label};
 });
 await group('QA-02',async()=>{
  await openEnrichment([game.id]);await idle();$('[data-fill-field=release_year]').click();await click('#matching-create');await click('[data-review-row]');
  assert(!$('[data-match-field=release_year]').checked&&$('[data-match-field=release_year]').disabled,'Cover-only review selected or enabled year');
  const p=matchingState.preview,b=matchingState.batch;
  const rejected=await pywebview.api.apply_matching_work(b.id,matchingState.ordinal,matchingState.index,p.revision,['cover','release_year'],true);
  assert(!rejected.ok,'Backend accepted an unrequested year');
  assert(!(await callApi('get_item',game.id)).release_year,'Rejected request changed year');
  await click('[data-match-history]');await click('#matching-back');assert(!$('[data-match-field=release_year]').checked,'History reselected forbidden year');
  await click('#matching-apply');const saved=await callApi('get_item',game.id);assert(saved.has_cover&&!saved.release_year,'Cover-only Apply changed year');
  return {serverError:rejected.error.code,savedYear:saved.release_year};
 });
 await group('QA-03',async()=>{
  const film=await callApi('add_item',{category:'movie',title:'Source filter film'}),series=await callApi('add_item',{category:'series',title:'Source filter series'});
  await openEnrichment([game.id,film.id,series.id]);await idle();
  const options=()=>[...$('#enrichment-provider').options].map(e=>e.value);
  assert(JSON.stringify(options())===JSON.stringify(['auto']),'Mixed Game/Screen selection offers an incompatible source');
  for(const id of [film.id,series.id])$('[data-match-select="'+id+'"]').click();
  assert(options().includes('steam')&&options().includes('rawg')&&!options().includes('tvmaze')&&!options().includes('omdb'),'Game-only checkbox selection has Screen sources');
  $('[data-match-select="'+game.id+'"]').click();$('[data-match-select="'+series.id+'"]').click();
  assert(options().includes('tvmaze')&&!options().includes('steam'),'Changed selection did not refresh compatible sources');
  const response=await pywebview.api.create_enrichment_job([game.id],true,false,{fields:['release_year'],provider:'tvmaze'});
  assert(!response.ok&&response.error.code==='validation','Backend misclassified an incompatible category as missing credentials');
  await pywebview.api.journey_snapshot('compatible-sources');return {sources:options()};
 });
 await group('QA-04',async()=>{
  const description='A long description remains readable and copyable.\n\n'.repeat(180),item=await callApi('add_item',{category:'movie',title:'Long description fixture',description});
  const sizes=[];
  for(const [w,h] of [[1360,940],[980,720]]){
   await pywebview.api.journey_window_size(w,h);await wait(250);await openDetail(item.id);await wait(300);
   const text=$('.detail-description'),dialog=$('#detail-dialog'),cover=$('.detail-cover-frame');
   assert(text.textContent===description&&text.scrollHeight>text.clientHeight,'Full description is missing or has no internal scroll');
   text.scrollTop=10000;await wait();assert(text.scrollTop>0,'Description cannot scroll');
   const visible=s=>{const r=$(s).getBoundingClientRect(),d=dialog.getBoundingClientRect();return r.top>=d.top&&r.bottom<=Math.min(d.bottom,innerHeight)+1;};
   assert(visible('.modal-close')&&visible('#edit-item')&&visible('#detail-status')&&!dialog.querySelector('[data-match-item]'),'Long description hides Close or primary actions');
   const r=cover.getBoundingClientRect();assert(r.height/r.width<1.8,'Cover stretched with description');
   sizes.push({window:[w,h],descriptionHeight:text.clientHeight,descriptionScroll:text.scrollHeight,cover:[r.width,r.height]});
   await pywebview.api.journey_snapshot('long-card-'+w);await close();
  }return {sizes};
 });
 await group('T-01',async()=>{
  const sentinel=await pywebview.api.qa_steam_sentinel(),id=sentinel.item.data.id;
  const steam=await eval(await pywebview.api.qa_script('steam_smoke.js'));
  const after=await pywebview.api.qa_sentinel_state(id);
  assert(JSON.stringify(after)===JSON.stringify(sentinel),'Steam smoke deleted or altered pre-existing record/associations/history');
  assert(steam.ok,'Steam smoke failed: '+steam.error);return {sentinelId:id,checks:steam.checks.length};
 });
 return {ok:Object.values(results).every(r=>r.ok)&&!window.feinlistErrors.length,results,errors:window.feinlistErrors};
})()
