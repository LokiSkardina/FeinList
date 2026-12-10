(async()=>{
 const $=s=>document.querySelector(s),checks=[],measurements=[],wait=(ms=40)=>new Promise(r=>setTimeout(r,ms));
 const assert=(v,label)=>{if(!v)throw Error(label);checks.push(label);};
 const rect=e=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height,right:r.right,bottom:r.bottom};};
 const font=s=>parseFloat(getComputedStyle($(s)).fontSize);
 const fits=e=>{const r=e.getBoundingClientRect();return r.left>=-1&&r.top>=-1&&r.right<=innerWidth+1&&r.bottom<=innerHeight+1&&e.scrollWidth<=e.clientWidth+1;};
 async function close(){for(const d of [...document.querySelectorAll('dialog[open]')].reverse())d.close();await wait(100);}
 try{
  await close();const movie=(await callApi('get_library')).items.find(i=>i.title==='Interaction title for copying');
  for(const size of [[1360,940],[980,720]]){
   await pywebview.api.journey_window_size(...size);await wait(220);settingsState.tab='interface';await openSettings();await wait(250);
   const first=rect($('#settings-dialog'));
   for(const tab of ['interface','sources','transfer','about']){
    $(`[data-settings-tab="${tab}"]`).click();const current=rect($('#settings-dialog'));
    assert(Math.abs(first.width-current.width)<1&&Math.abs(first.height-current.height)<1,'Stable Settings rectangle: '+tab+' at '+size.join('x'));
    assert(fits($('#settings-dialog'))&&$('#settings-content').scrollWidth<=$('#settings-content').clientWidth+1,'Settings stays inside the viewport without horizontal overflow: '+tab+' at '+size.join('x'));
   }
   settingsState.tab='sources';renderSettings();for(const d of document.querySelectorAll('.settings-source'))d.open=true;
   assert(font('.settings-copy')>=14&&font('#settings-dialog .settings-hint')>=13&&font('.settings-nav button')>=14,'Settings text uses readable sizes at '+size.join('x'));
   $('#settings-content').scrollTop=$('#settings-content').scrollHeight;assert($('#settings-content').scrollTop>0&&$('#settings-dialog').scrollTop===0,'Long Sources scrolls inside Settings at '+size.join('x'));
   $('#source-add').click();$('[data-source-add=omdb]').click();await wait();
   assert(font('#key-omdb')>=14&&$('#key-omdb').getBoundingClientRect().right<=$('#settings-content').getBoundingClientRect().right+1,'Credential editor fits at '+size.join('x'));
   $('#source-add-cancel').click();settingsState.tab='transfer';renderSettings();
   for(const d of document.querySelectorAll('.library-section')){d.open=true;await wait();assert(fits($('#settings-dialog')),'Expanded Library section fits at '+size.join('x'));}
   await wait(240);await pywebview.api.journey_snapshot('settings-'+size[0]);await close();
   await openDetail(movie.id);await wait(280);
   const d=$('#detail-dialog'),edit=$('#edit-item'),del=$('#delete-item'),closeButton=d.querySelector('.modal-close');
   assert(edit.classList.contains('secondary-button')&&!d.querySelector('[data-match-item]'),'Edit is the single metadata entry point at '+size.join('x'));
   const a=rect(edit),c=rect(del),x=rect(closeButton);
   assert(x.y>=rect(d).y&&x.bottom<=rect(d).bottom&&$('#detail-title').getBoundingClientRect().top>=rect(d).y,'A long work opens at its title with Close visible at '+size.join('x'));
   assert(Math.abs(a.y+a.height/2-c.y-c.height/2)<1,'Primary actions and Delete align at '+size.join('x'));
   assert(c.width===40&&c.height===40&&x.width===40&&x.height===40,'Delete and Close have equal 40px targets at '+size.join('x'));
   assert(font('.detail-description')>=14&&font('.detail-tags')>=14&&font('.status-label')>=13&&font('.detail-source-label')>=13,'Detail secondary text is readable at '+size.join('x'));
   assert(fits(d)&&d.querySelector('.detail-layout').scrollWidth<=d.clientWidth+1,'Two-column detail has no horizontal overflow at '+size.join('x'));
   assert(getComputedStyle(d.querySelector('.detail-layout')).gridTemplateColumns.split(' ').length===2,'Detail retains two columns at '+size.join('x'));
   d.scrollTop=d.scrollHeight;await wait(70);assert(rect(del).bottom<=rect(d).bottom+1,'Delete remains reachable through dialog scrolling at '+size.join('x'));
   await pywebview.api.journey_snapshot('detail-'+size[0]);measurements.push({size,viewport:[innerWidth,innerHeight],dpr:devicePixelRatio,settings:first,actions:[a,c,x]});await close();
  }
  assert(measurements.every(m=>m.dpr>=1.25),'Both window sizes were checked at an actual elevated Windows DPI');
  assert(!window.feinlistErrors.length,'Readability checks have no JavaScript errors');return {ok:true,checks,measurements};
 }catch(error){return {ok:false,checks,error:error.stack||String(error),measurements,js_errors:window.feinlistErrors};}
})();
