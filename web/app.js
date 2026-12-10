"use strict";

const text = window.FeinListText;
const { labels, singular, addTitles, statuses } = text;
const categoryRoutes = { movie: "screen/films", series: "screen/series", anime: "screen/anime", cartoon: "screen/animation", game: "games" };
const routeCategories = Object.fromEntries(Object.entries(categoryRoutes).map(([key, value]) => [value, key]));
const statusClasses = { completed: "completed", in_progress: "progress", paused: "later", dropped: "dropped", played:"progress" };
// This is a view cache. All queries, counts and writes come from SQLite via Python.
const appState = { items: [], route: "home", query: "", status: "all", sort: "added", detail: null, total: 0, scopeTotal: 0, libraryTotal: 0, sectionTotals: null, loaded: false, pending: false, error: null, request: 0 };
const numberFormat = new Intl.NumberFormat("en-US");
const content = document.querySelector("#content");
const icon = (name) => `<svg class="icon" aria-hidden="true"><use href="#i-${name}"/></svg>`;
const escapeHTML = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
const artPath = (item) => item.cover_url || "assets/blank.svg";
const screenRoute = () => appState.route === "screen" || appState.route.startsWith("screen/");
const category = () => routeCategories[appState.route];
const dialogOpeners = new WeakMap();
let toastTimer, searchTimer;
let addChoices = [];
let editingId = null;
let detailItem = null;
let saving = false;
let deleting = false;
let openingDetail = false;
let coverBusy = false;

window.feinlistErrors = [];
function recordInterfaceError(value){window.feinlistErrors.push(value);if(window.feinlistErrors.length>100)window.feinlistErrors.shift();}
window.addEventListener("error", (event) => recordInterfaceError(event.message));
window.addEventListener("unhandledrejection", (event) => recordInterfaceError(String(event.reason)));

async function callApi(method, ...args) {
  let result;
  try {
    result = await window.pywebview.api[method](...args);
  } catch (_) {
    throw Object.assign(new Error(text.bridgeError), { code: "bridge_error" });
  }
  if (!result?.ok) throw Object.assign(new Error(result?.error?.message || text.bridgeError), { code: result?.error?.code, duplicates: result?.duplicates || [] });
  return result.data;
}

function statusLabel(value,scope=null) {return value==="paused"&&scope==="game"?"Paused":statuses[value];}
function statusOptions(selected = "", allowAll = false, scope=null) {
  return `${allowAll ? `<option value="all">${text.allStatuses}</option>` : ""}<option value="" ${selected === "" ? "selected" : ""}>${text.noStatus}</option>${Object.entries(text.statuses).filter(([key])=>key!=="played"||scope==="game").map(([key]) => `<option value="${key}" ${selected === key ? "selected" : ""}>${statusLabel(key,scope)}</option>`).join("")}`;
}

function plural(n, forms) {
  return forms[Math.abs(n)===1 ? 0:1];
}

function card(item) {
  const mixedCategories = appState.route === "home" || appState.route === "screen";
  const attribution = item.source_provider === "rawg" && item.source_id ? `<a class="card-source" href="${escapeHTML(item.source_url || "https://rawg.io")}" data-source-provider="rawg" data-source-id="${escapeHTML(item.source_id)}">RAWG</a>` : "";
  return `<article class="media-card"><button class="card-button" draggable="${item.category!=='game'&&screenRoute()}" data-item="${item.id}" aria-label="Open: ${escapeHTML(item.title)}" aria-pressed="false" aria-describedby="collection-selection-help"><div class="cover"><img src="${escapeHTML(artPath(item))}" alt="" loading="lazy" draggable="false">${item.status ? `<span class="status-pill" title="${statusLabel(item.status,item.category)}" aria-label="${statusLabel(item.status,item.category)}"><span class="status-dot status-${statusClasses[item.status]}"></span><span class="status-name">${statusLabel(item.status,item.category)}</span></span>` : ""}<span class="cover-open">${icon("arrow")}</span></div><h3 class="card-title" title="${escapeHTML(item.title)}">${escapeHTML(item.title)}</h3></button><div class="card-meta"><span>${item.release_year || text.noYear}</span>${mixedCategories ? `<span class="meta-sep"></span><span class="card-category">${singular[item.category]}</span>` : ""}${attribution}</div></article>`;
}

function collectionBody() {
  if (appState.error) return `<div class="empty-state library-error"><h2>${text.loadError}</h2><p>${escapeHTML(appState.error)}</p><button class="secondary-button" id="retry-library">${text.retry}</button></div>`;
  if (!appState.loaded) return `<div class="loading">${text.loading}</div>`;
  if (appState.items.length) return appState.items.map(card).join("");
  const empty = appState.scopeTotal === 0 || appState.route === "home";
  return `<div class="empty-state">${icon(empty ? "plus" : "search")}<h2>${empty ? text.emptyTitle : text.nothingFound}</h2><p>${empty ? "Add a work or bring in your existing collection." : text.resetCopy}</p>${empty ? '<div class="empty-actions"><button type="button" class="secondary-button" data-empty-add>Add a work</button><button type="button" class="secondary-button" data-open-import>Import collection</button></div>' : `<button class="secondary-button" id="reset-filters">${text.reset}</button>`}</div>`;
}

function renderHome() {
  content.innerHTML = `<section class="home-layout page-enter">
    <div class="home-intro"><span class="eyebrow">YOUR PERSONAL COLLECTION</span><h1>Great stories. <span>Always close.</span></h1><p class="intro-copy">The things you want to watch. The worlds you want to play.</p><span class="intro-side">A little home for bigger worlds</span></div>
    <div class="portals">
      <a href="#screen" class="portal portal-screen"><img class="portal-art" src="assets/hero-screen.svg" alt="" draggable="false"><span class="portal-number">WATCH<span data-section-total="screen" hidden></span></span><span class="portal-type">${icon("screen")}</span><span class="portal-quote">Every story, a new world</span><div><h2>Screen</h2><p>Movies, series, anime and animation.<br>Everything that leaves a mark.</p></div></a>
      <a href="#games" class="portal portal-games"><img class="portal-art" src="assets/hero-games.svg" alt="" draggable="false"><span class="portal-number">PLAY<span data-section-total="games" hidden></span></span><span class="portal-type">${icon("game")}</span><span class="portal-quote">Beyond the familiar</span><div><h2>Games</h2><p>Worlds you want to return to.<br>Your adventure starts here.</p></div></a>
    </div>
    <section class="home-recent"><div class="section-heading"><h2>In your collection</h2><span class="muted">Recently added stories</span></div><div class="card-grid" id="home-showcase">${collectionBody()}</div></section>
  </section>`;
}

function renderCollection() {
  const games = appState.route === "games";
  const title = text.labels[category()] || "Screen";
  content.innerHTML = `<section class="page-enter">
    <div class="collection-top"><div><span class="eyebrow">${games ? "YOUR ADVENTURES" : "YOUR STORIES"}</span><h1>${title}</h1><p class="intro-copy">${games ? "Worlds to return to. And worlds still waiting to be discovered." : "Great discoveries, favorite scenes and stories that stay with you."}</p></div><span class="collection-total" id="collection-total" hidden><span aria-hidden="true"></span><span class="collection-sr-only"></span></span></div>
    <div class="collection-controls"><div class="toolbar">
      <div class="search-box">${icon("search")}<input type="search" id="search" aria-label="Search in ${title}" placeholder="${games ? "Find a game…" : "Find in " + title + "…"}" value="${escapeHTML(appState.query)}" autocomplete="off"><button class="search-clear" id="clear-search" aria-label="Clear search" ${appState.query ? "" : "hidden"}>${icon("close")}</button></div>
      <div class="select-wrap filter-wrap">${icon("filter")}<select id="status-filter" aria-label="Filter by status">${statusOptions(appState.status, true, games ? "game":null)}</select><span class="select-chevron" aria-hidden="true">${icon("chevron")}</span></div>
      <div class="select-wrap sort-wrap"><select id="sort" aria-label="Sort order"><option value="added">Date added</option><option value="title">Title: A–Z</option><option value="newest">Newest first</option><option value="oldest">Oldest first</option></select><span class="select-chevron" aria-hidden="true">${icon("chevron")}</span></div>
      <button type="button" class="secondary-button" id="find-metadata" aria-haspopup="dialog">Complete information</button>
    </div>${!games ? `<nav class="category-tabs" aria-label="Screen categories"><a href="#screen" ${!category() ? 'aria-current="page"' : ""}>All</a>${Object.entries(text.labels).filter(([key]) => key !== "game").map(([key, label]) => `<a href="#${categoryRoutes[key]}" ${category() === key ? 'aria-current="page"' : ""}>${label}</a>`).join("")}</nav>` : ""}
      <div class="results-line"><span id="result-count" aria-live="polite" hidden></span><span id="collection-selection-count" class="collection-selection-count" hidden></span></div>
    </div><div class="card-grid" id="collection-grid"></div>
  </section>`;
  document.querySelector("#status-filter").value = appState.status;
  document.querySelector("#sort").value = appState.sort;
  updateGrid();
}

function updateLibraryCounts() {
  const ready = appState.loaded && !appState.error;
  if (appState.route === "home") {
    for (const label of content.querySelectorAll("[data-section-total]")) {
      const total = appState.sectionTotals?.[label.dataset.sectionTotal];
      label.hidden = !ready || total == null;
      label.textContent = label.hidden ? "" : ` / ${numberFormat.format(total)}`;
    }
    return;
  }
  const heading = document.querySelector("#collection-total");
  const count = document.querySelector("#result-count");
  const forms = text.counts[category() || "all"];
  const scopeTotal = numberFormat.format(appState.scopeTotal);
  heading.hidden = !ready;
  heading.firstElementChild.textContent = ready ? scopeTotal : "";
  heading.lastElementChild.textContent = ready ? `${scopeTotal} ${plural(appState.scopeTotal, forms)} in total` : "";
  count.hidden = !ready || (!appState.query.trim() && appState.status === "all");
  count.textContent = count.hidden ? "" : `${numberFormat.format(appState.total)} ${plural(appState.total, forms)}`;
}

function updateGrid() {
  const grid = document.querySelector("#collection-grid") || document.querySelector("#home-showcase");
  if (!grid) return;
  collectionViewUpdated();
  renderLibraryGrid(grid);
  updateLibraryCounts();
  const clear = document.querySelector("#clear-search");
  if (clear) clear.hidden = !appState.query;
}

function libraryViewFilters() {
  return appState.route === "home"
    ? { limit: 6, sort: "added", summary: true, section_totals: true }
    : { category: category() || "screen", query: appState.query, status: appState.status, sort: appState.sort, summary: true };
}

function applyLibraryView(data) {
  Object.assign(appState, {
    items: data.items, total: data.total, scopeTotal: data.scope_total,
    libraryTotal: data.library_total, sectionTotals: data.section_totals ?? null,
  });
}

let libraryReading=false, queuedLibraryRead=null;
function loadItems() {
  invalidateCollectionSelection();
  clearTimeout(searchTimer);
  const request = ++appState.request;
  appState.pending = true;
  content.setAttribute("aria-busy", "true");
  const filters = libraryViewFilters();
  return new Promise(resolve=>{
    queuedLibraryRead?.resolve(false);
    queuedLibraryRead={request,filters,resolve};
    if(!libraryReading)void drainLibraryReads();
  });
}

async function drainLibraryReads(){
  libraryReading=true;
  try{
    while(queuedLibraryRead){
      const job=queuedLibraryRead;queuedLibraryRead=null;
      try{
        const data=await callApi("get_library",job.filters);
        if(job.request===appState.request){
          applyLibraryView(data);
          appState.loaded=true;appState.error=null;
          document.querySelector("#open-add").disabled=false;
        }
      }catch(error){
        if(job.request===appState.request){appState.error=error.message;document.querySelector("#open-add").disabled=true;}
      }
      const current=job.request===appState.request;
      if(current){appState.pending=false;content.setAttribute("aria-busy","false");updateGrid();}
      job.resolve(current&&!appState.error);
    }
  }finally{libraryReading=false;}
}

const routePositions=new Map();
const routePositionKey=()=>JSON.stringify([appState.route,appState.query,appState.status,appState.sort]);
async function route() {
  invalidateCollectionSelection();
  clearTimeout(searchTimer);
  if(appState.loaded&&!appState.pending){
    routePositions.set(routePositionKey(),scrollY);
    if(routePositions.size>32)routePositions.delete(routePositions.keys().next().value);
  }
  const previousGroup = screenRoute() ? "screen" : appState.route;
  const requested = location.hash.slice(1) || "home";
  const allowed = ["home", "screen", ...Object.values(categoryRoutes)];
  appState.route = allowed.includes(requested) ? requested : "home";
  const group = screenRoute() ? "screen" : appState.route;
  if (previousGroup !== group) { appState.query = ""; appState.status = "all"; appState.sort = "added"; }
  Object.assign(appState, { items: [], loaded: false, error: null });
  for (const link of document.querySelectorAll("[data-nav]")) {
    if (link.dataset.nav === group) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  updateNavigationPill();
  content.classList.toggle("home-page", appState.route === "home");
  if (appState.route === "home") renderHome(); else renderCollection();
  const position=routePositions.get(routePositionKey())||0;
  window.scrollTo({top:0,behavior:"instant"});
  const loaded=await loadItems();
  if(loaded){window.scrollTo({top:position,behavior:"instant"});virtualCollection?.render(true);}
  return loaded;
}

function updateNavigationPill() {
  const nav=document.querySelector('.main-nav'),active=nav.querySelector('[aria-current="page"]');
  if(!active)return;
  nav.style.setProperty('--nav-left',active.offsetLeft+'px');
  nav.style.setProperty('--nav-width',active.offsetWidth+'px');
  nav.classList.add('has-indicator');
}
const navigationObserver=new ResizeObserver(updateNavigationPill);
navigationObserver.observe(document.querySelector('.main-nav'));
for(const link of document.querySelectorAll('[data-nav]'))navigationObserver.observe(link);

function showDialog(dialog) {
  if(typeof cancelCollectionGesture==="function"){
    cancelCollectionGesture(true);endCollectionDrag();collectionGesture.suppressClick=false;
  }
  closeCollectionMenu(false);
  if(dialog.matches('.confirm-dialog,.settings-dialog'))getSelection()?.removeAllRanges();
  dialogOpeners.set(dialog, document.activeElement);
  dialog.showModal();
}

function renderDetail(item) {
  detailItem = item;
  appState.detail = item.id;
  const distinctOriginal=item.original_title&&item.original_title.normalize("NFKC").trim().toLowerCase()!==item.title.normalize("NFKC").trim().toLowerCase();
  const genre = Array.isArray(item.genres) ? item.genres.join(", ") : "";
  document.querySelector("#detail-dialog").innerHTML = `<div class="detail-close"><button class="icon-button modal-close" data-close="detail-dialog" aria-label="Close details">${icon("close")}</button></div><div class="detail-layout"><div class="detail-cover-frame"><img src="${escapeHTML(artPath(item))}" class="detail-cover" alt="Cover: ${escapeHTML(item.title)}"><button class="${item.has_cover ? "secondary-button cover-edit-trigger" : "secondary-button cover-add-trigger"}" id="detail-cover-toggle" aria-label="${item.has_cover ? "Manage cover" : text.addCover}" title="${item.has_cover ? "Manage cover" : text.addCover} · ${('JPG, PNG, WebP · up to 10 MB')}" aria-haspopup="menu" aria-expanded="false">${icon(item.has_cover ? "edit" : "plus")}${item.has_cover ? "Manage cover" : text.addCover}</button><div class="cover-menu" id="detail-cover-menu" role="menu" hidden><button type="button" role="menuitem" id="detail-cover-replace">Choose image from computer</button><button type="button" role="menuitem" id="detail-cover-find">Find official cover</button>${posterVariantMenu(item)}</div></div><div class="detail-content"><span class="eyebrow">${singular[item.category]}</span><h2 id="detail-title">${escapeHTML(item.title)}</h2>${distinctOriginal ? `<p class="original-title">${escapeHTML(item.original_title)}</p>` : ""}<div class="detail-tags"><span class="detail-year">${item.release_year || text.noYear}</span>${genre ? `<span class="detail-genres">${escapeHTML(genre)}</span>` : ""}</div><p class="detail-description" tabindex="0" aria-label="Description">${escapeHTML(item.description || text.noDescription)}</p><div class="detail-status-field"><label class="status-label" for="detail-status">Collection status</label><span class="select-wrap"><select id="detail-status">${statusOptions(item.status || "",false,item.category)}</select><span class="select-chevron" aria-hidden="true">${icon("chevron")}</span></span></div><p id="detail-error" class="form-error" role="alert"></p><div class="detail-actions"><div class="detail-edit-actions"><button class="secondary-button" id="edit-item">Edit</button></div><button class="icon-button delete-icon" id="delete-item" aria-label="Remove work" title="Remove work">${icon("trash")}</button></div><div class="detail-source"></div></div></div>`;
  document.querySelector("#detail-dialog .detail-source").innerHTML=detailSourceMarkup(item);
  void refreshDetailSources(item,document.querySelector("#detail-dialog").firstElementChild);
}

async function openDetail(id) {
  if (openingDetail || document.querySelector("#detail-dialog").open) return;
  openingDetail = true;
  try {
    const item = await callApi("get_item", id);
    renderDetail(item);
    const dialog=document.querySelector("#detail-dialog");
    showDialog(dialog);
    // Native autofocus may scroll to the cover action at the bottom of a
    // tall poster. A newly opened work should begin with its title and Close.
    dialog.querySelector('.modal-close').focus({preventScroll:true});
    dialog.scrollTop=0;
  } catch (error) { toast(error.message, 6500); }
  finally { openingDetail = false; }
}

function resetEditor() {
  resetCatalog();
  document.querySelector("#add-form").reset();
  document.querySelector("#add-year").setCustomValidity("");
  document.querySelector("#add-error").textContent = "";
  document.querySelector("#duplicate-warning").hidden = true;
}

function openAdd() {
  if (saving || document.querySelector("#open-add").disabled) return;
  editingId = null;
  resetEditor();
  document.querySelector("#editor-eyebrow").textContent = "NEW STORY";
  document.querySelector("#save-item").textContent = "Add";
  const knownCategory = category();
  addChoices = knownCategory ? [knownCategory] : Object.keys(labels).filter((key) => !screenRoute() || key !== "game");
  if (knownCategory) showAddForm(knownCategory); else showCategoryPicker();
  showDialog(document.querySelector("#add-dialog"));
  document.querySelector(knownCategory ? "#add-name" : "[data-add-category]").focus();
}

function showCategoryPicker() {
  resetCatalog();
  document.querySelector("#add-title").textContent = "What shall we add?";
  document.querySelector("#add-form").hidden = true;
  document.querySelector("#add-category-step").hidden = false;
  document.querySelector("#add-category-choices").innerHTML = addChoices.map((key) => `<button type="button" class="category-choice" data-add-category="${key}">${icon(key === "game" ? "game" : "screen")}<span>${singular[key]}</span></button>`).join("");
}

function showAddForm(selectedCategory) {
  if (!addChoices.includes(selectedCategory)) return;
  document.querySelector("#add-title").textContent = editingId ? text.editTitle : addTitles[selectedCategory];
  document.querySelector("#add-category-step").hidden = true;
  document.querySelector("#add-form").hidden = false;
  document.querySelector("#add-category").value = selectedCategory;
  const status=document.querySelector("#add-status");
  status.innerHTML=statusOptions(status.value||"",false,selectedCategory);
  document.querySelector("#add-category-label").innerHTML = `${icon(selectedCategory === "game" ? "game" : "screen")}${singular[selectedCategory]}`;
  const editing = editingId !== null;
  document.querySelector(".add-context").hidden = editing;
  document.querySelector("#change-add-category").hidden = editing || addChoices.length === 1;
  document.querySelector("#edit-category-field").hidden = !editing;
  document.querySelector("#edit-category").disabled = !editing;
  document.querySelector("#edit-category").value = selectedCategory;
  document.querySelector("#editor-extra").hidden = !editing;
  document.querySelector("#catalog-results").hidden = editing;
  initCatalog(selectedCategory,editing);
  refreshEditorMetadataAction();
  document.querySelector("#add-error").textContent = "";
  document.querySelector("#duplicate-warning").hidden = true;
  document.querySelector("#add-name").focus();
}

function openEditor() {
  if (!detailItem) return;
  resetEditor();
  editingId = detailItem.id;
  addChoices = Object.keys(labels);
  document.querySelector("#editor-eyebrow").textContent = "YOUR COLLECTION";
  document.querySelector("#save-item").textContent = "Save";
  showAddForm(detailItem.category);
  document.querySelector("#add-name").value = detailItem.title;
  document.querySelector("#add-year").value = detailItem.release_year || "";
  document.querySelector("#add-status").value = detailItem.status || "";
  document.querySelector("#edit-description").value = detailItem.description || "";
  refreshEditorMetadataAction();
  showDialog(document.querySelector("#add-dialog"));
  document.querySelector("#add-name").focus();
}

function setEditorBusy(busy) {
  saving = busy;
  for (const element of document.querySelectorAll("#add-dialog button, #add-dialog input, #add-dialog select, #add-dialog textarea")) element.disabled = busy;
  if (editingId === null) document.querySelector("#edit-category").disabled = true;
}

async function saveForm(allowDuplicate = false) {
  const form = document.querySelector("#add-form");
  sanitizeYear();
  if (saving || !form.reportValidity()) return;
  if (editingId === null && catalogState.selected) { await saveCatalog(); return; }
  const data = new FormData(form);
  const selectedCategory = data.get("category");
  const title = data.get("title").trim();
  const errorElement = document.querySelector("#add-error");
  errorElement.textContent = "";
  if (!title) { errorElement.textContent = text.requiredTitle; return; }
  if (!addChoices.includes(selectedCategory)) return;
  const fields = { title, category: selectedCategory, release_year: data.get("year") ? Number(data.get("year")) : null, status: data.get("status") || null };
  const wasEditing = editingId !== null;
  const previousCategory = detailItem?.category;
  if (wasEditing) fields.description = document.querySelector("#edit-description").value;
  if (wasEditing) for (const key of Object.keys(fields)) if (fields[key] === detailItem[key]) delete fields[key];
  setEditorBusy(true);
  try {
    const saved = wasEditing ? await callApi("update_item", editingId, fields, allowDuplicate) : await callApi("add_item", fields, allowDuplicate);
    if (wasEditing) renderDetail(saved);
    document.querySelector("#add-dialog").close();
    if (wasEditing) {
      await refreshSavedItem(saved);
    } else {
      appState.query = ""; appState.status = "all"; appState.sort = "added";
      const next = categoryRoutes[saved.category];
      if (location.hash === `#${next}`) await route(); else location.hash = next;
    }
    toast(wasEditing && previousCategory !== saved.category ? text.moved.replace("{category}", labels[saved.category]) : wasEditing ? text.updated : text.saved);
  } catch (error) {
    if (error.code === "duplicate") {
      document.querySelector("#duplicate-message").textContent = text.duplicate + " " + error.duplicates.map((item) => `${item.title}${item.release_year ? ` (${item.release_year})` : ""}`).join("; ");
      document.querySelector("#duplicate-warning").hidden = false;
    } else errorElement.textContent = error.message;
  } finally { setEditorBusy(false); }
}

function hideCoverMenu() {
  const menu = document.querySelector("#detail-cover-menu");
  if (menu) menu.hidden = true;
  document.querySelector("#detail-cover-toggle")?.setAttribute("aria-expanded", "false");
}

function toggleCoverMenu() {
  const menu = document.querySelector("#detail-cover-menu");
  menu.hidden = !menu.hidden;
  document.querySelector("#detail-cover-toggle").setAttribute("aria-expanded", String(!menu.hidden));
  if (!menu.hidden) menu.querySelector("button").focus();
}

async function changeDetailCover(remove = false) {
  if (coverBusy || !detailItem) return;
  const id = detailItem.id;
  let selection = null;
  coverBusy = true;
  hideCoverMenu();
  const disabledState = new Map([...document.querySelectorAll("#detail-dialog button, #detail-dialog select")].map(button => [button, button.disabled]));
  for (const button of disabledState.keys()) button.disabled = true;
  try {
    if (!remove) {
      selection = await callApi("choose_cover");
      if (!selection) return;
    }
    const saved = remove ? await callApi("remove_custom_cover",id) : await callApi("set_cover", id, selection?.token || null, false);
    renderDetail(saved);
    await refreshSavedItem(saved);
    document.querySelector("#detail-cover-toggle").focus({ preventScroll: true });
    toast(remove ? text.coverRemoved : text.coverAdded);
  } catch (error) {
    document.querySelector("#detail-error").textContent = error.message;
    if (selection?.token) void callApi("discard_cover", selection.token).catch(() => {});
  } finally {
    coverBusy = false;
    // A rerender creates new controls with their own availability; restore only the old ones.
    for (const [button, disabled] of disabledState) button.disabled = disabled;
  }
}

async function saveStatus(select) {
  if (!detailItem) return;
  const id = detailItem.id;
  const previous = detailItem.status || "";
  const errorElement = document.querySelector("#detail-error");
  errorElement.textContent = "";
  select.disabled = true;
  const actions = [...document.querySelectorAll("#edit-item, #delete-item, #detail-cover-toggle")];
  for (const action of actions) action.disabled = true;
  try {
    const saved = await callApi("set_status", id, select.value || null);
    if (appState.detail === id) detailItem = saved;
    await refreshSavedItem(saved);
  } catch (error) {
    select.value = previous;
    errorElement.textContent = error.message;
  } finally {
    select.disabled = false;
    for (const action of actions) action.disabled = false;
  }
}

function confirmDelete() {
  if (!detailItem) return;
  document.querySelector("#delete-copy").textContent = detailItem.title;
  document.querySelector("#delete-error").textContent = "";
  showDialog(document.querySelector("#delete-dialog"));
}

async function deleteItem() {
  if (deleting || !detailItem) return;
  deleting = true;
  const id = detailItem.id;
  const focusIndex=Math.max(0,appState.items.findIndex(item=>item.id===id)),deletionRoute=appState.route;
  for (const button of document.querySelectorAll("#delete-dialog button")) button.disabled = true;
  try {
    await callApi("delete_item", id, true);
    document.querySelector("#delete-dialog").close();
    document.querySelector("#detail-dialog").close();
    detailItem = null;
    appState.detail = null;
    await loadItems();
    if(appState.route===deletionRoute){
      const next=appState.items[Math.min(focusIndex,appState.items.length-1)];
      (document.querySelector(`[data-item="${next?.id}"]`)||document.querySelector("#search")||content).focus({preventScroll:true});
    }
    toast(text.deleted);
  } catch (error) { document.querySelector("#delete-error").textContent = error.message; }
  finally {
    deleting = false;
    for (const button of document.querySelectorAll("#delete-dialog button")) button.disabled = false;
  }
}

function toast(message, duration = 3500) {
  clearTimeout(toastTimer);
  const element = document.querySelector("#toast");
  element.textContent = message;
  element.classList.add("visible");
  toastTimer = setTimeout(() => element.classList.remove("visible"), duration);
}

document.addEventListener("click", (event) => {
  const close = event.target.closest("[data-close]");
  if (close) document.getElementById(close.dataset.close).close();
  const cardButton = event.target.closest("[data-item]");
  if (cardButton) void openDetail(cardButton.dataset.item);
  if (event.target.closest("[data-empty-add]")) openAdd();
  if (event.target.closest("#open-add")) openAdd();
  if (event.target.closest("#edit-item")) openEditor();
  if (event.target.closest("#detail-cover-toggle")) toggleCoverMenu();
  if (event.target.closest("#detail-cover-find") && !coverBusy) { hideCoverMenu(); void openMatching([detailItem.id],null,false,true,"cover"); }
  if (event.target.closest("#detail-cover-replace")) void changeDetailCover();
  if (event.target.closest("#detail-cover-remove")) void changeDetailCover(true);
  if (!event.target.closest(".detail-cover-frame")) hideCoverMenu();
  if (event.target.closest("#delete-item")) confirmDelete();
  if (event.target.closest("#confirm-delete")) void deleteItem();
  if (event.target.closest("#confirm-duplicate")) void saveForm(true);
  if (event.target.closest("#retry-library")) void loadItems();
  const categoryChoice = event.target.closest("[data-add-category]");
  if (categoryChoice) showAddForm(categoryChoice.dataset.addCategory);
  if (event.target.closest("#change-add-category")) {
    showCategoryPicker();
    document.querySelector("[data-add-category]").focus();
  }
  if (event.target.closest("#reset-filters")) {
    appState.query = ""; appState.status = "all";
    document.querySelector("#search").value = "";
    document.querySelector("#status-filter").value = "all";
    void loadItems();
  }
  if (event.target.closest("#clear-search")) {
    appState.query = "";
    document.querySelector("#search").value = "";
    document.querySelector("#search").focus();
    void loadItems();
  }
});

document.addEventListener("input", (event) => {
  if (event.target.id === "search") {
    appState.query = event.target.value;
    appState.request++;
    appState.pending=true;
    content.setAttribute("aria-busy","true");
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => { void loadItems(); }, 160);
  }
  if (event.target.closest("#add-form")) document.querySelector("#duplicate-warning").hidden = true;
});
document.addEventListener("change", (event) => {
  if (event.target.id === "edit-category") {
    const status=document.querySelector("#add-status");
    if(status.value==="played"&&event.target.value!=="game"){
      event.target.value="game";document.querySelector("#add-error").textContent="Choose another status before moving a played game to Screen.";return;
    }
    document.querySelector("#add-category").value=event.target.value;
    status.innerHTML=statusOptions(status.value||"",false,event.target.value);
  }
  if (event.target.id === "status-filter") { appState.status = event.target.value; void loadItems(); }
  if (event.target.id === "sort") { appState.sort = event.target.value; void loadItems(); }
  if (event.target.id === "detail-status") void saveStatus(event.target);
  if (event.target.closest("#add-form")) document.querySelector("#duplicate-warning").hidden = true;
});
document.querySelector("#add-form").addEventListener("submit", (event) => { event.preventDefault(); void saveForm(); });

for (const dialog of document.querySelectorAll("dialog")) {
  const isBusy = () => (dialog.id === "collection-delete-dialog" && collectionState.busy) || (dialog.id === "add-dialog" && saving) || (dialog.id === "delete-dialog" && deleting) || (dialog.id === "detail-dialog" && coverBusy) || (dialog.id === "settings-dialog" && (settingsState.busy || transferState.busy)) || (dialog.id === "transfer-dialog" && transferState.busy) || (dialog.id === "steam-dialog" && steamState.busy);
  dialog.addEventListener("cancel", (event) => { if (isBusy()) event.preventDefault(); });
  dialog.addEventListener("click", (event) => {
    const rect = dialog.getBoundingClientRect();
    if (!isBusy() && event.target === dialog && (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom)) dialog.close();
  });
  dialog.addEventListener("close", () => {
    if(dialog.matches('.confirm-dialog,.settings-dialog'))getSelection()?.removeAllRanges();
    const opener = dialogOpeners.get(dialog);
    if (opener?.isConnected) opener.focus({ preventScroll: true });
    else {
      const parent = [...document.querySelectorAll("dialog[open]")].at(-1);
      (parent?.querySelector("button") || content).focus({ preventScroll: true });
    }
  });
}

document.addEventListener("keydown", (event) => {
  const modal=[...document.querySelectorAll('dialog[open]')].at(-1);
  if((event.ctrlKey||event.metaKey)&&(event.code==='KeyA'||event.key.toLowerCase()==='a')&&modal?.matches('.confirm-dialog,.settings-dialog')&&!event.target.closest?.('input,textarea,[contenteditable="true"]')){
    // Chromium can otherwise select inert background text and reveal it when
    // a top-layer dialog closes. Editors keep their native Select All.
    event.preventDefault();getSelection()?.removeAllRanges();return;
  }
  const menu = document.querySelector("#detail-cover-menu:not([hidden])");
  if (menu && ["Escape", "ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
    event.preventDefault();
    if (event.key === "Escape") { hideCoverMenu(); document.querySelector("#detail-cover-toggle").focus(); }
    else {
      const buttons = [...menu.querySelectorAll("button:not(:disabled)")];
      const index = buttons.indexOf(document.activeElement);
      const next = event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1 : (index + (event.key === "ArrowUp" ? -1 : 1) + buttons.length) % buttons.length;
      buttons[next].focus();
    }
    return;
  }
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "f" && document.querySelector("#search") && !document.querySelector("dialog[open]")) {
    event.preventDefault(); document.querySelector("#search").focus();
  }
});

if (window.matchMedia("(hover: hover) and (prefers-reduced-motion: no-preference)").matches) {
  let tiltFrame=0, pointer=null, tilted=null;
  content.addEventListener("pointermove", (event) => {
    const button=event.target.closest(".card-button");
    if(!button)return;
    pointer={button,x:event.clientX,y:event.clientY};
    if(!tiltFrame)tiltFrame=requestAnimationFrame(()=>{
      tiltFrame=0;
      if(!pointer?.button.isConnected)return;
      const {button,x,y}=pointer,cover=button.querySelector(".cover");
      // The stationary button supplies the origin; aspect ratio supplies height.
      const rect=button.getBoundingClientRect(),height=rect.width*1.5;
      if(tilted&&tilted!==cover){tilted.style.removeProperty("--rx");tilted.style.removeProperty("--ry");}
      tilted=cover;
      cover.style.setProperty("--rx",`${-(y-rect.top-height/2)/height*6}deg`);
      cover.style.setProperty("--ry",`${(x-rect.left-rect.width/2)/rect.width*7}deg`);
    });
  });
  content.addEventListener("pointerout", (event) => {
    const button = event.target.closest(".card-button");
    if (button && !button.contains(event.relatedTarget)) {
      if(pointer?.button===button){pointer=null;cancelAnimationFrame(tiltFrame);tiltFrame=0;}
      button.querySelector(".cover").style.removeProperty("--rx");
      button.querySelector(".cover").style.removeProperty("--ry");
    }
  });
}

document.addEventListener("error", (event) => {
  if (event.target instanceof HTMLImageElement && !event.target.src.endsWith("/assets/blank.svg")) event.target.src = "assets/blank.svg";
}, true);
window.addEventListener("hashchange", () => { void route(); });

const bridgeReady = window.pywebview?.api?.get_library ? Promise.resolve() : new Promise((resolve) => window.addEventListener("pywebviewready", resolve, { once: true }));
document.querySelector("#open-add").disabled = true;
document.addEventListener("DOMContentLoaded",()=>{void bridgeReady.then(async () => { await initializePreferences(); await route(); window.feinlistReady = true; });},{once:true});


// A year is optional, but typing and paste never produce more than four digits.
const yearInput=document.querySelector("#add-year");
function sanitizeYear() {
  yearInput.value=yearInput.value.replace(/\D/g,"").slice(0,4);
  const value=yearInput.value;
  yearInput.setCustomValidity(!value || (/^[0-9]{4}$/.test(value)&&Number(value)>=1800&&Number(value)<=2100) ? "" : ("Enter a year from 1800 to 2100 or leave it blank."));
}
yearInput.addEventListener("input",sanitizeYear);
yearInput.addEventListener("paste",event=>{
  if(yearInput.readOnly||yearInput.disabled||!event.clipboardData)return;
  event.preventDefault();
  const start=yearInput.selectionStart??yearInput.value.length,end=yearInput.selectionEnd??start;
  const pasted=event.clipboardData.getData("text").replace(/\D/g,"");
  yearInput.value=(yearInput.value.slice(0,start)+pasted+yearInput.value.slice(end)).slice(0,4);
  sanitizeYear();yearInput.setSelectionRange(Math.min(start+pasted.length,4),Math.min(start+pasted.length,4));
  yearInput.dispatchEvent(new Event("input",{bubbles:true}));
});

document.querySelector("#add-name").addEventListener("invalid",event=>{if(!event.target.value.trim())event.target.setCustomValidity(text.requiredTitle);});
document.querySelector("#add-name").addEventListener("input",event=>event.target.setCustomValidity(""));
