(async()=>{
  const checks=[],$=s=>document.querySelector(s),wait=(ms=25)=>new Promise(r=>setTimeout(r,ms)),assert=(v,s)=>{if(!v)throw Error(s);checks.push(s);};const until=async(fn,label)=>{for(let i=0;i<400;i++){if(fn())return;await wait();}throw Error('Timed out: '+label);};
  try{
    const before=(await callApi('get_library')).total;$('#open-add').click();$('[data-add-category=movie]').click();
    assert($('#manual-add').textContent==='Manual entry'&&$('#save-item').textContent==='Add manually','Mode switch and save action have different, accurate labels');$('#manual-add').click();
    assert(catalogState.manual&&$('#manual-add').textContent==='Return to search'&&(await callApi('get_library')).total===before,'Manual entry changes mode without claiming to save a work');$('#add-name').value='Manual mode probe';$('#add-name').dispatchEvent(new Event('input',{bubbles:true}));$('#save-item').click();$('#save-item').click();await until(()=>!saving&&!$('#add-dialog').open,'double save');
    assert((await callApi('get_library')).items.filter(i=>i.title==='Manual mode probe').length===1,'A double save produces one record');
    history.replaceState(null,'','#games');await route();appState.query='Archive game';appState.sort='title';await loadItems();await wait(100);
    const nodes=[...document.querySelectorAll('.card-button')],ids=nodes.slice(0,6).map(n=>Number(n.dataset.item));assert(ids.length===6,'Imported collection is available for normal library management');
    nodes[0].dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,ctrlKey:true}));nodes[5].dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,shiftKey:true}));assert(collectionState.selected.size===6&&!$('#detail-dialog').open,'Ctrl/Shift selects a range without opening details');
    nodes[0].dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,clientX:200,clientY:400}));$('[data-collection-action=status]').click();$('[data-collection-action="set-status"][data-value=paused]').click();await until(()=>!collectionState.busy,'bulk status');
    const all=(await callApi('get_library')).items;assert(ids.every(id=>all.find(i=>i.id===id).status==='paused'),'One bulk action saves status for all six selected works');assert(all.filter(i=>i.title.startsWith('Archive game')&&i.status==='paused').length===6,'Bulk status preserves unselected imported works');
    const first=$(`[data-item="${ids[0]}"]`);first.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,ctrlKey:true}));document.body.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));assert(!collectionState.selected.size,'Escape clears the remaining selection');
    assert(!window.feinlistErrors.length,'Manual entry and bulk management have no JavaScript errors');return {ok:true,checks};
  }catch(e){return {ok:false,checks,error:e.stack||String(e)};}
})();
