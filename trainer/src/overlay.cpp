#include "overlay.h"
#include "ipc_bridge.h"
#include "map_system.h"

#include <d3d11.h>
#include <dxgi.h>
#include <shellapi.h>
#include <atomic>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include "imgui.h"
#include "imgui_impl_win32.h"
#include "imgui_impl_dx11.h"
#include "MinHook.h"

extern IMGUI_IMPL_API LRESULT ImGui_ImplWin32_WndProcHandler(HWND hWnd, UINT msg, WPARAM wParam, LPARAM lParam);

namespace NJOverlay {

using PresentFn = HRESULT(__stdcall*)(IDXGISwapChain*, UINT, UINT);
using ResizeBuffersFn = HRESULT(__stdcall*)(IDXGISwapChain*, UINT, UINT, UINT, DXGI_FORMAT, UINT);

static PresentFn oPresent = nullptr;
static ResizeBuffersFn oResizeBuffers = nullptr;

static ID3D11Device* g_device = nullptr;
static ID3D11DeviceContext* g_context = nullptr;
static ID3D11RenderTargetView* g_rtv = nullptr;
static HWND g_hwnd = nullptr;
static WNDPROC oWndProc = nullptr;

static std::atomic<bool> g_initialized{false};
static std::atomic<bool> g_shutting_down{false};
static std::atomic<bool> g_hook_thread_started{false};
static std::atomic<bool> g_enable_trainer{false};
static std::atomic<bool> g_enable_map{false};
static std::atomic<bool> g_menu_open{false}; // Start hidden; show brief toast on launch
static bool g_pin_watermark = false;
static uint64_t g_init_tick = 0;

static IpcBridge g_ipc;
static IpcBridge g_map_ipc;
static MapSystem g_map;
static TrainerSettings g_settings;
static GameTelemetry g_telemetry;
static GameTelemetry g_map_telemetry;
static char g_console_input[256] = "";
static int g_custom_life_max = 200;

struct WeaponEntry {
    const char* label;
    const char* prop_name;
};

static const WeaponEntry kWeapons[] = {
    {"投石索", "Slynge"},
    {"爆裂投石弹", "SlyngeExplo"},
    {"猎熊巨弩", "Armbrost"},
    {"转轮连发弩", "AutoArmbrost"},
    {"虫群速射弩", "TrekkeArmbrost"},
    {"重型弩炮", "Ballista"},
    {"东方长弓", "Bue"},
    {"出土飞斧", "Oks"},
    {"投矛", "Spyd"},
    {"冥渊飞剑", "Sverd"},
    {"鱼叉", "Harpun"},
    {"火箭", "Rakett"},
    {"雷霆法杖", "Tordenstav"},
    {"献祭法杖", "Hornstavn"},
    {"蠕虫法杖", "SlangeStav"},
    {"滑索滑轮", "TauTrinse"},
};

struct LevelEntry {
    const char* map_id;
    const char* cn_name;
};

static const LevelEntry kLevels[] = {
    {"StartMap", "费达峡湾·启程 (StartMap)"},
    {"StartMap1", "死水井 (StartMap1)"},
    {"Gronnskog", "林间小径 / 绿谷 (Gronnskog)"},
    {"Gravhauger", "渡鸦沼泽 (Gravhauger)"},
    {"Mellom1", "河丘 (Mellom1)"},
    {"UnderTjern", "水妖池塘 / 三叶虫墓穴 (UnderTjern)"},
    {"Skog", "酸木林 (Skog)"},
    {"Fjordvegg", "坠碎崖 (Fjordvegg)"},
    {"Fjelldal", "绿隙谷 / 花岗裂谷 (Fjelldal)"},
    {"Toppfjell", "闹鬼冰川 (Toppfjell)"},
    {"Trollgrotte", "巨魔洞窟 上层 (Trollgrotte)"},
    {"Trollgrotte2", "巨魔洞窟 深处 (Trollgrotte2)"},
    {"Drommeskog", "酸木林·梦境 (Drommeskog)"},
    {"Ruin", "失温荒原 / 遗迹 (Ruin)"},
    {"Mare", "梦魇沼泽 (Mare)"},
    {"Nidhogg", "暗喉洞 (Nidhogg)"},
    {"Nidhugg2", "淹没地脉 (Nidhugg2)"},
    {"Prest", "死水井教堂 (Prest)"},
    {"Portal2", "太初深渊 (Portal2)"},
    {"Slutten", "终章·归途 (Slutten)"},
};

static std::wstring GetModuleDirectory(HMODULE mod) {
    wchar_t buf[MAX_PATH] = {};
    if (GetModuleFileNameW(mod, buf, MAX_PATH) == 0) {
        return L".";
    }
    std::wstring path(buf);
    size_t pos = path.find_last_of(L"\\/");
    return (pos == std::wstring::npos) ? L"." : path.substr(0, pos);
}

static void TriggerAction(const char* name, const char* arg = "") {
    g_settings.action_seq++;
    g_settings.action_name = name;
    g_settings.action_arg = arg ? arg : "";
    g_ipc.PushSettings(g_settings);
}

static void SyncSettings() {
    g_ipc.PushSettings(g_settings);
}

static void CreateRenderTarget(IDXGISwapChain* pSwapChain) {
    ID3D11Texture2D* pBackBuffer = nullptr;
    if (SUCCEEDED(pSwapChain->GetBuffer(0, __uuidof(ID3D11Texture2D), reinterpret_cast<void**>(&pBackBuffer))) && pBackBuffer) {
        g_device->CreateRenderTargetView(pBackBuffer, nullptr, &g_rtv);
        pBackBuffer->Release();
    }
}

static void CleanupRenderTarget() {
    if (g_rtv) {
        g_rtv->Release();
        g_rtv = nullptr;
    }
}

static void ApplyNordicTheme() {
    ImGuiStyle& style = ImGui::GetStyle();
    style.WindowRounding = 8.0f;
    style.FrameRounding = 5.0f;
    style.GrabRounding = 4.0f;
    style.TabRounding = 5.0f;
    style.PopupRounding = 6.0f;
    style.ScrollbarRounding = 6.0f;
    style.WindowPadding = ImVec2(14.0f, 12.0f);
    style.FramePadding = ImVec2(8.0f, 5.0f);
    style.ItemSpacing = ImVec2(8.0f, 7.0f);
    style.WindowBorderSize = 1.0f;

    ImVec4* c = style.Colors;
    c[ImGuiCol_Text]                 = ImVec4(0.93f, 0.94f, 0.92f, 1.00f);
    c[ImGuiCol_TextDisabled]         = ImVec4(0.55f, 0.58f, 0.56f, 1.00f);
    c[ImGuiCol_WindowBg]             = ImVec4(0.08f, 0.10f, 0.11f, 0.93f);
    c[ImGuiCol_ChildBg]              = ImVec4(0.11f, 0.13f, 0.14f, 0.65f);
    c[ImGuiCol_PopupBg]              = ImVec4(0.09f, 0.11f, 0.12f, 0.96f);
    c[ImGuiCol_Border]               = ImVec4(0.32f, 0.36f, 0.33f, 0.60f);
    c[ImGuiCol_FrameBg]              = ImVec4(0.15f, 0.18f, 0.19f, 0.85f);
    c[ImGuiCol_FrameBgHovered]       = ImVec4(0.22f, 0.27f, 0.28f, 0.95f);
    c[ImGuiCol_FrameBgActive]        = ImVec4(0.27f, 0.34f, 0.33f, 1.00f);
    c[ImGuiCol_TitleBg]              = ImVec4(0.07f, 0.09f, 0.10f, 0.98f);
    c[ImGuiCol_TitleBgActive]        = ImVec4(0.12f, 0.17f, 0.16f, 0.98f);
    c[ImGuiCol_CheckMark]            = ImVec4(0.84f, 0.69f, 0.34f, 1.00f);
    c[ImGuiCol_SliderGrab]           = ImVec4(0.76f, 0.61f, 0.28f, 0.90f);
    c[ImGuiCol_SliderGrabActive]     = ImVec4(0.90f, 0.74f, 0.38f, 1.00f);
    c[ImGuiCol_Button]               = ImVec4(0.18f, 0.25f, 0.24f, 0.90f);
    c[ImGuiCol_ButtonHovered]        = ImVec4(0.26f, 0.36f, 0.33f, 1.00f);
    c[ImGuiCol_ButtonActive]         = ImVec4(0.76f, 0.61f, 0.28f, 0.95f);
    c[ImGuiCol_Header]               = ImVec4(0.20f, 0.28f, 0.26f, 0.80f);
    c[ImGuiCol_HeaderHovered]        = ImVec4(0.28f, 0.38f, 0.35f, 0.90f);
    c[ImGuiCol_HeaderActive]         = ImVec4(0.76f, 0.61f, 0.28f, 0.85f);
    c[ImGuiCol_Tab]                  = ImVec4(0.12f, 0.16f, 0.16f, 0.90f);
    c[ImGuiCol_TabHovered]           = ImVec4(0.28f, 0.38f, 0.35f, 0.95f);
    c[ImGuiCol_TabActive]            = ImVec4(0.22f, 0.33f, 0.30f, 1.00f);
    c[ImGuiCol_Separator]            = ImVec4(0.32f, 0.38f, 0.35f, 0.55f);
}

static void LoadChineseFont() {
    ImGuiIO& io = ImGui::GetIO();

    ImFontGlyphRangesBuilder builder;
    builder.AddRanges(io.Fonts->GetGlyphRangesChineseFull());
    builder.AddText("·—《》「」【】●○▲▼↑↓°");
    static ImVector<ImWchar> ranges;
    ranges.clear();
    builder.BuildRanges(&ranges);

    const char* font_candidates[] = {
        "C:\\Windows\\Fonts\\msyh.ttc",
        "C:\\Windows\\Fonts\\msyh.ttf",
        "C:\\Windows\\Fonts\\simhei.ttf",
        "C:\\Windows\\Fonts\\simsun.ttc",
    };

    ImFont* loaded = nullptr;
    for (const char* path : font_candidates) {
        DWORD attrs = GetFileAttributesA(path);
        if (attrs != INVALID_FILE_ATTRIBUTES && !(attrs & FILE_ATTRIBUTE_DIRECTORY)) {
            loaded = io.Fonts->AddFontFromFileTTF(path, 17.0f, nullptr, ranges.Data);
            if (loaded) {
                break;
            }
        }
    }
    if (!loaded) {
        io.Fonts->AddFontDefault();
    }
}

static LRESULT CALLBACK hkWndProc(HWND hWnd, UINT uMsg, WPARAM wParam, LPARAM lParam) {
    const bool trainer_on = g_enable_trainer.load();
    const bool map_on = g_enable_map.load();

    if (trainer_on && uMsg == WM_KEYDOWN && (wParam == VK_INSERT || wParam == VK_F1)) {
        if ((lParam & (1 << 30)) == 0) { // ignore key repeat
            bool next = !g_menu_open.load();
            g_menu_open.store(next);
        }
        return TRUE;
    }

    bool typing_in_ui = g_initialized.load() && trainer_on && g_menu_open.load() && ImGui::GetIO().WantTextInput;
    if (map_on && uMsg == WM_KEYDOWN && wParam == 'M' && !typing_in_ui) {
        if ((lParam & (1 << 30)) == 0) {
            g_map.ToggleWorldMap();
        }
        return TRUE;
    }

    if (map_on && uMsg == WM_KEYDOWN && wParam == 'N' && !typing_in_ui) {
        if ((lParam & (1 << 30)) == 0) {
            g_map.ToggleMinimap();
        }
        return TRUE;
    }

    if (uMsg == WM_KEYDOWN && wParam == VK_ESCAPE) {
        if (map_on && g_map.IsWorldMapOpen()) {
            if ((lParam & (1 << 30)) == 0) {
                g_map.SetWorldMapOpen(false);
            }
            return TRUE;
        }
        if (trainer_on && g_menu_open.load()) {
            if ((lParam & (1 << 30)) == 0) {
                g_menu_open.store(false);
            }
            return TRUE;
        }
    }

    if ((trainer_on && g_menu_open.load()) || (map_on && g_map.IsWorldMapOpen())) {
        ImGui_ImplWin32_WndProcHandler(hWnd, uMsg, wParam, lParam);
        switch (uMsg) {
            case WM_LBUTTONDOWN:
            case WM_LBUTTONUP:
            case WM_LBUTTONDBLCLK:
            case WM_RBUTTONDOWN:
            case WM_RBUTTONUP:
            case WM_MBUTTONDOWN:
            case WM_MBUTTONUP:
            case WM_MOUSEWHEEL:
            case WM_MOUSEHWHEEL:
            case WM_MOUSEMOVE:
            case WM_INPUT:
            case WM_CHAR:
            case WM_KEYDOWN:
            case WM_KEYUP:
                return TRUE;
            default:
                break;
        }
    }

    return CallWindowProcW(oWndProc, hWnd, uMsg, wParam, lParam);
}

static void RenderTrainerUI() {
    const bool trainer_on = g_enable_trainer.load();
    const bool map_on = g_enable_map.load();

    if (trainer_on) {
        g_ipc.PollTelemetry(g_telemetry);
    }
    if (map_on) {
        g_map_ipc.PollTelemetry(g_map_telemetry);
        g_map.UpdateAndRender(g_device, g_map_telemetry, trainer_on && g_menu_open.load());
    }

    uint64_t elapsed_ms = (g_init_tick > 0) ? (GetTickCount64() - g_init_tick) : 99999;
    const uint64_t kToastDurationMs = 6000;
    const uint64_t kFadeStartMs = 4500;
    bool show_toast = (trainer_on && g_pin_watermark) || (elapsed_ms < kToastDurationMs);

    if (show_toast) {
        float alpha = 1.0f;
        if (!(trainer_on && g_pin_watermark) && elapsed_ms > kFadeStartMs) {
            alpha = 1.0f - static_cast<float>(elapsed_ms - kFadeStartMs) / static_cast<float>(kToastDurationMs - kFadeStartMs);
            if (alpha < 0.0f) alpha = 0.0f;
        }
        ImGuiIO& io = ImGui::GetIO();
        ImGui::SetNextWindowPos(ImVec2(io.DisplaySize.x * 0.5f, 14.0f), ImGuiCond_Always, ImVec2(0.5f, 0.0f));
        ImGui::SetNextWindowBgAlpha(0.65f * alpha);
        ImGui::PushStyleVar(ImGuiStyleVar_Alpha, alpha);
        ImGuiWindowFlags wm_flags = ImGuiWindowFlags_NoDecoration | ImGuiWindowFlags_AlwaysAutoResize |
                                    ImGuiWindowFlags_NoSavedSettings | ImGuiWindowFlags_NoFocusOnAppearing |
                                    ImGuiWindowFlags_NoNav | ImGuiWindowFlags_NoInputs;
        if (ImGui::Begin("##NJTrainerWatermark", nullptr, wm_flags)) {
            if (map_on && trainer_on) {
                ImGui::TextColored(ImVec4(0.88f, 0.74f, 0.38f, 1.0f), "北方之旅 · 地图与修改器已就绪");
                ImGui::SameLine();
                ImGui::TextDisabled("| M 大地图 · N 小地图 · Insert/F1 修改器");
            } else if (map_on) {
                ImGui::TextColored(ImVec4(0.88f, 0.74f, 0.38f, 1.0f), "北方之旅 · 地图系统已就绪");
                ImGui::SameLine();
                ImGui::TextDisabled("| 按 M 打开大地图 · 按 N 开关小地图");
            } else {
                ImGui::TextColored(ImVec4(0.88f, 0.74f, 0.38f, 1.0f), "北方之旅 · 内置修改器已就绪");
                ImGui::SameLine();
                ImGui::TextDisabled("| 按 Insert 或 F1 呼出/隐藏面板");
            }
        }
        ImGui::End();
        ImGui::PopStyleVar();
    }

    if (!trainer_on || !g_menu_open.load()) {
        return;
    }

    ImGui::SetNextWindowSize(ImVec2(590.0f, 520.0f), ImGuiCond_FirstUseEver);
    ImGui::SetNextWindowPos(ImVec2(80.0f, 70.0f), ImGuiCond_FirstUseEver);

    bool open_flag = true;
    if (!ImGui::Begin("《北方之旅》中文内置修改器 (UE4SS + ImGui)", &open_flag, ImGuiWindowFlags_NoCollapse)) {
        ImGui::End();
        if (!open_flag) g_menu_open.store(false);
        return;
    }
    if (!open_flag) {
        g_menu_open.store(false);
    }

    // Status bar
    ImGui::BeginChild("##StatusBanner", ImVec2(0, 60), true);
    if (g_telemetry.connected) {
        ImGui::TextColored(ImVec4(0.45f, 0.88f, 0.55f, 1.0f), "[已连接]");
        ImGui::SameLine();
        ImGui::Text("关卡: %s | 生命: %d/%d | 应急药水: %d | 能量: %d | 弹药: %d/%d",
                    g_telemetry.map_name.c_str(),
                    g_telemetry.life, g_telemetry.life_max,
                    g_telemetry.flasks, g_telemetry.energi,
                    g_telemetry.ammo, g_telemetry.ammo_max);
    } else {
        ImGui::TextColored(ImVec4(0.95f, 0.68f, 0.30f, 1.0f), "[等待中]");
        ImGui::SameLine();
        ImGui::Text("等待进入关卡并加载玩家角色...");
    }
    ImGui::TextDisabled("反馈: %s", g_telemetry.status_msg.c_str());
    ImGui::EndChild();

    bool changed = false;

    if (ImGui::BeginTabBar("##MainTabs")) {
        // Tab 1: Player & Survival
        if (ImGui::BeginTabItem("角色与生存")) {
            ImGui::Spacing();
            ImGui::TextColored(ImVec4(0.88f, 0.74f, 0.38f, 1.0f), "持续生效开关");
            ImGui::Separator();

            if (ImGui::Checkbox("无敌锁血 (自动保持满生命)", &g_settings.god_mode)) changed = true;
            if (ImGui::Checkbox("无限应急生命药水 (保持至少 9 瓶)", &g_settings.inf_flask)) changed = true;
            if (ImGui::Checkbox("防止高空摔死", &g_settings.no_fall_death)) changed = true;
            if (ImGui::Checkbox("隐身模式 (敌人忽略 & 消除脚步声)", &g_settings.stealth)) changed = true;

            ImGui::Spacing();
            ImGui::TextColored(ImVec4(0.88f, 0.74f, 0.38f, 1.0f), "快捷操作");
            ImGui::Separator();

            if (ImGui::Button("瞬间回满生命与能量", ImVec2(190, 32))) {
                TriggerAction("heal_full");
            }
            ImGui::SameLine();
            if (ImGui::Button("应急生命药水 +5", ImVec2(150, 32))) {
                TriggerAction("add_flasks", "5");
            }

            ImGui::Spacing();
            ImGui::SetNextItemWidth(160);
            ImGui::InputInt("目标生命上限", &g_custom_life_max, 50, 100);
            if (g_custom_life_max < 50) g_custom_life_max = 50;
            if (g_custom_life_max > 9999) g_custom_life_max = 9999;
            ImGui::SameLine();
            if (ImGui::Button("应用生命上限", ImVec2(130, 28))) {
                char buf[32];
                std::snprintf(buf, sizeof(buf), "%d", g_custom_life_max);
                TriggerAction("set_life_max", buf);
            }

            ImGui::EndTabItem();
        }

        // Tab 2: Weapons & Ammo
        if (ImGui::BeginTabItem("武器与弹药")) {
            ImGui::Spacing();
            if (ImGui::Checkbox("无限弹药与法杖能量 (免装填消耗)", &g_settings.inf_ammo)) changed = true;

            ImGui::SetNextItemWidth(260);
            if (ImGui::SliderFloat("弹丸伤害倍率", &g_settings.damage_mult, 1.0f, 15.0f, "%.1fx")) {
                changed = true;
            }
            ImGui::SameLine();
            if (ImGui::Button("重置##dmg")) {
                g_settings.damage_mult = 1.0f;
                changed = true;
            }

            ImGui::Spacing();
            if (ImGui::Button("一键解锁全部武器并补满弹药", ImVec2(240, 32))) {
                TriggerAction("unlock_all_weapons");
            }
            ImGui::SameLine();
            if (ImGui::Button("一键补满所有弹药与能量", ImVec2(210, 32))) {
                TriggerAction("refill_all_ammo");
            }

            ImGui::Spacing();
            ImGui::TextColored(ImVec4(0.88f, 0.74f, 0.38f, 1.0f), "单独解锁指定武器 / 装备");
            ImGui::Separator();

            ImGui::BeginChild("##WeaponGrid", ImVec2(0, 220), true);
            int cols = 3;
            for (int i = 0; i < static_cast<int>(sizeof(kWeapons) / sizeof(kWeapons[0])); ++i) {
                if (i % cols != 0) ImGui::SameLine();
                if (ImGui::Button(kWeapons[i].label, ImVec2(168, 30))) {
                    TriggerAction("unlock_weapon", kWeapons[i].prop_name);
                }
            }
            ImGui::EndChild();

            ImGui::EndTabItem();
        }

        // Tab 3: Movement & World
        if (ImGui::BeginTabItem("移动与世界")) {
            ImGui::Spacing();
            if (ImGui::Checkbox("飞行模式 (自由浮空移动)", &g_settings.fly_mode)) {
                if (!g_settings.fly_mode) {
                    g_settings.noclip = false;
                }
                changed = true;
            }
            ImGui::SameLine();
            if (ImGui::Checkbox("穿墙模式 (关闭角色碰撞并启用飞行)", &g_settings.noclip)) {
                if (g_settings.noclip) {
                    g_settings.fly_mode = true;
                }
                changed = true;
            }

            ImGui::Spacing();
            ImGui::SetNextItemWidth(280);
            if (ImGui::SliderFloat("移动速度倍率", &g_settings.walk_speed_mult, 0.5f, 5.0f, "%.2fx")) changed = true;
            ImGui::SetNextItemWidth(280);
            if (ImGui::SliderFloat("跳跃高度倍率", &g_settings.jump_mult, 0.5f, 4.0f, "%.2fx")) changed = true;
            ImGui::SetNextItemWidth(280);
            if (ImGui::SliderFloat("重力倍率", &g_settings.gravity_scale, 0.1f, 2.5f, "%.2fx")) changed = true;
            ImGui::SetNextItemWidth(280);
            if (ImGui::SliderFloat("游戏时间流速", &g_settings.time_scale, 0.1f, 3.0f, "%.2fx")) changed = true;
            ImGui::SetNextItemWidth(280);
            if (ImGui::SliderFloat("视野 FOV (0=原版)", &g_settings.fov, 0.0f, 130.0f, "%.0f")) changed = true;

            ImGui::Spacing();
            if (ImGui::Button("一键还原所有默认物理与开关", ImVec2(240, 32))) {
                g_settings.god_mode = false;
                g_settings.inf_ammo = false;
                g_settings.inf_flask = false;
                g_settings.stealth = false;
                g_settings.no_fall_death = false;
                g_settings.fly_mode = false;
                g_settings.noclip = false;
                g_settings.walk_speed_mult = 1.0f;
                g_settings.jump_mult = 1.0f;
                g_settings.gravity_scale = 1.0f;
                g_settings.time_scale = 1.0f;
                g_settings.fov = 0.0f;
                g_settings.damage_mult = 1.0f;
                TriggerAction("reset_defaults");
            }

            ImGui::EndTabItem();
        }

        // Tab 4: Teleport & Levels
        if (ImGui::BeginTabItem("关卡与传送")) {
            ImGui::Text("当前位置: X = %.1f   Y = %.1f   Z = %.1f",
                        g_telemetry.pos_x, g_telemetry.pos_y, g_telemetry.pos_z);
            ImGui::Separator();

            for (int slot = 0; slot < 3; ++slot) {
                char btn_save[64], btn_load[64], arg[8];
                std::snprintf(btn_save, sizeof(btn_save), "记录点 %d##s%d", slot + 1, slot);
                std::snprintf(btn_load, sizeof(btn_load), "传送至点 %d##l%d", slot + 1, slot);
                std::snprintf(arg, sizeof(arg), "%d", slot + 1);
                if (ImGui::Button(btn_save, ImVec2(105, 26))) TriggerAction("save_pos", arg);
                ImGui::SameLine();
                if (ImGui::Button(btn_load, ImVec2(105, 26))) TriggerAction("load_pos", arg);
                ImGui::SameLine();
                ImGui::TextDisabled("[%s]", g_telemetry.slot_info[slot].c_str());
            }

            ImGui::Spacing();
            ImGui::TextColored(ImVec4(0.88f, 0.74f, 0.38f, 1.0f), "正式关卡直达 (切换前建议先手动存档)");
            ImGui::BeginChild("##LevelList", ImVec2(0, 210), true);
            for (int i = 0; i < static_cast<int>(sizeof(kLevels) / sizeof(kLevels[0])); ++i) {
                if (i % 2 != 0) ImGui::SameLine();
                if (ImGui::Button(kLevels[i].cn_name, ImVec2(262, 28))) {
                    TriggerAction("open_level", kLevels[i].map_id);
                }
            }
            ImGui::EndChild();

            ImGui::EndTabItem();
        }

        // Tab 5: Console & About
        if (ImGui::BeginTabItem("控制台与关于")) {
            ImGui::Spacing();
            ImGui::TextColored(ImVec4(0.88f, 0.74f, 0.38f, 1.0f), "UE4 原生控制台快捷指令");
            ImGui::Separator();

            if (ImGui::Button("开启帧率 (stat fps)", ImVec2(150, 28))) TriggerAction("exec_console", "stat fps");
            ImGui::SameLine();
            if (ImGui::Button("关闭帧率 (stat none)", ImVec2(160, 28))) TriggerAction("exec_console", "stat none");
            ImGui::SameLine();
            if (ImGui::Button("恢复常速 (slomo 1)", ImVec2(155, 28))) TriggerAction("exec_console", "slomo 1");

            if (ImGui::Button("切换自由相机 (开/关)", ImVec2(180, 28))) TriggerAction("toggle_debug_camera");
            ImGui::SameLine();
            if (ImGui::Button("强制恢复玩家视角", ImVec2(155, 28))) TriggerAction("restore_player_camera");

            ImGui::Spacing();
            ImGui::SetNextItemWidth(390);
            bool enter = ImGui::InputText("##ConsoleCmd", g_console_input, sizeof(g_console_input), ImGuiInputTextFlags_EnterReturnsTrue);
            ImGui::SameLine();
            if ((ImGui::Button("执行指令", ImVec2(110, 26)) || enter) && g_console_input[0] != '\0') {
                TriggerAction("exec_console", g_console_input);
                g_console_input[0] = '\0';
            }

            ImGui::Spacing();
            ImGui::Checkbox("常驻屏幕顶部快捷键提示条 (默认仅进游戏提示 6 秒)", &g_pin_watermark);

            ImGui::Spacing();
            ImGui::Separator();
            ImGui::TextDisabled(
                g_enable_map.load()
                    ? "快捷键: Insert / F1 修改器 · M 大地图 · N 小地图 · Esc 关闭 · ~ / F10 控制台"
                    : "快捷键: Insert / F1 呼出或隐藏修改器 · Esc 关闭面板 · ~ / F10 控制台"
            );
            ImGui::TextDisabled("架构: UE4SS v4 (Lua 反射后端) + 自研 DX11 ImGui 中文悬浮层");
            ImGui::TextDisabled("本模块独立于汉化 _P.pak 补丁，默认隐藏且不开启任何修改项。");
            ImGui::Spacing();
            ImGui::TextUnformatted("作者：伯翎飞云   ");
            ImGui::SameLine(0.0f, 0.0f);
            {
                const char* url = "https://blog.blfy.cc/";
                ImVec4 link_col = ImVec4(0.45f, 0.78f, 0.98f, 1.0f);
                ImGui::PushStyleColor(ImGuiCol_Text, link_col);
                ImGui::TextUnformatted(url);
                ImGui::PopStyleColor();
                ImVec2 min_p = ImGui::GetItemRectMin();
                ImVec2 max_p = ImGui::GetItemRectMax();
                bool hovered = ImGui::IsItemHovered();
                ImU32 line_col = hovered ? IM_COL32(150, 220, 255, 255) : IM_COL32(115, 198, 250, 180);
                ImGui::GetWindowDrawList()->AddLine(ImVec2(min_p.x, max_p.y), ImVec2(max_p.x, max_p.y), line_col, 1.0f);
                if (hovered) {
                    ImGui::SetMouseCursor(ImGuiMouseCursor_Hand);
                    ImGui::SetTooltip("点击在浏览器中打开 %s", url);
                }
                if (ImGui::IsItemClicked(ImGuiMouseButton_Left)) {
                    ShellExecuteW(nullptr, L"open", L"https://blog.blfy.cc/", nullptr, nullptr, SW_SHOWNORMAL);
                }
            }

            ImGui::EndTabItem();
        }

        ImGui::EndTabBar();
    }

    if (changed) {
        SyncSettings();
    }

    ImGui::End();
}

static HRESULT __stdcall hkPresent(IDXGISwapChain* pSwapChain, UINT SyncInterval, UINT Flags) {
    if (g_shutting_down.load()) {
        return oPresent(pSwapChain, SyncInterval, Flags);
    }

    if (!g_initialized.load()) {
        if (SUCCEEDED(pSwapChain->GetDevice(__uuidof(ID3D11Device), reinterpret_cast<void**>(&g_device))) && g_device) {
            g_device->GetImmediateContext(&g_context);
            DXGI_SWAP_CHAIN_DESC sd = {};
            pSwapChain->GetDesc(&sd);
            g_hwnd = sd.OutputWindow;

            CreateRenderTarget(pSwapChain);

            oWndProc = reinterpret_cast<WNDPROC>(
                SetWindowLongPtrW(g_hwnd, GWLP_WNDPROC, reinterpret_cast<LONG_PTR>(hkWndProc))
            );

            IMGUI_CHECKVERSION();
            ImGui::CreateContext();
            ImGuiIO& io = ImGui::GetIO();
            io.IniFilename = nullptr; // do not scatter imgui.ini into game root
            io.ConfigFlags |= ImGuiConfigFlags_NavEnableKeyboard;

            ApplyNordicTheme();
            LoadChineseFont();

            ImGui_ImplWin32_Init(g_hwnd);
            ImGui_ImplDX11_Init(g_device, g_context);

            g_init_tick = GetTickCount64();
            g_initialized.store(true);
            if (g_enable_trainer.load()) {
                SyncSettings();
            }
        }
    }

    if (g_initialized.load()) {
        if (!g_rtv) {
            CreateRenderTarget(pSwapChain);
        }

        ImGuiIO& io = ImGui::GetIO();
        io.MouseDrawCursor = (g_enable_trainer.load() && g_menu_open.load()) ||
                             (g_enable_map.load() && g_map.IsWorldMapOpen());

        ImGui_ImplDX11_NewFrame();
        ImGui_ImplWin32_NewFrame();
        ImGui::NewFrame();

        RenderTrainerUI();

        ImGui::Render();
        if (g_rtv && g_context) {
            g_context->OMSetRenderTargets(1, &g_rtv, nullptr);
            ImGui_ImplDX11_RenderDrawData(ImGui::GetDrawData());
        }
    }

    return oPresent(pSwapChain, SyncInterval, Flags);
}

static HRESULT __stdcall hkResizeBuffers(IDXGISwapChain* pSwapChain, UINT BufferCount, UINT Width, UINT Height, DXGI_FORMAT NewFormat, UINT SwapChainFlags) {
    CleanupRenderTarget();
    return oResizeBuffers(pSwapChain, BufferCount, Width, Height, NewFormat, SwapChainFlags);
}

static bool InstallDX11Hook() {
    WNDCLASSEXW wc = {};
    wc.cbSize = sizeof(WNDCLASSEXW);
    wc.style = CS_CLASSDC;
    wc.lpfnWndProc = DefWindowProcW;
    wc.hInstance = GetModuleHandleW(nullptr);
    wc.lpszClassName = L"NJTrainerDummyDX11Wnd";
    RegisterClassExW(&wc);

    HWND dummy_hwnd = CreateWindowExW(
        0, wc.lpszClassName, L"", WS_OVERLAPPEDWINDOW,
        0, 0, 100, 100, nullptr, nullptr, wc.hInstance, nullptr
    );
    if (!dummy_hwnd) {
        UnregisterClassW(wc.lpszClassName, wc.hInstance);
        return false;
    }

    DXGI_SWAP_CHAIN_DESC sd = {};
    sd.BufferCount = 1;
    sd.BufferDesc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    sd.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
    sd.OutputWindow = dummy_hwnd;
    sd.SampleDesc.Count = 1;
    sd.Windowed = TRUE;
    sd.SwapEffect = DXGI_SWAP_EFFECT_DISCARD;

    IDXGISwapChain* dummy_sc = nullptr;
    ID3D11Device* dummy_dev = nullptr;
    ID3D11DeviceContext* dummy_ctx = nullptr;
    D3D_FEATURE_LEVEL fl = D3D_FEATURE_LEVEL_11_0;

    HRESULT hr = D3D11CreateDeviceAndSwapChain(
        nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr, 0,
        &fl, 1, D3D11_SDK_VERSION, &sd, &dummy_sc, &dummy_dev, nullptr, &dummy_ctx
    );
    if (FAILED(hr)) {
        hr = D3D11CreateDeviceAndSwapChain(
            nullptr, D3D_DRIVER_TYPE_WARP, nullptr, 0,
            &fl, 1, D3D11_SDK_VERSION, &sd, &dummy_sc, &dummy_dev, nullptr, &dummy_ctx
        );
    }

    bool ok = false;
    if (SUCCEEDED(hr) && dummy_sc) {
        void** vtable = *reinterpret_cast<void***>(dummy_sc);
        void* present_addr = vtable[8];
        void* resize_addr = vtable[13];

        dummy_sc->Release();
        if (dummy_ctx) dummy_ctx->Release();
        if (dummy_dev) dummy_dev->Release();

        if (MH_Initialize() == MH_OK) {
            if (MH_CreateHook(present_addr, reinterpret_cast<void*>(&hkPresent), reinterpret_cast<void**>(&oPresent)) == MH_OK &&
                MH_CreateHook(resize_addr, reinterpret_cast<void*>(&hkResizeBuffers), reinterpret_cast<void**>(&oResizeBuffers)) == MH_OK) {
                MH_EnableHook(present_addr);
                MH_EnableHook(resize_addr);
                ok = true;
            }
        }
    }

    DestroyWindow(dummy_hwnd);
    UnregisterClassW(wc.lpszClassName, wc.hInstance);
    return ok;
}

static std::wstring ResolveModsDir(HMODULE mod) {
    std::wstring dll_dir = GetModuleDirectory(mod);
    // DLL lives in Mods/shared/nj_overlay_host.dll (or legacy Mods/NJTrainer/bin/...)
    size_t pos = dll_dir.find_last_of(L"\\/");
    if (pos == std::wstring::npos) return dll_dir;
    std::wstring leaf = dll_dir.substr(pos + 1);
    std::wstring parent = dll_dir.substr(0, pos);
    if (_wcsicmp(leaf.c_str(), L"shared") == 0) {
        return parent; // Mods/
    }
    // Legacy layout: Mods/NJTrainer/bin -> Mods/
    size_t pos2 = parent.find_last_of(L"\\/");
    return (pos2 == std::wstring::npos) ? parent : parent.substr(0, pos2);
}

static DWORD WINAPI InitThreadProc(LPVOID /*param*/) {
    // Wait briefly for game's D3D11 module to be loaded
    for (int i = 0; i < 60 && !g_shutting_down.load(); ++i) {
        if (GetModuleHandleW(L"d3d11.dll") != nullptr) {
            break;
        }
        Sleep(250);
    }

    if (!g_shutting_down.load()) {
        InstallDX11Hook();
    }
    return 0;
}

static bool EnsureHookThreadStarted() {
    if (!g_hook_thread_started.exchange(true)) {
        HANDLE th = CreateThread(nullptr, 0, InitThreadProc, nullptr, 0, nullptr);
        if (th) {
            CloseHandle(th);
            return true;
        }
        g_hook_thread_started.store(false);
        return false;
    }
    return true;
}

bool EnableTrainer(HMODULE module_handle) {
    if (!g_enable_trainer.exchange(true)) {
        std::wstring mods_dir = ResolveModsDir(module_handle);
        g_ipc.Init(mods_dir + L"\\NJTrainer\\runtime", L"lua_to_ui.cfg");
    }
    return EnsureHookThreadStarted();
}

bool EnableMap(HMODULE module_handle) {
    if (!g_enable_map.exchange(true)) {
        std::wstring mods_dir = ResolveModsDir(module_handle);
        std::wstring map_root = mods_dir + L"\\NJMap";
        g_map_ipc.Init(map_root + L"\\runtime", L"map_telemetry.cfg");
        g_map.Init(map_root);
    }
    return EnsureHookThreadStarted();
}

void Shutdown() {
    g_shutting_down.store(true);
    if (g_hwnd && oWndProc) {
        SetWindowLongPtrW(g_hwnd, GWLP_WNDPROC, reinterpret_cast<LONG_PTR>(oWndProc));
        oWndProc = nullptr;
    }
    MH_DisableHook(MH_ALL_HOOKS);
    MH_Uninitialize();
    g_map.Shutdown();
    if (g_initialized.exchange(false)) {
        ImGui_ImplDX11_Shutdown();
        ImGui_ImplWin32_Shutdown();
        ImGui::DestroyContext();
    }
    CleanupRenderTarget();
    if (g_context) { g_context->Release(); g_context = nullptr; }
    if (g_device) { g_device->Release(); g_device = nullptr; }
}

} // namespace NJOverlay
