#pragma once

#include <string>
#include <mutex>
#include <cstdint>

struct TrainerSettings {
    bool god_mode = false;
    bool inf_ammo = false;
    bool inf_flask = false;
    bool stealth = false;
    bool no_fall_death = false;
    bool fly_mode = false;
    bool noclip = false;

    float walk_speed_mult = 1.0f;
    float jump_mult = 1.0f;
    float gravity_scale = 1.0f;
    float time_scale = 1.0f;
    float fov = 0.0f; // 0 = keep game default
    float damage_mult = 1.0f;

    uint64_t action_seq = 0;
    std::string action_name;
    std::string action_arg;
};

struct GameTelemetry {
    bool connected = false;
    std::string map_raw;
    std::string map_name = "未知";
    int life = 0;
    int life_max = 0;
    int flasks = 0;
    int energi = 0;
    int ammo = 0;
    int ammo_max = 0;
    float pos_x = 0.0f;
    float pos_y = 0.0f;
    float pos_z = 0.0f;
    float yaw = 0.0f;
    std::string status_msg = "等待游戏加载角色...";
    std::string slot_info[3] = {"空", "空", "空"};
};

class IpcBridge {
public:
    void Init(const std::wstring& runtime_dir, const std::wstring& telemetry_file = L"lua_to_ui.cfg");
    void PushSettings(const TrainerSettings& settings);
    bool PollTelemetry(GameTelemetry& out_telemetry);
    std::wstring GetRuntimeDir() const { return runtime_dir_; }

private:
    std::wstring runtime_dir_;
    std::wstring ui_to_lua_path_;
    std::wstring lua_to_ui_path_;
    uint64_t last_poll_tick_ = 0;
    std::mutex mutex_;
};
