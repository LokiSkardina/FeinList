(async () => {
  const checks = [];
  const assert = (condition, message) => { if (!condition) throw new Error(message); checks.push(message); };
  const wait = (ms = 30) => new Promise((resolve) => setTimeout(resolve, ms));
  async function until(predicate, label, timeout = 8000) {
    const end = Date.now() + timeout;
    while (Date.now() < end) { if (predicate()) return; await wait(); }
    throw new Error(`Timed out: ${label}`);
  }
  async function settled() { await until(() => appState.loaded && !appState.pending && !appState.error, "library query"); }
  async function go(hash) { location.hash = hash; await wait(); await settled(); }
  async function change(selector, value, event = "change") {
    const before = appState.request;
    const element = document.querySelector(selector);
    element.value = value;
    element.dispatchEvent(new Event(event, { bubbles: true }));
    if (["search", "status-filter", "sort"].includes(element.id)) {
      await until(() => appState.request > before, "filter request started");
      await settled();
    }
  }
  const openAddFromHeader = () => { const button = document.querySelector("#open-add"); button.focus(); button.click(); };
  async function add(route, selected, title, year, status) {
    await go(route);
    openAddFromHeader();
    if (!document.querySelector("#add-category-step").hidden) document.querySelector(`[data-add-category="${selected}"]`).click();
    await change("#add-name", title, "input");
    await change("#add-year", year || "", "input");
    await change("#add-status", status || "");
    document.querySelector("#add-form").requestSubmit();
    await until(() => !saving && !document.querySelector("#add-dialog").open, "add completed");
    await wait(); await settled();
    const saved = (await callApi("get_library", { category: selected })).items.find((item) => item.title === title);
    assert(Boolean(saved), `SQLite add from ${route}: ${selected}`);
    return saved;
  }
  try {
    await settled();
    const baselineResources = new Set(performance.getEntriesByType("resource").map((entry) => entry.name));
    const externalResource = (entry) => { const url = new URL(entry.name, location.href); return ["http:", "https:"].includes(url.protocol) && url.origin !== location.origin && !["127.0.0.1", "localhost"].includes(url.hostname); };
    // Some Windows installations inject content scripts (here AdGuard) before
    // the app starts. Report their hosts separately; do not alter OS settings.
    const environmentHosts = [...new Set(performance.getEntriesByType("resource").filter(externalResource).map((entry) => new URL(entry.name).hostname))];
    // Block browser network APIs for the entire CRUD run. Native pywebview RPC
    // and the existing loopback asset server continue to work offline.
    window.fetch = async () => { throw new Error("Network disabled by the offline UI test"); };
    XMLHttpRequest.prototype.open = () => { throw new Error("Network disabled by the offline UI test"); };
    window.WebSocket = class { constructor() { throw new Error("Network disabled by the offline UI test"); } };
    assert((await callApi("get_library")).library_total === 0, "First launch has an empty SQLite library");
    assert(document.querySelectorAll(".portal").length === 2 && document.querySelector("#home-showcase .empty-state"), "Empty home preserves both illustrated sections");
    assert(document.querySelector(".portal-screen .portal-number").textContent.trim() === "WATCH / 0" && document.querySelector(".portal-games .portal-number").textContent.trim() === "PLAY / 0", "Empty Home shows zero for both sections");
    assert(document.querySelectorAll(".media-card").length === 0 && !/демо|demo collection/i.test(document.body.innerText), "Normal UI has no demo records or labels");
    assert(document.querySelectorAll("#open-add").length === 1 && document.querySelector(".app-header #open-add"), "Contextual Add remains a single header button");
    assert(!document.querySelector("footer, .portal-arrow"), "Approved home composition stays intact");
    const emptyHome=document.querySelector("[data-empty-add]");
    emptyHome.focus();emptyHome.click();
    assert(document.querySelector("#add-dialog").open&&document.querySelectorAll("[data-add-category]").length===5,"The empty Home area opens the existing category picker");
    document.querySelector("#add-dialog").close();await wait();

    openAddFromHeader();
    assert(document.querySelectorAll("[data-add-category]").length === 5, "Home Add offers five categories");
    document.querySelector('[data-add-category="movie"]').click();
    await change("#add-name", "Несохранённый черновик", "input");
    document.querySelector("#change-add-category").click();
    document.querySelector('[data-add-category="game"]').click();
    assert(document.querySelector("#add-name").value === "Несохранённый черновик", "Category change preserves a draft");
    document.querySelector('#add-dialog [data-close]').click();
    await wait();
    assert((await callApi("get_library")).total === 0 && document.activeElement.id === "open-add", "Cancel does not write and returns focus");

    for (const route of ["screen", "screen/films", "screen/series", "screen/anime", "screen/animation", "games"]) {
      await go(route);
      assert(document.querySelector(".empty-state") && appState.total === 0, `Empty category works: ${route}`);
      assert(document.querySelector("#collection-total [aria-hidden]").textContent === "0" && document.querySelector("#result-count").hidden, `Empty category shows one total: ${route}`);
      assert(document.querySelector(".toolbar > .sort-wrap + #find-metadata"), `Complete information follows sorting: ${route}`);
      const emptyArea=document.querySelector("[data-empty-add]");
      assert(emptyArea?.tabIndex===0&&getComputedStyle(emptyArea).cursor==="pointer",`Empty area is a keyboard-accessible action: ${route}`);
      for(const key of ["Enter"," "]){
        emptyArea.focus();emptyArea.dispatchEvent(new KeyboardEvent("keydown",{key,bubbles:true,cancelable:true}));
        const known=routeCategories[route];
        assert(document.querySelector("#add-dialog").open&&(known?document.querySelector("#add-category").value===known:document.querySelectorAll("[data-add-category]").length===4),`Empty area ${key===" "?"Space":"Enter"} opens contextual Add: ${route}`);
        document.querySelector("#add-dialog").close();await wait();
      }
      emptyArea.click();
      assert(document.querySelector("#add-dialog").open,`Clicking the entire empty area opens Add: ${route}`);
      document.querySelector("#add-dialog").close();await wait();
      openAddFromHeader();
      const selected = routeCategories[route];
      if (selected) assert(document.querySelector("#add-category").value === selected && document.querySelector("#add-category-step").hidden && document.querySelector("#change-add-category").hidden, `Known category is not asked again: ${route}`);
      else assert(document.querySelectorAll("[data-add-category]").length === 4 && !document.querySelector('[data-add-category="game"]'), "Screen All offers only screen categories");
      document.querySelector('#add-dialog [data-close]').click();
    }
    assert(!document.querySelector(".category-tabs"), "Games still have no platform subdivisions");

    const movie = await add("home", "movie", "Дюна: Часть вторая", 2024, "in_progress");
    const game = await add("games", "game", "Elden Ring", 2022, "paused");
    await add("screen", "series", "Разделение", 2022, "in_progress");
    await add("screen/anime", "anime", "Унесённые призраками", 2001, "completed");
    await add("screen/animation", "cartoon", "Душа", null, null);
    const arrival = await add("screen/films", "movie", "Прибытие", 2016, "paused");
    await callApi("update_item", movie.id, { original_title: "Dune: Part Two", genres: ["Фантастика", "Приключения"], description: "Проверка сохранности дополнительных полей.", source_provider: "test-fixture", source_id: "movie-1", source_url: "https://example.invalid/movie-1", cover_path: "web/assets/dune.svg" });
    await loadItems();
    assert(document.querySelectorAll(".card-category").length === 0 && document.querySelector("#collection-total [aria-hidden]").textContent === "2" && document.querySelector("#result-count").hidden, "Specific-category captions and the unfiltered total are correct");
    await openDetail(movie.id);
    const status = document.querySelector("#detail-status");
    status.value = "completed";
    status.dispatchEvent(new Event("change", { bubbles: true }));
    await until(() => !status.disabled, "status saved");
    assert((await callApi("get_item", movie.id)).status === "completed", "Status is committed to SQLite");
    assert((await callApi("get_library")).total === 6, "Status update does not create a duplicate");
    document.querySelector("#edit-item").click();
    await change("#add-name", "Дюна: Вторая часть", "input");
    await change("#add-year", 2025, "input");
    document.querySelector("#add-form").requestSubmit();
    await until(() => !saving && !document.querySelector("#add-dialog").open, "edit saved");
    await settled();
    const edited = await callApi("get_item", movie.id);
    assert(edited.title === "Дюна: Вторая часть" && edited.release_year === 2025 && edited.status === "completed", "Title and year edits persist");
    assert(edited.original_title === "Dune: Part Two" && edited.description && edited.genres.length === 2 && edited.cover_path === "web/assets/dune.svg" && edited.source_id === "movie-1", "Editing preserves all unseen metadata and the cover");
    assert(document.querySelector("#detail-title").textContent === edited.title, "Open detail updates after editing");
    document.querySelector('#detail-dialog [data-close]').click();

    await change("#status-filter", "completed");
    assert(appState.total === 1 && !document.querySelector("#result-count").hidden && document.querySelector("#result-count").textContent === "1 movie" && document.querySelector("#collection-total [aria-hidden]").textContent === "2", "Active status filter shows its count and preserves the section total");
    await change("#status-filter", "all");
    await change("#search", "dune", "input");
    assert(appState.total === 1, "Search includes the saved original title");
    await change("#search", "  ДЮНА  ", "input");
    assert(appState.total === 1, "Russian case and spaces are normalized in SQL search");
    await change("#search", "нет такого названия", "input");
    assert(appState.total === 0 && document.querySelector("#reset-filters"), "Search empty state differs from an empty category");
    document.querySelector("#reset-filters").click();
    await wait(); await settled();
    assert(appState.total === 2, "Reset restores the persisted category");
    await change("#sort", "oldest");
    assert(Number(document.querySelector("[data-item]").dataset.item) === arrival.id, "Oldest-first SQL sorting works");
    await change("#sort", "newest");
    assert(Number(document.querySelector("[data-item]").dataset.item) === movie.id, "Newest-first SQL sorting works");
    await change("#sort", "title");
    assert(Number(document.querySelector("[data-item]").dataset.item) === movie.id, "Russian title SQL sorting works");

    openAddFromHeader();
    await change("#add-name", "  ДЮНА:   ВТОРАЯ ЧАСТЬ ", "input");
    await change("#add-year", 2025, "input");
    document.querySelector("#add-form").requestSubmit();
    await until(() => !saving && !document.querySelector("#duplicate-warning").hidden, "duplicate warning");
    assert((await callApi("get_library")).total === 6, "Duplicate warning never overwrites or inserts automatically");
    document.querySelector("#confirm-duplicate").click();
    await until(() => !saving && !document.querySelector("#add-dialog").open, "explicit duplicate choice");
    await wait(); await settled();
    const duplicate = (await callApi("get_library")).items.find((item) => item.id !== movie.id && item.title === "ДЮНА: ВТОРАЯ ЧАСТЬ");
    assert(Boolean(duplicate) && (await callApi("get_library")).total === 7, "Explicit choice can save a separate record");
    await openDetail(duplicate.id);
    document.querySelector("#delete-item").click();
    assert(document.querySelector("#delete-dialog").open && (await callApi("get_library")).total === 7, "Delete first opens confirmation without writing");
    document.querySelector('#delete-dialog [data-close]').click();
    assert((await callApi("get_library")).total === 7, "Cancel delete keeps the record");
    document.querySelector("#delete-item").click();
    document.querySelector("#confirm-delete").click();
    await until(() => !deleting && !document.querySelector("#delete-dialog").open, "confirmed deletion");
    await settled();
    const remaining = await callApi("get_library");
    assert(remaining.total === 6 && remaining.items.some((item) => item.id === movie.id) && remaining.items.some((item) => item.id === game.id) && !remaining.items.some((item) => item.id === duplicate.id), "Confirmed delete removes only the selected row");

    await go("screen/animation");
    await change("#status-filter", "");
    assert(appState.total === 1 && document.querySelector("#result-count").textContent === "1 animation", "No-status records can be filtered");
    for(const [n,expected] of [[1,"movie"],[2,"movies"],[5,"movies"],[21,"movies"]])assert(plural(n,text.counts.movie)===expected,"English movie count: "+n);
    assert(plural(12,text.counts.game)==="games"&&plural(101,text.counts.game)==="games","English game counts");
    await go("screen");
    assert(document.querySelectorAll(".card-category").length === appState.total, "Mixed screen captions still include categories");

    const realGetLibrary = window.pywebview.api.get_library;
    window.pywebview.api.get_library = async () => ({ ok: false, error: { code: "database_error", message: "Fixture database access error" } });
    await loadItems();
    assert(document.querySelector(".library-error") && document.querySelector("#retry-library") && document.querySelector("#open-add").disabled, "Database read errors show a recoverable state");
    window.pywebview.api.get_library = realGetLibrary;
    document.querySelector("#retry-library").click();
    await wait(); await settled();
    assert(!document.querySelector(".library-error") && !document.querySelector("#open-add").disabled, "Retry recovers without restarting or clearing records");

    await go("games");
    openAddFromHeader();
    await change("#add-name", "Не терять черновик", "input");
    const realAdd = window.pywebview.api.add_item;
    window.pywebview.api.add_item = async () => ({ ok: false, error: { code: "database_error", message: "Fixture save error" } });
    document.querySelector("#add-form").requestSubmit();
    await until(() => !saving && document.querySelector("#add-error").textContent, "write error");
    assert(document.querySelector("#add-dialog").open && document.querySelector("#add-name").value === "Не терять черновик", "Write errors keep the form and unsaved draft");
    window.pywebview.api.add_item = realAdd;
    document.querySelector('#add-dialog [data-close]').click();

    await go("unknown");
    await wait(400);
    assert(document.querySelectorAll(".portal").length === 2 && document.querySelectorAll(".home-recent .media-card").length === 6, "Home uses the real latest SQLite records");
    assert(document.querySelector(".portal-screen .portal-number").textContent.trim() === "WATCH / 5" && document.querySelector(".portal-games .portal-number").textContent.trim() === "PLAY / 1", "Home counts the two sections separately");
    assert(document.querySelectorAll(".card-category").length === 6, "Home captions still show mixed categories");
    await Promise.all([...document.querySelectorAll("img")].map((image) => image.decode()));
    const external = performance.getEntriesByType("resource").filter((entry) => externalResource(entry) && !baselineResources.has(entry.name));
    assert(external.length === 0, "Offline CRUD succeeds with network APIs disabled and no new external requests");
    assert(window.feinlistErrors.length === 0, `No JavaScript errors: ${window.feinlistErrors.join(", ")}`);
    const snapshot = await callApi("get_library");
    return { ok: true, checks, viewport: { width: innerWidth, height: innerHeight }, environment_script_hosts: environmentHosts, restart_expected: snapshot.items };
  } catch (error) { return { ok: false, checks, error: String(error) }; }
})();
