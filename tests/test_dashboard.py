"""Exercise the assembled board page without importing camera, Hailo or remote-core drivers."""
import ast
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / 'bringup/board/install_interaction_boot.py'
RUNTIME = ROOT / 'runtime'
SAMPLE = '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAADAAQDASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAf/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFQEBAQAAAAAAAAAAAAAAAAAABQf/xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oADAMBAAIRAxEAPwCOALiMf//Z'


def assembled():
    def tree(name):
        return ast.parse((RUNTIME / f'interaction_{name}.py').read_text())

    def function(module, name, scope):
        f, = [n for n in ast.walk(tree(module)) if isinstance(n, ast.FunctionDef) and n.name == name]
        exec(compile(ast.Module(body=[f], type_ignores=[]), module, 'exec'), scope)
        return scope[name]

    a, = [n for n in tree('fusion').body if isinstance(n, ast.Assign)
          and getattr(n.targets[0], 'id', '') == 'PAGE']
    base = ast.literal_eval(a.value.func.value).encode()
    app = SimpleNamespace(fusion_ui=SimpleNamespace(PAGE=base))
    pose = function('pose_app', 'install_page', {'fusion_ui': app.fusion_ui})
    stable = function('pose_stable', 'page', {'original_page': pose, 'app': app})
    render = function('actions', 'dashboard_view', {})
    function('actions', 'page', {'original': stable, 'app': app, 'dashboard_view': render})()
    return app.fusion_ui.PAGE.decode()


# The real page polls /state, and two clicks POST a normalized rectangle to /roi.
# The fixture supplies the actual API shape; it deliberately has no timing fields.
MOCK = """
let frame=0, saved=null, online=true, count=12;
window.fetch=async (url,opt={})=>{
 if(url==='/roi'){saved=JSON.parse(opt.body).roi;return {ok:true,json:async()=>({roi:saved})};}
 if(url!=='/state')throw Error('unexpected URL '+url);
 frame++;
 const events=Array.from({length:count},(_,i)=>({unix_ms:1730000000000+i*3000,
   message:i%2?'移走物品；先前辨識為瓶子；曾見手腕接近（影像推定）':'放上：杯子（影像推定）；曾見手腕接近（影像推定）'}));
 return {ok:online,json:async()=>({vision:{valid:true,image:'IMAGE',frame,detections:[{label:'杯子',score:.91}],
  pose:{valid:true,visible:12,held_count:2,hand:{revision:1,message:'手腕接近'}}},
  fusion:{events,revision:1,roi:saved||[.1,.2,.8,.9],message:'秤台有杯子（影像推定）'},
  sensors:{usable:true,presence:{present:true},temperature:{valid:true,object_c:25.3}}})};
};
window.fixture={get saved(){return saved;},get frame(){return frame;},set online(v){online=v;},set count(v){count=v;}};
""".replace('IMAGE', SAMPLE)

PROBE = r"""
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const must=(ok,m)=>{if(!ok)throw Error(m)};
async function until(fn,msg){for(let i=0;i<160;i++){if(fn())return;await wait(25)}throw Error(msg)}
(async()=>{
 const pane=document.querySelector('iframe'),out=document.querySelector('#verdict');
 for(const [w,h,limit] of [[1920,900,12],[1536,720,3],[1536,720,12],[1280,600,12],[390,740,12]]){
  pane.style.width=w+'px';pane.style.height=h+'px';
  if(!pane.srcdoc){pane.srcdoc=MODEL;await until(()=>pane.contentWindow.fixture,'fixture init')}
  const win=pane.contentWindow,d=pane.contentDocument,el=id=>d.getElementById(id);
  win.fixture.count=limit;
  await until(()=>el('video')?.naturalWidth>0 && el('events').children.length===limit,'frames/events');
  await d.fonts.ready;void d.body.offsetHeight;
  const rect=s=>d.querySelector(s).getBoundingClientRect(),a=rect('.overview'),b=rect('#video'),c=rect('#roi'),
        results=rect('.results'),hist=rect('.history'),last=rect('#events li:last-child'),de=d.documentElement;
  const dim=w+'x'+h+' ('+limit+' events)';
  must(!el('speed')&&!el('pose-detail').textContent.includes('毫秒')&&
       el('pose-detail').textContent==='一歐元平滑｜灰色暫留 2 點','detail '+dim);
  must(el('pose').textContent==='12/17 個關節' && el('load').textContent==='有物品' &&
       el('objects').textContent.includes('杯子') && el('hand').textContent==='手腕接近','status '+dim);
  must(de.scrollWidth<=w+1,'horizontal scroll '+dim);
  if(w>=850){
   must(b.left>=a.right && b.top<a.top+45 && b.width>w*.27,'right-hand preview '+dim);
   must(results.left<a.right && results.top<=a.bottom+16,
        'results moved up '+dim+' results='+Math.round(results.top)+' overview end='+Math.round(a.bottom));
   must(de.scrollHeight<=h+1 && last.bottom<=h+1 && hist.bottom<=h+1 && b.bottom<=h+1,
        'overflow '+dim+' document='+de.scrollHeight+' last='+Math.round(last.bottom)+' image='+Math.round(b.bottom));
  }else{must(b.top>=a.bottom && results.top>=b.bottom,'narrow screen order');}
  for(const k of ['left','top','width','height'])must(Math.abs(b[k]-c[k])<=1,'image/selection '+dim);
  must(Math.abs(b.width/b.height-4/3)<.01,'image ratio '+dim);
 }
 // Exercise selection on the desktop layout, before and after a disconnect.
 pane.style.width='1536px';pane.style.height='720px';
 const win=pane.contentWindow,d=pane.contentDocument,el=id=>d.getElementById(id);
 el('choose').click();const canvas=el('roi'),r=canvas.getBoundingClientRect();
 for(const [x,y] of [[.2,.25],[.7,.8]])canvas.dispatchEvent(new win.MouseEvent('click',{
   clientX:r.left+x*r.width,clientY:r.top+y*r.height,bubbles:true}));
 await until(()=>!!win.fixture.saved && el('tip').textContent.includes('已儲存'),'selection was not posted');
 must(win.fixture.saved.every((v,i)=>Math.abs(v-[.2,.25,.7,.8][i])<.007),'normalized crop');
 el('clear').click();await until(()=>win.fixture.saved===null,'clear');
 win.fixture.online=false;await until(()=>el('notice').textContent.includes('連線中斷'),'disconnect');
 win.fixture.online=true;await until(()=>el('notice').textContent.includes('持續更新'),'recovery');
 out.textContent='PASS';
})().catch(e=>document.querySelector('#verdict').textContent='FAIL '+e.message);
"""


class DashboardTest(unittest.TestCase):
    def test_active_page_and_installer_match(self):
        page = assembled()
        for term in ('id="speed"', 'p.upload_ms', 'p.run_rpc_ms', '影像處理速度', '推論請求往返'):
            self.assertNotIn(term, page)
        for node in ('video', 'roi', 'objects', 'events', 'hand', 'temp', 'pose', 'pose-detail'):
            self.assertEqual(page.count(f'id="{node}"'), 1)
        g = runpy.run_path(str(INSTALLER))
        name = 'interaction_actions.py'
        manual = (INSTALLER.parent / 'manual-baseline' / name).read_text()
        active = (RUNTIME / name).read_text()
        self.assertEqual(g['convert'](name, manual), active)
        self.assertEqual(g['with_dashboard'](active), active)

    def test_desktop_mobile_and_roi(self):
        browser = next((shutil.which(n) for n in ('google-chrome', 'chromium', 'chromium-browser')
                        if shutil.which(n) and subprocess.run([n, '--version'],
                              capture_output=True).returncode == 0), None)
        if not browser:
            if os.environ.get('GITHUB_ACTIONS') == 'true':
                self.fail('A Chromium-based browser is required for dashboard checks.')
            self.skipTest('No Chromium browser executable')
        model = assembled().replace('<title>', '<script>'+MOCK+'</script><title>', 1)
        data = json.dumps(model, ensure_ascii=False).replace('<', r'\u003c')
        harness = ('<!doctype html><meta charset="utf-8"><pre id="verdict">WAIT</pre>'
                   '<iframe style="border:0"></iframe><script>const MODEL='+data+';'+PROBE+'</script>')
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / 'probe.html'
            f.write_text(harness)
            result = subprocess.run([
                browser, '--headless', '--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage',
                '--user-data-dir='+str(Path(td)/'profile'), '--force-device-scale-factor=1',
                '--window-size=2000,1100', '--virtual-time-budget=22000', '--dump-dom', f.as_uri()
            ], text=True, capture_output=True, timeout=60, check=True)
            verdict = result.stdout.split('<pre id="verdict">', 1)[-1].split('</pre>', 1)[0]
            self.assertEqual(verdict, 'PASS')


if __name__ == '__main__':
    unittest.main()
