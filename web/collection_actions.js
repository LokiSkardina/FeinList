"use strict";

const collectionState={selected:new Set(),anchor:null,items:null,lookup:new Map(),indices:new Map(),key:"",epoch:0,busy:false,menu:null,deletion:null};
const collectionMenu=document.querySelector("#collection-menu");
const collectionDeleteDialog=document.querySelector("#collection-delete-dialog");
const collectionViewKey=()=>JSON.stringify([appState.route,appState.query,appState.status,appState.sort,appState.request]);
const collectionScopeKey=()=>JSON.stringify([appState.route,appState.query,appState.status,appState.sort]);
const collectionReady=()=>!collectionState.busy&&!appState.pending&&appState.loaded&&!appState.error&&collectionState.key===collectionViewKey();

function paintCollectionSelection(grid=document.querySelector("#collection-grid")||document.querySelector("#home-showcase")){
  // Normal scrolling needs no per-card state work when selection is empty.
  const buttons=collectionState.selected.size?grid?.querySelectorAll(".card-button"):grid?.querySelectorAll(".is-selected .card-button");
  for(const button of buttons||[]){
    const selected=collectionState.selected.has(Number(button.dataset.item));
    const node=button.closest(".media-card");
    if(node.classList.contains("is-selected")!==selected)node.classList.toggle("is-selected",selected);
    if(button.getAttribute("aria-pressed")!==String(selected))button.setAttribute("aria-pressed",String(selected));
  }
  const message=collectionState.selected.size?`${collectionState.selected.size} selected · Esc to clear`:"";
  const count=document.querySelector("#collection-selection-count");
  if(count){if(count.hidden!==!message)count.hidden=!message;if(count.textContent!==message)count.textContent=message;}
  const live=document.querySelector("#collection-selection-live");
  if(live.textContent!==message)live.textContent=message;
}

function clearCollectionSelection(){
  collectionState.selected.clear();collectionState.anchor=null;paintCollectionSelection();
}

function closeCollectionMenu(restoreFocus=false){
  const opener=collectionState.menu?.opener;
  collectionState.menu=null;collectionMenu.hidden=true;
  if(restoreFocus&&opener?.isConnected)opener.focus({preventScroll:true});
  virtualCollection?.schedule();
}

function invalidateCollectionSelection(){
  if(typeof cancelCollectionGesture==="function"){cancelCollectionGesture(false);endCollectionDrag();}
  collectionState.epoch++;collectionState.key="";
  closeCollectionMenu();clearCollectionSelection();
  if(collectionDeleteDialog.open&&!collectionState.busy){collectionState.deletion=null;collectionDeleteDialog.close();}
}

function collectionViewUpdated(){
  const key=collectionViewKey();
  if(collectionState.items===appState.items&&collectionState.key===key)return;
  closeCollectionMenu();clearCollectionSelection();
  collectionState.items=appState.items;collectionState.key=key;
  collectionState.lookup=new Map(appState.items.map(item=>[item.id,item]));
  collectionState.indices=new Map(appState.items.map((item,index)=>[item.id,index]));
}

function selectCollectionCard(id,range=false,additive=false){
  if(!collectionReady()||!collectionState.lookup.has(id))return;
  closeCollectionMenu();
  const s=collectionState,index=s.indices.get(id),anchor=s.indices.get(s.anchor);
  if(range&&anchor!==undefined){
    if(!additive)s.selected.clear();
    for(let i=Math.min(index,anchor);i<=Math.max(index,anchor);i++)s.selected.add(appState.items[i].id);
  }else{
    if(s.selected.has(id))s.selected.delete(id);else s.selected.add(id);
    s.anchor=id;
  }
  paintCollectionSelection();
}

function collectionSnapshot(id){
  if(!collectionReady()||!collectionState.lookup.has(id))return null;
  const s=collectionState;
  if(!s.selected.has(id)){s.selected.clear();s.selected.add(id);s.anchor=id;paintCollectionSelection();}
  const items=[...s.selected].map(value=>s.lookup.get(value));
  if(items.some(item=>!item))return null;
  return {items:items.map(item=>({...item})),selection:items.map(({id,updated_at,cover_path,cover_mode})=>({id,updated_at,cover_path,cover_mode})),key:s.key,scope:collectionScopeKey(),epoch:s.epoch,focusId:id,index:s.indices.get(id)};
}

function collectionSnapshotCurrent(snapshot){
  const s=collectionState;
  return Boolean(snapshot&&!appState.pending&&!appState.error&&snapshot.epoch===s.epoch&&snapshot.key===collectionViewKey()&&snapshot.selection.length===s.selected.size&&
    snapshot.selection.every(item=>{const current=s.lookup.get(item.id);return s.selected.has(item.id)&&current&&["updated_at","cover_path","cover_mode"].every(field=>current[field]===item[field]);}));
}

function collectionMenuButton(action,label,options="",role="menuitem"){
  return `<button type="button" role="${role}" tabindex="-1" data-collection-action="${action}" ${options}>${label}</button>`;
}

function renderCollectionMenu(panel="main"){
  const state=collectionState.menu;if(!state)return;
  const items=state.snapshot.items,allGames=items.every(item=>item.category==="game"),allScreen=items.every(item=>item.category!=="game");
  const heading=items.length===1?items[0].title:`${items.length} selected items`;
  let body="";
  if(panel==="main"){
    body=collectionMenuButton("status","Change status"+icon("chevron"),'aria-haspopup="menu"')+
      (allScreen?collectionMenuButton("category","Change category"+icon("chevron"),'aria-haspopup="menu"'):"")+
      collectionMenuButton("edit","Edit",items.length===1?"":'disabled title="Select one item to edit"')+
      collectionMenuButton("enrich","Complete information")+
      collectionMenuButton("delete","Delete",'class="collection-menu-delete"');
  }else{
    body=collectionMenuButton("back","← Back",'class="collection-menu-back"');
    if(panel==="status"){
      const choices=allGames?[["","No status"],["played","Played"],["in_progress","In Progress"],["completed","Completed"],["paused","Paused"],["dropped","Dropped"]]:
        [["","No status"],["in_progress","In progress"],["completed","Completed"],["paused","On hold"],["dropped","Dropped"]];
      body+=choices.map(([value,label])=>collectionMenuButton("set-status",label,`data-value="${value}" aria-checked="${items.every(item=>(item.status||"")===value)}"`,"menuitemradio")).join("");
    }else body+=Object.entries(labels).filter(([key])=>key!=="game").map(([value,label])=>collectionMenuButton("set-category",label,`data-value="${value}" aria-checked="${items.every(item=>item.category===value)}"`,"menuitemradio")).join("");
  }
  state.panel=panel;
  collectionMenu.innerHTML=`<p class="collection-menu-heading" role="presentation">${escapeHTML(heading)}</p>${body}`;
  collectionMenu.hidden=false;
  const rect=collectionMenu.getBoundingClientRect();
  collectionMenu.style.left=`${Math.max(8,Math.min(state.x,innerWidth-rect.width-8))}px`;
  collectionMenu.style.top=`${Math.max(8,Math.min(state.y,innerHeight-rect.height-8))}px`;
  collectionMenu.querySelector("button:not(:disabled)").focus({preventScroll:true});
}

function openCollectionMenu(button,x,y){
  if(!collectionReady()||document.querySelector("dialog[open]"))return;
  const snapshot=collectionSnapshot(Number(button.dataset.item));if(!snapshot)return;
  collectionState.menu={snapshot,opener:button,x,y,panel:"main"};
  renderCollectionMenu();
}

function focusCollectionAfterAction(snapshot){
  if(snapshot.scope!==collectionScopeKey()||appState.pending)return;
  const index=Math.min(snapshot.index,appState.items.length-1),item=appState.items[index];
  if(item&&virtualCollection){virtualCollection.focus(index,false);return;}
  (document.querySelector(`[data-item="${item?.id}"]`)||document.querySelector("#search")||document.querySelector("[data-empty-add]")||content).focus({preventScroll:true});
}

async function changeCollection(snapshot,changes){
  if(collectionState.busy)return;
  if(!collectionSnapshotCurrent(snapshot)){closeCollectionMenu();toast("The selection changed. Select the items again.");return;}
  closeCollectionMenu(true);collectionState.busy=true;
  try{
    const result=await callApi("change_collection",snapshot.selection,changes);
    const sameView=snapshot.key===collectionViewKey()&&!appState.pending;
    clearCollectionSelection();
    if(sameView&&result.field==="status"){
      const ids=new Set(result.ids),removed=[];
      appState.items=appState.items.flatMap(item=>{
        if(!ids.has(item.id))return [item];
        const saved={...item,status:result.value,updated_at:result.updated_at};
        if(appState.route!=="home"&&appState.status!=="all"&&(saved.status||"")!==appState.status){removed.push(item.id);return [];}
        return [saved];
      });
      appState.total-=removed.length;updateGrid();
    }else await loadItems();
    focusCollectionAfterAction(snapshot);
    toast(result.changed?`${result.changed} ${result.changed===1?"item":"items"} updated`:"The selected items already have this value.");
  }catch(error){toast(error.message,6500);await loadItems();}
  finally{collectionState.busy=false;}
}

function confirmCollectionDelete(snapshot){
  if(!collectionSnapshotCurrent(snapshot))return;
  closeCollectionMenu(true);collectionState.deletion=snapshot;
  const count=snapshot.items.length;
  document.querySelector("#collection-delete-title").textContent=`Delete ${count} selected ${count===1?"item":"items"}?`;
  document.querySelector("#collection-delete-copy").textContent=snapshot.items.slice(0,3).map(item=>item.title).join(" · ")+(count>3?` · and ${count-3} more`:"")+". Local cover files will be kept.";
  document.querySelector("#collection-delete-error").textContent="";
  showDialog(collectionDeleteDialog);
}

async function deleteCollection(){
  if(collectionState.busy)return;
  const snapshot=collectionState.deletion;
  if(!collectionSnapshotCurrent(snapshot)){collectionDeleteDialog.close();toast("The selection changed. Confirm a new selection before deleting.");return;}
  collectionState.busy=true;
  for(const button of collectionDeleteDialog.querySelectorAll("button"))button.disabled=true;
  try{
    const result=await callApi("delete_collection",snapshot.selection,true);
    collectionDeleteDialog.close();clearCollectionSelection();await loadItems();focusCollectionAfterAction(snapshot);
    toast(`${result.deleted} ${result.deleted===1?"item":"items"} removed from your collection`);
  }catch(error){
    if(error.code==="validation"){collectionDeleteDialog.close();await loadItems();toast(error.message,6500);}
    else document.querySelector("#collection-delete-error").textContent=error.message;
  }
  finally{
    collectionState.busy=false;
    for(const button of collectionDeleteDialog.querySelectorAll("button"))button.disabled=false;
  }
}

async function editCollectionItem(snapshot){
  if(collectionState.busy||!collectionSnapshotCurrent(snapshot)||snapshot.items.length!==1)return;
  closeCollectionMenu(true);collectionState.busy=true;
  try{
    const item=await callApi("get_item",snapshot.focusId);
    if(!collectionSnapshotCurrent(snapshot))return;
    detailItem=item;appState.detail=item.id;clearCollectionSelection();openEditor();
  }catch(error){toast(error.message,6500);}
  finally{collectionState.busy=false;}
}

// One delegated selection listener for both the regular and virtualized grids.
document.addEventListener("click",event=>{
  const button=event.target.closest?.(".card-button[data-item]");
  if(!button||!content.contains(button)||document.querySelector("dialog[open]"))return;
  if(collectionState.busy){event.preventDefault();event.stopImmediatePropagation();return;}
  if(event.ctrlKey||event.metaKey||event.shiftKey){
    event.preventDefault();event.stopImmediatePropagation();
    selectCollectionCard(Number(button.dataset.item),event.shiftKey,event.ctrlKey||event.metaKey);
  }else{closeCollectionMenu();clearCollectionSelection();collectionState.anchor=Number(button.dataset.item);}
},true);

document.addEventListener("contextmenu",event=>{
  const card=event.target.closest?.(".media-card"),button=card?.querySelector(".card-button[data-item]");
  if(!button||!content.contains(button)||!collectionReady()||document.querySelector("dialog[open]"))return;
  event.preventDefault();openCollectionMenu(button,event.clientX,event.clientY);
});

document.addEventListener("pointerdown",event=>{if(!collectionMenu.hidden&&!collectionMenu.contains(event.target))closeCollectionMenu();},true);
document.addEventListener("input",event=>{if(event.target.id==="search")invalidateCollectionSelection();},true);
document.addEventListener("change",event=>{if(["sort","status-filter"].includes(event.target.id))invalidateCollectionSelection();},true);
window.addEventListener("scroll",()=>{if(!collectionMenu.hidden)closeCollectionMenu();},{passive:true});
window.addEventListener("resize",()=>closeCollectionMenu());
window.addEventListener("blur",()=>closeCollectionMenu());

collectionMenu.addEventListener("click",event=>{
  const button=event.target.closest?.("[data-collection-action]");if(!button||button.disabled)return;
  const menu=collectionState.menu,snapshot=menu?.snapshot;
  if(!collectionSnapshotCurrent(snapshot)){closeCollectionMenu();return;}
  const action=button.dataset.collectionAction;
  if(action==="status"||action==="category")renderCollectionMenu(action);
  if(action==="back")renderCollectionMenu();
  if(action==="set-status")void changeCollection(snapshot,{status:button.dataset.value||null});
  if(action==="set-category")void changeCollection(snapshot,{category:button.dataset.value});
  if(action==="edit")void editCollectionItem(snapshot);
  if(action==="enrich"&&collectionSnapshotCurrent(snapshot)){closeCollectionMenu();void openEnrichment(snapshot.items.map(item=>item.id));}
  if(action==="delete")confirmCollectionDelete(snapshot);
});
document.querySelector("#collection-confirm-delete").addEventListener("click",()=>void deleteCollection());
collectionDeleteDialog.addEventListener("close",()=>{collectionState.deletion=null;});

document.addEventListener("keydown",event=>{
  if(event.key==="Escape"&&typeof collectionGesture!=="undefined"&&(collectionGesture.pointer||collectionGesture.drag)){
    event.preventDefault();event.stopImmediatePropagation();cancelCollectionGesture(true);endCollectionDrag();return;
  }
  if(!collectionMenu.hidden){
    if(event.key==="Escape"){event.preventDefault();event.stopImmediatePropagation();closeCollectionMenu(true);clearCollectionSelection();return;}
    if(event.key==="Tab"){closeCollectionMenu(true);return;}
    if(["ArrowDown","ArrowUp","Home","End","ArrowLeft","ArrowRight"].includes(event.key)){
      event.preventDefault();event.stopImmediatePropagation();
      if(event.key==="ArrowLeft"){if(collectionState.menu.panel!=="main")renderCollectionMenu();return;}
      if(event.key==="ArrowRight"){const action=document.activeElement.dataset.collectionAction;if(action==="status"||action==="category")renderCollectionMenu(action);return;}
      const buttons=[...collectionMenu.querySelectorAll("button:not(:disabled)")],current=buttons.indexOf(document.activeElement);
      const next=event.key==="Home"?0:event.key==="End"?buttons.length-1:(current+(event.key==="ArrowUp"?-1:1)+buttons.length)%buttons.length;
      buttons[next].focus();return;
    }
  }
  if(document.querySelector("dialog[open]"))return;
  if(event.key==="Escape"&&collectionState.selected.size){event.preventDefault();clearCollectionSelection();return;}
  if(event.target.closest?.("[data-empty-add]")&&["Enter"," "].includes(event.key)){
    event.preventDefault();if(!event.repeat)openAdd();return;
  }
  const button=event.target.closest?.(".card-button[data-item]");if(!button||!content.contains(button))return;
  if(event.key==="ContextMenu"||(event.shiftKey&&event.key==="F10")){
    event.preventDefault();const rect=button.getBoundingClientRect();openCollectionMenu(button,rect.left+12,rect.top+24);
  }
  if(event.key===" "&&(event.ctrlKey||event.metaKey||event.shiftKey)){
    event.preventDefault();event.stopImmediatePropagation();if(!event.repeat)selectCollectionCard(Number(button.dataset.item),event.shiftKey,event.ctrlKey||event.metaKey);
  }
},true);
