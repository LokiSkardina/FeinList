(async()=>{
  const checks=[],$=s=>document.querySelector(s),wait=(ms=50)=>new Promise(r=>setTimeout(r,ms));
  const assert=(v,label)=>{if(!v)throw new Error(label);checks.push(label);};
  async function until(test,label){const end=Date.now()+90000;while(Date.now()<end){if(test())return;await wait();}throw new Error('Timed out: '+label);}
  try{
    const sample=await callApi('add_item',{title:'Public cover sample',category:'game',source_provider:'steam',source_id:'620',status:'paused'});
    await callApi('set_cover',sample.id,null,true);await openDetail(sample.id);
    $('#detail-cover-toggle').click();$('#detail-cover-find').click();
    await until(()=>matchingDialog.open&&!matchingState.busy,'public known-ID cover preview');
    assert(matchingState.preview?.candidate.source_id==='620','Find cover retains the exact public AppID 620');
    assert(matchingState.preview.cover_available,'Steam provides a cover for the sample');
    await $('#matching-cover').decode();assert($('#matching-cover').naturalHeight>$('#matching-cover').naturalWidth,'Real vertical preview decodes in WebView');
    assert((await callApi('get_item',sample.id)).cover_mode==='none','Preview preserves an intentionally removed cover');
    $('#matching-apply').click();await until(()=>!matchingState.busy&&!matchingDialog.open,'explicit cover apply');
    const saved=await callApi('get_item',sample.id);
    assert(saved.has_cover&&saved.cover_mode==='user','Explicit confirmation saves the real image locally as a protected user choice');
    assert(saved.title===sample.title&&saved.status===sample.status&&saved.category===sample.category&&saved.source_id==='620'&&saved.description==='','The real cover flow preserves metadata, status, category and ID');
    await $('.detail-cover').decode();assert($('.detail-cover').naturalHeight>$('.detail-cover').naturalWidth,'Detail immediately decodes the saved vertical image');
    $('#detail-dialog').close();await wait();await openDetail(sample.id);await $('.detail-cover').decode();
    assert(detailItem.cover_path===saved.cover_path,'Reopening the card retains its saved cover');
    assert(window.feinlistErrors.length===0,'The live scenario has no unhandled JavaScript errors');
    return {ok:true,checks,appid:'620',cover_path:saved.cover_path,image:{width:$('.detail-cover').naturalWidth,height:$('.detail-cover').naturalHeight}};
  }catch(error){return {ok:false,checks,error:String(error),ui_error:$('#matching-error')?.textContent,js_errors:window.feinlistErrors};}
})();
