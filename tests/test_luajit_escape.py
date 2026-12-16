"""Preserve actual Lua5.1 wildcard escape semantics on both compilers."""
from pathlib import Path
import importlib,unittest,re
ROOT=Path(__file__).resolve().parents[1]
class EscapeTests(unittest.TestCase):
 def test_original_lua51_values_and_full_library_compilation(self):
  old=importlib.import_module('lupa.lua51').LuaRuntime()
  original=old.eval(r'"^%d+\.%d+"')
  raw=(ROOT/'Libs/LibSink-2.0/LibSink-2.0.lua').read_text(encoding='utf-8-sig')
  literal=re.search(r'string.match\(GetAddOnMetadata\("MikScrollingBattleText", "Version"\) or "",("[^"]+")\)',raw)[1]
  for engine in ('lua51','luajit21'):
   vm=importlib.import_module('lupa.'+engine).LuaRuntime();pattern=vm.eval(literal)
   self.assertEqual(original,pattern)
   vm.eval('function(s)local f,e=loadstring(s);assert(f,e)end')(raw)
   for text in ('4.2','5.1','4e0','4x2','10.5','garbage'):
    self.assertEqual(old.eval('function(s,p)return s:match(p)end')(text,original),vm.eval('function(s,p)return s:match(p)end')(text,pattern))
