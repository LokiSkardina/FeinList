(async()=>{
  const checks=[],$=s=>document.querySelector(s),wait=(ms=30)=>new Promise(resolve=>setTimeout(resolve,ms));
  const assert=(value,label)=>{if(!value)throw new Error(label);checks.push(label);};
  const originalApi=callApi;let calls=[];
  async function until(test,label){const end=Date.now()+15000;while(Date.now()<end){if(test())return;await wait();}throw new Error("Timed out: "+label);}
  function key(value,props={}){document.activeElement.dispatchEvent(new KeyboardEvent("keydown",{key:value,bubbles:true,cancelable:true,...props}));}
  try{
    history.replaceState(null,"","#screen");await route();appState.query="";appState.status="all";appState.sort="title";await loadItems();
    window.scrollTo({top:0,behavior:"instant"});await wait(80);
    const total=appState.total,end=Math.min(2505,Math.floor(appState.items.length/2)),target=appState.items[end];
    const initial=appState.items.slice(0,end+1).map(item=>item.id);
    const grid=collectionGrid(),g=collectionGeometry(grid),row=Math.floor(end/g.columns);
    const pointer=(type,x,y)=>content.dispatchEvent(new PointerEvent(type,{bubbles:true,cancelable:true,pointerId:91,pointerType:'mouse',isPrimary:true,button:0,buttons:type==='pointerup'?0:1,clientX:x,clientY:y}));
    pointer('pointerdown',g.left-3,g.top-scrollY-3);
    window.scrollTo({top:g.top+row*g.stride-200,behavior:'instant'});await wait(80);
    const right=g.left+g.columns*(g.width+g.gap),bottom=g.top+row*g.stride+Math.min(180,g.height/2)-scrollY;
    const rectangleStart=performance.now();pointer('pointermove',right,bottom);await wait(60);
    const rectangleMs=performance.now()-rectangleStart,expected=Math.min(appState.items.length,(row+1)*g.columns);
    assert(collectionState.selected.size===expected&&appState.items.slice(0,expected).every(item=>collectionState.selected.has(item.id)),"Rectangle selection includes every crossed row, including unmounted cards");
    if(virtualCollection)assert(document.querySelectorAll('.media-card').length<150,"Rectangle selection of thousands keeps the virtualized DOM bounded");
    pointer('pointerup',right,bottom);clearCollectionSelection();window.scrollTo({top:0,behavior:'instant'});await wait(80);
    $(".card-button").focus({preventScroll:true});key(" ",{ctrlKey:true});
    if(virtualCollection)virtualCollection.focus(end,false);
    else{const node=$(`[data-item="${target.id}"]`);node.scrollIntoView({block:"center"});node.focus({preventScroll:true});}
    await wait(60);key(" ",{shiftKey:true});
    assert(collectionState.selected.size===end+1&&initial.every(id=>collectionState.selected.has(id)),"Shift selection follows full library order across offscreen rows");
    assert([...document.querySelectorAll(".is-selected .card-button")].every(node=>node.getAttribute("aria-pressed")==="true"),"Mounted selected cards expose their state to assistive technology");
    if(virtualCollection)assert(document.querySelectorAll(".media-card").length<150,"A selection of thousands does not expand the virtualized DOM");
    await pywebview.api.test_capture("collection-selection");
    const opener=document.activeElement;
    window.scrollTo({top:0,behavior:"instant"});await wait(100);key("F10",{shiftKey:true});await wait(80);
    assert(!collectionMenu.hidden&&collectionState.menu.snapshot.items.length===end+1,"Keyboard context menu targets the full offscreen selection");
    assert(opener.isConnected,"Virtualization keeps the context-menu opener mounted for focus return");
    const rect=collectionMenu.getBoundingClientRect();
    assert(rect.left>=0&&rect.top>=0&&rect.bottom<=innerHeight&&rect.right<=innerWidth,"Keyboard menu is clamped to the viewport even for an offscreen opener");
    await pywebview.api.test_capture("collection-menu");
    $("[data-collection-action=status]").click();
    assert(!$('[data-collection-action="set-status"][data-value="played"]'),"Large Screen selections do not offer a game-only status");
    callApi=async(method,...args)=>{calls.push(method);return originalApi(method,...args);};
    $('[data-collection-action="set-status"][data-value="paused"]').click();await until(()=>!collectionState.busy,"large bulk write");
    assert(calls.filter(method=>method==="change_collection").length===1&&!calls.includes("get_library")&&!calls.includes("get_item"),"Hundreds or thousands of statuses use one request without per-record reads");
    assert(appState.total===total&&appState.items.slice(0,end+1).every(item=>item.status==="paused"),"Large bulk changes update statuses without losing records or changing order");
    assert(!collectionState.selected.size&&collectionMenu.hidden,"Completed large action clears selection and closes its menu");
    if(virtualCollection)assert(document.querySelectorAll(".media-card").length<150,"The virtualized DOM stays bounded after the write");
    const saved=await originalApi("get_library",{category:"screen",summary:true,sort:"title"});
    const wanted=new Set(initial);
    assert(saved.items.filter(item=>wanted.has(item.id)).every(item=>item.status==="paused"),"SQLite stores every status in the large batch");
    assert(window.feinlistErrors.length===0,"Large selection and bulk update have no unhandled JavaScript errors");
    return {ok:true,checks,selected:end+1,total,rectangle_selected:expected,rectangle_observed_ms:rectangleMs};
  }catch(error){return {ok:false,checks,error:String(error),stack:error.stack,js_errors:window.feinlistErrors};}
  finally{callApi=originalApi;closeCollectionMenu();clearCollectionSelection();}
})();
