(async()=>{
  const checks=[],created=[],$=selector=>document.querySelector(selector);
  const wait=(ms=30)=>new Promise(resolve=>setTimeout(resolve,ms));
  const assert=(value,label)=>{if(!value)throw new Error(label);checks.push(label);};
  const originalApi=callApi,originalPreferences={...preferences};
  const originalHash=location.hash;
  const before=(await originalApi("get_library")).items;
  async function go(hash){history.replaceState(null,"",hash);await route();await wait();}
  async function open(id){await openDetail(id);await wait();}
  async function close(){if(matchingDialog.open)matchingDialog.close();if($("#detail-dialog").open)$("#detail-dialog [data-close]").click();await wait();}
  function deferredCover(){
    let resolve,reject;
    callApi=(method,...args)=>method==="apply_matching_work"
      ?new Promise((yes,no)=>{resolve=item=>yes({item,batch:matchingState.batch});reject=no;})
      :originalApi(method,...args);
    Object.assign(matchingState,{single:true,batch:{id:"fixture"},preview:{purpose:"cover",protected:[],revision:"fixture"},origin:$("#detail-dialog").firstElementChild});
    matchingFrame('<button id="matching-apply">Use this cover</button>');showDialog(matchingDialog);
    const pending=matchingAction(applyMatching);
    return {pending,resolve,reject};
  }
  try{
    const first=await originalApi("add_item",{title:"Movies",category:"movie",description:"Settings",genres:["Animation"],source_provider:"omdb",source_id:"tt9900001",source_url:"https://www.imdb.com/title/tt9900001/"});
    created.push(first.id);
    const second=await originalApi("add_item",{title:"Other audit work",category:"movie"});
    created.push(second.id);
    for(const [hash,en] of [["#screen/series","Series"],["#screen/animation","Animation"],["#screen/films","Movies"]]){
      await go(hash);
      assert($(".collection-top h1").textContent===en,"Category heading is English: "+en);
      assert($("#status-filter option[value=completed]").textContent==="Completed","Status options are English");
      assert(!$("#interface-language")&&document.documentElement.lang==="en","No language switch or localization machinery is needed");
    }
    assert([...document.querySelectorAll(".card-title")].some(node=>node.textContent==="Movies"),"A work title matching an English UI label is never translated");
    await changePreference(originalPreferences);
    await open(first.id);
    assert($("#detail-title").textContent==="Movies"&&$(".detail-description").textContent==="Settings"&&$(".detail-tags").textContent.includes("Animation"),"User title, description and genre survive both language directions");

    let request=deferredCover();
    await close();await open(second.id);
    let activeView=$("#detail-dialog").firstElementChild;
    request.resolve({...first,has_cover:true});
    await request.pending;
    assert(detailItem.id===second.id&&$("#detail-dialog").firstElementChild===activeView,"Delayed cover success never replaces a different open work");
    assert($("#detail-error").textContent==="","Delayed success leaves the other dialog untouched");

    await close();await open(first.id);
    request=deferredCover();
    await close();await open(second.id);
    activeView=$("#detail-dialog").firstElementChild;
    request.reject(new Error("Delayed cover failure"));
    await request.pending;
    assert(detailItem.id===second.id&&$("#detail-dialog").firstElementChild===activeView&&$("#detail-error").textContent==="","Delayed cover failure is not shown on another work");

    await close();await open(first.id);
    request=deferredCover();
    await close();await open(first.id);
    activeView=$("#detail-dialog").firstElementChild;
    request.resolve({...first,title:"Stale detail result",has_cover:true});
    await request.pending;
    assert($("#detail-dialog").firstElementChild===activeView&&$("#detail-title").textContent==="Movies","Closing and reopening the same work invalidates its older cover response");

    request=deferredCover();
    request.reject(new Error("Current cover failure"));
    await request.pending;
    assert($("#matching-error").textContent==="Current cover failure"&&!$("#matching-apply").disabled,"A failure on the current detail remains visible and enables retry");
    await close();callApi=originalApi;
    for(const id of created)await originalApi("delete_item",id,true);
    created.length=0;
    await go(originalHash||"#home");
    assert(JSON.stringify((await originalApi("get_library")).items)===JSON.stringify(before),"Audit regression scenarios preserve every pre-existing test record");
    assert(window.feinlistErrors.length===0,"Audit regressions have no unhandled JavaScript errors");
    return {ok:true,checks,restart_expected:(await originalApi("get_library")).items};
  }catch(error){
    return {ok:false,checks,error:String(error),js_errors:window.feinlistErrors};
  }finally{
    callApi=originalApi;
    if(matchingDialog.open)matchingDialog.close();
    if($("#detail-dialog").open)$("#detail-dialog").close();
    for(const id of created)await originalApi("delete_item",id,true);
    await changePreference(originalPreferences);
  }
})();
