"use strict";

// Geometry-based selection also covers unmounted rows of a large collection.
const collectionGesture={pointer:null,drag:null,frame:0,box:null,suppressClick:false};
function collectionGrid(){return document.querySelector('#collection-grid')||document.querySelector('#home-showcase');}
function blankCollectionArea(target){
  return target instanceof Element&&!target.closest('dialog,header,nav,a,button,input,select,textarea,label,.media-card,[role="button"],#collection-menu')&&
    (content.contains(target)||target===document.body||target===document.documentElement);
}
function collectionContentPoint(event){
  // Native page scrollbars are outside the document's client area.
  return event.clientX>=0&&event.clientX<document.documentElement.clientWidth&&event.clientY>=0&&event.clientY<document.documentElement.clientHeight;
}
function collectionRectangleBounds(grid){
  const rect=grid.getBoundingClientRect(),controls=content.querySelector('.collection-controls'),results=content.querySelector('.results-line');
  const uiBottom=Math.max(document.querySelector('.app-header').getBoundingClientRect().bottom,controls?.getBoundingClientRect().bottom||0);
  return {left:Math.max(0,rect.left-24),right:Math.min(document.documentElement.clientWidth,rect.right+24),
    top:Math.max(uiBottom,results?.getBoundingClientRect().bottom||0,rect.top-18),bottom:rect.bottom+24};
}
function collectionRectangleArea(target,grid,event){
  if(!grid||!blankCollectionArea(target))return false;
  if(grid.contains(target))return true;
  if(!event)return false;
  const area=collectionRectangleBounds(grid);
  return event.clientX>=area.left&&event.clientX<=area.right&&event.clientY>=area.top&&event.clientY<=area.bottom;
}
function cancelCollectionGesture(restore=true){
  const p=collectionGesture.pointer;
  cancelAnimationFrame(collectionGesture.frame);collectionGesture.frame=0;
  collectionGesture.pointer=null;collectionGesture.box?.remove();collectionGesture.box=null;
  document.body.classList.remove('collection-selecting');
  if(p&&content.hasPointerCapture?.(p.id))content.releasePointerCapture(p.id);
  if(restore&&p&&p.key===collectionViewKey()&&collectionReady()){
    collectionState.selected=new Set(p.base);collectionState.anchor=p.anchor;paintCollectionSelection();
  }
}
function collectionGeometry(grid){
  if(virtualCollection?.grid===grid)return {left:grid.getBoundingClientRect().left+scrollX,top:virtualCollection.top,columns:virtualCollection.columns,width:virtualCollection.cardWidth,height:virtualCollection.height,stride:virtualCollection.stride,gap:virtualCollection.columnGap};
  const first=grid.querySelector('.media-card');if(!first)return null;
  const style=getComputedStyle(grid),rect=first.getBoundingClientRect(),columns=style.gridTemplateColumns.split(' ').length;
  const gap=parseFloat(style.columnGap)||0,height=cardBlockHeight(first);
  return {left:grid.getBoundingClientRect().left+scrollX,top:gridDocumentTop(grid),columns,width:rect.width,height,stride:height+(parseFloat(style.rowGap)||0),gap};
}
function collectionRectangleIds(rect,g){
  const ids=[],rows=Math.ceil(appState.items.length/g.columns);
  const first=Math.max(0,Math.floor((rect.top-g.top)/g.stride)),last=Math.min(rows-1,Math.floor((rect.bottom-g.top)/g.stride));
  for(let row=first;row<=last;row++){
    const top=g.top+row*g.stride;if(top+g.height<=rect.top||top>=rect.bottom)continue;
    for(let col=0;col<g.columns;col++){
      const index=row*g.columns+col,left=g.left+col*(g.width+g.gap);
      if(index<appState.items.length&&left<rect.right&&left+g.width>rect.left)ids.push(appState.items[index].id);
    }
  }
  return ids;
}
function paintCollectionRectangle(){
  const p=collectionGesture.pointer;collectionGesture.frame=0;
  if(!p?.active)return;
  if(document.querySelector('dialog[open]')){cancelCollectionGesture(true);return;}
  if(p.key!==collectionViewKey()||!collectionReady()||!p.grid.isConnected){cancelCollectionGesture(false);return;}
  const scroll=p.y<100?-Math.ceil((100-p.y)/5):p.y>innerHeight-36?Math.ceil((p.y-innerHeight+36)/5):0;
  if(scroll)window.scrollBy({top:Math.max(-24,Math.min(24,scroll)),behavior:'instant'});
  const x=p.x+scrollX,y=p.y+scrollY,rect={left:Math.min(p.startX,x),right:Math.max(p.startX,x),top:Math.min(p.startY,y),bottom:Math.max(p.startY,y)};
  const ids=collectionRectangleIds(rect,p.geometry),selected=new Set(p.additive?p.base:[]);
  for(const id of ids)selected.add(id);
  collectionState.selected=selected;collectionState.anchor=ids[0]??p.anchor;paintCollectionSelection(p.grid);
  const bounds=collectionRectangleBounds(p.grid);
  const left=Math.max(0,rect.left-scrollX,bounds.left),top=Math.max(bounds.top,rect.top-scrollY);
  collectionGesture.box.style.cssText=`left:${left}px;top:${top}px;width:${Math.max(0,Math.min(innerWidth,rect.right-scrollX,bounds.right)-left)}px;height:${Math.max(0,Math.min(innerHeight,rect.bottom-scrollY,bounds.bottom)-top)}px`;
  if(scroll)collectionGesture.frame=requestAnimationFrame(paintCollectionRectangle);
}
function scheduleCollectionRectangle(){if(!collectionGesture.frame)collectionGesture.frame=requestAnimationFrame(paintCollectionRectangle);}

document.addEventListener('pointerdown',event=>{
  collectionGesture.suppressClick=false;
  if(event.button!==0||event.isPrimary===false||event.pointerType==='touch'||!collectionContentPoint(event)||!collectionReady()||document.querySelector('dialog[open]')||!blankCollectionArea(event.target))return;
  const grid=collectionGrid();if(!collectionRectangleArea(event.target,grid,event))return;
  const geometry=collectionGeometry(grid);
  if(!geometry){clearCollectionSelection();return;}
  closeCollectionMenu();
  collectionGesture.pointer={id:event.pointerId,key:collectionViewKey(),grid,geometry,startX:event.clientX+scrollX,startY:event.clientY+scrollY,x:event.clientX,y:event.clientY,
    base:new Set(collectionState.selected),anchor:collectionState.anchor,additive:event.ctrlKey||event.metaKey||event.shiftKey,active:false};
  if(event.isTrusted)content.setPointerCapture(event.pointerId);
  event.preventDefault();
},true);
document.addEventListener('pointermove',event=>{
  const p=collectionGesture.pointer;if(!p||p.id!==event.pointerId)return;
  if(document.querySelector('dialog[open]')){cancelCollectionGesture(true);return;}
  p.x=event.clientX;p.y=event.clientY;
  if(!p.active&&Math.hypot(p.x+scrollX-p.startX,p.y+scrollY-p.startY)>=5){
    p.active=true;collectionGesture.box=document.createElement('div');collectionGesture.box.className='collection-marquee';collectionGesture.box.setAttribute('aria-hidden','true');document.body.append(collectionGesture.box);document.body.classList.add('collection-selecting');
  }
  if(p.active){event.preventDefault();scheduleCollectionRectangle();}
},true);
document.addEventListener('pointerup',event=>{
  const p=collectionGesture.pointer;if(!p||event.pointerId!==p.id)return;
  if(document.querySelector('dialog[open]')){cancelCollectionGesture(true);return;}
  if(p.active){p.x=event.clientX;p.y=event.clientY;paintCollectionRectangle();collectionGesture.suppressClick=true;}
  else if(!p.additive)clearCollectionSelection();
  cancelCollectionGesture(false);
},true);
document.addEventListener('pointercancel',()=>cancelCollectionGesture(true),true);
content.addEventListener('lostpointercapture',event=>{if(collectionGesture.pointer?.id===event.pointerId&&!content.hasPointerCapture(event.pointerId))cancelCollectionGesture(true);});
window.addEventListener('click',event=>{
  if(collectionGesture.suppressClick&&event.detail){event.preventDefault();event.stopImmediatePropagation();collectionGesture.suppressClick=false;}
  else if(collectionContentPoint(event)&&!document.querySelector('dialog[open]')&&collectionReady()&&blankCollectionArea(event.target)&&!event.ctrlKey&&!event.metaKey&&!event.shiftKey)clearCollectionSelection();
},true);
window.addEventListener('blur',()=>{cancelCollectionGesture(true);endCollectionDrag();});
window.addEventListener('resize',()=>cancelCollectionGesture(true));
window.addEventListener('scroll',()=>{if(collectionGesture.pointer?.active)scheduleCollectionRectangle();},{passive:true});

// Native HTML drag begins on a card; rectangle selection begins on empty space.
// Drop targets are the existing Screen category tabs. External payloads never
// select library IDs and never trigger writes.
function endCollectionDrag(){
  collectionGesture.drag=null;
  for(const tab of document.querySelectorAll('.collection-drop-target'))tab.classList.remove('collection-drop-target');
}
function collectionDropCategory(target){
  const tab=target.closest?.('.category-tabs a');if(!tab)return null;
  const key=Object.keys(categoryRoutes).find(key=>tab.hash==='#'+categoryRoutes[key]);
  return key&&key!=='game'?{tab,category:key}:null;
}
document.addEventListener('dragstart',event=>{
  const button=event.target.closest?.('.card-button[data-item]');
  if(!button||!screenRoute()||!collectionReady()||document.querySelector('dialog[open]')||collectionGesture.pointer)return;
  const item=collectionState.lookup.get(Number(button.dataset.item));
  if(!item||item.category==='game'){event.preventDefault();return;}
  const snapshot=collectionSnapshot(item.id);
  if(!snapshot||snapshot.items.some(item=>item.category==='game')){event.preventDefault();return;}
  closeCollectionMenu();collectionGesture.drag={snapshot,token:String(Date.now())+':'+item.id};
  event.dataTransfer.effectAllowed='move';event.dataTransfer.setData('application/x-feinlist-screen',collectionGesture.drag.token);
},true);
document.addEventListener('dragover',event=>{
  const target=collectionDropCategory(event.target),drag=collectionGesture.drag;
  if(!drag){event.preventDefault();event.dataTransfer.dropEffect='none';return;}
  if(!drag||!target||!collectionSnapshotCurrent(drag.snapshot)||drag.snapshot.items.every(item=>item.category===target.category))return;
  event.preventDefault();event.dataTransfer.dropEffect='move';
  for(const tab of document.querySelectorAll('.collection-drop-target'))if(tab!==target.tab)tab.classList.remove('collection-drop-target');
  target.tab.classList.add('collection-drop-target');
});
document.addEventListener('dragleave',event=>{
  const target=collectionDropCategory(event.target);if(target&&!target.tab.contains(event.relatedTarget))target.tab.classList.remove('collection-drop-target');
});
document.addEventListener('drop',event=>{
  const target=collectionDropCategory(event.target),drag=collectionGesture.drag;
  event.preventDefault();
  if(!target){endCollectionDrag();return;}
  if(!drag||event.dataTransfer.getData('application/x-feinlist-screen')!==drag.token){endCollectionDrag();return;}
  const snapshot=drag.snapshot;endCollectionDrag();collectionGesture.suppressClick=true;
  if(collectionSnapshotCurrent(snapshot)&&snapshot.items.some(item=>item.category!==target.category))void changeCollection(snapshot,{category:target.category});
});
document.addEventListener('dragend',()=>{endCollectionDrag();collectionGesture.suppressClick=true;});
