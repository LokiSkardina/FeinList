(async()=>{
  const checks=[],$=s=>document.querySelector(s),wait=(ms=30)=>new Promise(resolve=>setTimeout(resolve,ms));
  const assert=(value,label)=>{if(!value)throw new Error(label);checks.push(label);};
  async function until(test,label){const end=Date.now()+15000;while(Date.now()<end){if(test())return;await wait();}throw new Error('Timed out: '+label);}
  const originalApi=callApi,before=(await callApi('get_library')).items;
  let created=[],calls=[],metadata=false;
  callApi=async(method,...args)=>{calls.push(method);return originalApi(method,...args);};
  const button=id=>$(`[data-item="${id}"]`);
  function click(id,keys={}){button(id).dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,...keys}));}
  function pointer(type,target,x,y,keys={}){target.dispatchEvent(new PointerEvent(type,{bubbles:true,cancelable:true,pointerId:71,pointerType:'mouse',isPrimary:true,button:0,buttons:type==='pointerup'?0:1,clientX:x,clientY:y,...keys}));}
  function key(value,props={}){document.activeElement.dispatchEvent(new KeyboardEvent('keydown',{key:value,bubbles:true,cancelable:true,...props}));}
  async function go(hash,query=''){
    history.replaceState(null,'','#'+hash);await route();appState.query=query;appState.status='all';appState.sort='title';await loadItems();
    if($('#search'))$('#search').value=query;window.scrollTo({top:0,behavior:'instant'});await wait(90);
  }
  function startDrag(id){
    const transfer=new DataTransfer();button(id).dispatchEvent(new DragEvent('dragstart',{bubbles:true,cancelable:true,dataTransfer:transfer}));return transfer;
  }
  async function drop(transfer,hash){
    const tab=$(`.category-tabs a[href="#${hash}"]`);
    const over=new DragEvent('dragover',{bubbles:true,cancelable:true,dataTransfer:transfer});tab.dispatchEvent(over);
    assert(over.defaultPrevented&&tab.classList.contains('collection-drop-target'),'An allowed category drop receives visible feedback');
    tab.dispatchEvent(new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:transfer}));
    await until(()=>!collectionState.busy,'Category drop');
  }
  try{
    for(const dialog of document.querySelectorAll('dialog[open]'))dialog.close();await wait();
    const fixture=await pywebview.api.test_ux_selection_fixture();created=[...fixture.games,...fixture.screen,...fixture.conflict].map(item=>item.id);
    const games=fixture.games.map(item=>item.id),screen=fixture.screen.map(item=>item.id);
    await go('games','UX game');
    click(games[0],{ctrlKey:true});click(games[1],{ctrlKey:true});
    pointer('pointerdown',document.documentElement,document.documentElement.clientWidth,200);
    document.documentElement.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,detail:1,clientX:document.documentElement.clientWidth,clientY:200}));
    assert(!collectionGesture.pointer&&collectionState.selected.size===2,'The native page scrollbar is excluded from selection gestures');
    content.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,detail:1}));
    assert(!collectionState.selected.size&&!$('#detail-dialog').open,'Clicking free space clears selected cards without opening details');
    const grid=collectionGrid(),g=collectionGeometry(grid),start={x:g.left+3*g.width+2.5*g.gap-scrollX,y:g.top-scrollY+3},end={x:g.left+1-scrollX,y:g.top+Math.min(g.height,180)-scrollY};
    pointer('pointerdown',grid,start.x,start.y);pointer('pointermove',grid,end.x,end.y);await wait(65);
    assert(collectionState.selected.size===3&&games.slice(0,3).every(id=>collectionState.selected.has(id)),'A rectangle from empty space selects intersecting cards');
    assert($('.collection-marquee')&&!$('#detail-dialog').open,'Rectangle feedback does not open a card');
    await pywebview.api.test_capture('ux-selection');
    pointer('pointerup',grid,end.x,end.y);click(games[2],{detail:1});
    assert(collectionState.selected.size===3&&!$('#detail-dialog').open&&!$('.collection-marquee'),'The release click is suppressed without losing the rectangle selection');
    key('Escape');click(games[5],{ctrlKey:true});
    pointer('pointerdown',grid,start.x,start.y,{ctrlKey:true});pointer('pointermove',grid,end.x,end.y,{ctrlKey:true});await wait(50);pointer('pointerup',grid,end.x,end.y,{ctrlKey:true});
    assert(collectionState.selected.has(games[5])&&collectionState.selected.has(games[0]),'Ctrl rectangle selection retains the previous selection');
    const retained=[...collectionState.selected].sort(),retainedAnchor=collectionState.anchor,cancelX=g.left+g.width+g.gap/2-scrollX;
    pointer('pointerdown',grid,cancelX,start.y);pointer('pointermove',grid,cancelX+g.width*.6,end.y);await wait(40);key('Escape');
    assert(!$('.collection-marquee')&&JSON.stringify([...collectionState.selected].sort())===JSON.stringify(retained)&&collectionState.anchor===retainedAnchor,'Escape cancels a rectangle and restores selection and the Shift range anchor');
    clearCollectionSelection();button(games[0]).focus();key(' ',{ctrlKey:true});button(games[2]).focus();key(' ',{shiftKey:true});
    assert(collectionState.selected.size===3,'Ctrl Space and Shift Space still select a range');
    const context=new MouseEvent('contextmenu',{bubbles:true,cancelable:true,clientX:400,clientY:400});button(games[1]).dispatchEvent(context);
    assert(context.defaultPrevented&&collectionState.menu.snapshot.items.length===3,'The context menu still targets a rectangle or keyboard selection');
    closeCollectionMenu();clearCollectionSelection();click(games[0]);await until(()=>$('#detail-dialog').open,'Ordinary click after gestures');
    assert($('#detail-title').textContent===fixture.games[0].title,'An ordinary click still opens a card after selection gestures');$('#detail-dialog').close();await wait();
    pointer('pointerdown',grid,start.x,start.y);pointer('pointermove',grid,end.x,end.y);await wait();await go('screen','UX screen');
    assert(!collectionState.selected.size&&!$('.collection-marquee')&&!collectionGesture.pointer,'Navigation cancels a pending rectangle and its old selection');
    assert(button(screen[0]).draggable,'Screen cards support dragging onto existing category tabs');
    click(screen[0],{ctrlKey:true});click(screen[1],{ctrlKey:true});
    const transfer=startDrag(screen[0]);assert(collectionGesture.drag?.snapshot.items.length===2,'Dragging a selected Screen card preserves its selected group');
    const tab=$('.category-tabs a[href="#'+categoryRoutes.cartoon+'"]');tab.dispatchEvent(new DragEvent('dragover',{bubbles:true,cancelable:true,dataTransfer:transfer}));
    await pywebview.api.test_capture('ux-drop');const callsBefore=calls.length;
    await drop(transfer,categoryRoutes.cartoon);
    const moved=await Promise.all(screen.slice(0,2).map(id=>callApi('get_item',id)));
    assert(moved.every(item=>item.category==='cartoon'&&item.status==='completed'&&item.description==='User notes'),'Drop changes only the category and preserves the selected works’ data');
    assert(calls.slice(callsBefore).filter(name=>name==='change_collection').length===1&&appState.route==='screen','The group drop uses one atomic operation without navigating to another page');
    const noDragCalls=calls.length,external=new DataTransfer();external.setData('application/x-feinlist-screen','external');
    const externalDrop=new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:external});tab.dispatchEvent(externalDrop);await wait();
    assert(externalDrop.defaultPrevented&&calls.length===noDragCalls,'External drag payloads cannot change library records or navigate the app');
    const canceled=startDrag(screen[2]);key('Escape');
    tab.dispatchEvent(new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:canceled}));await wait();
    assert(!collectionGesture.drag&&calls.length===noDragCalls,'Escape cancels a card drag before it can write');
    const stale=startDrag(screen[2]);await callApi('set_status',screen[2],'paused');await drop(stale,categoryRoutes.cartoon);
    const unchanged=await callApi('get_item',screen[2]);
    assert(unchanged.category==='movie'&&unchanged.status==='paused','A record changed during drag is rejected and its newer status is kept');
    await go('screen','UX conflicting title');const conflict=startDrag(fixture.conflict[0].id);await drop(conflict,categoryRoutes.series);
    assert((await callApi('get_item',fixture.conflict[0].id)).category==='movie','A drop that would create a duplicate leaves the source category unchanged');
    await go('games','UX game');assert(!button(games[0]).draggable,'Game cards cannot be moved into Screen by dragging');
    click(games[0],{ctrlKey:true});click(games[1],{ctrlKey:true});
    button(games[0]).dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,clientX:300,clientY:300}));
    $('[data-collection-action="enrich"]').click();await until(()=>matchingDialog.open&&!matchingState.busy,'Selected works check');$('#matching-create').click();await until(()=>matchingState.batch&&!matchingState.busy,'Continue with selected works');
    assert(matchingState.batch.total===2&&!$('#matching-create'),'Selected cards stay selected when continuing to the source check');matchingDialog.close();await wait();

    const works=await pywebview.api.test_ux_metadata_fixture();metadata=true;created.push(...works.map(item=>item.id));
    const untouched=JSON.stringify(await Promise.all(works.map(item=>callApi('get_item',item.id))));
    await openEnrichment(works.map(item=>item.id));$('#matching-create').click();await until(()=>matchingState.batch&&!matchingState.busy,'Check ten selected works');
    assert(matchingState.batch.total===10&&await pywebview.api.test_catalog_call_count()===0,'Ten selected animation works are checked without making requests');
    assert($('.matching-progress').textContent.includes('10')&&!$('#matching-confirm-run'),'One Fill action clearly states the number of works and needs no second confirmation');
    $('#matching-start').click();await until(()=>!matchingState.busy&&!matchingState.running,'Ten OMDb queries');
    assert(matchingState.batch.counts.review===10&&!matchingState.batch.counts.unavailable&&!matchingState.batch.counts.not_configured,'Too many matches is Needs review, never a missing-key or availability error');
    assert(matchingState.batch.rows.every(row=>row.candidates.length===1),'Successful original-title results survive broad translated-title searches');
    assert(JSON.stringify(await Promise.all(works.map(item=>callApi('get_item',item.id))))===untouched,'Broad searches do not automatically save uncertain matches');
    assert(!$('#matching-stop')||$('#matching-stop').disabled,'Stop is disabled when no operation is running');
    await pywebview.api.test_capture('ux-metadata');
    const rows=matchingDialog.querySelectorAll('tbody tr');assert(![...rows].some(row=>row.textContent.includes('key missing')),'Results do not blame the API key for a broad query');
    $('[data-match-preview="0"]').click();await until(()=>matchingState.preview&&!matchingState.busy,'Review known original title');
    assert(matchingState.preview.candidate.title==='Toy Story'&&!$('[data-match-field="title"]').checked,'Review shows the known original title and leaves the saved title unchanged');
    $('[data-match-field="description"]').checked=true;$('#matching-apply').click();await until(()=>!matchingState.preview&&!matchingState.busy,'Confirmed OMDb application');
    const saved=await callApi('get_item',works[0].id);assert(saved.title===works[0].title&&saved.description&&saved.source_provider==='omdb','Reviewed OMDb data persists in the card without renaming it');
    matchingDialog.close();await wait();renderDetail(saved);assert($('.detail-description').textContent===saved.description,'Reopening the enriched card shows its saved description');$('#detail-dialog').close();
    assert(window.feinlistErrors.length===0,'Functional UX scenarios produce no unhandled JavaScript errors');
    return {ok:true,checks};
  }catch(error){return {ok:false,checks,error:String(error),ui_error:$('#matching-error')?.textContent,js_errors:window.feinlistErrors};}
  finally{
    callApi=originalApi;cancelCollectionGesture(false);endCollectionDrag();
    for(const dialog of document.querySelectorAll('dialog[open]'))dialog.close();await wait(60);
    for(const id of created)await callApi('delete_item',id,true);
    if(metadata)await pywebview.api.test_ux_metadata_fixture(true);
    await loadItems();
    const after=(await callApi('get_library')).items;
    if(JSON.stringify(after)!==JSON.stringify(before))throw new Error('UX fixtures changed an existing isolated record');
  }
})();
