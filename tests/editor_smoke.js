(async()=>{
  const checks=[],$=s=>document.querySelector(s),wait=(ms=30)=>new Promise(resolve=>setTimeout(resolve,ms));
  const assert=(ok,label)=>{if(!ok)throw new Error(label);checks.push(label);};
  try {
    const before=(await callApi("get_library")).items;
    await openDetail(before[0].id);$("#edit-item").click();await wait();
    assert(!$(".editor-cover")&&!$("#editor-cover-pick")&&!$("#editor-cover-remove"),"Editor has category, title, year, status and description without cover controls");
    const year=$("#add-year");
    assert(year.type==="text"&&year.maxLength===4&&year.inputMode==="numeric"&&!year.required,"Optional year uses a four-digit numeric text input");
    year.value="202512345";year.dispatchEvent(new Event("input",{bubbles:true}));
    assert(year.value==="2025","Long year input is limited to four digits");
    year.value="20a2e5+";year.dispatchEvent(new Event("input",{bubbles:true}));
    assert(year.value==="2025","Letters and extra symbols never remain in the year field");
    year.value="";year.setSelectionRange(0,0);
    const data=new DataTransfer();data.setData("text","ab20x26zz1234");
    year.dispatchEvent(new ClipboardEvent("paste",{clipboardData:data,bubbles:true,cancelable:true}));
    assert(year.value==="2026","Pasted text is sanitized before the four-digit limit is applied");
    year.value="2101";year.dispatchEvent(new Event("input",{bubbles:true}));
    assert(!year.checkValidity(),"Year above 2100 remains invalid");
    year.value="";year.dispatchEvent(new Event("input",{bubbles:true}));
    assert(year.checkValidity(),"Year can be cleared and remains optional");
    $("#add-dialog").close();await wait(50);
    assert($("#detail-cover-toggle").title.includes("JPG, PNG, WebP")&&$("#detail-cover-toggle").title.includes("10"),"Detail cover action has a compact format and size tooltip");
    $("#detail-cover-toggle").focus();await wait(250);
    assert(getComputedStyle($("#detail-cover-toggle")).opacity==="1","The cover action is visible to keyboard users");
    $("#detail-dialog").close();await wait(50);
    const invalid=await pywebview.api.update_item(before[0].id,{release_year:99999});
    assert(!invalid.ok&&invalid.error.code==="validation","Backend year validation still rejects invalid direct input");
    assert(JSON.stringify((await callApi("get_library")).items)===JSON.stringify(before),"Canceled editor checks leave all persisted metadata and images unchanged");
    assert(window.feinlistErrors.length===0,"Editor cleanup has no JavaScript errors");
    return {ok:true,checks};
  }catch(error){return {ok:false,checks,error:String(error)};}
})();
