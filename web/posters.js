"use strict";

const posterState={preview:null,busy:false};
const posterNames={official:"Official cover",generated:"Generated cover",custom:"Custom cover",none:"Placeholder"};

function posterVariantMenu(item){
  return '<div class="cover-menu-divider" role="separator"></div>'+Object.entries(posterNames).map(([kind,name])=>{
    const available=kind==='none'||item.cover_variants?.[kind]?.available;
    const note=item.active_cover_type===kind?(available?' · Selected':' · Missing (selected)'):!available?' · Unavailable':item.display_cover_type===kind?' · Shown':'';
    return '<button type="button" role="menuitemradio" data-cover-type="'+kind+'" aria-checked="'+(item.active_cover_type===kind)+'" '+(!available?'disabled':'')+'>'+name+note+'</button>';
  }).join('')+(item.custom_cover_path?'<button type="button" role="menuitem" id="detail-cover-remove">Remove custom cover</button>':'');
}

async function selectDetailPoster(kind){
  if(coverBusy||!detailItem)return;
  const id=detailItem.id;coverBusy=true;hideCoverMenu();
  const disabledState=new Map([...document.querySelectorAll('#detail-dialog button,#detail-dialog select')].map(input=>[input,input.disabled]));
  for(const input of disabledState.keys())input.disabled=true;
  try{
    const saved=await callApi('select_cover_type',id,kind);renderDetail(saved);await refreshSavedItem(saved);
    document.querySelector('#detail-cover-toggle').focus({preventScroll:true});
    toast(kind==='none'?'Placeholder selected':posterNames[kind]+' selected');
  }catch(error){document.querySelector('#detail-error').textContent=error.message;}
  finally{coverBusy=false;for(const [input,disabled] of disabledState)input.disabled=disabled;}
}

function posterSettings(){
  return '<details class="transfer-operation library-section"><summary><span><h4>Posters</h4><span>Keep official, generated and custom covers together.</span></span></summary><label class="field-label" for="poster-default">Default cover preference</label><select id="poster-default"><option value="official">Prefer official covers</option><option value="generated">Prefer generated covers</option></select><p class="settings-hint">Explicit choices for individual works are kept.</p><div class="library-actions"><button class="secondary-button" id="poster-import">Import poster pack</button><button class="secondary-button" id="poster-rescan">Rescan poster folders</button></div><p class="settings-hint">Choose a folder, or copy generated posters into the generated folder and rescan. Review matches before saving.</p><div class="library-actions">'+['official','generated','custom'].map(k=>'<button class="text-button" data-poster-folder="'+k+'">Open '+k+' folder</button>').join('')+'</div><p id="poster-settings-result" class="settings-hint" role="status"></p></details>';
}

async function preparePosterPack(rescan=false){
  if(posterState.busy||transferState.busy||document.querySelector('#transfer-dialog').open)return;
  posterState.busy=transferState.busy=true;
  const note=document.querySelector('#poster-settings-result');if(note)note.textContent=rescan?'Scanning poster folders…':'Choose a poster folder…';
  try{
    const result=await callApi('prepare_poster_pack',rescan);if(!result){if(note)note.textContent='';return;}
    posterState.preview=result;transferState.preview=null;
    const dialog=document.querySelector('#transfer-dialog');
    dialog.innerHTML=importHeading('Import generated posters')+'<p class="settings-copy">'+result.matched+' matched · '+result.skipped+' skipped. Existing covers and manual choices are kept.</p><div class="poster-pack-list">'+result.rows.map(row=>'<div><strong>'+escapeHTML(row.title||row.file)+'</strong><span>'+escapeHTML(row.state==='ready'?'Ready to import · '+row.reason:row.reason)+'</span></div>').join('')+'</div>'+(result.more?'<p class="settings-hint">'+result.more+' more files. All matched files will be imported.</p>':'')+'<p id="import-error" class="form-error" role="alert"></p><div class="workflow-footer"><button class="secondary-button" data-close="transfer-dialog">Cancel</button><div class="workflow-next"><button class="primary-button" id="poster-confirm" '+(!result.matched?'disabled':'')+'>Import '+result.matched+' posters</button></div></div>';
    if(note)note.textContent='';showDialog(dialog);
  }catch(error){if(note)note.textContent=error.message;else toast(error.message);}
  finally{posterState.busy=transferState.busy=false;}
}

async function importPosters(){
  if(posterState.busy||!posterState.preview)return;
  posterState.busy=transferState.busy=true;
  for(const b of document.querySelectorAll('#transfer-dialog button'))b.disabled=true;
  const note=document.querySelector('#import-error');note.textContent='Importing posters…';
  try{
    const result=await callApi('import_poster_pack',posterState.preview.token,true);posterState.preview=null;
    document.querySelector('#transfer-dialog').close();await loadItems();
    if(document.querySelector('#detail-dialog').open&&detailItem)renderDetail(await callApi('get_item',detailItem.id));
    toast(result.imported+' posters imported · '+result.skipped+' skipped'+(result.failed?' (files or works changed; rescan to review)':''),6500);
  }catch(error){note.textContent=error.message;}
  finally{posterState.busy=transferState.busy=false;for(const b of document.querySelectorAll('#transfer-dialog button'))b.disabled=false;}
}

document.addEventListener('click',event=>{
  const type=event.target.closest('[data-cover-type]');if(type&&!type.disabled)void selectDetailPoster(type.dataset.coverType);
  if(event.target.closest('#poster-import'))void preparePosterPack(false);
  if(event.target.closest('#poster-rescan'))void preparePosterPack(true);
  if(event.target.closest('#poster-confirm'))void importPosters();
  const folder=event.target.closest('[data-poster-folder]');if(folder)void callApi('open_poster_folder',folder.dataset.posterFolder).catch(error=>toast(error.message));
});
document.addEventListener('change',event=>{
  if(event.target.id==='poster-default')void changePreference({cover_preference:event.target.value}).then(()=>loadItems());
});
