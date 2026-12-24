-- Club: direct HUD rendering, no external textures or sound.
vise.ui.on_hud(function()
    if not W.open then return end
    local vw,vh=vise.ui.viewport_size()
    if vw<=0 or vh<=0 then return end
    local cx,cy,u=vw/2,vh/2,math.min(vw,vh)/720
    local function label(x,y,s,chosen)
        local w=math.max(108,(vise.ui.measure_text(s) or 90)+24)
        vise.ui.draw_rect(x-w/2,y-19,w,38,chosen and 0.67 or 0.06,0.08,chosen and 0.41 or 0.15,0.94,12)
        vise.ui.draw_text(x-(vise.ui.measure_text(s) or 90)/2,y-10,s,1,1,1,1)
    end
    for i=0,7 do
        local m=bySlot[W.page*8+i]
        local a=math.pi*i/4
        if m then label(cx+math.sin(a)*212*u,cy-math.cos(a)*172*u,(i+1).."  "..m.caps,i==W.sel) end
    end
    label(cx,cy,W.sel>=0 and "松开开始" or "按 1–8 选择舞步",false)
end)
