"""Check the pre-paint theme and the actual settings handler without a browser."""
from pathlib import Path
import shutil
import subprocess
import unittest

FRONTEND = Path(__file__).resolve().parents[1] / 'frontend'


class ThemeDefaults(unittest.TestCase):
    def test_each_workspace_loads_theme_before_css(self):
        for name in ('index', 'audio', 'characters', 'clip-editor', 'loras', 'motion'):
            html = (FRONTEND / (name + '.html')).read_text(encoding='utf8')
            self.assertLess(html.index('theme-init.js'), html.index('stylesheet'), name)
            self.assertLess(html.index('theme-init.js'), html.index('studio-themes.js'), name)

    @unittest.skipUnless(shutil.which('node'), 'JavaScript runtime required')
    def test_saved_choices_and_legacy_default(self):
        subprocess.run(['node', '-e', r"""
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const init = fs.readFileSync('theme-init.js', 'utf8');
const panel = fs.readFileSync('studio-themes.js', 'utf8');
const key = 'minimax:theme';
function open(values, denied=false) {
  const events = {}, fields = {};
  const element = () => ({setAttribute(){},add(){},append(){},after(){},querySelector(name){
    const field=element();
    fields[name] ??= field;
    return field;
  }});
  const document = {documentElement:{dataset:{}},head:{append(){}},createElement:element,
    getElementById(){},querySelector(){},addEventListener(){}};
  const context = vm.createContext({document,Option:function(){},localStorage:{
    getItem(name){if(denied)throw Error();return values[name]??null;},
    setItem(name,value){if(denied)throw Error();values[name]=value;}
  },addEventListener(name,fn){events[name]=fn;}});
  context.window=context;
  vm.runInContext(init,context);
  const root=document.documentElement.dataset;
  context.studioPrepareBlossomFonts=async()=>{};
  vm.runInContext(panel,context);
  const field=fields.select;
  assert.equal(field.value,root.theme);
  return {root,field,events};
}
const fresh={};
assert.equal(open(fresh).root.theme,'blossom');
assert.deepEqual(fresh,{});
assert.equal(open({},true).root.theme,'blossom');
assert.equal(open({[key]:'unknown'}).root.theme,'blossom');
for(const theme of ['dark','light','ocean','blossom','blossom-dark','flowers']){
  assert.equal(open({[key]:theme}).root.theme,theme);
}
const legacy={[key]:'flowers','minimax:flowers-design':'1'};
const first=open(legacy), second=open(legacy);
assert.equal(first.root.theme,'blossom');
assert.equal(legacy[key],'flowers');
first.field.value='flowers';
first.field.onchange();
assert.equal(open(legacy).root.theme,'flowers');
second.events.storage({key:'minimax:theme-chosen'});
assert.equal(second.root.theme,'flowers');
assert.equal(second.field.value,'flowers');
first.field.value='ocean';
first.field.onchange();
assert.equal(open(legacy).root.theme,'ocean');
delete legacy[key];
second.events.storage({key:null});
assert.equal(second.field.value,'blossom');
"""], cwd=FRONTEND, check=True, timeout=20)
