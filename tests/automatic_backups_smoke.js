(async()=>{
 const checks=[],$=selector=>document.querySelector(selector),pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
 const assert=(value,label)=>{if(!value)throw Error(label);checks.push(label);};
 const until=async(test,label)=>{for(let i=0;i<240;i++){if(await test())return;await pause(50);}throw Error('Timed out: '+label);};
 const update=async()=>{automaticBackupState.value=await callApi('automatic_backup_status');paintAutomaticBackups();return automaticBackupState.value;};
 try{
  await callApi('add_item',{category:'movie',title:'Automatic backup UI fixture',status:'completed'});
  settingsState.tab='transfer';await openSettings();await pause(100);
  $('#automatic-backups-title').closest('details.transfer-operation').open=true;
  $('#automatic-backups-title').scrollIntoView({block:'start'});
  assert($('#automatic-backup-frequency').value==='daily'&&!$('#automatic-backup-enabled').checked,'Automatic backups default to off and Daily');
  assert($('#automatic-backup-now').disabled&&$('#automatic-backup-open').disabled,'Folder actions are disabled before choosing a folder');
  await pywebview.api.backup_test_prepare();
  $('#automatic-backup-browse').click();await until(()=>!automaticBackupState.busy&&automaticBackupState.value.folder,'Choose a backup folder');
  assert($('#automatic-backup-folder').value.includes('Резервные копии')&&!$('#automatic-backup-open').disabled,'The selected Unicode folder is shown and can be opened');
  await pywebview.api.backup_test_slow();
  $('#automatic-backup-enabled').checked=true;$('#automatic-backup-enabled').dispatchEvent(new Event('change',{bubbles:true}));
  await until(async()=>(await update()).status==='in_progress','Initial background backup');
  let heartbeat=0;const timer=setInterval(()=>heartbeat++,20);
  try{
    const library=await callApi('get_library');await pause(2200);
    assert(library.total===1&&heartbeat>=1,'The library bridge and JavaScript timers remain responsive during backup');
  }finally{clearInterval(timer);await pywebview.api.backup_test_release();}
  await until(async()=>Boolean((await update()).last_success),'Initial backup success');
  assert($('#automatic-backup-status').textContent==='Up to date'&&$('#automatic-backup-last').textContent!=='Never','Successful backup date and status are shown');
  for(const frequency of ['weekly','monthly','daily']){
    $('#automatic-backup-frequency').value=frequency;$('#automatic-backup-frequency').dispatchEvent(new Event('change',{bubbles:true}));
    await until(async()=>!automaticBackupState.busy&&(await update()).frequency===frequency,'Save '+frequency);
  }
  assert((await update()).frequency==='daily','Daily, Weekly and Monthly settings persist');
  const before=await pywebview.api.backup_test_count();$('#automatic-backup-now').click();
  await until(async()=>(await pywebview.api.backup_test_count())===before+1,'Manual backup');
  await until(async()=>(await update()).status!=='in_progress','Manual backup complete');
  assert((await pywebview.api.backup_test_count())===before+1,'Back up now creates a new snapshot without waiting for the schedule');
  await pywebview.api.backup_test_missing_folder();$('#automatic-backup-now').click();
  await until(async()=>(await update()).status==='failed','Unavailable folder feedback');
  assert($('#automatic-backup-error').textContent.includes('folder'),'An unavailable destination has actionable feedback');
  await pywebview.api.backup_test_restore_folder();$('#automatic-backup-now').click();
  await until(async()=>(await update()).status==='up_to_date','Retry after reconnecting the folder');
  await pywebview.api.backup_test_size();await pause(150);
  $('#automatic-backups-title').scrollIntoView({block:'start'});
  const host=$('#automatic-backups-title').closest('section'),panel=$('#settings-content');
  assert(host.getBoundingClientRect().right<=panel.getBoundingClientRect().right+1&&panel.scrollHeight>panel.clientHeight,'The backup block fits a small Settings window with internal scrolling');
  $('#automatic-backup-enabled').checked=false;$('#automatic-backup-enabled').dispatchEvent(new Event('change',{bubbles:true}));
  await until(async()=>!automaticBackupState.busy&&!(await update()).enabled,'Disable backups');
  assert((await pywebview.api.backup_test_count())>=3,'Disabling backups preserves successful archives');
  assert(!window.feinlistErrors.length,'No unhandled JavaScript errors');
  return {ok:true,checks};
 }catch(error){return {ok:false,error:error.stack,checks,errors:window.feinlistErrors,backup:automaticBackupState.value};}
})()
