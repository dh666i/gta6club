-- GTA 6 Club single-player street sparring. Only the spawned challenger is owned.
local npc = require("npc_director")
local director = npc.Director.new({default_cleanup_mode="delete"})
local pending, rival, owner, origin = false, nil, nil, nil
local msg, ttl, age, generation, wins = "", 0, 0, 0, 0

local function call(name, sig, ...)
    local ok, a,b,c = pcall(vise.native.call, name, sig, ...)
    if ok then return a,b,c end
end
local function valid(p)
    return type(p)=="string" and vise.native.handle_valid(p)
end
local function tell(s)
    msg,ttl=s,3
end
local function stop(s)
    generation += 1
    pending,rival,owner,origin=false,nil,nil,nil
    director:cleanup("delete")
    tell(s)
end
local function begin(me)
    local x,y,z=call("ENTITY::GET_ENTITY_COORDS","h,b->v3",me,true)
    if not z then tell("当前位置不可用") return end
    local heading=call("ENTITY::GET_ENTITY_HEADING","h->f32",me) or 0
    local angle=math.rad(heading)
    generation+=1
    local ticket=generation
    age,owner,pending,origin=0,me,true,{x,y,z}
    tell("正在寻找对手…")
    director:spawn_async({model="a_m_y_skater_01", x=x-4*math.sin(angle),y=y+4*math.cos(angle),z=z,
        heading=(heading+180)%360,snap_ground=true,behavior="none",timeout_ms=5000},
        function(ped)
            if generation~=ticket then return end
            pending=false
            if valid(ped) and valid(me) and npc.set_combat_target(ped,me) then
                rival,age=ped,0
                tell("徒手对决开始")
            else
                msg,ttl="无法开始，请换一片空地重试",3
            end
        end)
end
local function tick(dt)
    ttl-=dt
    local pressed=vise.input.is_key_down(0x12) and vise.input.just_pressed("H")
    if not owner and not pressed then return end
    if pressed and owner then stop("已退出拳赛") return end
    local me=call("PLAYER::PLAYER_PED_ID","->h")
    if not valid(me) or (owner and me~=owner) or call("MISC::GET_MISSION_FLAG","->b")
        or call("PED::IS_PED_IN_ANY_VEHICLE","h,b->b",me,false) then
        stop("请在自由活动时步行到空地") return
    end
    if call("ENTITY::IS_ENTITY_DEAD","h->b",me) then stop("本回合落败") return end
    if pressed then begin(me) return end
    age+=dt
    director:tick(dt)
    if pending then
        if age>8 then stop("未找到对手，请稍后重试") end
        return
    end
    if not valid(rival) then stop("本回合结束，请换一片空地重试") return end
    if call("ENTITY::IS_ENTITY_DEAD","h->b",rival) or call("PED::IS_PED_DEAD_OR_DYING","h,b->b",rival,true) then
        wins+=1
        stop("胜利！本次已获胜 "..wins.." 场") return
    end
    local x,y=call("ENTITY::GET_ENTITY_COORDS","h,b->v3",me,true)
    if not y or (x-origin[1])^2+(y-origin[2])^2>25^2 or age>=90 then stop("已离场或时间已到") end
end
vise.on_tick(function(dt)
    if not vise.native.available() then return end
    if not pcall(tick,dt) then stop("拳赛已停止") end
end)
vise.ui.on_hud(function()
    if ttl<=0 and not rival then return end
    local w,h=vise.ui.viewport_size()
    if not w or w<=0 then return end
    local s=ttl>0 and msg or ("徒手对决  "..math.max(0,math.ceil(90-age)).." 秒    Alt+H 退出")
    local width=math.max(320,(vise.ui.measure_text(s) or 300)+36)
    vise.ui.draw_rect((w-width)/2,h*0.12,width,42,0.06,0.04,0.13,0.86,12)
    vise.ui.draw_text((w-width)/2+18,h*0.12+10,s,1,0.91,0.74,1)
end)
vise.on_unload(function() stop("") end)
