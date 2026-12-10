(async()=>{
  const checks=[],$=s=>document.querySelector(s),wait=(ms=50)=>new Promise(resolve=>setTimeout(resolve,ms));
  const assert=(value,label)=>{if(!value)throw new Error(label);checks.push(label);};
  async function until(test,label){const end=Date.now()+280000;while(Date.now()<end){if(test())return;await wait();}throw new Error('Timed out: '+label);}
  let rows=[],counts={};
  try{
    assert((await callApi('get_library')).total===0,'Live OMDb check starts with an empty isolated library');
    const works=[];
    for(const [title,original,year] of await pywebview.api.test_titles())works.push(await callApi('add_item',{title,original_title:original,release_year:year,category:'cartoon'}));
    await openEnrichment(works.map(item=>item.id));
    assert(matchingState.batch.total===10&&await pywebview.api.test_request_count()===0,'Selection check makes no catalog requests');
    assert(Object.keys(matchingState.batch.sources).join(',')==='omdb','Only OMDb participates in the real catalog check');
    assert(!$('#matching-confirm-run'),'Fill begins with one explicit action');
    $('#matching-start').click();await until(()=>!matchingState.busy&&!matchingState.running,'OMDb Fill next 10');
    counts=matchingState.batch.counts;
    rows=matchingState.batch.rows.map(row=>({title:row.original_title,state:row.state,message:row.message,candidates:row.candidates.map(c=>({id:c.source_id,title:c.title,year:c.release_year,warning:c.warning}))}));
    assert(!counts.unavailable&&!counts.not_configured&&!counts.error&&!counts.rate_limited,'Real OMDb responses are processed without availability, key or quota errors');
    assert(!counts.pending&&!counts.running,'All ten public works are processed');
    assert(rows.every(row=>['review','enriched','filled','missing'].includes(row.state)),'Result states distinguish matching from availability');
    const review=matchingState.batch.rows.find(row=>row.state==='review'&&row.candidates.length);
    let applied=null;
    if(review){
      await matchingAction(()=>matchingPreview(review.ordinal,0));
      for(const input of matchingDialog.querySelectorAll('[data-match-field]'))input.checked=['description','genres','source','cover'].includes(input.dataset.matchField)&&!input.disabled;
      $('#matching-apply').click();await until(()=>!matchingState.preview&&!matchingState.busy,'Explicit review and save');
      applied=await callApi('get_item',review.item_id);
      assert(applied.description&&applied.source_provider==='omdb','Confirmed real OMDb details persist in isolated SQLite');
    }
    const saved=await Promise.all(works.map(item=>callApi('get_item',item.id)));
    assert(saved.every((item,index)=>item.title===works[index].title&&item.original_title===works[index].original_title&&item.category==='cartoon'),'Original names, saved titles and categories are preserved');
    assert(saved.some(item=>item.description&&item.has_cover&&item.cover_url.startsWith('/local-covers/')),'Real English description and decoded poster are saved locally');
    matchingDialog.close();
    const detail=applied||saved.find(item=>item.description);renderDetail(detail);
    assert($('.detail-description').textContent===detail.description,'Saved metadata is visible when reopening the card');
    assert(!window.feinlistErrors.length,'Real OMDb UX flow has no unhandled JavaScript errors');
    return {ok:true,checks,counts,rows,saved:saved.map(item=>({title:item.original_title,source_id:item.source_id,description:!!item.description,poster:item.has_cover,genres:item.genres.length}))};
  }catch(error){return {ok:false,checks,counts,rows,error:String(error),ui_error:$('#matching-error')?.textContent,js_errors:window.feinlistErrors};}
})();
