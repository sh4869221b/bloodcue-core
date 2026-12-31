// WebView boundary check for both packages. Native code exercises the
// semantics with Windows APIs and synthetic fixtures in tests/shared.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { join, relative, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const core = fileURLToPath(new URL('../', import.meta.url));
const app = dirname(core);
const product = process.env.BLOODCUE_PRODUCT || 'Core';
assert.ok(['Core','Local','Stream'].includes(product));

function walk(dir) {
  return readdirSync(dir, {withFileTypes:true}).flatMap(item => {
    if (item.name.startsWith('.')) return [];
    const name = join(dir,item.name);
    if (item.isDirectory()) return walk(name);
    return name.endsWith('.blood') ? [[name, readFileSync(name,'utf8')]] : [];
  });
}
function production(root, paths, prefix) {
  return paths.flatMap(dir => walk(join(root,dir))).map(([name,code]) =>
    [prefix + relative(root,name).replaceAll('\\','/'),code]);
}
const files = production(core,['cue','browse','windows'],'bloodcue-core/');
if (product !== 'Core') {
  const dirs = product === 'Stream' ? ['source','delivery'] : ['source'];
  files.push(...production(app, dirs, ''));
  const identity = readFileSync(join(app,'source','version.blood'),'utf8');
  assert.ok(identity.includes('PRODUCT_NAME:str="BloodCue '+product+'"'));
}
function used(pattern) {
  return files.filter(([,code]) => pattern.test(code)).map(([path])=>path.replaceAll('\\','/')).sort();
}
const source = name => readFileSync(join(core, 'windows', name+'.blood'),'utf8');

test('only interactive login can create a visible controller',()=>{
  assert.deepEqual(used(/\b(?:browser_begin|make_controller)\(/), [
    'bloodcue-core/windows/account/login_window.blood','bloodcue-core/windows/account/web_session.blood'
  ]);
  assert.deepEqual(used(/Com\.wv_environment\(/),['bloodcue-core/windows/account/web_session.blood']);
  assert.match(source('account'), /if mode==\.Interactive \{show_login\(mut app\);return\}/);
  assert.match(source('account/login_window'), /app\.account\.mode!=\.Interactive/);
  assert.doesNotMatch(source('dialogs/navigation'), /LOGIN_VIEW\s*=>\s*\.Window/);
});
test('checking, ordinary use and logout have no script or hidden browser fallback',()=>{
  assert.deepEqual(used(/\b(?:wv_script|eval_on_page|ExecuteScript|OPEN_OFFICIAL|StreamPlayer|navigate_watch|OfficialScreen|hide_login|WATCH_WINDOW|WEB_PLAY_SCOPE)\b/),[]);
  assert.deepEqual(used(/Com\.wv_cookies\(/),['bloodcue-core/windows/account/login_result.blood']);
  assert.deepEqual(used(/\bweb\.hidden\b|\bapp\.web\b/).filter(p=>!p.includes('windows/account')&&!p.endsWith('/windows/dialogs.blood')),[]);
  assert.match(source('account/login_window'),/dismiss_login\(mut app\)\s*let \.Some\(proof\)=ticket[\s\S]*start_check\(mut app,move proof\)/);
});
test('lifetime is bounded and the reusable session is protected by Windows',()=>{
  assert.match(source('account/login_window'),/d\.section is \.Login && d\.close \{cancel_login/);
  assert.match(source('account/web_session'),/release\(web\.controller\)[\s\S]*release\(web\.env\)/);
  assert.match(source('account/protection'),/Win\.protect\(input,0,entropy,0,0,1,mut result\)/);
  assert.match(source('account/protection'),/Win\.unprotect\(input,0,entropy,0,0,1,mut result\)/);
  assert.match(source('account'),/app\.account\.save\.expires=value\.expires/);
  assert.match(source('account/save'),/if expires!=0 \{q\.cipher=proof\.cipher\.clone\(\)\}/);
});
test('no login capability in public, thumbnail, or fragment requests',()=>{
  assert.deepEqual(used(/\bCookie: user_session=/),['bloodcue-core/windows/account/native_api.blood']);
  assert.deepEqual(used(/\bsession_line\(/),[
    'bloodcue-core/windows/account/native_api.blood',
    ...(product === 'Stream' ? ['source/relay/https.blood'] : [])
  ]);
  assert.match(source('comments/history_request'), /request_bytes\(http,req\)/);
  assert.match(source('comments/http'), /send_https\(session,request,""\)/);
  assert.doesNotMatch(source('account/transport'),/env\(|PROBE|[Ff]ixture/);
});

test('login navigation and cookie handoff require the visible WebView controller',()=>{
  const setup = source('account/web_session');
  for (const name of ['browser_begin', 'make_controller']) {
    const body = setup.split('priv fn '+name+'(')[1].split('\n}')[0];
    assert.match(body, /if [^\n]*Win\.visible\(web\.hwnd\)==0 \{return false\}/, name);
  }
  assert.match(setup, /fn navigate_official[\s\S]*?if !visible_login\(web\)/);
  assert.match(setup, /Com\.wv_value\(slot\(web\.controller,3\),web\.controller,mut shown\)>=0 && shown\[0\]!=0/);
  assert.doesNotMatch(setup, /wv_int\(slot\((?:ctl|web\.controller),4\),[^,]+,0\)/);
  assert.match(source('account/login_window'),/!present_login\(app\.web,app\.windows\)[\s\S]+?navigate_official\(mut app\.web,target\)/);
  assert.match(source('account/login_result'), /visible_login\(web\) && web\.view!=0/);
  assert.deepEqual(used(/\b(?:test_login_fn|pending_login|bc_test_login)\b/),[]);
});

test('only startup, explicit actions and login results can start account requests',()=>{
  const account=source('account');
  assert.deepEqual(used(/\bstart_check\(/),['bloodcue-core/windows/account.blood','bloodcue-core/windows/account/login_window.blood']);
  const pump=account.split('priv fn service_account(')[1].split('\ntest "')[0];
  assert.equal(pump.match(/\baccount_request\(/g)?.length,1);
  assert.match(pump,/if app\.request is \.Account\(request\) \{\s*app\.request=\.Idle\s*account_request\(mut app,request\)/);
  assert.doesNotMatch(pump,/start_check\(|\.Restore\b|\.Check\b|\bsubmit\(|show_login\(/);
  assert.match(pump,/wall_ms\(\)\/1000>=app\.account\.expires/);
  assert.deepEqual(used(/\.Account\(\.(?:Restore|Check)\)/),[
    'bloodcue-core/windows/account.blood','bloodcue-core/windows/dialogs/navigation.blood',
    'bloodcue-core/windows/dialogs/options.blood','bloodcue-core/windows/ui/commands.blood'
  ]);
});

test('the public Commons tree only uses a bounded guest GET and never a web controller',()=>{
  const worker=source('browse/tree_worker');
  assert.match(worker,/browse\.tree_path\(q\)/);
  assert.match(worker,/host:browse\.TREE_HOST,path,limit:browse\.TREE_LIMIT/);
  assert.match(worker,/request_bytes\(session,req\)/);
  assert.doesNotMatch(worker,/session_line|send_https|winhttp_send|post:|\.account\b|\.web\b/);
  assert.doesNotMatch(source('dialogs/related'),/browser_begin|\.web\b|\.account\b|request_bytes|Win\.wait\(/);
});
