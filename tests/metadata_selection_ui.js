// Real handlers and SQLite selection API; no external catalog requests.
const appState={route:'games',query:'Selection',status:'',sort:'title'};
const singular={game:'Game',movie:'Movie',series:'Series',anime:'Anime',cartoon:'Animation'};
const providerNames={steam:'Steam'};
const icon=()=>'';
const escapeHTML=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const category=()=>appState.route==='games'?'game':'movie';
const screenRoute=()=>appState.route!=='games';
const metadataSources=()=>[];
const showDialog=dialog=>dialog.showModal();
const toast=()=>{};
const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
let failListing=false,holdListings=null;
const calls=[];
async function callApi(method,...args){
 calls.push({method,args});
 if(method==='matching_items'){
  if(holdListings)await holdListings;
  if(failListing)throw Error('Fixture selection read failed.');
 }
 const response=await window.pywebview.api[method](...args);
 if(!response.ok)throw Error(response.error.message);
 return response.data;
}
const checks=[];
function check(value,name){if(!value)throw Error(name);checks.push(name);}
async function idle(){
 for(let i=0;i<300&&matchingState.busy;i++)await delay(10);
 if(matchingState.busy)throw Error('Selection did not finish');
}
async function change(selector,value){
 const input=matchingDialog.querySelector(selector);
 if(!input||input.disabled)throw Error('Missing or disabled control: '+selector);
 if(input.type==='checkbox')input.checked=value;else input.value=value;
 input.focus();input.dispatchEvent(new Event('change',{bubbles:true}));await idle();
}
async function openSelection(ids=null,filters={category:'game',query:'Selection'}){
 if(matchingDialog.open){matchingDialog.close();await delay(30);}
 await openMatching(ids,filters,true);
 if(!matchingState.listing)throw Error('Selection did not load');
}
async function runMetadataChecks(){
 try{
  for(let i=0;i<300&&!window.pywebview?.api;i++)await delay(10);
  await openSelection();
  const s=matchingState;
  check(s.listing.total===1&&s.selection.has(fixtureIds.empty),'Default selection includes missing years and covers only');
  await change('[data-match-select="'+fixtureIds.empty+'"]',false);
  document.querySelector('#enrichment-configure').open=true;
  document.querySelector('#enrichment-works').open=true;
  await change('#enrichment-field-description',true);
  check(s.listing.total===2&&s.selection.has(fixtureIds.description),'Description selection includes a work with an existing year and cover');
  check(!s.selection.has(fixtureIds.empty),'Refreshing fields preserves an explicit deselection');
  check(document.querySelector('#enrichment-configure').open&&document.querySelector('#enrichment-works').open,'Refreshing fields keeps both selection panels open');
  check(document.activeElement.id==='enrichment-field-description','Keyboard focus returns to the changed field');
  await change('#enrichment-field-release_year',false);
  await change('#enrichment-field-cover',false);
  check(s.filters.missing_fields.join(',')==='description'&&s.listing.total===2,'Description-only selection uses the chosen fields');
  await change('#enrichment-scope','section');
  check(s.listing.total===3&&s.selection.has(fixtureIds.outside),'All in section uses the same chosen fields');
  await change('#enrichment-field-genres',true);
  check(s.listing.total===4&&s.selection.has(fixtureIds.genres),'Adding genres refreshes the current scope and includes newly eligible works');
  await change('#enrichment-field-description',false);
  check(s.listing.total===2&&!s.selection.has(fixtureIds.description),'Removing a field removes works that no longer qualify');
  await change('#enrichment-field-genres',false);
  check(s.listing.total===0&&document.querySelector('#matching-create').disabled,'No chosen fields leaves an empty list and disables search');
  check(!document.querySelector('#enrichment-field-description').disabled,'Fields remain usable when the list is empty');
  await change('#enrichment-field-original_title',true);
  check(s.listing.total===0,'Original title does not offer games');
  await change('#enrichment-field-original_title',false);
  await change('#enrichment-field-description',true);
  const previousIds=s.listing.ids.join(','),previousFields=s.fillFields.join(',');
  failListing=true;
  await change('#enrichment-field-genres',true);
  failListing=false;
  check(s.fillFields.join(',')===previousFields&&s.listing.ids.join(',')===previousIds&&!document.querySelector('#enrichment-field-genres').checked,'A failed refresh restores the previous fields and selection');
  check(document.querySelector('#matching-error').textContent.includes('selection read failed'),'A failed refresh gives visible feedback');

  appState.route='screen';appState.query='Page';
  await openSelection(null,{category:'movie',query:'Page',sort:'title'});
  await change('#enrichment-field-release_year',false);
  await change('#enrichment-field-cover',false);
  await change('#enrichment-field-description',true);
  check(s.listing.total===53&&s.listing.items.length===50,'Description-only list keeps bounded pages');
  matchingDialog.querySelector('[data-match-selection-page="1"]').click();await idle();
  check(s.listing.page===1&&s.listing.items.length===3&&s.filters.missing_fields.join(',')==='description','Next page preserves the selected fields and query');
  const selected=new Set(s.selection);
  // Exercise the real back-to-selection handler after a completed fill.
  s.stage='review';s.fillProvider='auto';
  matchingFrame('<button id="matching-new">Back to selection</button>');
  matchingDialog.querySelector('#matching-new').click();await idle();
  check(s.fillFields.join(',')==='description'&&s.listing.total===53&&s.selection.size===selected.size,'Returning from results restores description-only selection');

  await openSelection([fixtureIds.original],{ids:[fixtureIds.original]});
  await change('#enrichment-field-release_year',false);
  await change('#enrichment-field-cover',false);
  await change('#enrichment-field-original_title',true);
  check(s.listing.total===1&&s.selection.has(fixtureIds.original)&&s.scopeChoice==='selected','Original-title lookup respects the selected Screen work');

  let release;
  holdListings=new Promise(resolve=>{release=resolve;});
  const oldListing=s.listing;
  const input=document.querySelector('#enrichment-field-description');input.checked=true;
  input.dispatchEvent(new Event('change',{bubbles:true}));
  check(s.busy&&document.querySelector('#enrichment-scope').disabled,'Selection controls are disabled during refresh');
  matchingDialog.close();await delay(30);release();holdListings=null;await idle();
  check(!matchingDialog.open&&s.listing===oldListing,'Closing during refresh discards the late result');

  s.enrichment=false;s.batch={id:'fixture',provider:'steam',purpose:'metadata',total:3,state:'paused',page:0,pages:1,rows:[],pause_reason:'Steam: The catalog returned an invalid response.',counts:{pending:1,running:0,review:1,applied:0,not_found:0,skipped:0,unavailable:1}};
  matchingDialog.showModal();renderMatchingBatch();
  check(document.querySelector('#matching-error').textContent===s.batch.pause_reason,'Plain batch search displays the saved stop reason');
  window.metadataResult={ok:true,checks,selectionCalls:calls.filter(call=>call.method==='matching_items').length};
 }catch(error){window.metadataResult={ok:false,error:String(error),stack:error.stack,checks};}
}
