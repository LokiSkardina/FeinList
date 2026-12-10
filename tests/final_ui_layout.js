(async()=>{
 const $=s=>document.querySelector(s),wait=(ms=50)=>new Promise(r=>setTimeout(r,ms));
 const checks=[],cards=[],history=[],probes=[];
 const check=(ok,label)=>checks.push({ok:!!ok,label});
 const rect=e=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height,right:r.right,bottom:r.bottom};};
 const close=async()=>{for(const d of [...document.querySelectorAll('dialog[open]')].reverse())d.close();await wait(100);};
 const idle=async()=>{for(let i=0;i<400;i++){if(!matchingState.busy&&!matchingState.running)return;await wait(30);}throw Error('Metadata timeout');};
 const visible=(e,d)=>{const a=rect(e),b=rect(d);return a.y>=b.y&&a.bottom<=Math.min(b.bottom,innerHeight)+1&&a.x>=b.x&&a.right<=b.right;};
 try{
  const phase=await pywebview.api.layout_phase();
  const canvas=document.createElement('canvas');canvas.width=200;canvas.height=300;const ctx=canvas.getContext('2d');ctx.scale(.5,.5);
  const g=ctx.createLinearGradient(0,0,400,600);g.addColorStop(0,'#304748');g.addColorStop(1,'#192428');ctx.fillStyle=g;ctx.fillRect(0,0,400,600);
  ctx.strokeStyle='#dca881';ctx.lineWidth=3;ctx.strokeRect(2,2,396,596);ctx.fillStyle='#dca881';ctx.font='22px Segoe UI';ctx.textAlign='center';ctx.fillText('FULL POSTER',200,35);ctx.fillText('BOTTOM EDGE',200,575);
  ctx.beginPath();ctx.arc(200,280,90,0,2*Math.PI);ctx.fill();
  await pywebview.api.test_image('layout-poster.png',canvas.toDataURL());
  const long='A complete description stays available for reading and copying.\n\n'.repeat(160),items=[];
  for(const [category,length,cover] of [['game','short',true],['game','long',true],['game','short',false],['game','long',false],['movie','short',true],['movie','long',true],['movie','short',false],['movie','long',false],['series','long',true],['anime','short',false],['cartoon','long',false]]){
   const title=category==='game'&&cover&&length==='long'?'Call of Duty: Modern Warfare II':category+' '+length+' '+(cover?'poster':'placeholder');
   let item=await callApi('add_item',{category,title,description:length==='long'?long:'A short description.',status:'completed',...(category==='game'?{source_provider:'steam',source_id:String(500000+items.length)}:{})});
   if(cover){await pywebview.api.test_select('layout-poster.png');const staged=await callApi('choose_cover');item=await callApi('set_cover',item.id,staged.token,false);}
   items.push({id:item.id,category,length,cover,title});
  }
  for(const [width,height] of [[1360,940],[980,720]]){
   await pywebview.api.journey_window_size(width,height);await wait(200);
   for(const item of items){
    await openDetail(item.id);await $('.detail-cover').decode();await wait(240);
    const d=$('#detail-dialog'),frame=rect($('.detail-cover-frame')),image=rect($('.detail-cover')),layout=rect($('.detail-layout')),x=rect(d.querySelector('.modal-close')),del=rect($('#delete-item')),p=$('.detail-description');
    const measurement={width,category:item.category,length:item.length,cover:item.cover,frame,image,layout,dialog:rect(d),gap:layout.bottom-frame.bottom,alignment:x.x+x.width/2-del.x-del.width/2,fit:getComputedStyle($('.detail-cover')).objectFit};cards.push(measurement);
    const label=[width,item.category,item.length,item.cover?'cover':'none'].join(' ');
    check(Math.abs(measurement.gap)<1,'No empty strip: '+label);
    check(Math.abs(measurement.alignment)<1,'Close and Delete centers: '+label);
    check(x.width===40&&x.height===40&&del.width===40&&del.height===40,'40px targets: '+label);
    check(measurement.fit==='contain'||Math.abs(image.height/image.width-1.5)<.01,'Unstretched uncropped poster: '+label);
    check(d.scrollWidth<=d.clientWidth+1,'No horizontal overflow: '+label);
    check(['.modal-close','#edit-item','#detail-status'].every(s=>visible(d.querySelector(s),d)),'Actions visible: '+label);
    if(item.length==='long'){
     check(p.textContent===long&&p.scrollHeight>p.clientHeight,'Complete internal description scroll: '+label);p.scrollTop=p.scrollHeight;await wait();
     check(p.scrollTop>0&&visible(d.querySelector('.modal-close'),d),'Description scroll keeps Close visible: '+label);
    }else check(p.scrollHeight===p.clientHeight,'Short description has no extra scroll: '+label);
    if(item.category==='game'&&item.cover&&item.length==='long'){
     p.scrollTop=0;await pywebview.api.journey_snapshot('card-long-'+width);
     if(phase==='before'&&width===1360){
      const style=document.createElement('style');document.head.append(style);
      for(const [name,css] of [
       ['flex-ratio','.detail-layout{display:flex}.detail-cover-frame{flex:0 0 auto;align-self:stretch;width:auto;min-width:280px;aspect-ratio:2/3}.detail-content{flex:1}'],
       ['grid-auto','.detail-layout{grid-template-columns:auto minmax(0,1fr)}.detail-cover-frame{align-self:stretch;width:auto;min-width:280px;aspect-ratio:2/3}'],
       ['grid-ratio','.detail-layout{grid-template-columns:minmax(280px,auto) minmax(0,1fr)}.detail-cover-frame{align-self:stretch;width:auto;min-width:280px;aspect-ratio:2/3}']]){
        style.textContent=css;await wait();probes.push({name,frame:rect($('.detail-cover-frame')),layout:rect($('.detail-layout')),dialog:rect(d)});
       }style.remove();
     }
    }
    if(item.category==='movie'&&item.length==='short'&&item.cover)await pywebview.api.journey_snapshot('card-short-'+width);
    await close();
   }
   if(width===1360){
    for(let i=0;i<24;i++){
     const item=await callApi('add_item',{category:'movie',title:i%2?'History fixture '+i:'A very long work title — The Complete Extended Anniversary Collection and Additional Chapters '+i});
     if(i%3===0)await callApi('create_enrichment_job',[item.id],true,false,{fields:['release_year','cover'],provider:'auto'});
     else await callApi('create_matching_job',[item.id],'auto',true,i%3===1?'cover':'metadata');
    }
   }
   const saved=await callApi('matching_options');
   await openEnrichment(items.slice(0,2).map(i=>i.id));await idle();$('.matching-saved').open=true;await wait(100);
   $('.matching-saved').scrollIntoView({block:'start'});await wait();
   const buttons=[...document.querySelectorAll('[data-matching-job]')],measurements=[];
   for(const button of buttons){
    const a=rect(button),title=rect(button.querySelector('span')),sub=rect(button.querySelector('small'));
    measurements.push({button:a,title,sub,scrollHeight:button.scrollHeight,clientHeight:button.clientHeight});
   }
   check(measurements.every(m=>m.title.y>=m.button.y+8&&m.sub.bottom<=m.button.bottom-8&&m.sub.y>=m.title.bottom+3),'History text fits rows with spacing: '+width);
   check(measurements.every(m=>m.scrollHeight<=m.clientHeight+1),'History rows do not clip: '+width);
   const scroll=$('.metadata-scroll');scroll.scrollTop=scroll.scrollHeight;await wait();
   check(scroll.scrollTop>0&&matchingDialog.scrollTop===0,'History keeps internal dialog scroll: '+width);
   await pywebview.api.journey_snapshot('history-bottom-'+width);
   $('.matching-saved').scrollIntoView({block:'start'});await wait();await pywebview.api.journey_snapshot('history-'+width);
   history.push({width,measurements,scrollHeight:scroll.scrollHeight,clientHeight:scroll.clientHeight});
   check(JSON.stringify(saved)===JSON.stringify(await callApi('matching_options')),'History display preserves saved jobs: '+width);
   const first=buttons[0].dataset.matchingJob;buttons[0].click();await wait();await idle();check(matchingState.batch.id===first,'Saved job opens unchanged: '+width);
   await close();
  }
  check(!window.feinlistErrors.length,'No JavaScript errors');
  return {ok:checks.every(c=>c.ok),checks,cards,history,probes,errors:window.feinlistErrors};
 }catch(error){return {ok:false,error:error.stack,checks,cards,history,probes,errors:window.feinlistErrors};}
})()
