(async()=>{
 const checks=[],$=s=>document.querySelector(s),wait=(ms=70)=>new Promise(r=>setTimeout(r,ms));
 const assert=(v,label)=>{if(!v)throw Error(label);checks.push(label);};
 const idle=async()=>{for(let i=0;i<500;i++){if(!matchingState.busy&&!matchingState.running)return;await wait();}throw Error('Timeout');};
 const close=async()=>{for(const d of document.querySelectorAll('dialog[open]'))d.close();await wait(120);};
 const rect=e=>e.getBoundingClientRect();
 try{
  const items=(await callApi('get_library')).items,wrong=items.find(item=>item.title==='The Witcher 3: Wild Hunt Enhanced');assert(wrong,'Existing isolated fixture retained after restart');
  location.hash='#games';await wait(220);await loadItems();appState.query='The Witcher';await loadItems();
  await openEnrichment([wrong.id]);await idle();assert(matchingState.scopeListings.current.total===1,'Current filter uses the actual gallery query');
  assert(matchingState.scopeListings.section.total>2000&&matchingState.scopeFilters.section.category==='game','All in section covers games without Screen records');
  const requestCount=await pywebview.api.journey_request_count();$('#matching-create').click();await idle();assert(matchingState.batch.counts.review===1,'Saved wrong edition stays in review after restart');
  $('#matching-new').click();await idle();assert($('#matching-create')&&matchingState.fillFields.join(',')==='release_year,cover','Back retains fill options and a usable selection');
  assert(await pywebview.api.journey_request_count()===requestCount+1,'Back does not repeat completed catalog requests');await close();
  await openMatching([wrong.id]);await idle();assert(matchingState.single&&matchingState.preview,'Find metadata remains a direct single-work view');
  assert($('.review-reason')?.textContent.includes('differs')&&$('.metadata-overview').textContent.includes('In your library:'),'Manual preview makes a contradictory saved identity explicit');
  assert(!$('.metadata-comparison').open&&$('#matching-back').classList.contains('secondary-button'),'Compact comparison and visible Back');
  await wait(250); // Let the existing dialog entrance animation finish.
  const h=rect($('#matching-title')),f=rect($('.metadata-footer'));
  $('.metadata-comparison').open=true;$('.metadata-scroll').scrollTop=10000;await wait();
  assert(Math.abs(rect($('#matching-title')).y-h.y)<1&&Math.abs(rect($('.metadata-footer')).y-f.y)<1,'Header and actions stay fixed while comparison scrolls');
  assert(getComputedStyle($('#matching-title')).fontSize==='24px'&&getComputedStyle($('.settings-copy')).fontSize==='15px','Semantic heading and body token sizes');await close();
  settingsState.tab='sources';await openSettings();await wait(250);assert($('.connection-state').textContent&&getComputedStyle($('.connection-state'),'::before').content==='none','Sources explain state in words');
  assert([...document.querySelectorAll('#settings-content input')].every(input=>!input.value),'Sources do not reveal saved credentials');
  assert(getComputedStyle($('#settings-content h3')).fontSize==='18px','Settings shares section typography');
  await pywebview.api.journey_snapshot('unified-sources-final');await close();
  showDialog($('#credits-dialog'));await wait(250);const d=$('#credits-dialog');assert(d.scrollWidth<=d.clientWidth&&rect(d).bottom<=innerHeight+1,'Catalog credits fits with readable internal scrolling');
  assert(rect(d.querySelector('.icon-button')).right>rect(d).right-60,'Credits Close stays at the right edge');
  assert(parseFloat(getComputedStyle($('#catalog-credits-content p')).fontSize)>=14,'Catalog attribution remains readable');await pywebview.api.journey_snapshot('unified-credits-final');await close();
  await openDetail(wrong.id);await wait(150);openEditor();await wait(150);
  assert($('#editor-find-metadata').classList.contains('secondary-button'),'Editor metadata action is a recognizable button');
  assert(parseFloat(getComputedStyle($('#add-year')).fontSize)>=15&&parseFloat(getComputedStyle($('.optional')).fontSize)>=13,'Editor fields and optional labels remain readable');await pywebview.api.journey_snapshot('unified-editor-final');await close();
  assert(getComputedStyle(document.body).userSelect!=='none','Normal text copying remains available');
  assert(!window.feinlistErrors.length,'Final production UI has no unhandled JavaScript errors');
  return {ok:true,checks,dpi:devicePixelRatio,records:items.length};
 }catch(error){return {ok:false,checks,error:error.stack||String(error),js_errors:window.feinlistErrors,message:$('#matching-error')?.textContent};}
})();
