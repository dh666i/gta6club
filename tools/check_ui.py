"""Offline browser checks for Club. Uses Playwright Chromium, temporary data and simulated measurements."""
from pathlib import Path
import argparse, math, sys,os,json,tempfile,threading,functools,traceback,contextlib
from unittest.mock import patch, PropertyMock
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from playwright.sync_api import expect, sync_playwright
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))

from launcher.paths import Paths, update_json, atomic_bytes
from launcher import __version__, xess_cuda
from bridge import Desktop

class Requests(SimpleHTTPRequestHandler):
    def log_message(self,*args):
        pass

class Session:
    def __init__(self,profile,mode):
        self.profile=profile
        self.paths=paths=Paths.for_user(root,profile)
        self.copy=''
        self.mode=mode
        self.calls=[]
        self.failures=[]
        self.fake=dict(graphicsAdapter=dict(name='NVIDIA GeForce RTX 4060',vram=8*1024**3),
                       performance=sample(), latestPerformance=sample()['sample'])
        update_json(paths.local/'first-run-v1.json',dict(state='completed',cacheRevision=3,playerReady=True))
        if mode!='empty':
            folder=profile/'D盘内的一个特别特别长的目录'/'Games'/'Grand Theft Auto VI'
            atomic_bytes(folder/'game_scarlett_master.exe',b'test')
            atomic_bytes(folder/'MicrosoftGame.Config',b'<Game><TitleId>7952987A</TitleId></Game>')
            update_json(paths.config_json,{'game_dir':str(folder)})
            for i in range(18):
                atomic_bytes(paths.saves/f'SARC{i:04d}~10234/v7/0',b'player data')
            update_json(xess_cuda.prefs(paths),dict(enabled=True,multiplier="3x"))
        self.app=app=Desktop(paths)
        app.health.hardware=lambda *args,**kw:{'gpus':[dict(name='NVIDIA GeForce RTX 4060 Laptop GPU',vram=7956*1024**2)],'display':dict(width=1920,height=1080,hz=144)}
        if mode!='empty':
            app.save_picture(dict(console='series-x',resolution='2560x1440',frame_generation='2x',upscaler='fsr') if paths.selected_larp_variant=='amd' else dict(console='series-x',resolution='2560x1440',skip_bink=True,frame_generation='2x',upscaler='dlss'))
        app.first_run.start()
    def call(self,msg):
        method=msg['method']
        params=msg.get('params',{})
        self.calls.append((method,params))
        if isinstance(self.fake.get(method),Exception):
            return dict(id=msg['id'],ok=False,error=str(self.fake[method]))
        def run():
            if method in self.fake:
                return self.fake[method]
            if method in ('shaderHeap','setShaderHeap'):
                raise AssertionError("Driver settings require test data")
            if method=='window.mapShortcut': return False
            if method.startswith('window.'): return None
            if method=='copyText':
                self.copy=params['text']
                return True
            if method=='scanGames': return {'directories':[]}
            if method=='startUpdateCheck':
                return dict(state='current',currentVersion='v'+__version__,provider='CNB')
            if method=='componentCheck':return self.app.run('componentStatus',{})
            if method=='lanScan':return []
            if method=='lanStatus':
                return dict(self.app.run('lanStatus',{}),interfaces=['192.168.1.20'],player="玩家",roomName="派对")
            if method=='mapCatalog':raise ValueError('测试离线地图')
            if method in ['setMod','prepareVisualExtension','componentOffer','applyWorldsmithKeys','install','launch','launchNative','launchSafe','launchCompatible','pickGame','openFolder','openCrash','openGroupInvite','installUpdate','prepareKernel','componentAction','chooseGame','precompile','installMod','installFsrSdk','installGraphicsSdk','mapLink','lanCreate','lanJoin','rescanLegacyCache']:
                raise AssertionError(method)
            response=self.app.run(method,params)
            if self.mode=='ready':
                if method=='career':
                    response['trend']=[dict(p,end=p['time'],engine='LARP') for p in reversed(sample()['points'][::3])]
                if method in ('runtime','home'):
                    runtime=response['runtime'] if method=='home' else response
                    runtime.update(ready=True,coreReady=True,coreVersion='v1.4.0',nativeReady=True,missingGraphics=[],problems=[])
                if method in ('home','kernelStatus'):
                    kernels=response['kernels'] if method=='home' else response
                    kernels['items'][0].update(ready=True,version='v1.4.0')
            return response
        try:
            result=run()
            return json.loads(json.dumps(dict(id=msg['id'],ok=True,result=result),default=str))
        except Exception as error:
            if method!='mapCatalog':
                traceback.print_exc()
                self.failures.append((method,str(error)))
            return dict(id=msg['id'],ok=False,error=str(error))

@contextlib.contextmanager
def browser(mode='ready',width=760,height=540,variant='nvidia',reduce=True,scale=1):
    with contextlib.ExitStack() as stack:
        profile=Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="club-ui-")))
        stack.enter_context(patch.dict(os.environ, LOCALAPPDATA=str(profile),
            PLAYWRIGHT_BROWSERS_PATH=str(Path(os.environ['LOCALAPPDATA'])/'ms-playwright')))
        stack.enter_context(patch.object(Paths,'offers_vodka',new_callable=PropertyMock,return_value=variant=='nvidia'))
        stack.enter_context(patch.object(Paths,'selected_larp_variant',new_callable=PropertyMock,return_value=variant))
        stack.enter_context(patch('launcher.runtime._processes',return_value={}))
        stack.enter_context(patch('launcher.play_sessions._processes',return_value={}))
        stack.enter_context(patch('bridge.Desktop._prepare_detected_gpu_runtime'))
        stack.enter_context(patch('bridge.lan_rooms.interfaces',return_value=[]))
        stack.enter_context(patch('bridge.Mods.start_trainer_previews'))
        session=Session(profile,mode)
        server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Requests,directory=str(root/'ui')))
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        stack.callback(server.server_close)
        stack.callback(server.shutdown)
        p=stack.enter_context(sync_playwright())
        chrome=p.chromium.launch()
        stack.callback(chrome.close)
        ctx=chrome.new_context(device_scale_factor=scale,viewport=dict(width=width,height=height),locale='zh-CN',reduced_motion='reduce' if reduce else 'no-preference')
        pg=ctx.new_page()
        pg.set_default_timeout(6000)
        pg.on('pageerror',lambda e: (session.failures.append(('page',str(e))),print('PAGEERR',e)))
        pg.on('console',lambda e:print('console:',e.text[:150]) if e.type in ('warning','error')
              and not e.text.startswith('Failed to load resource') else None)
        ctx.route('**/*',lambda route: route.continue_() if route.request.url.startswith('http://127.0.0.1:'+str(server.server_port)+'/') else route.abort())
        pg.expose_function('callLocal',session.call)
        pg.add_init_script("""window.chrome=window.chrome||{};let hooks=[];window.incoming=data=>hooks.forEach(f=>f({data}));window.chrome.webview={
            addEventListener:(k,f)=>hooks.push(f),
            postMessage:async message=>{
                const request=JSON.parse(message), delay=window.delays?.[request.method];
                if(delay)await new Promise(ok=>setTimeout(ok,delay));
                const data=await window.callLocal(request);
                hooks.forEach(fn=>fn({data}));
            }
        }""")
        pg.goto('http://127.0.0.1:'+str(server.server_port)+'/')
        pg.wait_for_selector('main[aria-busy=false]')
        pg.wait_for_timeout(120)
        yield pg,session

def navigate(pg,target):
    pg.locator('.sidebar [data-page="'+target+'"]').click()
    pg.wait_for_selector('main[data-page="'+target+'"][aria-busy=false]')
    pg.wait_for_timeout(150)
    if '暂时无法读取' in pg.locator('main').inner_text(): raise AssertionError(pg.locator('main').inner_text()[:250])

def sample():
    points=[]
    for i in range(45):
        fps=round(42+7*math.sin(i*.32)-12*(i in (9,30)),1)
        points.append(dict(time=f"2026-12-14T19:11:{i:02d}",gameFps=fps,presentFps=fps*2,
                           generatedFps=None if i in (14,15) else fps,
                           peakMiB=7552 if i==29 else 6000+i*10,slowWindows=int(i in (9,30))))
    metrics=dict(gameFps=42,presentFps=84,generatedFps=42,peakMiB=7552,
                 usedMiB=7350,budgetMiB=7600,smoothness=86,slowWindows=2,timedWindows=45)
    record=dict(id='demo',end=points[-1]['time'],metrics=metrics,count=45,physicalCount=45,generatedCount=43,
                duration=45,profile='LARP')
    return dict(sample=record,seconds=60,sources=[dict(id='demo',label='演示记录')],source='demo',
                saved=False,history=[],warnings=[],points=points)


def layout(pg, name, output=None):
    pg.wait_for_timeout(190)
    detail=pg.evaluate("""()=>{
        const main=document.querySelector('main'),side=document.querySelector('.sidebar');
        const overflow=[...document.querySelectorAll('button,h2,h3,.choice-value,.nav-label,.help,.row-actions,.key-row')]
          .filter(e=>e.clientWidth>0&&e.scrollWidth-e.clientWidth>4)
          .map(e=>[e.className.slice(0,30),e.scrollWidth-e.clientWidth]);
        return {main:[main.scrollWidth-main.clientWidth,main.scrollHeight-main.clientHeight],
            sidebar:side.scrollHeight-side.clientHeight,overflow:overflow.slice(0,6)};
    }""")
    width=pg.viewport_size['width']
    if output:
        pg.screenshot(path=str(output/(name+str(width)+'.png')),scale="css")
    assert max(*detail['main'],detail['sidebar'])<=1 and not detail['overflow'],(name,width,detail)
    return name


def chart(pg):
    plot=pg.locator('canvas.perf-plot')
    plot.wait_for()
    pg.wait_for_timeout(280)
    box=plot.bounding_box()
    y=box['y']+.43*box['height']
    pg.mouse.move(box['x']+.18*box['width'],y)
    pg.mouse.down()
    pg.mouse.move(box['x']+.85*box['width'],y,steps=8)
    pg.mouse.up()
    interval=pg.locator('.perf-interval')
    assert interval.is_visible() and '峰值' in interval.inner_text(),interval.inner_text()
    legend=pg.locator('[data-curve=gameFps]')
    legend.click()
    assert legend.get_attribute('aria-pressed')=='false'
    legend.click()
    interval.locator("button").click()
    assert not interval.is_visible()
    plot.focus()
    pg.keyboard.press('End')
    pg.keyboard.press('Shift+ArrowLeft')
    assert '2 点' in interval.inner_text()
    pg.keyboard.press('Escape')
    assert not interval.is_visible()
    assert 'NaN' not in pg.locator('main').inner_text()
    pg.mouse.move(2,2)
    plot.evaluate("e=>e.blur()")


def graphic_check(pg):
    memory=pg.locator('#graphics-memory')
    pg.locator("#graphics-memory",has_text="4060").wait_for()
    assert '7.2' in memory.inner_text(),memory.inner_text()
    select=pg.locator('[data-field=frame_generator]')
    pg.evaluate("window.sameField=document.querySelector('[data-field=resolution]');void 0")
    select.select_option('fsr',force=True)
    assert pg.evaluate("sameField===document.querySelector('[data-field=resolution]')")
    assert pg.evaluate("""()=>Array.from(document.querySelectorAll('select[data-field]')).every(s=>
      s.selectedIndex>=0&&s.options[s.selectedIndex].textContent===s.parentNode.querySelector('.choice-value').textContent)""")
    pg.locator('.diff-trigger').click()
    pg.locator('[data-revert]').click()
    pg.wait_for_selector('.diff-trigger',state='hidden')
    btn=pg.locator('[data-field=card_budget_mb]+.choice-button')
    btn.click()
    pg.keyboard.press('ArrowDown')
    pg.keyboard.press('ArrowUp')
    menu=pg.locator('#club-options')
    bounds=menu.bounding_box()
    assert bounds and bounds['y']>=0 and bounds['y']+bounds['height']<=pg.viewport_size['height']+1
    pg.keyboard.press('Escape')
    assert btn.get_attribute("aria-expanded")=="false"


def frame_pause_check(pg, s, output=None):
    """The current run must not look like the original or the next profile."""
    with patch('launcher.larp_picture.supported', return_value=True):
        s.app.save_picture(dict(upscaler="dlss", frame_generator="dlss", frame_generation="3x",
                                frame_rate="120", fg_backend="streamline", reflex="on", map_compat="on"))
        saved = s.app.picture_view()["values"]
        prefs = xess_cuda.prefs(s.paths).read_bytes()
        navigate(pg, "graphics")
        def tab(name):
            pg.locator('[data-graphics-tab='+name+']').click()
            pg.wait_for_selector('[data-graphics-view='+name+']')
        def check(label):
            control = pg.locator('.frame-value[data-field=frame_generation]')
            assert control.inner_text() == label
            assert "3×" in control.locator("..").inner_text()
            assert pg.locator('.frame-value[data-field=frame_rate]').inner_text() == "60 FPS"
            assert pg.locator('[data-action=saveGraphics]').is_disabled()
        check("启动时关闭")
        tab("frames")
        check("启动时关闭")
        for _ in range(2):
            pg.locator('[data-edit-original]').click()
            assert pg.locator('select[data-field=frame_generation]').input_value() == "3x"
            assert not pg.locator('.frame-override').count()
            pg.locator('[data-edit-original]').click()
            check("启动时关闭")
            assert pg.locator('[data-field=frame_generation]').count() == 1
        layout(pg, "frame-pause-next", output)
        record = dict(kind="game", status="running", pid=77777, engine="larp", variant="nvidia",
                      mapRecovery=True, gpuRecovery=True,
                      graphics=dict(LARP_FRAME_GENERATION="off", LARP_FRAME_RATE="60"))
        with patch.object(s.app.runtime, "_session", return_value=record):
            navigate(pg, "home")
            summary = pg.locator('.dashboard-tool[data-page=graphics]').inner_text()
            assert "本局暂停帧生成" in summary and "3×" not in summary
            navigate(pg, "graphics")
            check("本局关闭")
            layout(pg, "frame-pause-current", output)
            pg.locator('[data-map-settings]').click()
            pg.locator('select[data-field=map_compat]').select_option("off", force=True)
            pg.wait_for_selector('main[aria-busy=false]')
            tab("frames")
            check("本局关闭")
            record["status"] = "completed"
            s.fake["sessionStatus"] = dict(pending=False, last=dict(status="completed"))
            pg.evaluate("()=>incoming({event:'gameClosed'})")
            pg.wait_for_selector(".frame-override", state="detached")
            pg.wait_for_selector("main[data-page=graphics][aria-busy=false]")
            assert pg.locator('select[data-field=frame_generation]').input_value() == "3x"
            assert pg.locator('select[data-field=frame_rate]').input_value() == "120"
        assert s.app.picture_view()["values"] == dict(saved, map_compat="off")
        assert xess_cuda.prefs(s.paths).read_bytes() == prefs
        assert not s.failures, s.failures


def shader_heap_check(pg,s,output):
    """Exercise the driver UI in isolation, without a native write or UAC."""
    with patch('launcher.larp_picture.supported',return_value=True), \
            patch('launcher.larp_picture._version',return_value='v1.4-rc.2'):
        s.fake['shaderHeap']=dict(current=512,recommended=1024)
        s.fake['setShaderHeap']=dict(current=1024,recommended=1024)
        navigate(pg,'graphics')
        pg.locator('[data-graphics-tab=memory]').click()
        button=pg.locator('.heap-field button')
        expect(button).to_contain_text('512 MiB')
        assert pg.locator('main').evaluate('e=>e.scrollHeight<=e.clientHeight+1')
        if output:pg.screenshot(path=str(output/'heap-memory.png'))
        button.click()
        expect(pg.locator('#modal input:checked')).to_have_value('1024')
        pg.locator('[data-heap-back]').click()
        assert not any(name=='setShaderHeap' for name,args in s.calls)
        button.click()
        pg.locator('[data-heap-apply]').click()
        expect(button).to_contain_text('1024 MiB')
        assert [args for name,args in s.calls if name=='setShaderHeap']==[
            dict(engine='larp',variant='nvidia',size=1024,previous=512)]
        assert pg.locator('[data-action=saveGraphics]').is_disabled()
        s.fake['shaderHeap']=s.fake['setShaderHeap']
        button.click()
        expect(pg.locator('[data-heap-apply]')).to_be_disabled()
        pg.locator('#modal input[value="2048"]').check()
        expect(pg.locator('[data-heap-apply]')).to_be_enabled()
        pg.locator('[data-heap-back]').click()
        assert not s.failures,s.failures


def extension_check(pg,s):
    fav=pg.locator('[data-favorite=ghst]')
    fav.click()
    assert fav.get_attribute('aria-pressed')=='true'
    pg.locator('.toast-undo').click()
    assert fav.get_attribute('aria-pressed')=='false'
    pg.evaluate("window.otherRow=document.querySelectorAll('[data-extension]')[1];void 0")
    status=s.app.run('mods',{})
    mod=next(m for m in status['items'] if m['id']=='ghst')
    toggle=pg.locator('[data-mod=ghst]')
    s.fake['setMod']=ValueError("模拟失败")
    toggle.click()
    retry=pg.locator('[data-retry-mod]')
    retry.wait_for()
    assert not toggle.is_checked()
    mod.update(enabled=True)
    s.fake['setMod']=status
    retry.click()
    pg.wait_for_selector('[data-mod=ghst]:checked:not(:disabled)')
    pg.wait_for_selector('[data-retry-mod]',state='detached')
    assert pg.evaluate("!!otherRow&&otherRow.isConnected")
    mod.update(enabled=False)
    toggle.click()
    pg.locator('.toast-undo').wait_for()
    mod.update(enabled=True)
    pg.locator('.toast-undo').click()
    pg.wait_for_selector('[data-mod=ghst]:checked:not(:disabled)')
    rows=pg.locator('#modRows')
    assert not pg.locator('.extension-options :is([data-step],[data-category],[data-local-tab],[data-paged-list])').count()
    cards=rows.locator('[data-extension]:visible')
    ids=cards.evaluate_all('all=>all.map(e=>e.dataset.extension)')
    assert ids[:5]==['ghst','companion-pets','web-shooters','web-powers','leonida-undead'],ids[:5]
    assert len(ids)==len(status['items'])+len(status.get('unavailableItems',[]))
    assert rows.evaluate('e=>e.scrollHeight>e.clientHeight && e.scrollWidth<=e.clientWidth')
    query=pg.locator('.mod-filters input')
    before=query.bounding_box()['y']
    rows.hover()
    pg.mouse.wheel(0,5000)
    expect(cards.last).to_be_in_viewport(ratio=0.99)
    assert abs(query.bounding_box()['y']-before)<1
    assert not pg.locator('#modHint').is_visible()
    pos=rows.evaluate('e=>e.scrollTop')
    cards.last.locator('[data-favorite]').click()
    assert abs(rows.evaluate('e=>e.scrollTop')-pos)<2
    query.fill('收藏')
    assert cards.count()==1 and cards.first.get_attribute('data-extension')==ids[-1]
    cards.first.locator('[data-favorite]').click()
    expect(rows.locator('.surface-empty')).to_be_visible()
    pg.locator('.toast-undo').click()
    assert cards.count()==1
    query.fill('已开启')
    expect(toggle).to_be_visible()
    query.fill('xyz-no-result')
    rows.locator('[data-reset-filter]').click()
    expect(query).to_have_value('')
    expect(cards.first).to_be_in_viewport(ratio=0.99)
    expect(pg.locator('#modHint')).to_be_visible()
    assert cards.count()==len(ids)


def check_interactions(pg,s,output):
    pg.locator('.path-copy').click()
    pg.wait_for_timeout(140)
    assert s.copy.endswith('Grand Theft Auto VI') and '…' not in s.copy
    pg.locator('[data-action=openCover]').click()
    pg.wait_for_selector("body.immersive")
    pg.keyboard.press("Escape")
    pg.wait_for_selector("body.immersive",state='detached')
    pg.locator('[data-action=openCover]').click()
    pg.wait_for_timeout(490)
    if output:pg.screenshot(path=str(output/'cover.png'))
    pg.keyboard.press("Escape")
    pg.wait_for_selector(".launch-back",state='detached')
    assert pg.evaluate("!document.querySelector('main').inert&&!document.querySelector('.sidebar').inert")
    navigate(pg,'graphics')
    graphic_check(pg)
    navigate(pg,'trainer')
    extension_check(pg,s)
    navigate(pg,'keys')
    pg.locator('[data-player=testKeys]').click()
    pg.keyboard.down('w')
    assert pg.locator('.is-pressed').count()
    pg.keyboard.up('w')
    pg.keyboard.press('Escape')
    pg.locator('[data-physical=Mouse1]').click()
    assert pg.locator('[data-physical=Mouse1].km-selected').count()
    pg.keyboard.press('Escape')
    pg.locator('[data-physical=KeyW]').click()
    if not pg.locator('#modal').is_visible():
        pg.locator('[data-km-assign]').click()
    pg.locator('#km-key').select_option('S',force=True)
    assert '已用于' in pg.locator('.km-warning').inner_text()
    pg.locator('#km-key').select_option('P',force=True)
    pg.locator('[data-km-apply]').click()
    assert '向前' in pg.locator('[data-physical=KeyP]').get_attribute('title')
    assert '向前' not in pg.locator('[data-physical=KeyW]').get_attribute('title')
    pg.locator('.sidebar [data-page=career]').click()
    pg.locator('[data-edit-choice=discard]').click()
    pg.wait_for_selector('main[data-page=career][aria-busy=false]')
    pg.locator('[data-studio=records]').click()
    chart(pg)
    layout(pg,'records',output)
    navigate(pg,'settings')
    pg.locator('[data-page=performance]').click()
    pg.wait_for_selector('main[data-page=performance][aria-busy=false]')
    chart(pg)
    layout(pg,'performance',output)
    pg.evaluate('window.testCanvas=document.querySelector("canvas.perf-plot");void 0')
    s.fake['performance']['sample']['metrics']['gameFps']=41
    pg.locator("[data-reading=gameFps]",has_text="41").wait_for(timeout=8500)
    assert pg.evaluate("testCanvas.isConnected")
    assert not s.failures,s.failures



def check_marker(pg,zoom):
    pg.wait_for_function("""expected=>{
        const rail=document.querySelector('.sidebar');
        const current=rail.querySelector('[aria-current]').getBoundingClientRect();
        const marker=rail.querySelector('.nav-selection').getBoundingClientRect();
        return Math.abs(Number(getComputedStyle(document.body).zoom)-expected)<.001 &&
            current.height>0 && current.bottom<=innerHeight+1 && rail.scrollHeight<=rail.clientHeight+1 &&
            ['x','y','width','height'].every(k=>Math.abs(current[k]-marker[k])<1);
    }""",arg=zoom)


def zoom_check(pg):
    original=pg.viewport_size
    try:
        pg.set_viewport_size(dict(width=1253,height=877))
        navigate(pg,'saves')
        for steps in [-2,5]:
            pg.keyboard.press('Control+0')
            pg.evaluate("""n=>{
                for(let i=0;i<Math.abs(n);i++)
                    window.dispatchEvent(new WheelEvent('wheel',{ctrlKey:true,deltaY:-Math.sign(n)}));
            }""",steps)
            scale=1+steps/10
            check_marker(pg,scale)
            for width,height in [(480,315),(158,26)]:
                pg.set_viewport_size(dict(width=width,height=height))
                expect(pg.locator("body")).to_have_css("zoom","0.8")
                pg.set_viewport_size(dict(width=1253,height=877))
                check_marker(pg,scale)
            navigate(pg,'about')
            check_marker(pg,scale)
            navigate(pg,'graphics')
            check_marker(pg,scale)
            pg.locator('[data-field=resolution]+.choice-button').click()
            pg.wait_for_function("""z=>{
                const b=document.querySelector('[data-field=resolution]').parentElement.getBoundingClientRect();
                const list=document.querySelector('#club-options'),r=list.getBoundingClientRect();
                const gap=list.dataset.side==='above'?b.top-r.bottom:r.top-b.bottom;
                return r.height>0 && r.bottom<=innerHeight && r.top>=0 &&
                    Math.abs(r.x-b.x)<1 && Math.abs(gap-5*z)<1;
            }""",arg=scale)
            pg.keyboard.press('Escape')
            navigate(pg,'saves')
    finally:
        pg.keyboard.press('Control+0')
        pg.set_viewport_size(original)
    check_marker(pg,1)


def check_cover(pg):
    pg.wait_for_selector('.club-starting.art-ready .launch-art[data-current]')
    pg.wait_for_function("""()=>{
        const root=document.querySelector('.club-starting.art-ready');
        const art=root.querySelector('.launch-art[data-current]');
        const title=root.querySelector('h2').getBoundingClientRect();
        const play=root.querySelector('.cover-start .play').getBoundingClientRect();
        const keys=root.querySelector('.launch-keys').getBoundingClientRect();
        const row=root.querySelector('.poster-controls').getBoundingClientRect();
        const status=root.querySelector('.game-status').getBoundingClientRect();
        return art.naturalWidth===3840 && art.naturalHeight===2160 &&
            getComputedStyle(art).opacity==='1' && title.top>0 && title.bottom<=play.top &&
            play.height>0 && play.bottom<=keys.top+1 && keys.bottom<=row.top &&
            row.bottom<=innerHeight && row.right<root.querySelector('.launch-back').getBoundingClientRect().left &&
            Math.max(title.right,status.right,play.right)<=innerWidth*.42;
    }""")
    assert pg.locator('.poster-dot').count() >= 8
    toggle = pg.locator('.poster-toggle')
    if toggle.is_visible():
        toggle.click()
        pg.wait_for_selector('.club-starting.poster-held')
    pg.locator('.poster-dot').last.click()
    pg.wait_for_selector('.poster-dot:nth-last-child(2)[aria-current=true]')
    pg.keyboard.press('ArrowRight')
    pg.wait_for_selector('.poster-dot:first-child[aria-current=true]')
    pg.wait_for_selector('.launch-art:not([data-current])', state='detached')
    assert pg.locator('.launch-art').count() == 1
    if toggle.is_visible():
        toggle.click()
        pg.wait_for_selector('.club-starting:not(.poster-held)')


def launch_check(pg,s):
    s.fake.update(sessionStatus=dict(pending=False,last=dict(status='completed')),
                  finishedScore=dict(score=86,fps=59.3,display=114),
                  launch=dict(pid=5050,engine='larp'),launchProgress=dict(phase='测试中',ended=False),
                  usageTerms=dict(available=True,accepted=True))
    pg.evaluate("window.delays={launch:250};void 0")
    pg.locator('.dashboard-start .play').click()
    pg.wait_for_selector(".club-starting[aria-label='游戏启动进度'] .launch-back:visible")
    pg.evaluate("()=>incoming({event:'gameVisible',pid:5050})")
    pg.wait_for_selector(".club-starting[aria-label='封面模式']")
    original=pg.viewport_size
    pg.set_viewport_size(dict(width=480,height=315))
    expect(pg.locator("body")).to_have_css("zoom","0.8")
    pg.evaluate("()=>incoming({event:'gameClosed',pid:5050})")
    pg.set_viewport_size(original)
    pg.locator('#toast',has_text='本局流畅度 86').wait_for()
    check_marker(pg,1)
    assert pg.locator('.club-starting').is_visible()
    pg.reload()
    pg.wait_for_selector(".club-starting[aria-label='封面模式']")
    check_cover(pg)
    assert pg.evaluate("document.querySelector('main').firstElementChild.inert")
    pg.keyboard.press("Escape")
    pg.wait_for_selector('.launch-back',state='detached')
    assert pg.evaluate("!document.querySelector('main').firstElementChild.inert")
    pg.evaluate("()=>incoming({event:'windowState',maximized:true})")
    assert pg.locator('#maximize').get_attribute('aria-label')=='还原'
    pg.evaluate("()=>incoming({event:'windowState',maximized:false})")
    assert pg.locator('#maximize').get_attribute('aria-label')=='最大化'
    pg.locator('[data-player=players]').click()
    pg.wait_for_timeout(200)
    assert pg.evaluate("()=>!!document.querySelector('#modal').style.transformOrigin")
    pg.locator('[data-player=close]').click()


def extension_loading_check(pg,s,output):
    """Hold the actual list reply, retry, and deliver stale replies out of order."""
    pg.evaluate("""() => {
        const host=window.chrome.webview,post=host.postMessage;
        window.heldMods=[];
        host.postMessage=raw=>{
            const q=JSON.parse(raw);
            if(q.method==="mods"){heldMods.push(q.id);return}
            return post(raw)
        };
        window.restoreMods=()=>{host.postMessage=post};
    }""")
    def reply(index,success=False):
        result=s.app.run("mods",{}) if success else None
        pg.evaluate("""({index,result})=>window.incoming({id:heldMods[index],ok:!!result,
                        result,error:"测试读取失败"})""",dict(index=index,result=json.loads(json.dumps(result,default=str))))
    nav=pg.locator('.sidebar [data-page=trainer]')
    retry=pg.locator('main [data-action=retry]')
    nav.click()
    pg.locator('.surface-loading').wait_for()
    retry.wait_for(timeout=7200)
    assert not pg.locator('.surface-loading,main[inert]').count()
    assert '读取扩展用时较长' in pg.locator('main').inner_text()
    if output:pg.screenshot(path=str(output/'extensions-wait.png'))
    pg.locator('main [data-action=copyIssue]').click()
    pg.wait_for_timeout(220)
    assert '游戏扩展' in s.copy and '读完后' in s.copy
    retry.click()
    pg.locator('.surface-loading').wait_for()
    assert pg.evaluate('heldMods.length')==2
    reply(1)
    pg.get_by_text('测试读取失败',exact=True).wait_for()
    assert not pg.locator('.surface-loading,main[inert]').count()
    reply(0,True)
    pg.wait_for_timeout(90)
    assert '测试读取失败' in pg.locator('main').inner_text()
    retry.click()
    pg.locator('.surface-loading').wait_for()
    assert pg.evaluate('heldMods.length')==3
    reply(2,True)
    pg.locator('#modRows [data-extension=ghst]').wait_for()
    navigate(pg,'saves')
    nav.click()
    pg.locator('.surface-loading').wait_for()
    assert pg.evaluate('heldMods.length')==4
    navigate(pg,'saves')
    reply(3,True)
    pg.wait_for_timeout(130)
    assert pg.locator('main[data-page=saves] #saveRows').count()
    nav.click()
    pg.locator('.surface-loading').wait_for()
    assert pg.evaluate('heldMods.length')==5
    retry.wait_for(timeout=7200)
    reply(4,True)
    pg.locator('#modRows [data-extension=ghst]').wait_for()
    assert not pg.locator('.surface-loading,main[inert],[data-read-issue]').count()
    pg.evaluate('window.restoreMods()')
    assert not s.failures,s.failures


def download_check(pg,s,output):
    pg.evaluate("window.delays={mods:330};void 0")
    pg.locator('.sidebar [data-page=trainer]').click()
    pg.locator('.surface-loading').wait_for()
    pg.wait_for_selector('main[data-page=trainer][aria-busy=false]')
    pg.evaluate("window.delays={prepareVisualExtension:850};void 0")
    btn=pg.locator('[data-action=prepareExtension][data-id=vicenet]')
    pg.evaluate("window.staticRow=document.querySelector('[data-extension=ghst]');void 0")
    s.fake.update(prepareVisualExtension=ValueError('模拟下载失败'),
                  componentProgress=dict(id='vicenet',state='downloading',received=35,size=100))
    btn.click()
    pg.locator('[data-choice=yes]').click()
    pg.locator('.extension-progress',has_text='35%').wait_for()
    assert pg.locator('.sidebar .has-transfer').count()==1
    pg.wait_for_timeout(175)
    if output:pg.screenshot(path=str(output/'progress.png'))
    pg.locator('[data-action=prepareExtension][data-id=vicenet]',has_text='重试').wait_for()
    assert not pg.locator('.sidebar .has-transfer').count()
    s.fake['prepareVisualExtension']=True
    status=s.app.run('mods',{})
    next(m for m in status['items'] if m['id']=='vicenet').update(installed=True,canToggle=True)
    s.fake['mods']=status
    btn.click()
    pg.locator('[data-choice=yes]').click()
    pg.wait_for_selector('[data-extension=vicenet].just-imported')
    assert not pg.locator('.extension-progress').count()
    assert pg.evaluate('staticRow.isConnected')
    s.fake.pop('mods')
    pg.evaluate("window.delays={};void 0")
    navigate(pg,'home')


def map_check(pg,s,output):
    places=[dict(id="p"+str(i),category="easter-egg",group="eggs",x=-3950+i*70,y=420+i*57,
                 area="城区",label="彩蛋",name="剧情"+str(i),note="描述") for i in range(12)]
    s.fake.update(mapCatalog=dict(places=places,state=dict(route=[],done=[])))
    navigate(pg,'map')
    pg.locator('[data-world=route]').click()
    pg.locator('[data-quiet]').check()
    pg.locator('[data-min="30"]').click()
    pg.locator('[data-move]').first.wait_for()
    assert '剧情' not in pg.locator('.club-stops').inner_text()
    pg.locator('[data-share]').click()
    code=pg.locator('[aria-label=路线码]').input_value()
    assert code.startswith('ClubMap-')
    pg.locator('#modal [data-action=dismiss]').click()
    pg.locator('[data-world=route]').click()
    pg.locator('[data-code]').fill(code)
    pg.locator('[data-load]').click()
    pg.locator('[data-move]').first.wait_for()
    pg.keyboard.press('Escape')
    pg.wait_for_selector('#modal[open]',state='detached')
    popup=pg.context.new_page()
    popup.on('pageerror',lambda e:s.failures.append(('map',str(e))))
    popup.set_default_timeout(5000)
    popup.goto(pg.url.split('#')[0]+'#map')
    popup.wait_for_selector('.map-only .map-brand')
    popup.locator('[data-world=route]').click()
    popup.locator('[data-min="30"]').wait_for()
    popup.wait_for_timeout(280)
    if output:popup.screenshot(path=str(output/'map-dialog.png'))
    popup.close()
    assert not s.failures,s.failures
    navigate(pg,'home')



def navigation_timings(pg):
    # Include the next animation frame after the visible page is ready. This
    # measures scheduling in Chromium, not the display's physical refresh rate.
    pg.wait_for_timeout(360)
    result=pg.evaluate("""async()=>{
        const next=()=>new Promise(requestAnimationFrame);
        const pause=ms=>new Promise(ok=>setTimeout(ok,ms));
        let running=true,last=0;
        const intervals=[],clicks=[],pages=[],tasks=[];
        const observer=new PerformanceObserver(events=>events.getEntries().forEach(e=>tasks.push(e.duration)));
        observer.observe({type:'longtask'});
        function frame(t){if(last)intervals.push(t-last);last=t;if(running)requestAnimationFrame(frame)}
        requestAnimationFrame(frame);
        const main=document.querySelector('main'), nav=p=>document.querySelector('.sidebar [data-page="'+p+'"]');
        for(const name of ['home','graphics','trainer','saves','keys','career','about','home']){
            const start=performance.now();
            nav(name).click();
            await next();
            if(!nav(name).classList.contains('active'))throw new Error('tab not active: '+name);
            clicks.push(performance.now()-start);
            while(main.dataset.page!==name||main.getAttribute('aria-busy')!=='false'){
                if(performance.now()-start>5000)throw new Error('page timeout: '+name);
                await next();
            }
            pages.push(performance.now()-start);
            await pause(260);
        }
        for(const name of ['graphics','saves','keys','home','trainer','career','about','home']){
            nav(name).click();await next();
        }
        await pause(550);running=false;observer.disconnect();
        if(main.dataset.page!=='home'||main.inert||main.getAttribute('aria-busy')!=='false'||
           document.querySelector('.surface-flight,.surface-loading')||!main.querySelector('.dashboard-hero')){
            throw new Error('interrupted navigation leaked a pending view');
        }
        const stats=a=>{
            const t=a.sort((a,b)=>a-b),f=p=>+(t[Math.max(0,Math.ceil(t.length*p)-1)]||0).toFixed(2);
            return {samples:t.length,p50:f(.5),p95:f(.95),max:f(1)};
        };
        return {nextFrameMs:stats(clicks),readyMs:stats(pages),frameMs:stats(intervals),longTasksMs:stats(tasks)};
    }""")
    result["goalsMs"]=dict(click=50,ready=250,hz60=16.7,hz120=8.3)
    result["responsePassed"]=result['nextFrameMs']['p95']<=50 and result['readyMs']['p95']<=250
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,help="Optional directory for screenshots and JSON.")
    parser.add_argument('--quick',action='store_true',help='Only test the compact layout.')
    args=parser.parse_args()
    output=args.output
    if output:output.mkdir(parents=True,exist_ok=True)
    report={'layouts':[], 'timings':{}}
    cases=[(760,540,1,False),(1120,720,1,False),(1536,864,1.25,False),
           (1707,960,1.5,True),(2194,1234,1.75,True)]
    for width,height,scale,reduce in cases[:1] if args.quick else cases:
        with browser('ready',width,height,reduce=reduce,scale=scale) as (pg,s):
            pages=[]
            try:
                for name in ('home','graphics','keys','trainer','saves','career','lan','cache','settings','about'):
                    if name!='home':navigate(pg,name)
                    pages.append(layout(pg,name,output))
                report['layouts'].append(dict(width=width,height=height,scale=scale,reduce=reduce,pages=pages))
                print('layout',width,height,scale,pages,flush=True)
                if width in (760,1120):
                    t=report['timings'][width]=navigation_timings(pg)
                    print('timings',width,t,flush=True)
                    check_interactions(pg,s,output)
                    zoom_check(pg)
                    navigate(pg,'home')
                    launch_check(pg,s)
                    download_check(pg,s,output)
                    map_check(pg,s,output)
                if reduce:
                    assert pg.evaluate('ClubSurface.quiet()')
                    navigate(pg,'home')
                    pg.locator('[data-action=openCover]').click()
                    pg.keyboard.press('Escape')
                    assert not pg.locator('.surface-cover,.surface-flight').count()
                assert not s.failures,s.failures
            except Exception:
                if output:pg.screenshot(path=str(output/'error.png'))
                raise
    with browser('ready',1240,840) as (pg,s):
        extension_loading_check(pg,s,output)
    with browser('ready') as (pg,s):
        frame_pause_check(pg,s,output)
    with browser('ready') as (pg,s):
        shader_heap_check(pg,s,output)
    if output:(output/'check-ui.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    assert all(t['responsePassed'] for t in report['timings'].values()),report['timings']
    print('OK',sum(len(c['pages']) for c in report['layouts']),'page layouts')


if __name__=='__main__':
    main()

