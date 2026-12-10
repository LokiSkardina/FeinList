"use strict";

// Keep DOM identity across refreshes. Only the current grid owns these records.
const libraryGrids=new WeakMap();
let measuredCard=null, measuredGrid=null;
let virtualCollection=null;
let cardMeasureFrame=0;
const cardBlockHeight=node=>node.querySelector(".card-button").getBoundingClientRect().height+node.querySelector(".card-meta").getBoundingClientRect().height;
function gridDocumentTop(grid){
  const transform=getComputedStyle(grid.parentElement).transform;
  return grid.getBoundingClientRect().top+scrollY-(transform==="none"?0:new DOMMatrix(transform).m42);
}
const cardSizeObserver=new ResizeObserver(entries=>{
  if(!cardMeasureFrame)cardMeasureFrame=requestAnimationFrame(()=>{
    cardMeasureFrame=0;
    if(!measuredCard?.isConnected||!measuredGrid?.isConnected)return;
    const value=`${cardBlockHeight(measuredCard)}px`;
    if(measuredGrid.style.getPropertyValue("--card-height")!==value)measuredGrid.style.setProperty("--card-height",value);
  });
});

function cardSignature(item){
  return JSON.stringify([item.id,item.title,item.release_year,item.category,item.status,item.source_provider,item.source_id,item.source_url,artPath(item),appState.route==="screen"||appState.route==="home"]);
}

function patchCard(node,item){
  const template=document.createElement("template");
  template.innerHTML=card(item);
  const fresh=template.content.firstElementChild;
  const button=node.querySelector(".card-button"), nextButton=fresh.querySelector(".card-button");
  button.setAttribute("aria-label",nextButton.getAttribute("aria-label"));
  button.draggable=nextButton.draggable;
  const image=node.querySelector("img"), source=fresh.querySelector("img").getAttribute("src");
  if(image.getAttribute("src")!==source)image.setAttribute("src",source);
  const badge=node.querySelector(".status-pill"), nextBadge=fresh.querySelector(".status-pill");
  if(badge?.outerHTML!==nextBadge?.outerHTML){
    if(badge){if(nextBadge)badge.replaceWith(nextBadge);else badge.remove();}
    else if(nextBadge)node.querySelector(".cover").append(nextBadge);
  }
  const title=node.querySelector(".card-title");
  if(title.textContent!==item.title)title.textContent=item.title;
  title.title=item.title;
  const meta=node.querySelector(".card-meta"), nextMeta=fresh.querySelector(".card-meta");
  if(meta.innerHTML!==nextMeta.innerHTML)meta.replaceChildren(...nextMeta.childNodes);

}

function reconcileCards(grid,items){
  let state=libraryGrids.get(grid);
  if(!state?.nodes.size){
    grid.innerHTML=items.map(card).join("");
    state={nodes:new Map()};
    items.forEach((item,index)=>state.nodes.set(item.id,{node:grid.children[index],signature:cardSignature(item)}));
    libraryGrids.set(grid,state);
  }else{
    const active=document.activeElement;
    const next=new Map();
    const wanted=new Set(items.map(item=>item.id));
    for(const [id,entry] of state.nodes)if(!wanted.has(id))entry.node.remove();
    let cursor=grid.firstElementChild;
    for(const item of items){
      const signature=cardSignature(item);
      let entry=state.nodes.get(item.id);
      if(!entry){
        const template=document.createElement("template");template.innerHTML=card(item);
        entry={node:template.content.firstElementChild,signature};
      }else if(entry.signature!==signature){patchCard(entry.node,item);entry.signature=signature;}
      if(entry.node!==cursor)grid.insertBefore(entry.node,cursor);
      else cursor=cursor.nextElementSibling;
      next.set(item.id,entry);
    }
    state.nodes=next;
    if(active?.isConnected&&active!==document.activeElement)active.focus({preventScroll:true});
  }
  paintCollectionSelection(grid);
}

function renderLibraryGrid(grid){
  const hasItems=appState.loaded&&!appState.error&&appState.items.length;
  const virtual=grid.id==="collection-grid"&&hasItems&&appState.items.length>2000;
  if(virtualCollection&&(!virtual||virtualCollection.grid!==grid)){
    virtualCollection.dispose();virtualCollection=null;
  }
  if(virtual){
    cardSizeObserver.disconnect();measuredCard=measuredGrid=null;
    if(!virtualCollection)virtualCollection=new VirtualCollection(grid);
    virtualCollection.update(appState.items);
    return;
  }
  if(!hasItems){
    const markup=collectionBody();
    if(grid.innerHTML!==markup)grid.innerHTML=markup;
    libraryGrids.set(grid,{nodes:new Map()});
  }else reconcileCards(grid,appState.items);
  const contained=grid.id==="collection-grid"&&appState.items.length>200&&Boolean(hasItems);
  grid.classList.toggle("large-collection",contained);
  const first=contained?grid.firstElementChild:null;
  if(first!==measuredCard||grid!==measuredGrid){
    cardSizeObserver.disconnect();measuredCard=first;measuredGrid=first?grid:null;
    if(first){
      grid.style.setProperty("--card-height",`${cardBlockHeight(first)}px`);
      cardSizeObserver.observe(first.querySelector(".card-button"));
    }
  }
}

// Window complete rows, retaining a focused/opened card even outside the window.
// Metadata stays available for SQLite-backed search and native Tab traversal.
class VirtualCollection {
  constructor(grid){
    this.grid=grid;this.items=[];this.indices=new Map();this.frame=0;this.measureFrame=0;this.width=0;
    grid.classList.remove("large-collection");grid.classList.add("virtual-collection");
    this.resize=new ResizeObserver(()=>{
      const width=grid.clientWidth;
      if(width!==this.width){
        this.width=width;cancelAnimationFrame(this.measureFrame);
        this.measureFrame=requestAnimationFrame(()=>{this.measureFrame=0;this.measure(true);});
      }
    });
    this.resize.observe(grid);
  }
  update(items){
    this.items=items;this.indices=new Map(items.map((item,index)=>[item.id,index]));
    if(!this.height){reconcileCards(this.grid,items.slice(0,1));this.measure(false);}
    this.top=gridDocumentTop(this.grid);
    this.render(true);
  }
  measure(preserve){
    if(!this.grid.isConnected||!this.items.length)return;
    const oldStride=this.stride,oldColumns=this.columns;
    const anchor=preserve&&oldStride?Math.max(0,Math.floor((scrollY-this.top)/oldStride))*oldColumns:0;
    const offset=oldStride?Math.max(0,scrollY-this.top)%oldStride:0;
    const style=getComputedStyle(this.grid);
    this.columns=style.gridTemplateColumns.split(" ").length;
    this.gap=parseFloat(style.rowGap);this.columnGap=parseFloat(style.columnGap);
    this.cardWidth=(this.grid.clientWidth-(this.columns-1)*this.columnGap)/this.columns;
    const node=this.grid.querySelector(".media-card:not(.pinned-card)")||this.grid.firstElementChild;
    if(!node)return;
    this.height=cardBlockHeight(node);
    this.stride=this.height+this.gap;this.top=gridDocumentTop(this.grid);
    if(preserve&&oldColumns&&(oldColumns!==this.columns||oldStride!==this.stride)&&scrollY>this.top){
      this.render(true);
      window.scrollTo({top:this.top+Math.floor(anchor/this.columns)*this.stride+offset,behavior:"instant"});
    }
    this.render(true);
  }
  schedule(){
    if(!this.frame)this.frame=requestAnimationFrame(()=>{this.frame=0;if(this.grid.isConnected)this.render();});
  }
  pinnedId(){
    let card=document.activeElement?.closest(".media-card");
    if(!card)card=collectionState.menu?.opener?.closest(".media-card");
    if(!card)for(const dialog of document.querySelectorAll("dialog[open]")){
      card=dialogOpeners.get(dialog)?.closest(".media-card");if(card)break;
    }
    return card&&this.grid.contains(card)?Number(card.querySelector("[data-item]").dataset.item):null;
  }
  render(force=false){
    if(!this.height)return;
    const rows=Math.ceil(this.items.length/this.columns);
    const first=Math.max(0,Math.min(rows-1,Math.floor((scrollY-this.top)/this.stride)-3));
    const last=Math.max(first+1,Math.min(rows,Math.ceil((scrollY+innerHeight-this.top)/this.stride)+3));
    const start=first*this.columns,end=Math.min(this.items.length,last*this.columns),pinned=this.pinnedId();
    const stamp=`${start}:${end}:${pinned}`;
    if(!force&&this.stamp===stamp)return;
    this.stamp=stamp;
    const visible=this.items.slice(start,end),pinIndex=this.indices.get(pinned);
    const outside=pinIndex!==undefined&&(pinIndex<start||pinIndex>=end);
    if(outside){if(pinIndex<start)visible.unshift(this.items[pinIndex]);else visible.push(this.items[pinIndex]);}
    this.grid.style.paddingTop=`${first*this.stride}px`;
    this.grid.style.paddingBottom=`${Math.max(0,(rows-last)*this.stride)}px`;
    reconcileCards(this.grid,visible);
    for(const item of visible){
      const node=libraryGrids.get(this.grid).nodes.get(item.id).node,index=this.indices.get(item.id);
      const isPinned=outside&&item.id===pinned;
      node.classList.toggle("pinned-card",isPinned);
      if(isPinned){node.style.position="absolute";node.style.top=`${Math.floor(index/this.columns)*this.stride}px`;node.style.left=`${index%this.columns*(this.cardWidth+this.columnGap)}px`;node.style.width=`${this.cardWidth}px`;}
      else node.removeAttribute("style");
      node.setAttribute("aria-posinset",String(index+1));node.setAttribute("aria-setsize",String(this.items.length));node.setAttribute("role","listitem");
    }
    this.grid.setAttribute("role","list");
  }
  focus(index,backward){
    const top=this.top+Math.floor(index/this.columns)*this.stride;
    if(top<scrollY+210||top+this.height>scrollY+innerHeight)window.scrollTo({top:Math.max(0,top-220),behavior:"instant"});
    this.render(true);
    const node=libraryGrids.get(this.grid).nodes.get(this.items[index].id)?.node;
    (backward?node?.querySelector(".card-source")||node?.querySelector(".card-button"):node?.querySelector(".card-button"))?.focus({preventScroll:true});
  }
  dispose(){
    cancelAnimationFrame(this.frame);cancelAnimationFrame(this.measureFrame);this.resize.disconnect();
    this.grid.style.removeProperty("padding-top");this.grid.style.removeProperty("padding-bottom");
    this.grid.classList.remove("virtual-collection");this.grid.removeAttribute("role");
    for(const node of this.grid.children){node.removeAttribute("style");node.classList.remove("pinned-card");node.removeAttribute("role");node.removeAttribute("aria-posinset");node.removeAttribute("aria-setsize");}
  }
}

window.addEventListener("scroll",()=>virtualCollection?.schedule(),{passive:true});
window.addEventListener("resize",()=>virtualCollection?.schedule(),{passive:true});
document.addEventListener("focusin",()=>virtualCollection?.schedule());
document.addEventListener("keydown",event=>{
  const view=virtualCollection;
  if(event.key!=="Tab"||!view?.grid.contains(document.activeElement))return;
  const card=document.activeElement.closest(".media-card"),source=card.querySelector(".card-source");
  if((!event.shiftKey&&source&&document.activeElement!==source)||(event.shiftKey&&document.activeElement===source))return;
  const current=view.indices.get(Number(card.querySelector("[data-item]").dataset.item));
  const next=current+(event.shiftKey?-1:1);
  if(next>=0&&next<view.items.length){event.preventDefault();view.focus(next,event.shiftKey);}
});

// Status/cover changes do not alter title ordering. Keep the authoritative saved
// record and reconcile locally; uncertain membership is re-queried from SQLite.
async function refreshSavedItem(saved){
  invalidateCollectionSelection();
  const index=appState.items.findIndex(item=>item.id===saved.id), previous=appState.items[index];
  if(appState.pending||!previous||previous.category!==saved.category||previous.title!==saved.title||previous.release_year!==saved.release_year)return loadItems();
  const dialog=document.querySelector("#detail-dialog"),opener=dialogOpeners.get(dialog);
  const removed=appState.status!=="all"&&(saved.status||"")!==appState.status;
  if(removed){
    appState.items.splice(index,1);appState.total--;
  }else appState.items[index]=saved;
  updateGrid();
  if(removed&&Number(opener?.dataset.item)===saved.id){
    const next=appState.items[Math.min(index,appState.items.length-1)];
    dialogOpeners.set(dialog,document.querySelector(`[data-item="${next?.id}"]`)||document.querySelector("#search")||content);
  }
  return true;
}
