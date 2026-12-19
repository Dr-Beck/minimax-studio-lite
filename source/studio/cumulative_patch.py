"""Publish a verified, transactional cumulative updater for supported releases."""
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile
import zipfile

from .distribution_layout import destination, release_version
from .overlay_update import bases_folder
from .patch_installer import ROOT_FILES, SMALL_MODELS, digest, permitted
from .preview_decoder import PREVIEW_ASSET, check_release
from .storage import atomic_json, read_json

CODE_PREFIXES = ('studio/', 'frontend/', 'integrations/', 'engine/custom_nodes/')

def _version(value):
    try:
        result=tuple(map(int,value.split('.')))
        if len(result)!=2 or any(n<0 for n in result):raise ValueError()
        return result
    except (AttributeError,ValueError):
        raise ValueError('Неизвестная версия Studio: '+str(value))


def _historical_source_hashes(source_root, selected, first, last, known):
    """Add hashes from versioned Git source; old overlay manifests can be stale."""
    if not (source_root/'.git').exists():return {}
    commits=subprocess.check_output(['git','-C',str(source_root),'log','--format=%H','--','VERSION'],
                                    text=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).splitlines()
    versions={}
    for commit in commits:
        result=subprocess.run(['git','-C',str(source_root),'show',commit+':VERSION'],capture_output=True,
                              text=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode:continue
        value=result.stdout.strip()
        try:inside=first<=_version(value)<=last
        except ValueError:continue
        if inside:versions.setdefault(value,commit)
    for value,commit in versions.items():
        proc=subprocess.Popen(['git','-C',str(source_root),'archive','--format=tar',commit],
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            with tarfile.open(fileobj=proc.stdout,mode='r|') as archive:
                for entry in archive:
                    if entry.isfile() and entry.name in selected:
                        stream=archive.extractfile(entry)
                        if entry.size<=10*1024*1024 and Path(entry.name).suffix.lower() in ('.py','.js','.cjs','.css','.html','.md','.txt','.json','.ps1','.svg'):
                            raw=stream.read()
                            known.setdefault(entry.name,set()).update((hashlib.sha256(raw).hexdigest(),
                                hashlib.sha256(raw.replace(b'\r\n',b'\n')).hexdigest()))
                        else:
                            h=hashlib.sha256()
                            for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
                            known.setdefault(entry.name,set()).add(h.hexdigest())
            # tarfile stops at the end marker; drain remaining Git padding so
            # the child can finish before we wait for stderr/exit status.
            while proc.stdout.read(1024*1024):pass
            error=proc.stderr.read()
            if proc.wait()!=0:raise ValueError('Не удалось прочитать историю '+value+': '+error.decode(errors='replace'))
        finally:
            if proc.poll() is None:proc.kill();proc.wait()
    return versions


def publish(root, source_root=None, *, minimum='1.40', output_dir=None):
    root=Path(root).resolve();source_root=Path(source_root or root).resolve()
    version=(source_root/'VERSION').read_text(encoding='utf-8').strip()
    release=release_version(source_root);first=_version(minimum);last=_version(version)
    if first>last:raise ValueError('Минимальная версия новее текущей.')
    current={};source={};editions={};commits=set()
    for edition in ('full','lite'):
        target=destination(root,edition);build=read_json(target/'BUILD.json',{})
        if build.get('version')!=version:raise ValueError('Сначала обновите сборку '+edition)
        commits.add(build.get('source_commit'))
        rows = read_json(target/'bundle-manifest.json',{}).get('files',[])
        check_release(target, {r['path']: r for r in rows})
        for row in rows:
            name=row['path']
            if not permitted(name):continue
            if name in current and current[name]['sha256']!=row['sha256']:
                raise ValueError('Разные управляемые файлы Full/Lite: '+name)
            current[name]=row;source[name]=target/name;editions.setdefault(name,set()).add(edition)
    if len(commits)!=1 or None in commits or not current:raise ValueError('Нужны манифесты Full/Lite из одного коммита.')
    if PREVIEW_ASSET in editions and editions[PREVIEW_ASSET] != {'full', 'lite'}:
        raise ValueError('TAEH3 должен входить в обе сборки Full и Lite.')
    # Historical Lite installations were reported without the face detector;
    # keep explicitly approved support models available for repair.
    # Existing identical files are never rewritten by the installer.
    selected={n for n in current if n in ROOT_FILES or n in SMALL_MODELS or n.startswith(CODE_PREFIXES)}
    known={};versions=set();seen_editions={}
    snapshots=[]
    for path in bases_folder(root).glob('*.json'):
        data=read_json(path,{});v=data.get('version');edition=data.get('edition')
        try:within=first<=_version(v)<=last
        except ValueError:continue
        if within and edition in ('full','lite'):
            snapshots.append(path);versions.add(v);seen_editions.setdefault(v,set()).add(edition)
    if minimum not in seen_editions or seen_editions[minimum]!={'full','lite'}:
        raise ValueError('Нет парных исторических манифестов минимальной версии '+minimum)
    if any(value!={'full','lite'} for value in seen_editions.values()):
        raise ValueError('Не для всех исторических версий найдены Full/Lite манифесты.')
    # Versioned writer runtimes supersede the legacy paths without deleting the
    # recipient's old runtime. Fresh kits omit it; cumulative updates preserve it.
    from .writer_runtime import STANDARD_RELEASE
    retained_prefixes = tuple('runtime/bin/local-writer/' + kind + '/' for kind in ('cpu', 'cuda')
                             if 'runtime/bin/local-writer/' + STANDARD_RELEASE + '/' + kind + '/llama-server.exe' in current)
    retained_legacy = set()
    # Any other difference in a supported historical base must be restored.
    for path in snapshots:
        snap=read_json(path,{})
        previous={r['path']:r for r in snap.get('files',[]) if r.get('path') in current}
        removed=[r['path'] for r in snap.get('files',[]) if permitted(r.get('path',''))
                 and r['path'] not in current]
        retained_legacy.update(name for name in removed if name.startswith(retained_prefixes))
        unexplained = [name for name in removed if not name.startswith(retained_prefixes)]
        if unexplained:
            raise ValueError('У старой сборки есть отсутствующие управляемые файлы; требуется проверенная миграция: '+', '.join(unexplained[:8]))
        for name,row in current.items():
            if snap['edition'] not in editions[name]:continue
            old=previous.get(name)
            if not old or old.get('sha256')!=row['sha256']:selected.add(name)
    # Overlay metadata can be newer than the base manifest when ZIPs were stacked.
    # Read only small manifests, never unpack historic payloads or user data.
    for archive_path in (root/'Сборки/Патчи').glob('*.zip'):
        with zipfile.ZipFile(archive_path) as archive:
            manifests=[n for n in archive.namelist() if n=='UPDATE.json' or n.endswith('/patch.json')]
            if len(manifests)!=1:continue
            info=archive.getinfo(manifests[0])
            if info.file_size>64*1024**2:raise ValueError('Неожиданно большой манифест '+archive_path.name)
            data=json.loads(archive.read(info))
            try:in_range=first<=_version(data.get('app_version'))<=last
            except ValueError:in_range=False
            for row in data.get('files',[]):
                name=row.get('path')
                if name in current and row.get('sha256'):
                    known.setdefault(name,set()).add(row['sha256'])
                    if row['sha256']!=current[name]['sha256'] or (in_range and name.startswith(('runtime/','MiniMaxRuntime/'))):
                        selected.add(name)
    # Load one baseline at a time; storing all 30k-entry manifests together
    # needlessly consumes gigabytes on a production machine.
    for path in snapshots:
        snap=read_json(path,{})
        for row in snap.get('files',[]):
            name=row.get('path')
            if name in selected and row.get('sha256'):known.setdefault(name,set()).add(row['sha256'])
    source_versions=_historical_source_hashes(source_root,selected,first,last,known)
    rows=[]
    for name in sorted(selected):
        row=current[name];path=source[name]
        if not path.is_file() or path.stat().st_size!=row['bytes'] or digest(path)!=row['sha256']:
            raise ValueError('Файл сборки не совпадает с манифестом: '+name)
        if name in SMALL_MODELS and row['sha256']!=SMALL_MODELS[name]:
            raise ValueError('Непроверенная служебная модель: '+name)
        rows.append({**{k:row[k] for k in ('path','bytes','sha256')},
                     'previous_sha256':sorted(known.get(name,set())), 'editions':sorted(editions[name])})
    commit=commits.pop()
    spec={'schema':3,'format':'cumulative-verified','family':'MiniMax Studio','minimum_version':minimum,
          'app_version':version,'release':release,'source_commit':commit,'supported_base_snapshots':sorted(versions,key=_version),
          'historical_source_commits':source_versions,'editions':['full','lite'],'files':rows,'includes_large_models':False,
          'retained_legacy_files':sorted(retained_legacy)}
    output_dir=Path(output_dir) if output_dir else root/'Сборки/Патчи';output_dir.mkdir(parents=True,exist_ok=True)
    output=output_dir/f'MiniMax-Studio-{version}-cumulative-from-{minimum}.zip'
    if output.exists():raise ValueError('Такой накопительный пакет уже существует; не перезаписывайте выпуск.')
    folder=f'MiniMax Studio Update {version}'
    cmd='@echo off\r\nchcp 65001 >nul\r\npowershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0update.ps1"\r\npause\r\n'
    ps=r'''$ErrorActionPreference = 'Stop'
$target = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$runtime = Join-Path $target 'runtime'
$runner = Join-Path $runtime ('update-runner-' + [guid]::NewGuid().ToString('N'))
$code = 1
try {
    New-Item -ItemType Directory -Path $runner | Out-Null
    Get-ChildItem -LiteralPath (Join-Path $runtime 'python') -File | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $runner }
    Get-ChildItem -LiteralPath $runner -Filter 'python*._pth' | ForEach-Object {
        $zip = $_.BaseName + '.zip'
        [IO.File]::WriteAllText($_.FullName, "$zip`n.`n", [Text.Encoding]::ASCII)
    }
    & (Join-Path $runner 'python.exe') -B (Join-Path $PSScriptRoot 'apply_patch.py') --target $target
    $code = $LASTEXITCODE
} catch { Write-Host $_.Exception.Message }
finally {
    if (Test-Path -LiteralPath $runner) {
        $resolved = (Resolve-Path -LiteralPath $runner).Path
        if ([IO.Path]::GetDirectoryName($resolved) -eq $runtime -and [IO.Path]::GetFileName($resolved).StartsWith('update-runner-')) {
            Remove-Item -LiteralPath $resolved -Recurse -Force
        }
    }
}
exit $code
'''
    guide=(f'Накопительное обновление MiniMax Studio {version}, Full/Lite начиная с {minimum}.\n'
           'Закройте Studio и движок. Распакуйте папку обновления из ZIP в папку Studio рядом с MiniMax Studio.exe.\n'
           'Откройте папку обновления и запустите UPDATE.cmd. Промежуточные патчи не нужны.\n'
           'Обновление проверяет файлы, не допускает понижения версии и сохраняет резервную копию изменяемых файлов.\n'
           'Проекты, настройки, ключи, пользовательские LoRA и большие модели не входят в пакет.\n')
    temporary=output.with_suffix('.building')
    try:
        with zipfile.ZipFile(temporary,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            z.writestr(folder+'/patch.json',json.dumps(spec,ensure_ascii=False,indent=2).encode('utf-8'))
            z.writestr(folder+'/apply_patch.py',(source_root/'studio/patch_installer.py').read_bytes())
            z.writestr(folder+'/UPDATE.cmd',cmd.encode('utf-8'))
            z.writestr(folder+'/update.ps1',ps.encode('utf-8-sig'))
            z.writestr(folder+'/ПРОЧИТАЙТЕ.txt',guide.encode('utf-8-sig'))
            for row in rows:z.write(source[row['path']],folder+'/payload/'+row['path'])
        with zipfile.ZipFile(temporary) as z:
            for row in rows:
                h=hashlib.sha256()
                with z.open(folder+'/payload/'+row['path']) as stream:
                    for block in iter(lambda:stream.read(8*1024*1024),b''):h.update(block)
                if h.hexdigest()!=row['sha256']:raise ValueError('Повреждён файл ZIP: '+row['path'])
        temporary.rename(output)
    except Exception:
        temporary.unlink(missing_ok=True);raise
    result={'path':str(output),'bytes':output.stat().st_size,'sha256':digest(output),'files':len(rows),
            'minimum_version':minimum,'app_version':version,'release':release,'source_commit':commit,
            'payload_bytes':sum(row['bytes'] for row in rows),'snapshot_versions':spec['supported_base_snapshots']}
    atomic_json(output.with_suffix('.json'),result)
    return result
