-- Northern Journey (Skog) Standalone Map System (UE4SS Lua Backend)
-- Read-only telemetry & live enemy feeder for NJMap (M: World Map, N: Minimap)
-- Completely decoupled from NJTrainer and localization _P.pak

local UEHelpers = require("UEHelpers")

local function get_mod_root()
    local src = debug.getinfo(1, "S").source
    if src:sub(1, 1) == "@" then
        src = src:sub(2)
    end
    src = src:gsub("/", "\\")
    local scripts_dir = src:match("^(.*)\\[^\\]+$") or "."
    local mod_root = scripts_dir:match("^(.*)\\[^\\]+$") or scripts_dir
    return mod_root
end

local MOD_ROOT = get_mod_root()
local MODS_DIR = MOD_ROOT:match("^(.*)\\[^\\]+$") or MOD_ROOT
local RUNTIME_DIR = MOD_ROOT .. "\\runtime"
local TELEMETRY_PATH = RUNTIME_DIR .. "\\map_telemetry.cfg"
local ENEMIES_PATH = RUNTIME_DIR .. "\\map_enemies.cfg"
local HOST_DLL = MODS_DIR .. "\\shared\\nj_overlay_host.dll"

local ENEMY_CLASSES = {}
do
    local ok, tbl = pcall(dofile, MOD_ROOT .. "\\scripts\\enemy_classes.lua")
    if ok and type(tbl) == "table" then
        ENEMY_CLASSES = tbl
    end
end

print("[NJMap] Mod root: " .. MOD_ROOT)

local function start_map_overlay()
    local loader, err = package.loadlib(HOST_DLL, "StartNJMapModule")
    if loader then
        pcall(loader)
        print("[NJMap] Map overlay module started: " .. HOST_DLL)
    else
        print("[NJMap] Failed to load overlay host DLL: " .. tostring(err))
    end
end

start_map_overlay()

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

local function safe_get(obj, prop)
    local ok, val = pcall(function() return obj[prop] end)
    if ok then return val end
    return nil
end

local function find_player()
    local p = FindFirstOf("FirstPersonCharacter_C")
    if p and p:IsValid() then
        return p
    end
    return nil
end

local function is_enemy_actor(actor)
    local ok_fn, full = pcall(function() return actor:GetFullName() end)
    if not ok_fn or type(full) ~= "string" or full == "" then
        return false
    end
    -- Skip CDOs / archetypes (e.g. "Kleggen_C /Game/...:Default__Kleggen_C")
    if full:find("Default__", 1, true) then
        return false
    end
    -- FullName format: "<ClassName> <OuterPath>.<InstanceName>"
    local short_cls = full:match("^([^%s]+)")
    if not short_cls then
        return false
    end
    return ENEMY_CLASSES[short_cls:lower()] == true
end

local function is_enemy_alive(actor)
    if not actor or not actor:IsValid() then
        return false
    end
    local hidden = safe_get(actor, "bHidden")
    if hidden == true then
        return false
    end
    local dead = safe_get(actor, "Dead")
    if dead == true then
        return false
    end
    local is_dead = safe_get(actor, "bIsDead")
    if is_dead == true then
        return false
    end
    local dod = safe_get(actor, "Dod")
    if dod == true then
        return false
    end
    local life = safe_get(actor, "Life")
    if type(life) == "number" and life <= 0 then
        return false
    end
    local liv = safe_get(actor, "Liv")
    if type(liv) == "number" and liv <= 0 then
        return false
    end
    local health = safe_get(actor, "Health")
    if type(health) == "number" and health <= 0 then
        return false
    end
    return true
end

local cached_enemies = {}
local tick_counter = 0

local function refresh_enemy_cache(player_addr)
    local next_list = {}
    local seen = {}
    local function scan_type(type_name)
        local list = FindAllOf(type_name)
        if not list then return end
        for _, pawn in ipairs(list) do
            if pawn and pawn:IsValid() then
                local addr = 0
                pcall(function() addr = pawn:GetAddress() end)
                if addr ~= 0 and addr ~= player_addr and not seen[addr] then
                    seen[addr] = true
                    if is_enemy_actor(pawn) and is_enemy_alive(pawn) then
                        next_list[#next_list + 1] = pawn
                    end
                end
            end
        end
    end
    scan_type("Character")
    scan_type("Pawn")
    cached_enemies = next_list
end

local function write_enemies_file()
    local lines = {}
    for _, enemy in ipairs(cached_enemies) do
        if is_enemy_alive(enemy) then
            local ok_l, loc = pcall(function() return enemy:K2_GetActorLocation() end)
            if ok_l and loc and loc.X and loc.Y and loc.Z then
                local yaw = 0.0
                local ok_r, rot = pcall(function() return enemy:K2_GetActorRotation() end)
                if ok_r and rot and rot.Yaw ~= nil then
                    yaw = rot.Yaw
                end
                lines[#lines + 1] = string.format("%.1f|%.1f|%.1f|%.1f", loc.X, loc.Y, loc.Z, yaw)
            end
        end
    end

    local f = io.open(ENEMIES_PATH, "wb")
    if f then
        if #lines > 0 then
            f:write(table.concat(lines, "\n") .. "\n")
        else
            f:write("")
        end
        f:close()
    end
end

local function write_map_telemetry()
    tick_counter = tick_counter + 1

    local connected = 0
    local map_raw = ""
    local map_name = "主菜单"
    local px, py, pz, yaw = 0.0, 0.0, 0.0, 0.0
    local player_addr = 0

    local world = UEHelpers.GetWorld()
    if world and world:IsValid() then
        local ok, fname = pcall(function() return world:GetFName():ToString() end)
        if ok and fname and fname ~= "" then
            map_raw = fname
            map_name = MAP_CN_NAMES[fname] or fname
        end
    end

    local player = find_player()
    if player and player:IsValid() then
        connected = 1
        pcall(function() player_addr = player:GetAddress() end)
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

    local lines = {
        "connected=" .. tostring(connected),
        "map_raw=" .. tostring(map_raw),
        "map=" .. tostring(map_name),
        string.format("pos_x=%.2f", px),
        string.format("pos_y=%.2f", py),
        string.format("pos_z=%.2f", pz),
        string.format("yaw=%.2f", yaw),
    }

    local f = io.open(TELEMETRY_PATH, "wb")
    if f then
        f:write(table.concat(lines, "\n") .. "\n")
        f:close()
    end

    -- Refresh enemy roster every 4 ticks (200ms); stream live coords/yaw every tick (50ms)
    if connected == 1 and map_raw ~= "Logo" and map_raw ~= "Menu" and map_raw ~= "Entry" then
        if tick_counter % 4 == 1 then
            refresh_enemy_cache(player_addr)
        end
        write_enemies_file()
    elseif #cached_enemies > 0 then
        cached_enemies = {}
        write_enemies_file()
    end
end

-- Poll on GameThread every 50ms (20Hz) for smooth minimap & live enemy tracking
LoopAsync(50, function()
    ExecuteInGameThread(function()
        pcall(write_map_telemetry)
    end)
    return false
end)

print("[NJMap] Standalone map & live enemy telemetry loop initialized.")
