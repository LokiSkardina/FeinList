(async()=>{
 const checks=[],$=s=>document.querySelector(s),wait=(n=60)=>new Promise(r=>setTimeout(r,n));
 const assert=(v,label)=>{if(!v)throw Error(label);checks.push(label);};
 const idle=async()=>{for(let i=0;i<600;i++){if(!matchingState.busy&&!matchingState.running)return;await wait(30);}throw Error('Metadata timeout');};
 const close=async()=>{for(const d of document.querySelectorAll('dialog[open]'))d.close();await wait(130);};
 const click=async s=>{$(s).click();await wait();await idle();};
 const selected=()=>[...matchingDialog.querySelectorAll('[data-match-field]:checked')].map(e=>e.dataset.matchField).sort();
 try{
  await callApi('save_api_key','rawg','fixture-valid');
  const game=await callApi('add_item',{category:'game',title:'Candidate switching fixture'});
  await openMatching([game.id]);await idle();assert(document.querySelectorAll('[data-match-preview]').length===2,'Two candidates available');
  await click('[data-candidate="0"]');$('.metadata-comparison').open=true;$('[data-match-field=release_year]').click();const first=selected();
  await click('#matching-back');await click('[data-candidate="1"]');
  assert($('[data-match-field=release_year]').checked&&!$('.metadata-comparison').open,'Another candidate has independent defaults');
  for(const input of matchingDialog.querySelectorAll('[data-match-field]:checked:not(:disabled)'))input.click();
  assert($('#matching-apply').disabled,'No selected fields disables Apply');await click('[data-match-history]');await click('#matching-back');
  assert($('#matching-apply').disabled&&$('#matching-apply').textContent==='Save details','History preserves disabled Apply and meaning');
  await click('#matching-back');await click('[data-candidate="0"]');
  assert(JSON.stringify(selected())===JSON.stringify(first)&&$('.metadata-comparison').open,'Returning to first candidate restores only its choices');
  await click('#matching-back');await callApi('update_item',game.id,{description:'New personal text'});await click('[data-candidate="0"]');
  assert($('[data-match-field=release_year]').checked,'Changed record revision invalidates stale choices');await close();
  const parentItem=await callApi('add_item',{category:'game',title:'The Witcher 3: Wild Hunt Enhanced',source_provider:'steam',source_id:'292030'});
  await openEnrichment([parentItem.id]);await idle();$('[data-fill-field=release_year]').click();await click('#matching-create');const parent=matchingState.batch.id;
  await click('[data-review-row]');await click('#matching-another');await click('[data-match-preview]');
  assert(matchingState.returnTo&&$('[data-match-field=release_year]').disabled&&!$('[data-match-field=release_year]').checked,'Manual fallback inherits cover-only parent profile');
  await click('#matching-apply');assert(matchingState.batch.id===parent,'Fallback resolves the original queue');
  const saved=await callApi('get_item',parentItem.id);assert(saved.has_cover&&!saved.release_year,'Fallback saves cover without year');await close();
  const description='Description line with selectable text.\n\n'.repeat(180),item=await callApi('add_item',{category:'movie',title:'Long description followup',description});
  const canvas=document.createElement('canvas');canvas.width=120;canvas.height=180;const context=canvas.getContext('2d');context.fillStyle='#40555a';context.fillRect(0,0,120,180);context.fillStyle='#d7aa82';context.fillRect(20,20,80,100);
  await pywebview.api.test_image('qa-long-cover.png',canvas.toDataURL());await pywebview.api.test_select('qa-long-cover.png');const staged=await callApi('choose_cover');await callApi('set_cover',item.id,staged.token,false);
  const sizes=[];
  for(const [width,height] of [[1360,940],[980,720]]){
   await pywebview.api.journey_window_size(width,height);await wait(250);await openDetail(item.id);await wait(300);
   const paragraph=$('.detail-description'),range=document.createRange();range.selectNodeContents(paragraph);getSelection().removeAllRanges();getSelection().addRange(range);
   assert(paragraph.textContent===description,'Full description remains in the document at '+width);
   // Chromium omits trailing empty block lines when serializing a selection.
   assert(getSelection().toString().trimEnd()===description.trimEnd(),'All description text is selectable at '+width);getSelection().removeAllRanges();
   paragraph.focus();paragraph.scrollTop=paragraph.scrollHeight;await wait();
   assert(paragraph.scrollTop>0,'Description scrolls at '+width);
   const dialog=$('#detail-dialog'),frame=$('.detail-cover-frame').getBoundingClientRect(),bounds=dialog.getBoundingClientRect();
   assert(Math.abs(frame.height/frame.width-1.5)<.02&&dialog.scrollWidth<=dialog.clientWidth,'Poster ratio and horizontal bounds at '+width);
   for(const selector of ['.modal-close','#edit-item','#detail-status']){const r=$(selector).getBoundingClientRect();assert(r.top>=bounds.top&&r.bottom<=bounds.bottom+1,'Action visible '+selector+' at '+width);}
   sizes.push({width,height,poster:[frame.width,frame.height],description:paragraph.clientHeight});await pywebview.api.journey_snapshot('long-final-'+width);await close();
  }
  const short=await callApi('add_item',{category:'movie',title:'Short description followup',description:'A short personal description.'});await openDetail(short.id);await wait(300);
  assert($('.detail-description').scrollHeight===$('.detail-description').clientHeight,'Short description has no extra scrolling');await pywebview.api.journey_snapshot('short-final');await close();
  const sentinel=await pywebview.api.qa_steam_sentinel(),id=sentinel.item.data.id,steam=await eval(await pywebview.api.qa_script('steam_smoke.js'));
  assert(steam.ok,'Updated Steam smoke passes');assert(JSON.stringify(await pywebview.api.qa_sentinel_state(id))===JSON.stringify(sentinel),'Steam sentinel and related data remain identical');
  assert(!window.feinlistErrors.length,'No unhandled JavaScript errors');return {ok:true,checks,sizes,steamChecks:steam.checks.length};
 }catch(e){return {ok:false,checks,error:e.stack,errors:window.feinlistErrors,message:$('#matching-error')?.textContent};}
})()
