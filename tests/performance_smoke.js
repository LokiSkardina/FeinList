(async () => {
  const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  const frame=()=>new Promise(requestAnimationFrame);
  const samples=[];
  let localizedMs=0, localizedCalls=0, renderMs=0;
  const originalUpdate=updateGrid;
  updateGrid=function(...args){const start=performance.now();try{return originalUpdate(...args);}finally{renderMs+=performance.now()-start;}};
  const tasks=[];
  const observer=new PerformanceObserver(list=>tasks.push(...list.getEntries().map(e=>e.duration)));
  observer.observe({entryTypes:["longtask"]});
  async function measure(name, action){
    localizedMs=localizedCalls=renderMs=0;
    const start=performance.now();
    await action(); await frame(); await frame();
    samples.push({name,elapsed_ms:performance.now()-start,render_ms:renderMs,localize_ms:localizedMs,localize_calls:localizedCalls,cards:document.querySelectorAll(".media-card").length,dom_elements:document.querySelectorAll("*").length});
    await wait(100);
  }
  try {
    await measure("open-screen",async()=>{history.replaceState(null,"","#screen");await route();});
    await measure("reload",()=>loadItems());
    await measure("search",()=>{appState.query="001";return loadItems();});
    await measure("clear-search",()=>{appState.query="";return loadItems();});
    await measure("filter",()=>{appState.status="completed";return loadItems();});
    await measure("clear-filter",()=>{appState.status="all";return loadItems();});
    await measure("sort-title",()=>{appState.sort="title";return loadItems();});
    await measure("category",async()=>{history.replaceState(null,"","#screen/anime");await route();});
    await measure("return-screen",async()=>{history.replaceState(null,"","#screen");await route();});
    await measure("status-style",()=>changePreference({status_display:"dot"}));
    await changePreference({status_display:"full"});
    await wait(500);
    const beforeScroll=await window.pywebview.api.test_metrics();
    const gaps=[];let previous=await frame();
    const maximum=document.documentElement.scrollHeight-innerHeight;
    for(let index=0;index<240;index++){
      window.scrollTo({top:Math.min(maximum,index*32),behavior:"instant"});
      const current=await frame();gaps.push(current-previous);previous=current;
    }
    const sorted=[...gaps].sort((a,b)=>a-b);
    const memory=await window.pywebview.api.test_metrics();
    const output={ok:true,viewport:{width:innerWidth,height:innerHeight,dpr:devicePixelRatio},samples,scroll:{frames:gaps.length,p50_ms:sorted[Math.floor(sorted.length*.5)],p95_ms:sorted[Math.floor(sorted.length*.95)],p99_ms:sorted[Math.floor(sorted.length*.99)],max_ms:sorted.at(-1),over_25ms:gaps.filter(v=>v>25).length,over_50ms:gaps.filter(v=>v>50).length},long_tasks:{count:tasks.length,max_ms:Math.max(0,...tasks)},before_scroll:beforeScroll,after_scroll:memory,js_heap:performance.memory?{used:performance.memory.usedJSHeapSize,total:performance.memory.totalJSHeapSize}:null,errors:window.feinlistErrors||[]};
    return output;
  } catch(error){return {ok:false,error:String(error),stack:error.stack,samples};}
  finally{observer.disconnect();updateGrid=originalUpdate;}
})()
