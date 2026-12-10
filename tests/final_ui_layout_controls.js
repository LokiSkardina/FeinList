(async()=>{
 const $=s=>document.querySelector(s),wait=(ms=70)=>new Promise(r=>setTimeout(r,ms)),checks=[],modals=[];
 const assert=(value,label)=>{if(!value)throw Error(label);checks.push(label);};
 const rect=e=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height,bottom:r.bottom,right:r.right};};
 const close=async()=>{for(const d of [...document.querySelectorAll('dialog[open]')].reverse())d.close();await wait(100);};
 const idle=async()=>{for(let i=0;i<400;i++){if(!matchingState.busy&&!matchingState.running)return;await wait(30);}throw Error('Metadata timeout');};
 async function inspect(id,width,closeIt=true){
  await wait(250);const dialog=$('#'+id),button=dialog.querySelector('[data-close="'+id+'"].icon-button'),b=rect(button),svg=button.querySelector('svg'),s=svg&&rect(svg);
  assert(b.w===40&&b.h===40,'40px Close target: '+id+' '+width);
  assert(svg?.querySelector('use')?.getAttribute('href')==='#i-close','Shared Close SVG: '+id+' '+width);
  assert(Math.abs((b.x+b.w/2)-(s.x+s.w/2))<.5&&Math.abs((b.y+b.h/2)-(s.y+s.h/2))<.5,'Centered SVG: '+id+' '+width);
  assert(s.w===18&&s.h===18,'18px proportional icon: '+id+' '+width);
  const heading=button.closest('.settings-heading,.dialog-heading'),title=heading?.querySelector('h2');
  if(title&&heading.children.length===2&&heading.firstElementChild===title){const t=rect(title);assert(Math.abs(b.y+b.h/2-t.y-t.h/2)<.5,'Close aligns with title: '+id+' '+width);}
  assert(b.y>=rect(dialog).y&&b.bottom<=Math.min(rect(dialog).bottom,innerHeight)+1,'Close inside visible dialog: '+id+' '+width);
  modals.push({id,width,button:b,icon:s});
  if(closeIt){button.click();await wait();assert(!dialog.open,'Close handler preserved: '+id+' '+width);}
 }
 try{
  const item=await callApi('add_item',{category:'game',title:'Close alignment fixture',description:'A short description.',source_provider:'steam',source_id:'620',status:'played'});
  const title=('A very long collection title with additional chapters and editions — ').repeat(3);
  const long=await callApi('add_item',{category:'movie',title});await callApi('create_matching_job',[long.id],'auto',true);
  const before=await callApi('get_item',item.id);
  for(const width of [1360,980]){
   await pywebview.api.journey_window_size(width,width===1360?940:720);await wait(200);
   await openDetail(item.id);await wait(250);
   const label=$('.detail-source-label'),link=$('.detail-source-list a');
   assert(label.textContent==='Sources used:'&&Math.abs(rect(label).y-rect(link).y)<8,'Single source on one readable line: '+width);
   await inspect('detail-dialog',width,false);$('#delete-item').click();await inspect('delete-dialog',width);
   assert($('#detail-dialog').open&&JSON.stringify(await callApi('get_item',item.id))===JSON.stringify(before),'Closing deletion confirmation keeps work: '+width);
   $('#edit-item').click();await inspect('add-dialog',width);await close();
   openAdd();await inspect('add-dialog',width);
   await openSettings();await inspect('settings-dialog',width);
   showDialog($('#credits-dialog'));await inspect('credits-dialog',width);
   openTitleImport();await inspect('transfer-dialog',width);
   await openSteamImport();await inspect('steam-dialog',width);
   await openSteamArtwork([item.id]);await inspect('steam-artwork-dialog',width);
   showDialog($('#collection-delete-dialog'));await inspect('collection-delete-dialog',width);
   await openEnrichment([item.id]);await idle();$('.matching-saved').open=true;$('.matching-saved').scrollIntoView({block:'start'});await wait();
   const row=matchingDialog.querySelector('[data-matching-job]'),small=row.querySelector('small'),r=rect(row),s=rect(small);
   assert(small.textContent.includes(title)&&small.textContent.includes('remaining'),'Long history title and state remain complete: '+width);
   assert(s.h>parseFloat(getComputedStyle(small).lineHeight)&&s.y>=r.y+12&&s.bottom<=r.bottom-10&&row.scrollHeight<=row.clientHeight+1,'Wrapped history grows without clipping: '+width);
   await pywebview.api.journey_snapshot('history-wrapped-'+width);await inspect('matching-dialog',width);
  }
  await pywebview.api.layout_attach_source(item.id);await openDetail(item.id);await wait(250);
  const links=[...document.querySelectorAll('.detail-source-list a')];
  assert(links.length===2&&links.every(a=>a.hasAttribute('data-source-provider')&&a.hasAttribute('data-source-id')&&a.href.startsWith('https://')),'Multiple source links keep their identities and URLs');
  await pywebview.api.journey_capture_links();links[0].click();await wait();links[1].click();await wait();
  const opened=await pywebview.api.journey_capture_links();assert(opened.length===2,'Both source links use the existing validated handler');
  await pywebview.api.journey_snapshot('sources-multiple');await close();
  // A nonstandard image must remain fully visible, rather than being cropped to 2:3.
  const canvas=document.createElement('canvas');canvas.width=160;canvas.height=160;const c=canvas.getContext('2d');c.fillStyle='#304748';c.fillRect(0,0,160,160);c.strokeStyle='#dca881';c.lineWidth=4;c.strokeRect(2,2,156,156);
  await pywebview.api.test_image('square.png',canvas.toDataURL());await pywebview.api.test_select('square.png');const selected=await callApi('choose_cover');await callApi('set_cover',item.id,selected.token,false);
  await openDetail(item.id);await $('.detail-cover').decode();await wait(250);
  assert(getComputedStyle($('.detail-cover')).objectFit==='contain'&&$('.detail-cover').naturalWidth===$('.detail-cover').naturalHeight,'Square cover is contained without stretching or cropping');
  const range=document.createRange();range.selectNodeContents($('.detail-description'));getSelection().removeAllRanges();getSelection().addRange(range);assert(getSelection().toString()==='A short description.','Description remains selectable');getSelection().removeAllRanges();
  await pywebview.api.journey_snapshot('square-cover');await close();
  assert(!window.feinlistErrors.length,'No JavaScript errors');return {ok:true,checks,modals};
 }catch(error){return {ok:false,error:error.stack,checks,modals,errors:window.feinlistErrors};}
})()
