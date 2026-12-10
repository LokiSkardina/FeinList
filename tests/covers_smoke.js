(async () => {
  const checks = [];
  const assert = (ok, message) => { if (!ok) throw new Error(message); checks.push(message); };
  const pause = (ms = 25) => new Promise((resolve) => setTimeout(resolve, ms));
  const $ = (selector) => document.querySelector(selector);
  async function until(predicate, label) {
    const end = Date.now() + 15000;
    while (Date.now() < end) { if (predicate()) return; await pause(); }
    throw new Error(`Timed out: ${label}`);
  }
  async function settled() { await until(() => appState.loaded && !appState.pending && !appState.error, "query"); }
  async function go(hash) { location.hash = hash; await pause(); await settled(); }
  function field(selector, value) { $(selector).value = value; $(selector).dispatchEvent(new Event("change", {bubbles:true})); }
  async function save() {
    $("#add-form").requestSubmit();
    await until(() => !saving && !$("#add-dialog").open, "editor save");
    await settled();
  }
  async function edit(id) { await openDetail(id); $("#edit-item").click(); }
  async function choose(name, selector) {
    await pywebview.api.test_select(name);
    if(selector==="#detail-cover-toggle"){$(selector).click();selector="#detail-cover-replace";}
    $(selector).click();
    await until(() => !saving && !coverBusy, "image selection");
  }
  try {
    const library = await callApi("get_library");
    const movie = library.items.find((item) => item.source_id === "movie-1");
    const arrival = library.items.find((item) => item.title === "Прибытие");
    const game = library.items.find((item) => item.category === "game");
    assert(!arrival.has_cover && arrival.description === "", "New records have the F placeholder and an empty description");

    await go("screen/films");
    await edit(arrival.id);
    assert($("#edit-category").required && $("#edit-category").options.length === 5 && !$("#editor-extra").hidden, "Editor exposes five categories, description and visible image controls");
    const description = "Первая строка — история.\n日本語 / English / Привет 👋";
    field("#edit-description", description);
    await save();
    assert((await callApi("get_item", arrival.id)).description === description && $(".detail-description").textContent === description, "Unicode and line breaks persist and immediately appear in detail");
    $("#edit-item").click(); field("#edit-description", "Изменённое описание\nВторая строка"); await save();
    assert((await callApi("get_item", arrival.id)).description.startsWith("Изменённое"), "Existing descriptions can be changed");
    $("#edit-item").click(); field("#edit-description", ""); await save();
    assert((await callApi("get_item", arrival.id)).description === "" && $(".detail-description").textContent === text.noDescription, "Clearing descriptions restores the placeholder without storing it");
    for (const category of ["series", "anime"]) {
      $("#edit-item").click(); field("#edit-category", category); await save();
      const moved = await callApi("get_item", arrival.id);
      assert(moved.id === arrival.id && moved.created_at === arrival.created_at && moved.status === arrival.status && moved.category === category, `In-place move to ${category} preserves ID, creation date and status`);
      assert(location.hash === "#screen/films" && appState.total === 1, `Move to ${category} refreshes the old category without forced navigation`);
      assert($("#toast").textContent.includes("Moved"), "Category move has a quiet confirmation");
    }
    $("#detail-dialog").close(); await go("screen/anime");
    assert(appState.total === 2 && appState.items.some((item) => item.id === arrival.id), "Moved record appears in the destination and updates counts");
    field("#status-filter", "paused"); await pause(); await settled();
    assert(appState.total === 1 && appState.items[0].id === arrival.id, "Status filter works after category transfer");
    field("#status-filter", "all"); await pause(); await settled();

    const target = await callApi("add_item", {title:movie.title, category:"series", release_year:movie.release_year});
    await edit(movie.id); field("#edit-category", "series"); $("#add-form").requestSubmit();
    await until(() => !saving && !$("#duplicate-warning").hidden, "target duplicate");
    assert((await callApi("get_item", movie.id)).category === "movie" && (await callApi("get_item", target.id)).category === "series", "A duplicate in the destination preserves both original records");
    $("#add-dialog").close(); $("#detail-dialog").close();
    await callApi("delete_item", target.id, true);

    const canvas = document.createElement("canvas"); canvas.width = 48; canvas.height = 72;
    const ctx = canvas.getContext("2d"); ctx.fillStyle = "#3b5554"; ctx.fillRect(0,0,48,72); ctx.fillStyle = "#e4b384"; ctx.fillRect(14,18,20,30);
    for (const [name, mime] of [["sample.png","image/png"],["sample.jpg","image/jpeg"],["sample.webp","image/webp"]]) {
      const data = canvas.toDataURL(mime);
      assert(data.startsWith(`data:${mime}`), `Existing WebView2 encodes ${mime} test fixtures`);
      await pywebview.api.test_image(name, data);
    }
    await pywebview.api.test_image("bad.png", "data:image/png;base64,YmFk");
    await pywebview.api.test_image("bad-stream.png", "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAIAAAADCAIAAAA2iEnWAAAAHUlEQVRub3QtYS12YWxpZC1jb21wcmVzc2VkLXN0cmVhbZNuAaMAAAAASUVORK5CYII=");
    await pywebview.api.test_image("bad.svg", "data:image/svg+xml;base64,PHN2Zy8+");

    await openDetail(arrival.id);
    assert($("#detail-cover-toggle").textContent.includes("Add cover"), "Missing artwork offers an accessible Add cover action");
    await choose(null, "#detail-cover-toggle");
    assert(!(await callApi("get_item", arrival.id)).has_cover, "Canceling the native selection does not change a coverless record");
    await choose("sample.png", "#detail-cover-toggle");
    const png = await callApi("get_item", arrival.id);
    assert(png.has_cover && png.cover_mode === "user" && png.cover_path.endsWith(".png"), "PNG is validated by the real decoder and copied under a unique owned filename");
    await $(".detail-cover").decode();
    assert(png.id === arrival.id && png.description === "" && png.category === "anime", "Cover import preserves all other fields");
    await pywebview.api.test_remove_source("sample.png");
    assert((await callApi("get_item", arrival.id)).cover_url === png.cover_url, "Deleting the selected source leaves the internal PNG copy readable");

    $("#detail-cover-toggle").click();
    assert(!$("#detail-cover-menu").hidden && document.activeElement.id === "detail-cover-replace", "Cover menu focuses its first keyboard action");
    document.dispatchEvent(new KeyboardEvent("keydown", {key:"ArrowDown",bubbles:true}));
    assert(document.activeElement.id === "detail-cover-find", "Cover menu supports arrow-key navigation");
    document.dispatchEvent(new KeyboardEvent("keydown", {key:"Escape",bubbles:true,cancelable:true}));
    assert($("#detail-cover-menu").hidden && document.activeElement.id === "detail-cover-toggle", "Escape closes the cover menu and restores focus");

    $("#edit-item").click();
    assert(!$("#editor-cover-pick")&&!$("#editor-cover-remove")&&!$(".editor-cover"),"The editor contains no duplicate cover controls");
    $("#edit-description").value="Canceled draft";
    $("#add-dialog").close(); await pause();
    assert((await callApi("get_item", arrival.id)).cover_path===png.cover_path&&(await callApi("get_item",arrival.id)).description==="","Canceling the editor retains the saved image and description");
    $("#detail-cover-toggle").click();await choose("sample.jpg","#detail-cover-replace");
    const jpeg = await callApi("get_item", arrival.id);
    assert(jpeg.has_cover && jpeg.cover_path.endsWith(".jpg") && jpeg.cover_path !== png.cover_path, "The detail action replaces PNG with a distinct JPEG copy");
    await $(".detail-cover").decode();
    for (const name of [null,"bad.png","bad-stream.png","bad.svg"]) {
      $("#detail-cover-toggle").click(); await choose(name, "#detail-cover-replace");
      assert((await callApi("get_item", arrival.id)).cover_path === jpeg.cover_path, `Cancel or invalid file preserves the JPEG: ${name}`);
      if (name) assert($("#detail-error").textContent, `Invalid ${name} shows a readable error`);
    }

    // Sharing is deliberately set through the test API to verify conservative retention.
    await callApi("update_item", game.id, {cover_path:jpeg.cover_path, cover_mode:"user"});
    $("#detail-cover-toggle").click(); $("#detail-cover-remove").click();
    await until(() => !coverBusy, "remove image"); await settled();
    const removed = await callApi("get_item", arrival.id);
    assert(removed.cover_mode === "none" && !removed.has_cover && removed.cover_path === null && $(".detail-cover").getAttribute("src") === "assets/blank.svg", "Removing a cover preserves its record and restores the F placeholder");
    assert((await callApi("get_item", game.id)).cover_url === jpeg.cover_url, "Removing a shared cover does not damage another record's image");
    const noAuto = await callApi("update_item", arrival.id, {cover_path:"web/assets/dune.svg", original_title:"Arrival"});
    assert(noAuto.cover_mode === "none" && !noAuto.has_cover, "Future automatic metadata cannot undo intentional removal");

    await choose("sample.webp", "#detail-cover-toggle");
    assert((await callApi("get_item", arrival.id)).cover_path.endsWith(".webp"), "WebP is imported and displayed through the normal detail action");
    await $(".detail-cover").decode();
    $("#detail-cover-toggle").click(); $("#detail-cover-remove").click(); await until(()=>!coverBusy,"remove WebP");
    assert((await callApi("get_item", arrival.id)).cover_mode === "none", "Removing a cover uses only the detail image action");
    assert($("#delete-item").getAttribute("aria-label") === "Remove work" && $("#delete-item use").getAttribute("href") === "#i-trash", "Delete uses a labeled trash icon away from the close action");
    $("#detail-dialog").close();

    // Leave both PNG and JPEG copies for a separate process to decode after restart.
    await pywebview.api.test_image("sample.png", canvas.toDataURL("image/png"));
    await openDetail(movie.id); $("#detail-cover-toggle").click(); await choose("sample.png", "#detail-cover-replace");
    const dune = await callApi("get_item", movie.id);
    assert(dune.source_id === "movie-1" && dune.genres.length === 2 && dune.description && dune.original_title === "Dune: Part Two", "Cover replacement preserves source IDs, genres and description");
    $("#detail-dialog").close(); await go("home"); await loadItems();
    await Promise.all([...document.images].map((image) => image.decode()));
    const snapshot = await callApi("get_library");
    assert(snapshot.total === 6 && window.feinlistErrors.length === 0, "Extended editor and cover checks leave six valid records without JavaScript errors");
    return {ok:true, checks, restart_expected:snapshot.items};
  } catch (error) { return {ok:false,checks,error:String(error)}; }
})();
