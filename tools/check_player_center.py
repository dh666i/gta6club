"""Repeatable offline desktop control checks without launching a game or opening a native dialogue."""
from check_ui import browser, navigate, layout, Path
import argparse

def main(out):
    out.mkdir(parents=True,exist_ok=True)
    for w,h in ((760,540),(1120,720),(1920,810)):
        with browser('ready',w,h,reduce=False) as (page,s):
            s.app.world_map._rows=[dict(id="test-%d"%i,name="示例地点 %d"%i,x=i,y=i,area="测试区") for i in range(12)]
            s.fake['mapCatalog']=dict(places=s.app.world_map._rows,state=dict(route=[],done=[]))
            page.set_default_timeout(4500)
            page.keyboard.press("Control+k")
            for q,title in [("wj","工程车"),("dy","钓鱼"),("xc","显存"),("xgq","GHST"),("kzzh","扩展组合"),("cundangbaohu","存档保护")]:
                page.locator("[aria-controls=clubMatches]").fill(q)
                page.locator("#clubMatches [data-match]").first.wait_for()
                assert title in page.locator("#clubMatches [data-match]").first.inner_text(),q
            page.keyboard.press("Enter")
            page.locator(".pc [data-cmd=after]").wait_for()
            page.keyboard.press("Escape")
            page.locator(".pc [data-cmd=library]").wait_for()
            page.keyboard.press("Escape")
            page.wait_for_selector("#modal",state="hidden")
            for cmd in ("library","profiles","group","cards","compare","report","daily","pins","network","custom","tips","lobby"):
                if cmd=="lobby":navigate(page,"lan")
                page.locator("#tools-shortcut").click()
                page.wait_for_timeout(190)
                if cmd=="library":page.screenshot(path=str(out/("tools%d.png"%w)))
                page.locator('[data-cmd="'+cmd+'"]').click()
                page.wait_for_timeout(360)
                msg=page.locator("#pc-msg").text_content()
                title=page.locator(".pc h2").text_content()
                assert title!="玩家工具" and not msg,(cmd,title,msg,s.failures)
                assert page.evaluate("""()=>{const n=document.querySelector('.pc');return n.getBoundingClientRect().bottom<=innerHeight&&
                    n.scrollWidth<=n.clientWidth+1&&n.querySelector('.pc-scroll').scrollWidth<=n.querySelector('.pc-scroll').clientWidth+2}"""),(w,cmd)
                if cmd=="compare":
                    plan=s.app.plans.capture("键位对照",{"keyboard"})
                    choice=next(i for i in plan["keyboard"] if i["scene"]=="global" and i["key"]=="MoveUp")
                    choice.update(value="F12",inherit=False)
                    file=s.profile/"test.club"
                    s.app.plans._write_export(plan,file)
                    previous=s.app.run
                    def with_path(method,args):
                        if method=="playerCenter" and args.get("op")=="keyPreview":
                            args=dict(args,path=str(file))
                        return previous(method,args)
                    s.app.run=with_path
                    page.locator(".pc [data-cmd=load]").click()
                    page.wait_for_selector("#pc-keyboard .changed")
                    page.wait_for_timeout(320)
                    page.screenshot(path=str(out/("diff%d.png"%w)))
                    page.locator(".pc [data-cmd=apply]").click()
                    page.wait_for_selector("#modal",state="hidden")
                    assert not s.app.run("playerCenter",dict(op="keyPreview",path=str(file)))["changes"]
                    s.app.run=previous
                    continue
                if cmd=="group":
                    page.locator("#pc-name").fill("临时组合")
                    page.locator(".pc [data-cmd=add]").click()
                    page.locator(".pc [data-cmd=g0]").wait_for()
                    page.screenshot(path=str(out/("group%d.png"%w)))
                    page.locator(".pc input[value=menyoo]").check()
                    page.locator(".pc [data-cmd=apply]").click()
                    page.locator(".pc [data-cmd=yes]").wait_for()
                    assert "下载" in page.locator(".pc [data-cmd=yes]").text_content()
                if cmd=="cards":
                    page.keyboard.press("Control+f")
                    assert page.evaluate("document.activeElement.id")=="pc-filter"
                    s.fake["savePoster"]=True
                    for key in ("work","fishing","flight"):
                        idx=next(i for i,x in enumerate(s.app.keyboard_view()["scenes"]) if x["id"]==key)
                        page.evaluate("""i=>{let n=document.querySelector('#pc-scene');n.value=i;n.dispatchEvent(new Event('change',{bubbles:true}))}""",str(idx))
                        page.locator(".pc [data-cmd=picture]").click()
                        page.wait_for_timeout(250)
                        import base64
                        req=[a for k,a in s.calls if k=="savePoster"][-1]
                        image=base64.b64decode(req["jpeg"])
                        assert image.startswith(b"\xff\xd8") and len(image)>20000
                        (out/(key+".jpg")).write_bytes(image)
                    page.evaluate("""()=>{let n=document.querySelector('#pc-scene');n.value='0';n.dispatchEvent(new Event('change',{bubbles:true}))}""")
                    page.locator("#pc-filter").fill("RT")
                    assert "鼠标左键" in page.locator("#pc-card").inner_text()
                if cmd=="network":
                    page.locator('.pc input[value=offline]').check()
                    page.locator('.pc [data-cmd=apply]').click()
                    page.wait_for_selector("#modal",state="hidden")
                    assert page.evaluate('ClubCenter.offline()')
                    continue
                if cmd=="custom":
                    page.locator('[data-cmd=pin6]').click()
                    page.locator('[data-cmd=apply]').click()
                    page.wait_for_selector("#modal",state="hidden")
                    page.wait_for_selector(".dashboard-tools .dashboard-tool[data-page=performance]")
                    continue
                if cmd=="library":
                    page.locator('[data-cmd=after]').click()
                    page.locator('button',has_text='退游备份已开启').wait_for()
                page.screenshot(path=str(out/(cmd+str(w)+".png")))
                page.locator('.pc [data-cmd=close]').click()
                page.wait_for_timeout(100)
            for name in ["home","trainer","saves","graphics","keys"]:
                navigate(page,name)
                layout(page,name,out)
            args=dict(parts="saves graphics mods map career keyboard".split(),path=str(s.profile/"Transfer.clubmove"))
            s.app.run("playerCenter",dict(args,op="save"))
            restored=s.app.run("playerCenter",dict(args,op="load",apply=True))
            assert len(restored["messages"])==6 and "暂未应用" not in str(restored),restored
            page.wait_for_timeout(450)
            assert not s.failures,s.failures
            print("OK",w,flush=True)

if __name__=="__main__":
    a=argparse.ArgumentParser()
    a.add_argument('output',type=Path)
    main(a.parse_args().output)

