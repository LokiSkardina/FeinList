(async()=>{
  const checks=[],$=s=>document.querySelector(s),wait=(ms=30)=>new Promise(resolve=>setTimeout(resolve,ms));
  const assert=(condition,label)=>{if(!condition)throw new Error(label);checks.push(label);};
  async function until(test,label){const end=Date.now()+9000;while(Date.now()<end){if(test())return;await wait();}throw new Error(`Timed out: ${label}`);}
  try {
    const before=(await callApi("get_library")).items;
    const calls=await pywebview.api.test_catalog_call_count();
    await openSettings();settingsState.tab="transfer";renderSettings();
    assert($("[data-import-library=csv]"),"Kinopoisk CSV is available as a file-specific import adapter");
    await pywebview.api.test_csv_fixture("ui-kinopoisk.csv");await pywebview.api.test_transfer_select("ui-kinopoisk.csv");
    await prepareImport("csv");
    assert(transferState.preview.info.encoding==="UTF-16 LE"&&transferState.preview.info.delimiter==="TAB"&&transferState.preview.info.columns===27,"CSV preview detects the observed UTF-16 LE, TAB and 27-column format");
    assert(transferState.preview.total===4&&transferState.preview.counts.selected===3&&transferState.preview.counts.review===1,"Unknown work type is left for review without guessing a category");
    assert(transferState.preview.rows[0].release_year===2020&&transferState.preview.rows[1].category==="anime","Year ranges use the start year and anime genre takes priority over cartoon type");
    assert($("#import-status-all").value===""&&transferState.preview.rows.every(row=>row.status===null),"CSV common status defaults to No status despite ratings in the file");
    const unknown=$('[data-import-category="3"]');unknown.value="series";unknown.dispatchEvent(new Event("change",{bubbles:true}));
    await until(()=>!transferState.busy&&transferState.preview.counts.selected===4,"unknown category reviewed");
    $("#import-status-all").value="paused";$("#import-status-all").dispatchEvent(new Event("change",{bubbles:true}));
    await until(()=>!transferState.busy&&transferState.preview.rows.every(row=>row.status==="paused"),"common status");
    const first=$('[data-import-status="0"]');first.value="";first.dispatchEvent(new Event("change",{bubbles:true}));
    await until(()=>!transferState.busy&&transferState.preview.rows[0].status===null,"individual status");
    assert(transferState.preview.rows[1].status==="paused"&&$("#import-status-all").value==="mixed","Individual row status overrides the chosen common status");
    assert((await callApi("get_library")).total===before.length,"CSV review and edits do not write to SQLite");
    await confirmImport();
    const imported=(await callApi("get_library")).items.filter(row=>row.source_provider==="kinopoisk_csv");
    assert(imported.length===4&&imported.every(row=>!row.has_cover&&row.source_id.startsWith("file:")&&row.source_url===null),"CSV commits reviewed rows with placeholders and file-scoped row IDs");
    assert(imported.find(row=>row.title==="CSV synthetic unknown").category==="series"&&imported.find(row=>row.title==="CSV synthetic film").status===null,"Reviewed category and individual status survive the import");
    $("#transfer-dialog").close();await wait(50);
    await pywebview.api.test_transfer_select("ui-kinopoisk.csv");await prepareImport("csv");
    assert(transferState.preview.counts.duplicates===4&&transferState.preview.counts.selected===0,"Repeating the same CSV blocks all prior row identities");
    $("#transfer-dialog").close();await wait(50);$("#settings-dialog").close();await wait(50);
    for(const item of before)assert(JSON.stringify(await callApi("get_item",item.id))===JSON.stringify(item),`CSV preserves existing isolated record ${item.id}`);
    assert(await pywebview.api.test_catalog_call_count()===calls,"CSV review and import make no external catalog or poster requests");
    await loadItems();
    assert(window.feinlistErrors.length===0,"CSV UI has no unhandled JavaScript errors");
    return {ok:true,checks,restart_expected:(await callApi("get_library")).items};
  }catch(error){return {ok:false,checks,error:String(error),ui_error:$("#import-error")?.textContent};}
})();
