(async () => {
  const checks=[];
  const $=(selector)=>document.querySelector(selector);
  const wait=(ms=25)=>new Promise(resolve=>setTimeout(resolve,ms));
  const assert=(ok,message)=>{if(!ok)throw new Error(message);checks.push(message);};
  async function until(predicate,label){const end=Date.now()+10000;while(Date.now()<end){if(predicate())return;await wait();}throw new Error(`Timed out: ${label}`);}
  async function settled(){await until(()=>appState.loaded&&!appState.pending&&!appState.error,"library");}
  async function go(hash){location.hash=hash;await wait();await settled();}
  function input(value){$("#add-name").value=value;$("#add-name").dispatchEvent(new Event("input",{bubbles:true}));}
  async function openAdd(route){await go(route);$("#open-add").click();await until(()=>$("#catalog-results").dataset.state!=="loading","catalog state");}
  async function find(query){input(query);await until(()=>$("#catalog-results").dataset.state==="results"&&$("[data-catalog-token]"),"search results");}
  async function select(){ $("[data-catalog-token]").click();await until(()=>!saving&&catalogState.selected,"catalog detail");}
  async function submit(){ $("#add-form").requestSubmit();await until(()=>!saving&&!$("#add-success").hidden,"import saved");await settled(); }
  try {
    const before=(await callApi("get_library")).items;
    await pywebview.api.test_catalogs(false);
    await openAdd("screen/anime");
    assert(catalogState.configuration.provider==='tvmaze'&&catalogState.configuration.configured&&$("#catalog-results").textContent.includes("TVmaze"),"Anime has the built-in TVmaze television catalog without keys");
    $("#manual-add").click();
    assert(catalogState.manual&&!$("#add-name").disabled,"Manual adding remains available with disabled catalogs");
    $("#add-dialog").close();
    await openAdd("games");
    assert($("#catalog-results").textContent.includes("not configured"),"Missing RAWG key has a clear local configuration message");
    $("#add-dialog").close();

    await pywebview.api.test_catalogs(true);
    await openAdd("screen/films");
    const realSearch=pywebview.api.search_catalog;
    let requests=0;
    pywebview.api.search_catalog=async(...args)=>{requests++;return realSearch(...args);};
    input("К");await wait(65);input("Ка");await wait(65);input("Каталог");
    await until(()=>$("[data-catalog-token]"),"debounced search");
    assert(requests===1,"Typing is debounced into one catalog request");
    input("");await wait(450);
    assert(requests===1,"Empty input never requests an API");

    let oldStarted=false,releaseOld;
    pywebview.api.search_catalog=async(category,query)=>{
      const result=await realSearch(category,query);
      if(query==="Старый"){oldStarted=true;await new Promise(resolve=>{releaseOld=resolve;});}
      return {...result,data:{...result.data,items:result.data.items.map(item=>({...item,title:query}))}};
    };
    input("Старый");await until(()=>oldStarted,"old request started");
    input("Новый");await until(()=>$("[data-catalog-token] strong")?.textContent==="Новый","new result");
    releaseOld();await wait(100);
    assert($("[data-catalog-token] strong").textContent==="Новый","An older response cannot replace a newer query");
    pywebview.api.search_catalog=realSearch;
    await find("Два названия");
    assert(document.querySelectorAll("[data-catalog-token]").length===2&&$("#catalog-results").textContent.includes("1984")&&$("#catalog-results").textContent.includes("2024"),"Same-title results display disambiguating release years");
    await find("Каталожный фильм");await select();
    assert($("#catalog-preview").textContent.includes("Новая строка")&&!$("#catalog-preview script")&&!$("#catalog-preview").textContent.includes("steal"),"Preview renders catalog descriptions as safe plain text");
    $("#catalog-back").click();
    assert(!catalogState.selected&&!$("#catalog-results").hidden,"Back returns to the result list without closing Add");
    await select();$("#add-status").value="completed";await submit();
    assert($("#add-dialog").open&&$("#add-success-copy").textContent==="Каталожный фильм","Import shows confirmation and Add another inside the same dialog");
    const movie=(await callApi("get_library")).items.find(item=>item.source_provider==="tmdb"&&item.source_id==="movie:101");
    assert(movie?.status==="completed"&&movie.has_cover&&movie.genres[0]==="Драма"&&movie.cover_mode==="auto","Movie import persists status, genres, plain description and a local catalog cover");
    $("#add-another").click();await find("Каталожный фильм");await select();$("#add-form").requestSubmit();
    await until(()=>!saving&&!$("#catalog-duplicates").hidden,"external duplicate");
    assert($("#catalog-duplicates").textContent.includes("already in your library")&&!$("[data-link-catalog]"),"A repeated external ID is blocked and offers the existing record");
    $("#add-dialog").close();

    const manual=await callApi("add_item",{title:"Catalog Game",category:"game",status:"paused",description:"Мой текст",cover_path:"web/assets/elden.svg",cover_mode:"user"});
    await openAdd("games");await find("Catalog Game");await select();$("#add-status").value="completed";$("#add-form").requestSubmit();
    await until(()=>!saving&&$("[data-link-catalog]"),"manual match");
    assert((await callApi("get_item",manual.id)).source_provider===null,"A probable manual match is never merged automatically");
    $("[data-link-catalog]").click();await until(()=>!saving&&!$("#add-success").hidden,"link confirmation");
    const linked=await callApi("get_item",manual.id);
    assert(linked.id===manual.id&&linked.status==="paused"&&linked.description==="Мой текст"&&linked.cover_path===manual.cover_path&&linked.cover_mode==="user"&&linked.source_provider==="rawg","Explicit linking preserves ID, user status, description and manual cover");
    $("#add-dialog").close();await go("games");await loadItems();
    assert($(".card-source[data-source-provider=rawg]"),"RAWG records show an active attribution link in collection pages");

    await openAdd("screen/series");await find("Каталожный сериал");await select();await submit();$("#add-dialog").close();
    await openAdd("screen/animation");await find("Анимация");
    assert($("#catalog-results").textContent.includes("Мультфильм")&&$("#catalog-results").textContent.includes("Мультсериал"),"Cartoon search includes animation movies and TV shows");
    await select();await submit();$("#add-another").click();await find("Анимация");
    document.querySelectorAll("[data-catalog-token]")[1].click();await until(()=>!saving&&catalogState.selected,"cartoon TV detail");await submit();$("#add-dialog").close();

    await openAdd("screen/anime");await find("Аниме");
    assert(document.querySelectorAll("[data-catalog-token]").length===2&&$("#catalog-results").textContent.includes("TMDB"),"Anime search offers both TMDB movie and TV results");
    await select();await submit();$("#add-dialog").close();
    const anime=(await callApi("get_library")).items.find(item=>item.category==="anime"&&item.source_id==="movie:404");
    assert(anime?.source_provider==="tmdb"&&anime.original_title==="テスト"&&anime.genres[0]==="Анимация","Anime imports through TMDB, preserving its category and Unicode metadata");

    await openDetail(movie.id);
    assert($(".detail-source [data-source-provider=tmdb]")&&!$(".detail-source [data-credits]"),"Detail shows its source; catalog-wide credits live in Settings");
    settingsState.tab="about";await openSettings();$(".settings-credits>summary").click();
    assert($(".settings-credits").open&&$(".settings-credits").textContent.includes("not endorsed or certified by TMDB")&&$(".settings-credits img").getAttribute("src")==="credits/tmdb.svg","Credits include the official TMDB logo and required notice");
    $("#settings-dialog").close();$("#detail-dialog").close();

    for(const original of before){
      const now=await callApi("get_item",original.id);
      assert(JSON.stringify(now)===JSON.stringify(original),`Existing isolated record ${original.id} is untouched by catalog operations`);
    }
    await go("home");await loadItems();await Promise.all([...document.images].map(image=>image.decode()));
    assert(window.feinlistErrors.length===0,"Catalog flows have no unhandled JavaScript errors");
    const snapshot=await callApi("get_library");
    assert(snapshot.total===before.length+6,"Counters include six catalog imports or explicitly linked records");
    return {ok:true,checks,restart_expected:snapshot.items};
  }catch(error){return {ok:false,checks,error:String(error)};}
})();
