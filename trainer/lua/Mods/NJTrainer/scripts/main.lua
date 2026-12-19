-- Northern Journey (Skog) UE4SS Lua Trainer Backend
-- Works with nj_trainer_ui.dll (DX11 ImGui Chinese Overlay)

local UEHelpers = require("UEHelpers")

local function get_mod_root()
    local src = debug.getinfo(1, "S").source
    if src:sub(1, 1) == "@" then
        src = src:sub(2)
    end
    src = src:gsub("/", "\\")
    -- scripts\main.lua -> mod root
    local scripts_dir = src:match("^(.*)\\[^\\]+$") or "."
    local mod_root = scripts_dir:match("^(.*)\\[^\\]+$") or scripts_dir
    return mod_root
end

local MOD_ROOT = get_mod_root()
local MODS_DIR = MOD_ROOT:match("^(.*)\\[^\\]+$") or MOD_ROOT
local RUNTIME_DIR = MOD_ROOT .. "\\runtime"
local UI_TO_LUA = RUNTIME_DIR .. "\\ui_to_lua.cfg"
local LUA_TO_UI = RUNTIME_DIR .. "\\lua_to_ui.cfg"
local DLL_PATH = MODS_DIR .. "\\shared\\nj_overlay_host.dll"

print("[NJTrainer] Mod root: " .. MOD_ROOT)

-- Start native DX11 ImGui Chinese Overlay Host (Trainer Module)
local function start_overlay()
    local loader, err = package.loadlib(DLL_PATH, "StartNJTrainerModule")
    if loader then
        pcall(loader)
        print("[NJTrainer] Native ImGui trainer module started: " .. DLL_PATH)
    else
        print("[NJTrainer] Failed to load overlay host DLL: " .. tostring(err))
    end
end

start_overlay()

-- State & defaults
local state = {
    god_mode = false,
    inf_ammo = false,
    inf_flask = false,
    stealth = false,
    no_fall_death = false,
    fly_mode = false,
    noclip = false,
    walk_speed_mult = 1.0,
    jump_mult = 1.0,
    gravity_scale = 1.0,
    time_scale = 1.0,
    fov = 0.0,
    damage_mult = 1.0,
    action_seq = 0,
    action_name = "",
    action_arg = "",
}

local last_handled_seq = 0
local last_status_msg = "修改器已就绪 (Insert / F1 切换面板)"
local saved_slots = { nil, nil, nil }

-- Baseline movement/damage values captured per player instance
local cached_player_addr = 0
local base_walk_speed = 600.0
local base_jump_z = 420.0
local base_proj_damage = 10
local prev_fly_mode = false
local prev_noclip = false
local prev_stealth = false
local prev_time_scale = 1.0
local prev_walk_mult = 1.0
local prev_jump_mult = 1.0
local prev_dmg_mult = 1.0
local debug_cam_active = false

local MAP_CN_NAMES = {
    Menu = "主菜单",
    Logo = "启动界面",
    StartMap = "费达峡湾·启程",
    StartMap1 = "死水井",
    Gronnskog = "林间小径 / 绿谷",
    Gravhauger = "渡鸦沼泽",
    Mellom1 = "河丘",
    UnderTjern = "水妖池塘 / 三叶虫墓穴",
    Skog = "酸木林",
    Fjordvegg = "坠碎崖",
    Fjelldal = "绿隙谷 / 花岗裂谷",
    Toppfjell = "闹鬼冰川",
    Trollgrotte = "巨魔洞窟 上层",
    Trollgrotte2 = "巨魔洞窟 深处",
    Drommeskog = "酸木林·梦境",
    Ruin = "失温荒原 / 遗迹",
    Mare = "梦魇沼泽",
    Nidhogg = "暗喉洞",
    Nidhugg2 = "淹没地脉",
    Prest = "死水井教堂",
    Portal2 = "太初深渊",
    Slutten = "终章·归途",
}

local WEAPON_CN_NAMES = {
    Slynge = "投石索",
    SlyngeExplo = "爆裂投石弹",
    Armbrost = "猎熊巨弩",
    AutoArmbrost = "转轮连发弩",
    TrekkeArmbrost = "虫群速射弩",
    Ballista = "重型弩炮",
    Bue = "东方长弓",
    Oks = "出土飞斧",
    Spyd = "投矛",
    Sverd = "冥渊飞剑",
    Harpun = "鱼叉",
    Rakett = "火箭",
    Tordenstav = "雷霆法杖",
    Hornstavn = "献祭法杖",
    SlangeStav = "蠕虫法杖",
    TauTrinse = "滑索滑轮",
}

local function localize_map_name(raw)
    if not raw or raw == "" then return "主菜单" end
    return MAP_CN_NAMES[raw] or raw
end

local WEAPON_AMMO_GROUPS = {
    { flag = "Slynge",         loaded = "SlyngeLadet",         total = "SlyngeTotal",         max = "SlyngeMax",         def = 50 },
    { flag = "Armbrost",       loaded = "ArmbrostLadet",       total = "ArmbrostTotal",       max = nil,                 def = 50 },
    { flag = "AutoArmbrost",   loaded = "AutoArmbrostLadet",   total = "AutoArmbrostTotal",   max = "RotasjonArmbrostMax", def = 80 },
    { flag = "TrekkeArmbrost", loaded = "TrekkeArmbrostLadet", total = "TrekkeArmbrostTotal", max = "TrekkeArmbrostMax", def = 50 },
    { flag = "Ballista",       loaded = "BallistaLadet",       total = "BallistaTotal",       max = "BallistaMax",       def = 30 },
    { flag = "Bue",            loaded = "BueLadet",            total = "BueTotal",            max = "BueMax",            def = 60 },
    { flag = "Oks",            loaded = "OksLadet",            total = "OksTotal",            max = nil,                 def = 30 },
    { flag = "Spyd",           loaded = "SpydLadet",           total = "SpydTotal",           max = nil,                 def = 30 },
    { flag = "Sverd",          loaded = "SverdLadet",          total = "SverdTotal",          max = "SverdMax",          def = 99 },
    { flag = "Harpun",         loaded = nil,                   total = "HarpunTotal",         max = nil,                 def = 40 },
    { flag = "Rakett",         loaded = nil,                   total = "RakettTotal",         max = nil,                 def = 30 },
    { flag = "Tordenstav",     loaded = "TordenstavLadet",     total = "TordenstavTotal",     max = nil,                 def = 99 },
    { flag = "Hornstavn",      loaded = "HornstavLadet",       total = "HornstavTotal",       max = nil,                 def = 99 },
    { flag = "SlangeStav",     loaded = "SlangeStavLadet",     total = "SlangeStavTotal",     max = nil,                 def = 99 },
}

local function safe_get(obj, prop, fallback)
    local ok, val = pcall(function() return obj[prop] end)
    if ok and val ~= nil then
        return val
    end
    return fallback
end

local function safe_set(obj, prop, val)
    pcall(function() obj[prop] = val end)
end

local function find_player()
    local p = FindFirstOf("FirstPersonCharacter_C")
    if p and p:IsValid() then
        return p
    end
    return nil
end

local function read_ui_config()
    local f = io.open(UI_TO_LUA, "rb")
    if not f then return end
    local content = f:read("*a")
    f:close()
    if not content then return end

    for line in content:gmatch("[^\r\n]+") do
        local k, v = line:match("^([^=]+)=(.*)$")
        if k and v then
            if k == "god_mode" then state.god_mode = (v == "1")
            elseif k == "inf_ammo" then state.inf_ammo = (v == "1")
            elseif k == "inf_flask" then state.inf_flask = (v == "1")
            elseif k == "stealth" then state.stealth = (v == "1")
            elseif k == "no_fall_death" then state.no_fall_death = (v == "1")
            elseif k == "fly_mode" then state.fly_mode = (v == "1")
            elseif k == "noclip" then state.noclip = (v == "1")
            elseif k == "walk_speed_mult" then state.walk_speed_mult = tonumber(v) or 1.0
            elseif k == "jump_mult" then state.jump_mult = tonumber(v) or 1.0
            elseif k == "gravity_scale" then state.gravity_scale = tonumber(v) or 1.0
            elseif k == "time_scale" then state.time_scale = tonumber(v) or 1.0
            elseif k == "fov" then state.fov = tonumber(v) or 0.0
            elseif k == "damage_mult" then state.damage_mult = tonumber(v) or 1.0
            elseif k == "action_seq" then state.action_seq = tonumber(v) or 0
            elseif k == "action_name" then state.action_name = v
            elseif k == "action_arg" then state.action_arg = v
            end
        end
    end
end

local function refill_all_weapons(player, unlock_all)
    if unlock_all then
        safe_set(player, "Weapon", true)
        safe_set(player, "SlyngeExplo", true)
        safe_set(player, "TauTrinse", true)
    end
    for _, w in ipairs(WEAPON_AMMO_GROUPS) do
        if unlock_all then
            safe_set(player, w.flag, true)
        end
        local owned = unlock_all or (safe_get(player, w.flag, false) == true)
        if owned then
            local target = w.def
            if w.max then
                local m = safe_get(player, w.max, 0)
                if type(m) == "number" and m > target then
                    target = m
                end
            end
            if w.total then safe_set(player, w.total, target) end
            if w.loaded then safe_set(player, w.loaded, math.max(10, math.floor(target / 2))) end
        end
    end
    local am = safe_get(player, "AmmoMax", 30)
    if type(am) ~= "number" or am < 10 then am = 30 end
    safe_set(player, "Ammo", am)
    safe_set(player, "inMag", am)
    safe_set(player, "VapenLadet", am)
    safe_set(player, "VapenTotal", math.max(am, 50))
    safe_set(player, "Energi", 100)
    pcall(function() player:SaveToStorer() end)
end

local function exec_console_cmd(cmd)
    local pc = UEHelpers.GetPlayerController()
    if pc and pc:IsValid() then
        local ok = pcall(function() pc:ConsoleCommand(cmd, true) end)
        if (not ok) or cmd:lower() == "stat none" then
            pcall(function()
                local ksl = StaticFindObject("/Script/Engine.Default__KismetSystemLibrary")
                if ksl and ksl:IsValid() then
                    ksl:ExecuteConsoleCommand(pc:GetWorld(), cmd, pc)
                end
            end)
        end
    end
end

local function disable_debug_camera(player)
    local restored = false
    -- 1. Try active DebugCameraController instances directly
    local dccs = FindAllOf("DebugCameraController")
    if dccs then
        for _, dcc in ipairs(dccs) do
            if dcc and dcc:IsValid() then
                local ok = pcall(function()
                    local cm = dcc.CheatManager
                    if cm and cm:IsValid() then
                        cm:DisableDebugCamera()
                        restored = true
                    end
                end)
                pcall(function()
                    dcc:ConsoleCommand("ToggleDebugCamera", true)
                    restored = true
                end)
            end
        end
    end
    -- 2. Try PlayerController's CheatManager & restore view target
    local pc = UEHelpers.GetPlayerController()
    if pc and pc:IsValid() then
        pcall(function()
            local cm = pc.CheatManager
            if cm and cm:IsValid() then
                cm:DisableDebugCamera()
                restored = true
            end
        end)
        if player and player:IsValid() then
            pcall(function() pc:SetViewTargetWithBlend(player, 0.0, 0, 0.0, false) end)
            pcall(function() pc:Possess(player) end)
        end
    end
    debug_cam_active = false
    return restored
end

local function handle_action(player, name, arg)
    if name == "exec_console" and arg ~= "" then
        exec_console_cmd(arg)
        last_status_msg = "已执行指令: " .. arg
        return
    elseif name == "toggle_debug_camera" then
        if debug_cam_active then
            disable_debug_camera(player)
            last_status_msg = "已关闭自由相机并恢复玩家视角"
        else
            local pc = UEHelpers.GetPlayerController()
            local enabled = false
            if pc and pc:IsValid() then
                pcall(function()
                    local cm = pc.CheatManager
                    if cm and cm:IsValid() then
                        cm:EnableDebugCamera()
                        enabled = true
                    end
                end)
            end
            if not enabled then
                exec_console_cmd("ToggleDebugCamera")
            end
            debug_cam_active = true
            last_status_msg = "已开启自由相机 (再次点击可恢复视角)"
        end
        return
    elseif name == "restore_player_camera" then
        disable_debug_camera(player)
        last_status_msg = "已强制恢复玩家视角"
        return
    elseif name == "open_level" and arg ~= "" then
        debug_cam_active = false
        exec_console_cmd("open " .. arg)
        last_status_msg = "正在传送至关卡: " .. localize_map_name(arg)
        return
    end

    if not player then
        last_status_msg = "请先进入游戏关卡加载角色"
        return
    end

    if name == "heal_full" then
        local lm = safe_get(player, "LifeMax", 100)
        if type(lm) ~= "number" or lm < 100 then lm = 100 end
        safe_set(player, "Life", lm)
        safe_set(player, "Energi", 100)
        safe_set(player, "deadFalling", false)
        last_status_msg = string.format("已恢复满生命 (%d) 与满能量", lm)

    elseif name == "add_flasks" then
        local add = tonumber(arg) or 5
        local cur = safe_get(player, "Healthy", 0)
        if type(cur) ~= "number" then cur = 0 end
        safe_set(player, "Healthy", cur + add)
        pcall(function() player:SaveToStorer() end)
        last_status_msg = string.format("应急生命药水 +%d (当前: %d)", add, cur + add)

    elseif name == "set_life_max" then
        local target = tonumber(arg) or 200
        safe_set(player, "LifeMax", target)
        safe_set(player, "Life", target)
        pcall(function() player:SaveToStorer() end)
        last_status_msg = string.format("生命上限已调整为 %d 并回满", target)

    elseif name == "unlock_all_weapons" then
        refill_all_weapons(player, true)
        last_status_msg = "已解锁全部武器与装备并补满弹药"

    elseif name == "refill_all_ammo" then
        refill_all_weapons(player, false)
        last_status_msg = "已补满所有已拥有武器的弹药与能量"

    elseif name == "unlock_weapon" and arg ~= "" then
        safe_set(player, "Weapon", true)
        safe_set(player, arg, true)
        for _, w in ipairs(WEAPON_AMMO_GROUPS) do
            if w.flag == arg then
                if w.total then safe_set(player, w.total, w.def) end
                if w.loaded then safe_set(player, w.loaded, math.max(10, math.floor(w.def / 2))) end
            end
        end
        pcall(function() player:SaveToStorer() end)
        last_status_msg = "已解锁装备: " .. (WEAPON_CN_NAMES[arg] or arg)

    elseif name == "save_pos" then
        local idx = tonumber(arg) or 1
        local ok, loc = pcall(function() return player:K2_GetActorLocation() end)
        if ok and loc then
            saved_slots[idx] = { X = loc.X, Y = loc.Y, Z = loc.Z }
            last_status_msg = string.format("已保存坐标点 %d (%.0f, %.0f, %.0f)", idx, loc.X, loc.Y, loc.Z)
        end

    elseif name == "load_pos" then
        local idx = tonumber(arg) or 1
        local pos = saved_slots[idx]
        if pos then
            pcall(function()
                player:K2_SetActorLocation({ X = pos.X, Y = pos.Y, Z = pos.Z }, false, {}, true)
            end)
            last_status_msg = string.format("已传送至坐标点 %d", idx)
        else
            last_status_msg = string.format("坐标点 %d 为空，请先记录", idx)
        end

    elseif name == "reset_defaults" then
        local cm = safe_get(player, "CharacterMovement", nil)
        if cm and cm:IsValid() then
            safe_set(cm, "MaxWalkSpeed", base_walk_speed)
            safe_set(cm, "JumpZVelocity", base_jump_z)
            safe_set(cm, "GravityScale", 1.0)
            pcall(function() cm:SetMovementMode(1, 0) end) -- MOVE_Walking
        end
        pcall(function() player:SetActorEnableCollision(true) end)
        safe_set(player, "EnemyInhibit", false)
        safe_set(player, "DisableNoise", false)
        safe_set(player, "ProsjektilSkade", base_proj_damage)
        exec_console_cmd("slomo 1")
        prev_fly_mode = false
        prev_noclip = false
        prev_stealth = false
        prev_time_scale = 1.0
        last_status_msg = "已还原所有默认设置"
    end
end

local function write_telemetry(player)
    local connected = 0
    local map_raw = ""
    local map_name = "主菜单"
    local life, life_max, flasks, energi, ammo, ammo_max = 0, 0, 0, 0, 0, 0
    local px, py, pz, yaw = 0.0, 0.0, 0.0, 0.0

    local world = UEHelpers.GetWorld()
    if world and world:IsValid() then
        local ok, fname = pcall(function() return world:GetFName():ToString() end)
        if ok and fname and fname ~= "" then
            map_raw = fname
            map_name = localize_map_name(fname)
        end
    end

    if player and player:IsValid() then
        connected = 1
        life = tonumber(safe_get(player, "Life", 0)) or 0
        life_max = tonumber(safe_get(player, "LifeMax", 0)) or 0
        flasks = tonumber(safe_get(player, "Healthy", 0)) or 0
        energi = tonumber(safe_get(player, "Energi", 0)) or 0
        ammo = tonumber(safe_get(player, "Ammo", 0)) or 0
        ammo_max = tonumber(safe_get(player, "AmmoMax", 0)) or 0
        local ok, loc = pcall(function() return player:K2_GetActorLocation() end)
        if ok and loc then
            px, py, pz = loc.X or 0, loc.Y or 0, loc.Z or 0
        end
        local got_yaw = false
        local pc = UEHelpers.GetPlayerController()
        if pc and pc:IsValid() then
            local ok_r, rot = pcall(function() return pc:GetControlRotation() end)
            if ok_r and rot and rot.Yaw ~= nil then
                yaw = rot.Yaw
                got_yaw = true
            end
        end
        if not got_yaw then
            local ok_r, rot = pcall(function() return player:K2_GetActorRotation() end)
            if ok_r and rot and rot.Yaw ~= nil then
                yaw = rot.Yaw
            end
        end
    end

    local function fmt_slot(s)
        if not s then return "空" end
        return string.format("%.0f, %.0f, %.0f", s.X, s.Y, s.Z)
    end

    local lines = {
        "connected=" .. tostring(connected),
        "map_raw=" .. tostring(map_raw),
        "map=" .. tostring(map_name),
        "life=" .. tostring(math.floor(life)),
        "life_max=" .. tostring(math.floor(life_max)),
        "flasks=" .. tostring(math.floor(flasks)),
        "energi=" .. tostring(math.floor(energi)),
        "ammo=" .. tostring(math.floor(ammo)),
        "ammo_max=" .. tostring(math.floor(ammo_max)),
        string.format("pos_x=%.2f", px),
        string.format("pos_y=%.2f", py),
        string.format("pos_z=%.2f", pz),
        string.format("yaw=%.2f", yaw),
        "status_msg=" .. tostring(last_status_msg),
        "slot_1=" .. fmt_slot(saved_slots[1]),
        "slot_2=" .. fmt_slot(saved_slots[2]),
        "slot_3=" .. fmt_slot(saved_slots[3]),
    }

    local f = io.open(LUA_TO_UI, "wb")
    if f then
        f:write(table.concat(lines, "\n") .. "\n")
        f:close()
    end
end

local function tick_trainer()
    read_ui_config()
    local player = find_player()

    if player then
        local addr = player:GetAddress()
        if addr ~= cached_player_addr then
            cached_player_addr = addr
            local cm = safe_get(player, "CharacterMovement", nil)
            if cm and cm:IsValid() then
                base_walk_speed = tonumber(safe_get(cm, "MaxWalkSpeed", 600.0)) or 600.0
                base_jump_z = tonumber(safe_get(cm, "JumpZVelocity", 420.0)) or 420.0
                if base_walk_speed < 50.0 then base_walk_speed = 600.0 end
                if base_jump_z < 50.0 then base_jump_z = 420.0 end
            end
            local pd = tonumber(safe_get(player, "ProsjektilSkade", 10)) or 10
            if pd > 0 and pd < 500 then
                base_proj_damage = pd
            end
        end

        -- Continuous toggles
        if state.god_mode then
            local lm = tonumber(safe_get(player, "LifeMax", 100)) or 100
            if lm < 100 then lm = 100 end
            safe_set(player, "Life", lm)
            safe_set(player, "deadFalling", false)
            safe_set(player, "PlayerDied", false)
        end

        if state.no_fall_death then
            safe_set(player, "deadFalling", false)
        end

        if state.inf_flask then
            local cur_f = tonumber(safe_get(player, "Healthy", 0)) or 0
            if cur_f < 9 then
                safe_set(player, "Healthy", 9)
            end
        end

        if state.inf_ammo then
            local am = tonumber(safe_get(player, "AmmoMax", 30)) or 30
            if am < 10 then am = 30 end
            safe_set(player, "Ammo", am)
            safe_set(player, "inMag", am)
            safe_set(player, "VapenLadet", am)
            safe_set(player, "VapenTotal", math.max(am, 50))
            safe_set(player, "Energi", 100)
        end

        if state.stealth then
            safe_set(player, "EnemyInhibit", true)
            safe_set(player, "DisableNoise", true)
            prev_stealth = true
        elseif prev_stealth then
            safe_set(player, "EnemyInhibit", false)
            safe_set(player, "DisableNoise", false)
            prev_stealth = false
        end

        -- Movement & physics
        local cm = safe_get(player, "CharacterMovement", nil)
        if cm and cm:IsValid() then
            if math.abs(state.walk_speed_mult - 1.0) > 0.01 or math.abs(prev_walk_mult - 1.0) > 0.01 then
                safe_set(cm, "MaxWalkSpeed", base_walk_speed * state.walk_speed_mult)
                safe_set(cm, "MaxFlySpeed", base_walk_speed * state.walk_speed_mult * 1.4)
                prev_walk_mult = state.walk_speed_mult
            end
            if math.abs(state.jump_mult - 1.0) > 0.01 or math.abs(prev_jump_mult - 1.0) > 0.01 then
                safe_set(cm, "JumpZVelocity", base_jump_z * state.jump_mult)
                prev_jump_mult = state.jump_mult
            end
            safe_set(cm, "GravityScale", state.gravity_scale)

            local want_fly = state.fly_mode or state.noclip
            if want_fly then
                pcall(function() cm:SetMovementMode(5, 0) end) -- MOVE_Flying
                prev_fly_mode = true
            elseif prev_fly_mode then
                pcall(function() cm:SetMovementMode(1, 0) end) -- MOVE_Walking
                prev_fly_mode = false
            end
        end

        if state.noclip then
            pcall(function() player:SetActorEnableCollision(false) end)
            prev_noclip = true
        elseif prev_noclip then
            pcall(function() player:SetActorEnableCollision(true) end)
            prev_noclip = false
        end

        if state.fov >= 60.0 and state.fov <= 130.0 then
            safe_set(player, "fov", state.fov)
            local cam = safe_get(player, "FirstPersonCamera", nil)
            if cam and cam:IsValid() then
                pcall(function() cam:SetFieldOfView(state.fov) end)
            end
        end

        if state.damage_mult > 1.05 or prev_dmg_mult > 1.05 then
            safe_set(player, "ProsjektilSkade", math.max(1, math.floor(base_proj_damage * state.damage_mult)))
            prev_dmg_mult = state.damage_mult
        end
    end

    -- World time scale
    if math.abs(state.time_scale - prev_time_scale) > 0.01 then
        exec_console_cmd(string.format("slomo %.2f", state.time_scale))
        prev_time_scale = state.time_scale
    end

    -- Handle one-shot actions
    if state.action_seq > last_handled_seq then
        last_handled_seq = state.action_seq
        handle_action(player, state.action_name, state.action_arg)
    end

    write_telemetry(player)
end

-- Poll on GameThread every 120ms
LoopAsync(120, function()
    ExecuteInGameThread(function()
        pcall(tick_trainer)
    end)
    return false
end)

print("[NJTrainer] Lua backend loop initialized.")
