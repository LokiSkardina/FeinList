"""Opt-in, hidden WebView2 validation checks. Never touches the working library."""
import json
import os
from pathlib import Path
import sys
import threading

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.environ['TEMP']=os.environ['TMP']=str(ROOT/'.cache/tmp')
os.environ['PYWEBVIEW_LOG']='error'

CHECKS=r"""
const checks=[];
function check(value,name){if(!value)throw Error(name);checks.push(name);}
function event(field,name){field.dispatchEvent(new Event(name,{bubbles:true}));}
const title=document.querySelector('#add-name');
check(title.validationMessage==='Enter the title of the work.','Empty title has English validation before any submit or hover');
event(title,'mouseover');check(!/[А-Яа-яЁё]/.test(title.validationMessage),'Hover message is English on Russian Windows');
title.value='Valid title';event(title,'input');check(title.validity.valid,'Entering a title clears the message');
title.value='';event(title,'input');check(!title.checkValidity()&&title.validationMessage==='Enter the title of the work.','Required validation remains active');
title.value='Русское название';event(title,'input');check(title.validity.valid&&title.value==='Русское название','User titles are preserved without transliteration');
const key=document.createElement('input');key.required=true;document.body.append(key);
event(key,'mouseover');check(key.validationMessage==='Please fill out this field.','Dynamic fields have English hover messages');
key.value='fixture';event(key,'input');check(key.validity.valid,'Dynamic valid fields can be submitted');
const year=document.querySelector('#add-year');year.value='12';event(year,'focusin');check(year.validationMessage==='Enter a year from 1800 to 2100 or leave it blank.','Year format feedback is English');
year.value='2024';event(year,'input');check(year.validity.valid,'Correcting the year clears the error');
year.value='';event(year,'input');check(year.validity.valid,'Optional years remain optional');
year.setCustomValidity('Existing domain validation.');event(year,'mouseover');check(year.validationMessage==='Existing domain validation.','Existing domain messages are preserved');
const count=document.createElement('input');count.type='number';count.min='1';count.max='25';document.body.append(count);count.value='26';event(count,'change');check(count.validationMessage==='Enter a value no greater than 25.','Number range feedback is English');
count.value='5';event(count,'input');check(count.validity.valid,'Correcting a number clears the message');
window.validationResult={ok:true,checks};
"""


def main():
    import webview
    output=ROOT/'.cache/portable-build/english-validation.json'
    output.parent.mkdir(parents=True,exist_ok=True)
    scripts=''.join('<script>'+ (ROOT/'web'/name).read_text(encoding='utf-8')+'</script>' for name in ('strings.js','validation.js'))
    html='<html lang="en"><body><form><input id="add-name" required><input id="add-year" pattern="[0-9]{4}"></form>'+scripts+'<script>try{'+CHECKS+'}catch(error){window.validationResult={ok:false,error:String(error),checks};}</script></body></html>'
    window=webview.create_window('FeinList hidden English validation checks',html=html,hidden=True,focus=False)
    report={}
    def verify():
        try:
            if not window.events.loaded.wait(20):raise TimeoutError('WebView2 readiness')
            report.update(window.evaluate_js('window.validationResult'))
        except Exception as error:report.update(ok=False,error=str(error))
        finally:
            output.write_text(json.dumps(report,indent=2),encoding='utf-8')
            window.destroy()
    webview.start(verify,gui='edgechromium',private_mode=True,storage_path=str(ROOT/'.cache/portable-build/validation-webview'))
    print(json.dumps(report))
    return 0 if report.get('ok') else 1


if __name__=='__main__':raise SystemExit(main())
