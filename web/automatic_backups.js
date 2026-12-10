"use strict";

const automaticBackupState={value:null,busy:false,timer:null,message:'',revision:0};
function automaticBackupSettings(){
  return '<section class="automatic-backups" aria-labelledby="automatic-backups-title"><h5 id="automatic-backups-title">Automatic backups</h5><label class="automatic-backup-toggle"><input type="checkbox" id="automatic-backup-enabled"> Enable automatic backups</label><p class="settings-hint">Runs only while FeinList is open. Missed backups are checked at the next launch.</p><label class="field-label" for="automatic-backup-folder">Backup folder</label><input id="automatic-backup-folder" type="text" readonly placeholder="Choose a folder"><div class="library-actions"><button class="secondary-button" id="automatic-backup-browse">Browse</button><button class="text-button" id="automatic-backup-open">Open folder</button></div><label class="field-label" for="automatic-backup-frequency">Backup frequency</label><select id="automatic-backup-frequency"><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option></select><p class="settings-hint">Keep last 7 backups. Manual exports and files in previous folders are kept.</p><dl class="automatic-backup-dates"><div><dt>Last successful backup</dt><dd id="automatic-backup-last">Never</dd></div><div><dt>Next backup</dt><dd id="automatic-backup-next">—</dd></div></dl><p id="automatic-backup-status" class="settings-hint" role="status">Loading…</p><p id="automatic-backup-error" class="form-error" role="alert"></p><button class="secondary-button" id="automatic-backup-now">Back up now</button></section>';
}
function paintAutomaticBackups(){
  const value=automaticBackupState.value;if(!value||!document.querySelector('#automatic-backup-enabled'))return;
  const date=value=>value?new Date(value).toLocaleString('en-GB',{dateStyle:'medium',timeStyle:'short'}):'—';
  document.querySelector('#automatic-backup-enabled').checked=value.enabled;
  document.querySelector('#automatic-backup-frequency').value=value.frequency;
  const folder=document.querySelector('#automatic-backup-folder');folder.value=value.folder;folder.title=value.folder;
  document.querySelector('#automatic-backup-last').textContent=value.last_success?date(value.last_success):'Never';
  document.querySelector('#automatic-backup-next').textContent=date(value.next_backup);
  document.querySelector('#automatic-backup-status').textContent=({disabled:'Automatic backups are off',up_to_date:'Up to date',due:'Backup due',in_progress:'Backup in progress',failed:'Backup failed'})[value.status]||'Backup due';
  document.querySelector('#automatic-backup-error').textContent=automaticBackupState.message||value.error||value.warning||'';
  for(const control of document.querySelectorAll('.automatic-backups button,.automatic-backups input,.automatic-backups select'))control.disabled=automaticBackupState.busy;
  document.querySelector('#automatic-backup-open').disabled=automaticBackupState.busy||!value.folder;
  document.querySelector('#automatic-backup-now').disabled=automaticBackupState.busy||!value.folder||value.status==='in_progress';
}
async function refreshAutomaticBackups(){
  clearTimeout(automaticBackupState.timer);
  if(!document.querySelector('#settings-dialog').open||!document.querySelector('.automatic-backups'))return;
  try{
    if(!automaticBackupState.busy){
      const revision=automaticBackupState.revision;
      const value=await callApi('automatic_backup_status');
      if(!automaticBackupState.busy&&revision===automaticBackupState.revision){automaticBackupState.value=value;paintAutomaticBackups();}
    }
  }catch(error){const note=document.querySelector('#automatic-backup-error');if(note)note.textContent=error.message;}
  automaticBackupState.timer=setTimeout(refreshAutomaticBackups,3000);
}
async function automaticBackupAction(action){
  if(automaticBackupState.busy)return;
  automaticBackupState.busy=true;automaticBackupState.message='';automaticBackupState.revision++;paintAutomaticBackups();
  try{const value=await action();if(value)automaticBackupState.value=value;}
  catch(error){automaticBackupState.message=error.message;}
  finally{automaticBackupState.busy=false;paintAutomaticBackups();}
}
document.addEventListener('change',event=>{
  if(event.target.id==='automatic-backup-enabled'){
    const enabled=event.target.checked;
    void automaticBackupAction(async()=>{
      if(enabled&&!automaticBackupState.value?.folder){
        automaticBackupState.value=await callApi('choose_automatic_backup_folder');
        if(!automaticBackupState.value.folder)return automaticBackupState.value;
      }
      return callApi('configure_automatic_backups',{enabled});
    });
  }
  if(event.target.id==='automatic-backup-frequency'){
    const frequency=event.target.value;
    void automaticBackupAction(()=>callApi('configure_automatic_backups',{frequency}));
  }
});
document.addEventListener('click',event=>{
  if(event.target.closest('#automatic-backup-browse'))void automaticBackupAction(()=>callApi('choose_automatic_backup_folder'));
  if(event.target.closest('#automatic-backup-now'))void automaticBackupAction(()=>callApi('automatic_backup_now'));
  if(event.target.closest('#automatic-backup-open'))void callApi('open_automatic_backup_folder').catch(error=>{const note=document.querySelector('#automatic-backup-error');if(note)note.textContent=error.message;});
});
document.querySelector('#settings-dialog').addEventListener('close',()=>clearTimeout(automaticBackupState.timer));
