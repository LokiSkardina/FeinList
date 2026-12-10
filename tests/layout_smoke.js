(async () => {
  const checks = [];
  const assert = (condition, description) => { if (!condition) throw new Error(description); checks.push(description); };
  const viewport = () => ({ width: innerWidth, height: innerHeight, devicePixelRatio });
  try {
    location.hash = "home";
    for (let attempt = 0; attempt < 200 && (!appState.loaded || appState.pending || appState.route !== "home"); attempt++) await new Promise((resolve) => setTimeout(resolve, 20));
    await new Promise((resolve) => setTimeout(resolve, 450));
    const page = document.documentElement;
    const cards = [...document.querySelectorAll(".home-recent .media-card")];
    const showcaseBottom = Math.max(...cards.map((card) => card.getBoundingClientRect().bottom));
    const mustFit = innerHeight >= 740 && innerWidth >= 1100;
    assert(page.scrollWidth <= innerWidth, "Home has no horizontal overflow");
    assert(cards.length === Math.min(appState.libraryTotal, 6) && cards.every((card) => card.offsetWidth > 0), "SQLite showcase cards remain visible");
    assert(cards.every((card) => {
      const rect = card.querySelector(".cover").getBoundingClientRect();
      return Math.abs(rect.width / rect.height - 2 / 3) < .01;
    }), "Poster proportions remain 2:3");
    if (mustFit) {
      assert(page.scrollHeight <= innerHeight + 1, "Standard window home fits without vertical scrolling");
      assert(showcaseBottom <= innerHeight + 1, "Entire showcase, including captions, is inside the window");
    } else {
      assert(!["hidden", "clip"].includes(getComputedStyle(document.body).overflowY) && !["hidden", "clip"].includes(getComputedStyle(page).overflowY), "Small windows keep normal scrolling");
    }
    const nav = document.querySelector(".main-nav").getBoundingClientRect();
    assert(Math.abs(nav.left + nav.width / 2 - page.clientWidth / 2) < 1, "Main navigation stays centered");
    assert(parseFloat(getComputedStyle(document.querySelector(".home-intro h1")).fontSize) >= 36, "Welcome heading keeps a comfortable size");
    assert(document.querySelectorAll(".portal-number").length === 2 && document.querySelectorAll(".portal-quote").length === 2, "Hero decorative markers and descriptions are preserved");
    if (appState.items.length) {
      await openDetail(appState.items[0].id);
      document.querySelector("#edit-item").click();
      await new Promise((resolve) => setTimeout(resolve, 250));
      const dialog = document.querySelector("#add-dialog");
      const rect = dialog.getBoundingClientRect();
      assert(rect.left >= 0 && rect.right <= innerWidth && rect.top >= 0 && rect.bottom <= innerHeight, "Expanded editor stays inside the viewport");
      assert(dialog.scrollWidth <= dialog.clientWidth, "Expanded editor has no horizontal overflow");
      document.querySelector("#save-item").scrollIntoView({block:"nearest"});
      const save = document.querySelector("#save-item").getBoundingClientRect();
      assert(save.top >= rect.top && save.bottom <= rect.bottom, "Save remains reachable by scrolling in a small window");
      dialog.close(); document.querySelector("#detail-dialog").close();
      openAdd(); document.querySelector('[data-add-category="game"]').click();
      for (let attempt=0;attempt<100&&document.querySelector("#catalog-results").dataset.state==="loading";attempt++) await new Promise(resolve=>setTimeout(resolve,20));
      catalogState.items=(await callApi("search_catalog","game","Layout")).items;
      renderCatalogResults();
      await new Promise(resolve=>setTimeout(resolve,250));
      let addRect=dialog.getBoundingClientRect();
      assert(dialog.scrollWidth<=dialog.clientWidth&&addRect.top>=0&&addRect.bottom<=innerHeight,"Catalog results fit the dialog without horizontal overflow");
      document.querySelector("[data-catalog-token]").click();
      for(let attempt=0;attempt<200&&(saving||!catalogState.selected);attempt++) await new Promise(resolve=>setTimeout(resolve,20));
      addRect=dialog.getBoundingClientRect();
      assert(Boolean(catalogState.selected)&&dialog.scrollWidth<=dialog.clientWidth&&addRect.top>=0&&addRect.bottom<=innerHeight,"Catalog preview fits the viewport");
      document.querySelector("#save-item").scrollIntoView({block:"nearest"});
      const addSave=document.querySelector("#save-item").getBoundingClientRect();
      assert(addSave.top>=addRect.top&&addSave.bottom<=addRect.bottom,"Import action stays reachable in the catalog preview");
      dialog.close();
      await new Promise(resolve=>setTimeout(resolve,50));
      openAdd();showAddForm("movie");
      document.querySelector("#catalog-provider").value="omdb";
      document.querySelector("#catalog-provider").dispatchEvent(new Event("change"));
      for(let attempt=0;attempt<100&&document.querySelector("#catalog-results").dataset.state==="loading";attempt++) await new Promise(resolve=>setTimeout(resolve,20));
      catalogState.items=(await callApi("search_catalog","movie","Layout","omdb")).items;
      renderCatalogResults();await new Promise(resolve=>setTimeout(resolve,100));
      addRect=dialog.getBoundingClientRect();
      assert(!document.querySelector("#catalog-provider-field").hidden&&dialog.scrollWidth<=dialog.clientWidth&&addRect.top>=0&&addRect.bottom<=innerHeight,"OMDb results and compact source selector fit the viewport");
      await selectCatalog(catalogState.items[0].token);
      addRect=dialog.getBoundingClientRect();
      assert(Boolean(catalogState.selected)&&dialog.scrollWidth<=dialog.clientWidth&&addRect.top>=0&&addRect.bottom<=innerHeight,"OMDb preview fits the viewport with the existing design");
      dialog.close();
      const credits=document.querySelector("#credits-dialog");showDialog(credits);
      await credits.querySelector("img").decode();
      const creditRect=credits.getBoundingClientRect();
      assert(credits.scrollWidth<=credits.clientWidth&&creditRect.top>=0&&creditRect.bottom<=innerHeight,"Compact credits fit the viewport with their local logo");
      credits.close();
      await new Promise(resolve=>setTimeout(resolve,50));
      await openSettings();
      const settings=document.querySelector("#settings-dialog");
      for(const language of ["en"]){
        for(const tab of ["interface","sources","transfer","about"]){
          settingsState.tab=tab;renderSettings();
          const settingsRect=settings.getBoundingClientRect();
          assert(settings.scrollWidth<=settings.clientWidth&&settingsRect.left>=0&&settingsRect.right<=innerWidth&&settingsRect.top>=0&&settingsRect.bottom<=innerHeight,`Settings ${tab} fits the ${language} viewport`);
        }
      }
      settingsState.tab="transfer";renderSettings();
      await pywebview.api.test_csv_fixture("layout-preview.csv");
      await pywebview.api.test_transfer_select("layout-preview.csv");
      await prepareImport("csv");
      const transfer=document.querySelector("#transfer-dialog"),transferRect=transfer.getBoundingClientRect();
      assert(transfer.scrollWidth<=transfer.clientWidth&&transferRect.left>=0&&transferRect.right<=innerWidth&&transferRect.top>=0&&transferRect.bottom<=innerHeight,"CSV preview with category review fits the viewport");
      document.querySelector("#import-confirm").scrollIntoView({block:"nearest"});
      const importAction=document.querySelector("#import-confirm").getBoundingClientRect();
      assert(importAction.top>=transferRect.top&&importAction.bottom<=transferRect.bottom,"Final import confirmation remains reachable by scrolling");
      transfer.close();await new Promise(resolve=>setTimeout(resolve,50));settings.close();
    }
    return { ok: true, checks, viewport: viewport(), scrollHeight: page.scrollHeight, showcaseBottom };
  } catch (error) { return { ok: false, checks, viewport: viewport(), error: String(error) }; }
})();
