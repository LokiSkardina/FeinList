(async()=>{
  const checks=[],$=s=>document.querySelector(s),wait=(ms=30)=>new Promise(resolve=>setTimeout(resolve,ms));
  const assert=(condition,label)=>{if(!condition)throw new Error(label);checks.push(label);};
  async function until(test,label){const end=Date.now()+12000;while(Date.now()<end){if(test())return;await wait();}throw new Error(`Timed out: ${label}`);}
  async function choose(name,kind){await pywebview.api.test_transfer_select(name);await prepareImport(kind);await until(()=>!transferState.busy,"import preview");}
  try {
    const before=(await callApi("get_library")).items;
    await openSettings();settingsState.tab="transfer";renderSettings();
    await pywebview.api.test_transfer_select("ui-export.json");await exportLibrary("json");
    const json=await pywebview.api.test_transfer_inspect("ui-export.json");
    assert(json.records===before.length&&json.images===0&&!json.contains_keys,"JSON export contains all works without binary images or API keys");
    await pywebview.api.test_transfer_select("ui-export.zip");await exportLibrary("zip");
    const zip=await pywebview.api.test_transfer_inspect("ui-export.zip");
    assert(zip.records===before.length&&zip.images>0&&!zip.contains_keys,"Full ZIP export includes local images and excludes key configuration");
    await choose("ui-export.json","json");
    assert(transferState.preview.counts.selected===0&&$("#import-confirm").disabled,"Existing exported library previews as skipped duplicates without a destructive restore");
    $("#transfer-dialog").close();await wait(50);
    await pywebview.api.test_transfer_fixture("ui-new.json","json");
    await choose("ui-new.json","json");
    assert((await callApi("get_library")).total===before.length&&transferState.preview.counts.selected===1,"Preparing JSON never adds a record before confirmation");
    const fileStatus=transferState.preview.rows[0].status;
    $("#import-status-all").value="dropped";$("#import-status-all").dispatchEvent(new Event("change",{bubbles:true}));
    await until(()=>!transferState.busy&&transferState.preview.rows[0].status==="dropped","common status");
    $("#import-status-all").value="keep";$("#import-status-all").dispatchEvent(new Event("change",{bubbles:true}));
    await until(()=>!transferState.busy&&transferState.preview.common_status==="keep","restore file status");
    assert(transferState.preview.rows[0].status===fileStatus&&$("#import-status-all").value==="keep","Choosing From file restores the original status after a common override");
    assert((await callApi("get_library")).total===before.length,"Restoring file statuses does not write to SQLite");
    $("#import-status-all").value="dropped";$("#import-status-all").dispatchEvent(new Event("change",{bubbles:true}));
    await until(()=>!transferState.busy&&transferState.preview.rows[0].status==="dropped","common status again");
    const category=$("[data-import-category]");category.value="game";category.dispatchEvent(new Event("change",{bubbles:true}));
    await until(()=>!transferState.busy&&transferState.preview.rows[0].category==="game","row category");
    assert($("#import-confirm").textContent.includes(String(transferState.preview.counts.selected))&&(await callApi("get_library")).total===before.length,"Import button shows the selected count before any write");
    await confirmImport();
    const jsonItem=(await callApi("get_library")).items.find(item=>item.title==="Imported JSON work");
    assert(jsonItem?.category==="game"&&jsonItem.status==="dropped","Confirmed JSON import preserves chosen row category and common status");
    $("#transfer-dialog").close();await wait(50);
    await choose("ui-new.json","json");
    assert(transferState.preview.counts.duplicates===1&&transferState.preview.counts.selected===0,"Reimporting the same JSON uses its persistent import identity");
    $("#transfer-dialog").close();await wait(50);
    await pywebview.api.test_transfer_fixture("ui-new.zip","zip");
    await choose("ui-new.zip","zip");await confirmImport();
    const zipItem=(await callApi("get_library")).items.find(item=>item.title==="Imported ZIP work");
    assert(zipItem?.has_cover&&zipItem.cover_url.startsWith("/local-covers/"),"ZIP restore validates the image with WebView2 and saves a local cover");
    $("#transfer-dialog").close();await wait(50);
    await pywebview.api.test_transfer_fixture("ui-large.json","json",true);
    await choose("ui-large.json","json");
    assert(transferState.preview.total===1383&&document.querySelectorAll(".import-table tbody tr").length===50&&transferState.preview.pages===28,"A synthetic 1383-work JSON renders only 50 rows per page");
    $("#import-next").click();await until(()=>!transferState.busy&&transferState.preview.page===1,"second page");
    assert(document.querySelectorAll(".import-table tbody tr").length===50,"Paging a large import keeps the DOM bounded");
    $("#transfer-dialog").close();await wait(50);
    assert((await callApi("get_library")).total===before.length+2,"Canceling the large preview does not import its works");
    for(const item of before)assert(JSON.stringify(await callApi("get_item",item.id))===JSON.stringify(item),`Transfer preserves existing isolated record ${item.id}`);
    $("#settings-dialog").close();await wait(50);await loadItems();
    assert(window.feinlistErrors.length===0,"Import/export UI has no unhandled JavaScript errors");
    return {ok:true,checks,restart_expected:(await callApi("get_library")).items};
  }catch(error){return {ok:false,checks,error:String(error),ui_error:$("#import-error")?.textContent,js_errors:window.feinlistErrors};}
})();
