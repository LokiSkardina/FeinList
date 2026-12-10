(async () => {
  const checks=[];
  const $=selector=>document.querySelector(selector);
  const wait=(ms=25)=>new Promise(resolve=>setTimeout(resolve,ms));
  const assert=(ok,label)=>{if(!ok)throw new Error(label);checks.push(label);};
  async function until(predicate,label){const end=Date.now()+9000;while(Date.now()<end){if(predicate())return;await wait();}throw new Error(`Timed out: ${label}`);}
  async function open(category){
    location.hash="home";await wait(50);await until(()=>!appState.pending&&appState.route==="home","home");
    openAdd();showAddForm(category);
    await until(()=>$("#catalog-results").dataset.state!=="loading","catalog state");
  }
  async function source(value){$("#catalog-provider").value=value;$("#catalog-provider").dispatchEvent(new Event("change"));await until(()=>$("#catalog-results").dataset.state!=="loading","source state");}
  function input(value){$("#add-name").value=value;$("#add-name").dispatchEvent(new Event("input",{bubbles:true}));}
  async function find(){input("OMDb test");await until(()=>catalogState.items[0]?.source_provider==="omdb"&&$("[data-catalog-token]"),"OMDb results");}
  async function select(){ $("[data-catalog-token]").click();await until(()=>!saving&&catalogState.selected,"OMDb preview"); }
  try {
    const before=(await callApi("get_library")).items;
    await pywebview.api.test_catalogs(false);
    await open("movie");await source("omdb");
    assert($("#catalog-results").dataset.state==="unavailable"&&$("#catalog-results").textContent.includes("OMDb is not configured"),"Missing OMDb key has a clear message in the existing form");
    $("#manual-add").click();
    assert(catalogState.manual&&!$("#add-name").disabled,"Manual entry remains available without an OMDb key");
    $("#add-dialog").close();
    await pywebview.api.test_catalogs(true);
    await open("game");
    assert($("#catalog-provider-field").hidden&&catalogState.configuration.provider==="rawg","Games keep RAWG and hide the screen source selector");
    $("#add-dialog").close();
    await open("movie");
    assert(catalogState.configuration.provider==="tmdb"&&!$("#catalog-provider-field").hidden,"TMDB remains the automatic source when both keys exist");
    const realSearch=pywebview.api.search_catalog;
    let oldStarted=false,releaseOld;
    pywebview.api.search_catalog=async(...args)=>{
      const result=await realSearch(...args);
      if(args[2]==="auto"){oldStarted=true;await new Promise(resolve=>{releaseOld=resolve;});}
      return result;
    };
    input("Source race");await until(()=>oldStarted,"old source search");
    await source("omdb");await until(()=>catalogState.items[0]?.source_provider==="omdb","new source results");
    releaseOld();await wait(100);
    assert(catalogState.items.every(item=>item.source_provider==="omdb"),"A delayed TMDB response cannot replace OMDb after switching sources");
    pywebview.api.search_catalog=realSearch;
    await select();
    assert($("#catalog-preview").textContent.includes("Синтетическое описание OMDb")&&catalogState.selected.genres.includes("Adventure"),"OMDb details use the existing preview and metadata model");
    assert($("#catalog-preview [data-source-provider=omdb]").getAttribute("href")==="https://www.imdb.com/title/tt9000001/","OMDb preview links to the canonical IMDb title without a key");
    await source("tmdb");
    assert(!catalogState.selected&&$("#catalog-preview").hidden&&!$("#add-name").readOnly,"Changing source clears the selected item and unlocks its title");
    await source("omdb");await find();await select();
    $("#catalog-back").click();
    assert(!catalogState.selected&&!$("#catalog-results").hidden,"OMDb Back preserves the result list");
    await select();$("#add-status").value="completed";await saveCatalog();
    assert(!$("#add-success").hidden,"OMDb import uses the existing confirmation");
    $("#add-dialog").close();
    await open("series");await source("omdb");await find();await select();await saveCatalog();
    assert(!$("#add-success").hidden,"OMDb series import succeeds through the same form");
    $("#add-dialog").close();
    for(const category of ["cartoon","anime"]){
      await open(category);await source("omdb");await find();
      assert(catalogState.items.length===2&&catalogState.items.every(item=>item.category===category),`OMDb movie and series results preserve the selected ${category} category`);
      await select();await saveCatalog();
      assert(!$("#catalog-duplicates").hidden&&$("#catalog-duplicates").textContent.includes("already in your library"),`Repeated IMDb ID is blocked across the ${category} category`);
      $("#add-dialog").close();
    }
    const snapshot=await callApi("get_library");
    const imported=snapshot.items.filter(item=>item.source_provider==="omdb");
    assert(imported.length===2&&imported.every(item=>item.has_cover&&item.cover_url.startsWith("/local-covers/")&&item.genres.length===2),"Both OMDb imports persist local posters and metadata");
    for(const original of before){
      assert(JSON.stringify(await callApi("get_item",original.id))===JSON.stringify(original),`OMDb leaves existing isolated record ${original.id} unchanged`);
    }
    await openDetail(imported[0].id);
    assert($(".detail-source [data-source-provider=omdb]"),"Saved OMDb detail retains source attribution");
    settingsState.tab="about";await openSettings();$(".settings-credits>summary").click();
    assert($(".settings-credits").textContent.includes("Brian Fritz")&&$(".settings-credits").textContent.includes("CC BY-NC 4.0"),"Compact credits include OMDb attribution and license");
    $("#settings-dialog").close();$("#detail-dialog").close();
    await route();await loadItems();
    assert(window.feinlistErrors.length===0,"OMDb UI has no unhandled JavaScript errors");
    return {ok:true,checks,restart_expected:snapshot.items};
  }catch(error){return {ok:false,checks,error:String(error)};}
})();
