(async()=>{
  const checks=[],screenshots=[],wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  const assert=(value,label)=>{if(!value)throw new Error(label);checks.push(label);};
  const capture=async name=>screenshots.push(await pywebview.api.test_capture(name));
  const originalApi=callApi;
  try{
    routePositions.clear();window.scrollTo({top:0,behavior:"instant"});
    history.replaceState(null,"","#screen");appState.query="";appState.status="all";appState.sort="added";await route();await wait(400);
    const first=document.querySelector(".card-button"),firstId=Number(first.dataset.item);
    if(appState.items.every(item=>item.has_cover)){
      const images=[...document.querySelectorAll("#collection-grid img")].slice(0,12);
      await Promise.all(images.map(image=>image.decode()));
      assert(images.every(image=>image.naturalWidth===120&&new URL(image.src).pathname.startsWith("/local-covers/")),"Local cover URLs decode the real fixture rather than a fallback");
    }
    first.focus({preventScroll:true});
    await loadItems();assert(document.querySelector(`[data-item="${firstId}"]`)===first,"Reload retains card and focused button identity");
    const top=scrollY;await changePreference({status_display:"dot"});
    assert(document.querySelector(`[data-item="${firstId}"]`)===first&&scrollY===top,"Presentation preference retains DOM, focus and scroll");
    await changePreference({status_display:"full"});
    let concurrent=0,maximum=0,reads=0;
    callApi=async function(method,...args){
      if(method!=="get_library")return originalApi(method,...args);
      reads++;concurrent++;maximum=Math.max(maximum,concurrent);
      try{await wait(60);return await originalApi(method,...args);}finally{concurrent--;}
    };
    const pending=[];
    for(const query of ["0","01","001",""]){appState.query=query;pending.push(loadItems());}
    await Promise.all(pending);callApi=originalApi;
    assert(maximum===1&&reads===2&&appState.total>=1000,"Rapid reads run one at a time and discard intermediate requests");
    if(virtualCollection){
      assert(document.querySelectorAll(".media-card").length<150,"Large collection keeps a bounded number of live cards");
      first.focus({preventScroll:true});
      window.scrollTo({top:document.documentElement.scrollHeight,behavior:"instant"});await wait(100);
      assert(document.activeElement===first&&first.isConnected&&document.querySelectorAll(".media-card").length<150,"Offscreen focused card stays mounted without expanding the window");
      first.focus({preventScroll:true});
      for(let i=0;i<100;i++)document.activeElement.dispatchEvent(new KeyboardEvent("keydown",{key:"Tab",bubbles:true,cancelable:true}));
      assert(Number(document.activeElement.dataset.item)===appState.items[100].id,"Tab crosses virtual row boundaries in library order");
      for(let i=0;i<20;i++)document.activeElement.dispatchEvent(new KeyboardEvent("keydown",{key:"Tab",shiftKey:true,bubbles:true,cancelable:true}));
      assert(Number(document.activeElement.dataset.item)===appState.items[80].id,"Shift Tab returns across virtual row boundaries");
    }
    const opener=document.activeElement.closest(".card-button")||document.querySelector(".card-button");opener.focus({preventScroll:true});
    const id=Number(opener.dataset.item),position=scrollY;
    await openDetail(id);await wait(100);await capture("detail");
    const select=document.querySelector("#detail-status");select.value="completed";await saveStatus(select);
    assert(scrollY===position&&document.querySelector(`[data-item="${id}"]`)===opener,"Status update preserves library position and originating button");
    document.querySelector("#detail-dialog").close();await wait(50);
    assert(document.activeElement===opener,"Closing detail restores focus to its original card");
    const returnPosition=scrollY;
    history.replaceState(null,"","#screen/anime");await route();
    history.replaceState(null,"","#screen");await route();await wait(80);
    assert(Math.abs(scrollY-returnPosition)<1,`Returning to a category restores its scroll position (${returnPosition} -> ${scrollY})`);
    assert(document.querySelector("[data-nav=home]").textContent==="Home"&&typeof localizeInterface==="undefined","English interface has no localization walks");
    if(virtualCollection){
      document.querySelector("#search").focus({preventScroll:true});
      for(const [width,height] of [[980,720],[1706,1000],[1360,940]]){
        const before=virtualCollection,anchor=Math.max(0,Math.floor((scrollY-before.top)/before.stride))*before.columns;
        await pywebview.api.test_resize(width,height);await wait(200);
        const after=virtualCollection,newAnchor=Math.max(0,Math.floor((scrollY-after.top)/after.stride))*after.columns;
        assert(Math.abs(anchor-newAnchor)<after.columns,`Resize ${width} preserves the visible row anchor`);
        const cover=document.querySelector(".cover").getBoundingClientRect();
        assert(Math.abs(cover.width/cover.height-2/3)<.01,`Resize ${width} preserves poster proportions`);
        if(width===980)await capture("narrow");
      }
      window.scrollTo({top:document.documentElement.scrollHeight,behavior:"instant"});await wait(150);
      const last=appState.items.at(-1),button=document.querySelector(`[data-item="${last.id}"]`);
      assert(button&&button.getBoundingClientRect().bottom<=innerHeight+1,"Final row is reachable without an oversized empty tail");
      await capture("last-row");
    }
    window.scrollTo({top:0,behavior:"instant"});await wait(200);await capture("collection");
    const hover=document.querySelector(".card-button"),rect=hover.getBoundingClientRect();
    hover.dispatchEvent(new PointerEvent("pointermove",{clientX:rect.left+20,clientY:rect.top+30,bubbles:true}));await new Promise(requestAnimationFrame);
    assert(hover.querySelector(".cover").style.getPropertyValue("--rx")!=="","Pointer tilt remains active");await capture("hover");
    hover.dispatchEvent(new PointerEvent("pointerout",{relatedTarget:document.body,bubbles:true}));await wait(300);
    await openSettings();settingsState.tab="sources";renderSettings();await wait(100);await capture("settings");document.querySelector("#settings-dialog").close();
    appState.status="completed";await loadItems();window.scrollTo({top:0,behavior:"instant"});await wait(80);
    let filtered=document.querySelector(".card-button");filtered.focus({preventScroll:true});
    const filteredId=Number(filtered.dataset.item);await openDetail(filteredId);
    const status=document.querySelector("#detail-status");status.value="paused";await saveStatus(status);
    document.querySelector("#detail-dialog").close();await wait(50);
    assert(document.activeElement.matches(".card-button")&&Number(document.activeElement.dataset.item)!==filteredId,"A record leaving the status filter returns focus to the next card");
    const deletedId=Number(document.activeElement.dataset.item);await openDetail(deletedId);confirmDelete();await deleteItem();await wait(50);
    assert(document.activeElement.matches(".card-button")&&Number(document.activeElement.dataset.item)!==deletedId,"Deletion returns focus to a remaining card");
    appState.status="all";await loadItems();
    history.replaceState(null,"","#home");await route();await wait(450);await capture("home");
    await Promise.all([...document.images].filter(image=>image.getBoundingClientRect().height&&image.closest("#content")).map(image=>image.decode()));
    assert(window.feinlistErrors.length===0,"No unhandled JavaScript errors during large-library regressions");
    return {ok:true,checks,screenshots};
  }catch(error){return {ok:false,checks,screenshots,error:String(error),stack:error.stack,js_errors:window.feinlistErrors};}
  finally{callApi=originalApi;}
})()
