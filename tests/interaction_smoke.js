(async()=>{
 const $=s=>document.querySelector(s),checks=[],wait=(ms=30)=>new Promise(r=>setTimeout(r,ms));
 const assert=(v,label)=>{if(!v)throw Error(label);checks.push(label);};
 const until=async(fn,label)=>{for(let i=0;i<600;i++){if(fn())return;await wait();}throw Error('Timed out: '+label);};
 const pointer=(type,target,x,y)=>target.dispatchEvent(new PointerEvent(type,{bubbles:true,cancelable:true,pointerId:93,pointerType:'mouse',isPrimary:true,button:0,buttons:type==='pointerup'?0:1,clientX:x,clientY:y}));
 const click=(id,keys={})=>$(`[data-item="${id}"]`).dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,...keys}));
 async function close(){for(const d of [...document.querySelectorAll('dialog[open]')].reverse())d.close();await wait(100);}
 async function games(){await close();history.replaceState(null,'','#games');await route();appState.query='';appState.status='all';appState.sort='title';await loadItems();window.scrollTo({top:0,behavior:'instant'});await wait(280);}
 try{
  const before=(await callApi('get_library')).items,encoded=JSON.stringify(before);await games();
  assert(appState.items.length===2105&&virtualCollection&&$('#collection-grid').children.length<100,'Large collection keeps virtualized DOM bounded');
  const grid=collectionGrid(),g=collectionGeometry(grid),left=g.left-scrollX,top=g.top-scrollY;
  for(const selector of ['.collection-top','.collection-top h1','.collection-controls','#search','#status-filter','#sort','.results-line','#find-metadata','.app-header']){
   const target=$(selector),r=target.getBoundingClientRect();pointer('pointerdown',target,r.left+5,r.top+5);pointer('pointermove',target,left+100,top+60);await wait(35);
   assert(!collectionGesture.pointer&&!$('.collection-marquee'),'No rectangle starts from '+selector);pointer('pointerup',target,left+100,top+60);
  }
  clearCollectionSelection();const split=Math.min(3,g.columns-1),startX=left+split*g.width+(split-.5)*g.gap,startY=top+3,endX=left+2,endY=Math.min(innerHeight-30,top+140);
  assert(document.elementFromPoint(startX,startY)===grid,'Rectangle origin is an actual empty gap of the grid');
  pointer('pointerdown',grid,startX,startY);pointer('pointermove',grid,endX,endY);await wait(50);
  assert(collectionState.selected.size===split&&$('.collection-marquee'),'Grid gaps still select visible cards');
  const box=$('.collection-marquee').getBoundingClientRect();assert(box.top>=Math.max(top,$('.collection-controls').getBoundingClientRect().bottom)-1,'Rectangle feedback stays below controls');
  await openSettings();assert(!collectionGesture.pointer&&!$('.collection-marquee')&&!document.body.classList.contains('collection-selecting'),'Opening a modal cancels the rectangle and releases its state');
  pointer('pointermove',$('#settings-dialog'),startX,startY);assert(!$('.collection-marquee'),'A stale pointer move cannot draw over a modal');await close();
  assert(getComputedStyle(document.body).userSelect!=='none','There is no global text selection ban');
  await openDetail(before.find(i=>i.title==='Interaction title for copying').id);
  assert(getComputedStyle($('#detail-title')).userSelect==='text'&&getComputedStyle($('.detail-description')).userSelect==='text','Work titles and descriptions remain selectable');
  $('#edit-item').click();assert(getComputedStyle($('#add-name')).userSelect==='text'&&getComputedStyle($('#edit-description')).userSelect==='text','Editors retain ordinary input selection');await close();
  await games();const first=appState.items[0].id,last=appState.items.at(-1).id;
  click(first,{ctrlKey:true});virtualCollection.focus(appState.items.length-1,false);await wait(60);click(last,{shiftKey:true});
  assert(collectionState.selected.size===2105,'Shift range includes all unmounted works between the first and last cards');
  const lastButton=$(`[data-item="${last}"]`);lastButton.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,clientX:300,clientY:300}));$('[data-collection-action=delete]').click();
  assert($('#collection-delete-title').textContent==='Delete 2105 selected items?'&&collectionState.deletion.items.length===2105,'Delete confirmation reports the full exact selection');
  assert(getComputedStyle($('#collection-delete-dialog')).userSelect==='none','Bulk confirmation suppresses accidental text selection locally');
  $('#collection-delete-dialog [data-close]').click();await wait(80);assert(JSON.stringify((await callApi('get_library')).items)===encoded,'Closing bulk confirmation changes no records');
  confirmCollectionDelete(collectionSnapshot(last));$('#collection-delete-dialog .dialog-actions [data-close]').click();await wait(80);
  assert(JSON.stringify((await callApi('get_library')).items)===encoded,'Cancel preserves every record in the large selection');
  confirmCollectionDelete(collectionSnapshot(last));await pywebview.api.journey_delete_failure(true);$('#collection-confirm-delete').click();await until(()=>!collectionState.busy,'controlled failure');
  assert($('#collection-delete-dialog').open&&$('#collection-delete-error').textContent,'A failed delete keeps a clear error and a retryable confirmation');
  assert(JSON.stringify((await callApi('get_library')).items)===encoded,'A failure after earlier rows were deleted rolls back the whole selection');
  await pywebview.api.journey_delete_failure(false);$('#collection-confirm-delete').click();await until(()=>!collectionState.busy,'confirmed delete');
  const after=(await callApi('get_library')).items,retained=before.filter(i=>i.category!=='game');
  assert(JSON.stringify(after)===JSON.stringify(retained),'Confirmed bulk deletion removes exactly 2105 selected games and preserves both unselected films');
  const one=after.find(i=>i.title==='Interaction title for copying');await openDetail(one.id);$('#delete-item').click();
  assert($('#delete-dialog').open&&getComputedStyle($('#delete-dialog')).userSelect==='none','Single deletion uses the same local selection policy');
  $('#delete-dialog .dialog-heading [data-close]').click();assert((await callApi('get_library')).total===2,'Closing single deletion retains both films');$('#delete-item').click();$('#delete-dialog .dialog-actions [data-close]').click();assert((await callApi('get_library')).total===2,'Canceling single deletion retains both films');
  $('#delete-item').click();$('#confirm-delete').click();await until(()=>!deleting,'single delete');
  const final=(await callApi('get_library')).items;assert(final.length===1&&final[0].title==='Retained screen item'&&final[0].description===retained.find(i=>i.title==='Retained screen item').description,'Confirmed single deletion preserves the other work and its notes');
  assert(!window.feinlistErrors.length,'Interaction and deletion scenarios have no JavaScript errors');
  return {ok:true,checks,remaining:final.length};
 }catch(error){return {ok:false,checks,error:error.stack||String(error),ui_error:$('#collection-delete-error')?.textContent,js_errors:window.feinlistErrors};}
 finally{await pywebview.api.journey_delete_failure(false);}
})();
