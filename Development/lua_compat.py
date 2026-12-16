"""Required offline Lua 5.1/LuaJIT compiler checks; never execute addon code."""
from importlib import import_module
import xml.etree.ElementTree as ET

BACKENDS = ('lua51', 'luajit21')
CONSTANT_LIMIT = 32768


def compiler(backend):
    try:
        vm = import_module('lupa.'+backend).LuaRuntime(encoding=None, unpack_returned_tuples=True)
    except ImportError as error:
        raise ValueError(backend+' compiler is required') from error
    parse = vm.eval(b'''function(s,n)
      compilerStats={gc=0,numeric=0,prototypes=0};
      local f,e=loadstring(s,n);return f~=nil,e,compilerStats
    end''')
    if backend == 'luajit21':
        vm.execute(b'''local u=require('jit.util');jit.attach(function(f)
          local s=compilerStats;if not s then return end
          local i=u.funcinfo(f);s.prototypes=s.prototypes+1
          s.gc=math.max(s.gc,i.gcconsts or 0)
          s.numeric=math.max(s.numeric,i.nconsts or 0)
        end,'bc')''')
    return vm, parse


def compile_source(vm, parse, backend, name, data, constant_limit=CONSTANT_LIMIT):
    ok, error, stats = parse(data.removeprefix(b'\xef\xbb\xbf'), ('@'+name).encode('utf-8'))
    if not ok:
        detail = error.decode('utf-8', 'backslashreplace') if isinstance(error, bytes) else str(error)
        raise ValueError(backend+' '+name+': '+detail)
    result = {k.decode(): v for k, v in stats.items()}
    if backend == 'luajit21' and max(result['gc'], result['numeric']) > constant_limit:
        raise ValueError(backend+' '+name+': constant budget exceeded ('+str(constant_limit)+')')
    vm.gccollect()
    return result


def script_units(files):
    for name, data in sorted(files.items()):
        if name.endswith('.lua'):
            yield name, data
        elif name.endswith('.xml'):
            try:
                tree = ET.fromstring(data)
            except ET.ParseError as error:
                raise ValueError(name+': invalid XML: '+str(error)) from error
            for index, element in enumerate(tree.iter()):
                tag = element.tag.rsplit('}', 1)[-1]
                if (tag.startswith('On') or tag in ('Script', 'Body')) and element.text and element.text.strip():
                    yield name+'::'+tag+':'+str(index), element.text.encode('utf-8')


def validate_lua(files, constant_limit=CONSTANT_LIMIT):
    units = list(script_units(files))
    if not units:
        raise ValueError('No Lua source or XML scripts to validate')
    results = {}
    for backend in BACKENDS:
        vm, parse = compiler(backend)
        maximum = {'gc': 0, 'numeric': 0, 'prototypes': 0, 'units': len(units)}
        for name, data in units:
            row = compile_source(vm, parse, backend, name, data, constant_limit)
            maximum['gc'] = max(maximum['gc'], row['gc'])
            maximum['numeric'] = max(maximum['numeric'], row['numeric'])
            maximum['prototypes'] += row['prototypes']
        results[backend] = maximum
    return results
