"""Build and validate a Mortoize WotLK fork installer from an explicit file map."""
from io import BytesIO, StringIO
from pathlib import Path
import hashlib
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def sha(raw): return hashlib.sha256(raw).hexdigest()


def git(*args):
    return subprocess.check_output(['git', '--no-optional-locks', '-C', str(ROOT), *args], stderr=subprocess.PIPE).decode().strip()


def tests(root):
    # Run the existing behavioral regressions against the actual source or extracted installer.
    script = '''import io,json,sys,unittest
suite=unittest.defaultTestLoader.discover('tests',pattern='test_*.py')
stream=io.StringIO();result=unittest.TextTestRunner(stream=stream,verbosity=2).run(suite)
print(json.dumps(dict(tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),skipped=len(result.skipped),output=stream.getvalue())))
sys.exit(0 if result.wasSuccessful() and not result.skipped and result.testsRun else 1)
'''
    p = subprocess.run([sys.executable, '-B', '-c', script], cwd=root, capture_output=True, text=True, encoding='utf-8')
    if p.returncode: raise RuntimeError(p.stdout + p.stderr)
    return json.loads(p.stdout)


def validate(files, config):
    from lupa.lua51 import LuaRuntime
    vm = LuaRuntime(encoding=None, unpack_returned_tuples=True)
    parse = vm.eval('function(s,n)local f,e=loadstring(s,n);return f~=nil,e end')
    spelling = {n.casefold(): n for n in files}
    assert len(spelling) == len(files), 'Case-colliding paths'
    parsed = 0
    for name, raw in files.items():
        parts = name.split('/')
        assert not name.startswith('/') and '\\' not in name and ':' not in name and '..' not in parts
        assert parts[0] in config['roots']
        assert not any(p.lower() in ['.git', 'tests', 'development', 'wtf', 'savedvariables', '__pycache__'] for p in parts)
        if name.endswith('.lua'):
            ok, error = parse(raw.removeprefix(b'\xef\xbb\xbf'), name.encode())
            assert ok, (name, error)
            parsed += 1
    pending = [root + '/' + root + '.toc' for root in config['roots']]
    seen = set()
    while pending:
        name = pending.pop()
        if name in seen: continue
        seen.add(name)
        raw = files[name]
        if name.endswith('.toc'):
            text = raw.decode('utf-8-sig')
            assert re.search(r'^##\s*Interface:\s*30300\s*$', text, re.M), name
            assert re.search(r'^##\s*X-Mortoize-Release:\s*' + re.escape(config['version']) + r'\s*$', text, re.M), name
            refs = [x.strip() for x in text.splitlines() if x.strip() and not x.lstrip().startswith('#')]
        else:
            refs = [x.get('file') for x in ET.fromstring(raw).iter() if x.tag.rsplit('}',1)[-1] in ['Script', 'Include'] and x.get('file')]
        for ref in refs:
            dest = posixpath.normpath(posixpath.dirname(name) + '/' + ref.replace('\\', '/'))
            assert dest.casefold() in spelling, (name, dest)
            actual = spelling[dest.casefold()]
            if actual.endswith(('.xml', '.toc')): pending.append(actual)
    from lua_compat import validate_lua
    dual_engine=validate_lua(files)
    return dict(lua51_files_parsed=parsed,toc_xml_load_files_checked=len(seen),dual_engine=dual_engine)


def build():
    config = json.loads((ROOT/'mortoize-release.json').read_text('utf-8'))
    files = {target:(ROOT/source).read_bytes() for target, source in config['files'].items()}
    syntax = validate(files, config)
    source_tests = tests(ROOT)
    assert source_tests['tests'] == config['expected_tests']
    stream = BytesIO()
    with zipfile.ZipFile(stream, 'w') as archive:
        for name, raw in sorted(files.items()):
            info = zipfile.ZipInfo(name, (2026,1,1,0,0,0)); info.create_system=3; info.external_attr=0o644<<16
            archive.writestr(info, raw, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    raw = stream.getvalue()
    with tempfile.TemporaryDirectory(prefix='mortoize-installer-') as tmp:
        extracted = Path(tmp)
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            assert archive.testzip() is None
            assert set(archive.namelist()) == set(files)
            for name in archive.namelist():
                assert archive.read(name) == files[name]
                path = extracted/name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(archive.read(name))
        if config.get('repository_layout') == 'single_root':
            testroot = extracted/config['roots'][0]
        else: testroot = extracted
        shutil.copytree(ROOT/'tests', testroot/'tests', ignore=shutil.ignore_patterns('__pycache__'))
        installer_tests = tests(testroot)
        assert installer_tests['tests'] == config['expected_tests']
    out = ROOT/'dist'; out.mkdir(exist_ok=True)
    target = out/config['asset']
    if target.exists(): assert target.read_bytes() == raw, 'Existing immutable installer differs'
    else: target.write_bytes(raw)
    receipt = dict(status='passed',candidate_sha256=sha(raw),source=source_tests,installer=installer_tests,
                   syntax=syntax,native_client_tested=False)
    (out/'test-results.json').write_text(json.dumps(receipt,indent=2)+'\n','utf-8')
    manifest = dict(schema=1,addon=config['addon'],repository=config['repository'],version=config['version'],
                    source_commit=git('rev-parse','HEAD'),source_dirty=bool(git('status','--porcelain','--untracked-files=no')),
                    asset=config['asset'],sha256=sha(raw),files={n:sha(b)for n,b in sorted(files.items())},
                    roots=config['roots'],native_client_tested=False,upstream_native_versions=config['native_versions'],
                    tests_sha256=sha((out/'test-results.json').read_bytes()))
    (out/'build-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n','utf-8')
    (out/'SHA256SUMS.txt').write_text(sha(raw)+'  '+config['asset']+'\n','utf-8')
    print(json.dumps(dict(version=config['version'],files=len(files),source_tests=source_tests['tests'],
                          installer_tests=installer_tests['tests'],sha256=sha(raw),**syntax)))


if __name__ == '__main__':
    assert sys.argv[1:] == ['ci'], 'Usage: python Development/mortoize_release.py ci'
    build()
