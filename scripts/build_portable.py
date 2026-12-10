"""Build a clean onedir distribution, using only the project's .venv."""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from uuid import uuid4
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from feinlist.configuration import VERSION

FORBIDDEN={'.venv','.cache','__pycache__','.data','tests','.git','poster-packs','logs'}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',default='dist')
    parser.add_argument('--install-dependencies',action='store_true')
    parser.add_argument('--folder-only', action='store_true', help='Create only the portable application folder.')
    args=parser.parse_args()
    if os.name!='nt' or Path(sys.executable).resolve()!=(ROOT/'.venv/Scripts/python.exe').resolve():
        raise RuntimeError('Run this build with the Windows Python in FeinList/.venv.')
    output=(ROOT/args.output).resolve()
    if not output.is_relative_to(ROOT) or output==ROOT or any(part in FORBIDDEN for part in output.relative_to(ROOT).parts):
        raise RuntimeError('Choose a separate build output directory inside FeinList, such as dist.')
    archive_name = f'FeinList-Portable-{VERSION}.zip'
    if (output/'FeinList').exists() or (not args.folder_only and (output/archive_name).exists()):
        raise RuntimeError('Build output already exists and was preserved. Choose another --output folder; it may contain user data.')
    work=ROOT/'.cache/portable-build'/uuid4().hex
    work.mkdir(parents=True)
    env=os.environ.copy()
    env.update(TEMP=str(ROOT/'.cache/tmp'),TMP=str(ROOT/'.cache/tmp'),PIP_CACHE_DIR=str(ROOT/'.cache/pip'),PYINSTALLER_CONFIG_DIR=str(ROOT/'.cache/pyinstaller'))
    for key in ('TEMP','TMP','PIP_CACHE_DIR','PYINSTALLER_CONFIG_DIR'):
        Path(env[key]).mkdir(parents=True,exist_ok=True)
    if args.install_dependencies:
        subprocess.run([sys.executable,'-m','pip','install','-r',str(ROOT/'requirements-build.txt')],cwd=ROOT,env=env,check=True)
    if importlib.metadata.version('pyinstaller')!='6.22.3':raise RuntimeError('Install the pinned requirements-build.txt into .venv.')
    command=[sys.executable,'-B','-m','PyInstaller','--noconfirm','--clean','--workpath',str(work/'work'),'--distpath',str(work/'dist'),str(ROOT/'FeinList.spec')]
    print('Building in '+str(work.relative_to(ROOT)),flush=True)
    with (work/'build.log').open('w',encoding='utf-8') as log:
        result=subprocess.run(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
    if result.returncode:raise RuntimeError('PyInstaller failed; see '+str(work/'build.log'))
    app=work/'dist/FeinList'
    # Static resources are separate from both the Python runtime and mutable data.
    shutil.copytree(ROOT/'web',app/'web',ignore=shutil.ignore_patterns('__pycache__','*.pyc','demo.json'))
    notices=[f'FeinList {VERSION} — third-party notices','Python, pywebview and pythonnet are included; WebView2 Runtime is a system prerequisite.']
    for package in ('pywebview','pythonnet','clr_loader','bottle','proxy_tools','cffi','pycparser','typing_extensions','pyinstaller'):
        dist=importlib.metadata.distribution(package)
        notices.append('\n--- '+package+' '+dist.version+' ---')
        for file in dist.files or []:
            if file.name.lower().startswith(('license','copying')):
                path=dist.locate_file(file)
                if path.is_file():notices.append(path.read_text(encoding='utf-8',errors='replace'))
    python_license=Path(sys.base_prefix)/'LICENSE.txt'
    if python_license.is_file():notices.append('\n--- Python ---\n'+python_license.read_text(encoding='utf-8'))
    (app/'THIRD_PARTY_NOTICES.txt').write_text('\n'.join(notices),encoding='utf-8')
    files=sorted(path for path in app.rglob('*') if path.is_file())
    for path in files:
        relative=path.relative_to(app)
        if any(part in FORBIDDEN for part in relative.parts) or path.suffix.lower() in ('.sqlite','.sqlite3','.db'):
            raise RuntimeError('Unexpected private/development file in bundle: '+relative.as_posix())
    # Also reject the project test package inside the frozen Python archive.
    toc=(work/'work/FeinList/Analysis-00.toc').read_text(encoding='utf-8')
    if "('tests'," in toc or "('tests." in toc:raise RuntimeError('Project tests must not be bundled.')
    from feinlist.sources import CATALOGS
    for source in CATALOGS.values():
        if source.enabled and "('feinlist."+source.adapter[0]+"'," not in toc:
            raise RuntimeError('A supported catalog adapter is missing from the bundle: '+source.id)
    report={'version':VERSION,'python':sys.version.split()[0],'pyinstaller':importlib.metadata.version('pyinstaller'),
        'files':len(files),'size_bytes':sum(path.stat().st_size for path in files),
        'work':work.relative_to(ROOT).as_posix()}
    archive = None
    if not args.folder_only:
        archive = work / archive_name
        with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as stream:
            for path in files:
                stream.write(path, 'FeinList/' + path.relative_to(app).as_posix())
        with zipfile.ZipFile(archive) as stream:
            if stream.testzip():
                raise RuntimeError('ZIP verification failed.')
        report.update(zip_bytes=archive.stat().st_size, zip_sha256=hashlib.sha256(archive.read_bytes()).hexdigest())
    output.mkdir(parents=True,exist_ok=True)
    shutil.copytree(app,output/'FeinList')
    if archive is not None:
        shutil.copy2(archive, output / archive.name)
        (output/'build-manifest.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
