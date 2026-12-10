(async () => {
  const checks=[], imported=[];
  const $=selector=>document.querySelector(selector);
  const wait=(ms=30)=>new Promise(resolve=>setTimeout(resolve,ms));
  const assert=(ok,label)=>{if(!ok)throw new Error(label);checks.push(label);};
  async function until(predicate,label){const end=Date.now()+18000;while(Date.now()<end){if(predicate())return;await wait();}throw new Error(`Timed out: ${label}`);}
  try {
    const state=await callApi("catalog_status","movie","omdb");
    assert(state.configured,"Local OMDb key is configured without exposing it to JavaScript");
    assert((await callApi("get_library")).total===0,"Live verification begins with a new empty isolated library");
    for (const [category,query,id] of [["movie","Guardians of the Galaxy Vol. 2","tt3896198"],["series","Severance","tt11280740"],["cartoon","Toy Story","tt0114709"],["anime","Spirited Away","tt0245429"]]) {
      openAdd();
      showAddForm(category);
      $("#catalog-provider").value="omdb";
      $("#catalog-provider").dispatchEvent(new Event("change"));
      await until(()=>$("#catalog-results").dataset.state!=="loading","source availability");
      $("#add-name").value=query;
      const result=await callApi("search_catalog",category,query,"omdb");
      const match=result.items.find(item=>item.source_id===id);
      assert(Boolean(match),`Official title search: ${category}`);
      catalogState.items=result.items;renderCatalogResults();
      await selectCatalog(match.token);
      assert(catalogState.selected?.source_id===id&&!$("#catalog-preview").hidden,`IMDb detail and existing preview: ${category}`);
      const detail=catalogState.selected;
      assert(detail.title&&detail.release_year&&detail.genres.length&&detail.description&&detail.source_url===`https://www.imdb.com/title/${id}/`,`Official metadata fields: ${category}`);
      $("#add-status").value="paused";
      await saveCatalog();
      assert(!$("#add-success").hidden,`Import confirmation: ${category}`);
      const saved=(await callApi("get_library")).items.find(item=>item.source_id===id);
      assert(saved?.category===category&&saved.status==="paused"&&saved.has_cover&&saved.cover_mode==="auto"&&saved.cover_path.startsWith(".cache/test-runs/")&&saved.cover_url.startsWith("/local-covers/"),`Local SQLite and decoded local poster: ${category}`);
      imported.push({id:saved.id,category,source_id:id,title:saved.title});
      $("#add-dialog").close();
      await wait(50);
    }
    const exact=await callApi("search_catalog","movie","tt3896198","omdb");
    assert(exact.items.length===1&&exact.items[0].source_id==="tt3896198","Direct IMDb ID lookup uses official details endpoint");
    const duplicate=await pywebview.api.import_catalog(exact.items[0].token);
    assert(!duplicate.ok&&duplicate.error.code==="already_exists","Live repeated IMDb ID is blocked without writing a duplicate");
    assert((await callApi("get_library")).total===4,"Only four intended records exist in the isolated live library");
    return {ok:true,checks,imported};
  } catch(error) { return {ok:false,checks,error:String(error),imported}; }
})();
