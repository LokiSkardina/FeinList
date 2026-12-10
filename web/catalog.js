"use strict";

const providerNames = {};
let sourceRegistry=[];
function applySourceRegistry(registry){
  if(!Array.isArray(registry))return;
  sourceRegistry=registry;
  for(const source of registry)if(source.provider)providerNames[source.provider]=source.name;
  const groups=new Set(),credits=document.querySelector('#catalog-credits-content');
  credits.innerHTML=registry.filter(source=>{
    if(groups.has(source.credit_group))return false;groups.add(source.credit_group);return true;
  }).map(source=>'<div class="credit-source">'+(source.logo?'<img src="'+escapeHTML(source.logo)+'" alt="'+escapeHTML(source.name)+'" width="88" height="63">':'')+
    '<a href="'+escapeHTML(source.homepage)+'" data-source-provider="'+source.id+'">'+escapeHTML(source.name)+'</a><p>'+escapeHTML(source.attribution)+'</p>'+
    (source.license_url?'<a href="'+escapeHTML(source.license_url)+'" data-source-provider="'+source.id+'-license">'+escapeHTML(source.license)+'</a>':'')+'</div>').join('');
}
function metadataSources(category=null,capability='details'){
  return sourceRegistry.filter(source=>source.enabled&&source.provider&&source.capabilities.includes(capability)&&(!category||source.categories.includes(category)));
}
const catalogState = {generation:0,timer:null,items:[],selected:null,manual:false,category:null,provider:"auto",configuration:null,lastCategory:null};

function resetCatalog() {
  clearTimeout(catalogState.timer);
  catalogState.generation++;
  catalogState.items = []; catalogState.selected = null; catalogState.manual = false;
  document.querySelector("#catalog-preview").hidden = true;
  document.querySelector("#catalog-duplicates").hidden = true;
  document.querySelector("#add-success").hidden = true;
  document.querySelector("#add-name").readOnly = false;
  document.querySelector("#add-year").readOnly = false;
}

function catalogMessage(message,state="idle") {
  const results = document.querySelector("#catalog-results");
  results.dataset.state = state;
  results.setAttribute("aria-busy",String(state === "loading"));
  results.innerHTML = `<p id="catalog-note">${state === "loading" ? '<span class="catalog-spinner" aria-hidden="true"></span>' : ""}${escapeHTML(message)}</p>`;
}

function initCatalog(selectedCategory,editing) {
  resetCatalog();
  catalogState.category = selectedCategory;
  catalogState.provider = "auto";
  document.querySelector('#catalog-provider').innerHTML='<option value="auto">Auto</option>'+metadataSources(selectedCategory,'search').map(source=>'<option value="'+source.provider+'">'+escapeHTML(source.name)+(source.builtin?' · no key':'')+'</option>').join('');
  document.querySelector("#catalog-provider").value = "auto";
  document.querySelector("#catalog-provider-field").hidden = selectedCategory === "game";
  document.querySelector("#catalog-mode-bar").hidden = editing;
  document.querySelector("#catalog-results").hidden = editing;
  document.querySelector("#manual-add").textContent = "Manual entry";
  if (editing) return;
  document.querySelector("#save-item").textContent = "Add manually";
  void refreshCatalogStatus();
}

async function refreshCatalogStatus(searchAfter=false) {
  const generation = catalogState.generation;
  catalogMessage("Checking catalog availability…","loading");
  try {
    const state = await callApi("catalog_status",catalogState.category,catalogState.provider);
    if (generation !== catalogState.generation) return;
    catalogState.configuration = state;
    catalogMessage(state.configured ? `Enter a title. Search in ${state.name}.` : state.message,state.configured ? "idle" : "unavailable");
    if (state.configured && searchAfter && document.querySelector("#add-name").value.trim()) void searchCatalog(generation);
  } catch(error) { if (generation === catalogState.generation) catalogMessage(error.message,"error"); }
}

function catalogResultMarkup(item) {
  const original = item.original_title && item.original_title !== item.title ? `<span class="catalog-original">${escapeHTML(item.original_title)}</span>` : "";
  const destination = item.source_provider === "omdb" ? "IMDb (OMDb data)" : providerNames[item.source_provider];
  return `<div class="catalog-result"><button type="button" class="catalog-result-choice" data-catalog-token="${escapeHTML(item.token)}"><img data-thumbnail="${escapeHTML(item.token)}" src="assets/blank.svg" alt=""><span><strong>${escapeHTML(item.title)}</strong>${original}<small>${item.release_year || text.noYear} · ${escapeHTML((item.type_label))}</small></span></button><a class="catalog-source" href="${escapeHTML(item.source_url)}" data-source-provider="${item.source_provider}" data-source-id="${escapeHTML(item.source_id)}" aria-label="Open ${escapeHTML(item.title)} on ${destination}">${providerNames[item.source_provider]}</a></div>`;
}

async function loadCatalogThumbnails(items,generation) {
  const queue = [...items];
  async function worker() {
    while (queue.length && generation === catalogState.generation) {
      const item = queue.shift();
      try {
        const url = await callApi("catalog_thumbnail",item.token);
        if (generation !== catalogState.generation) return;
        const image = document.querySelector(`[data-thumbnail="${item.token}"]`);
        if (image && url?.startsWith("data:image/")) image.src = url;
      } catch (_) { /* Missing thumbnails never block choosing a work. */ }
    }
  }
  await Promise.all([worker(),worker()]);
}

function renderCatalogResults() {
  document.querySelector("#catalog-results").hidden = false;
  const results = document.querySelector("#catalog-results");
  results.dataset.state = "results"; results.setAttribute("aria-busy","false");
  results.innerHTML = catalogState.items.length ? catalogState.items.map(catalogResultMarkup).join("") : '<p id="catalog-note">No matches found. You can add the work manually.</p>';
  void loadCatalogThumbnails(catalogState.items,catalogState.generation);
}

async function searchCatalog(generation) {
  if (generation !== catalogState.generation || catalogState.manual || editingId !== null) return;
  const query = document.querySelector("#add-name").value.trim();
  if (!query) { catalogMessage("Enter a title to search."); return; }
  catalogMessage("Searching the catalog…","loading");
  try {
    const result = await callApi("search_catalog",catalogState.category,query,catalogState.provider);
    if (generation !== catalogState.generation || !document.querySelector("#add-dialog").open) return;
    catalogState.items = result.items;
    renderCatalogResults();
    if (result.notice) document.querySelector("#catalog-results").insertAdjacentHTML("beforeend",`<p class="catalog-notice">${escapeHTML(result.notice)}</p>`);
  } catch (error) {
    if (generation === catalogState.generation) catalogMessage(error.message,"error");
  }
}

async function selectCatalog(token) {
  if (saving) return;
  const generation = ++catalogState.generation;
  setEditorBusy(true);
  catalogMessage("Loading work details…","loading");
  try {
    const item = await callApi("catalog_details",token);
    if (generation !== catalogState.generation) return;
    catalogState.selected = item;
    document.querySelector("#save-item").textContent = "Add";
    document.querySelector("#catalog-results").hidden = true;
    document.querySelector("#add-name").value = item.title;
    document.querySelector("#add-name").readOnly = true;
    document.querySelector("#add-year").value = item.release_year || "";
    document.querySelector("#add-year").readOnly = true;
    const preview = document.querySelector("#catalog-preview");
    preview.hidden = false;
    preview.innerHTML = `<button type="button" class="secondary-button" id="catalog-back">← Back to results</button><div class="catalog-preview-body"><img src="assets/blank.svg" data-thumbnail="${token}" alt="Cover: ${escapeHTML(item.title)}"><div><h3>${escapeHTML(item.title)}</h3><p class="muted">${escapeHTML(singular[catalogState.category])} · ${item.release_year || text.noYear}</p><p class="catalog-description">${escapeHTML(item.description || text.noDescription)}</p><a class="catalog-source" href="${escapeHTML(item.source_url)}" data-source-provider="${item.source_provider}" data-source-id="${escapeHTML(item.source_id)}">${providerNames[item.source_provider]}</a></div></div>`;
    void loadCatalogThumbnails([item],generation);
  } catch (error) {
    if (generation === catalogState.generation) catalogMessage(error.message,"error");
  } finally { setEditorBusy(false); }
}

async function saveCatalog(linkId=null) {
  if (saving || !catalogState.selected) return;
  setEditorBusy(true);
  document.querySelector("#add-error").textContent = "";
  document.querySelector("#catalog-duplicates").hidden = true;
  try {
    const result = await callApi("import_catalog",catalogState.selected.token,document.querySelector("#add-status").value || null,linkId);
    catalogState.lastCategory = catalogState.category;
    document.querySelector("#add-form").hidden = true;
    document.querySelector("#add-success").hidden = false;
    document.querySelector("#add-success-copy").textContent = result.item.title;
    document.querySelector("#add-success-warning").textContent = result.warning || (linkId ? "Linked to the catalog. Your status and changes were preserved." : "Details and cover are available offline.");
    await loadItems();
    document.querySelector("#add-another").focus();
    toast(linkId ? "Record linked to the catalog" : text.saved);
  } catch (error) {
    if (["already_exists","link_candidate"].includes(error.code)) {
      const panel = document.querySelector("#catalog-duplicates");
      panel.hidden = false;
      panel.innerHTML = `<p>${escapeHTML(error.message)}</p>` + error.duplicates.map((item) => `<div class="catalog-link-choice"><span>${escapeHTML(item.title)} · ${item.release_year || text.noYear}</span>${error.code === "link_candidate" && item.can_link ? `<button type="button" class="secondary-button" data-link-catalog="${item.id}">Link to this record</button>` : `<button type="button" class="text-button" data-existing-item="${item.id}">Open record</button>`}</div>`).join("") + '<p class="muted">Canceling will leave your library unchanged.</p>';
    } else document.querySelector("#add-error").textContent = error.message;
  } finally { setEditorBusy(false); }
}

function detailSourceMarkup(item) {
  return '<span class="detail-source-links">'+detailSourceLinks(item.source_id?[item]:[])+'</span>';
}
function detailSourceLinks(rows){
  const links=rows.filter(row=>providerNames[row.source_provider]&&row.source_id).map(row=>`<a href="${escapeHTML(row.source_url || "#")}" data-source-provider="${row.source_provider}" data-source-id="${escapeHTML(row.source_id)}">${providerNames[row.source_provider]}</a>`);
  return links.length?'<span class="detail-source-label">Sources used:</span><span class="detail-source-list">'+links.join('')+'</span>':'';
}
async function refreshDetailSources(item,view){
  try{
    const [rows,collection]=await Promise.all([callApi("item_sources",item.id),callApi("item_collection",item.id)]),dialog=document.querySelector("#detail-dialog");
    if(dialog.firstElementChild===view&&detailItem?.id===item.id)dialog.querySelector(".detail-source-links").innerHTML=detailSourceLinks(rows)+(collection.locations.length?`<span class="detail-owned"><span class="detail-source-label">Owned on</span><span>${collection.locations.map(escapeHTML).join(" · ")}</span></span>`:"");
  }catch{/* The saved primary source remains available if history cannot be read. */}
}

document.addEventListener("input",(event) => {
  if (event.target.id !== "add-name" || editingId !== null || catalogState.manual) return;
  clearTimeout(catalogState.timer);
  const generation = ++catalogState.generation;
  catalogState.selected = null;
  document.querySelector("#catalog-duplicates").hidden = true;
  if (!event.target.value.trim()) { catalogMessage("Enter a title to search."); return; }
  catalogMessage("Searching the catalog…","loading");
  catalogState.timer = setTimeout(() => { void searchCatalog(generation); },400);
});

document.querySelector("#catalog-provider").addEventListener("change",(event) => {
  if (saving || editingId !== null) return;
  resetCatalog();
  catalogState.provider = event.target.value;
  document.querySelector("#manual-add").textContent = "Manual entry";
  document.querySelector("#save-item").textContent = "Add manually";
  document.querySelector("#catalog-results").hidden = false;
  void refreshCatalogStatus(true);
});

document.addEventListener("click",(event) => {
  const result = event.target.closest("[data-catalog-token]");
  if (result) void selectCatalog(result.dataset.catalogToken);
  const source = event.target.closest("[data-source-provider]");
  if (source) { event.preventDefault(); void callApi("open_source",source.dataset.sourceProvider,source.dataset.sourceId || null,source.getAttribute("href")).catch(error=>toast(error.message)); }
  if (event.target.closest("[data-credits]")) showDialog(document.querySelector("#credits-dialog"));
  if (event.target.closest("#manual-add")) {
    clearTimeout(catalogState.timer); catalogState.generation++;
    catalogState.manual = !catalogState.manual; catalogState.selected = null;
    document.querySelector("#save-item").textContent = "Add manually";
    document.querySelector("#catalog-preview").hidden = true;
    document.querySelector("#add-name").readOnly = false;
    document.querySelector("#add-year").readOnly = false;
    document.querySelector("#catalog-results").hidden = false;
    document.querySelector("#manual-add").textContent = catalogState.manual ? "Return to search" : "Manual entry";
    catalogMessage(catalogState.manual ? "Manual entry. Only a title is required; year and status are optional." : "Enter a title to search.");
    if (!catalogState.manual) void searchCatalog(catalogState.generation);
    document.querySelector("#add-name").focus();
  }
  if (event.target.closest("#catalog-back")) {
    catalogState.generation++; catalogState.selected = null;
    document.querySelector("#save-item").textContent = "Add manually";
    document.querySelector("#catalog-preview").hidden = true;
    document.querySelector("#catalog-duplicates").hidden = true;
    document.querySelector("#add-name").readOnly = false; document.querySelector("#add-year").readOnly = false;
    renderCatalogResults(); document.querySelector("#add-name").focus();
  }
  const link = event.target.closest("[data-link-catalog]");
  if (link) void saveCatalog(Number(link.dataset.linkCatalog));
  const existing = event.target.closest("[data-existing-item]");
  if (existing) { document.querySelector("#add-dialog").close(); void openDetail(existing.dataset.existingItem); }
  if (event.target.closest("#add-another")) {
    document.querySelector("#add-form").reset();
    showAddForm(catalogState.lastCategory);
  }
});

document.querySelector("#add-dialog").addEventListener("close",() => { clearTimeout(catalogState.timer); catalogState.generation++; });
