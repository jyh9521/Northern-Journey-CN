#include "ipc_bridge.h"

#include <windows.h>
#include <fstream>
#include <sstream>
#include <iomanip>

static std::string Trim(const std::string& s) {
    size_t start = 0;
    while (start < s.size() && (s[start] == ' ' || s[start] == '\t' || s[start] == '\r' || s[start] == '\n')) {
        ++start;
    }
    size_t end = s.size();
    while (end > start && (s[end - 1] == ' ' || s[end - 1] == '\t' || s[end - 1] == '\r' || s[end - 1] == '\n')) {
        --end;
    }
    return s.substr(start, end - start);
}

static std::string SanitizeSingleLine(const std::string& s) {
    std::string out;
    out.reserve(s.size());
    for (char c : s) {
        if (c == '\r' || c == '\n') {
            out.push_back(' ');
        } else {
            out.push_back(c);
        }
    }
    return out;
}

void IpcBridge::Init(const std::wstring& runtime_dir, const std::wstring& telemetry_file) {
    std::lock_guard<std::mutex> lock(mutex_);
    runtime_dir_ = runtime_dir;
    CreateDirectoryW(runtime_dir_.c_str(), nullptr);
    ui_to_lua_path_ = runtime_dir_ + L"\\ui_to_lua.cfg";
    lua_to_ui_path_ = runtime_dir_ + L"\\" + telemetry_file;
}

void IpcBridge::PushSettings(const TrainerSettings& s) {
    std::lock_guard<std::mutex> lock(mutex_);
    if (ui_to_lua_path_.empty()) {
        return;
    }

    std::ostringstream oss;
    oss << std::fixed << std::setprecision(3);
    oss << "god_mode=" << (s.god_mode ? 1 : 0) << "\n";
    oss << "inf_ammo=" << (s.inf_ammo ? 1 : 0) << "\n";
    oss << "inf_flask=" << (s.inf_flask ? 1 : 0) << "\n";
    oss << "stealth=" << (s.stealth ? 1 : 0) << "\n";
    oss << "no_fall_death=" << (s.no_fall_death ? 1 : 0) << "\n";
    oss << "fly_mode=" << (s.fly_mode ? 1 : 0) << "\n";
    oss << "noclip=" << (s.noclip ? 1 : 0) << "\n";
    oss << "walk_speed_mult=" << s.walk_speed_mult << "\n";
    oss << "jump_mult=" << s.jump_mult << "\n";
    oss << "gravity_scale=" << s.gravity_scale << "\n";
    oss << "time_scale=" << s.time_scale << "\n";
    oss << "fov=" << s.fov << "\n";
    oss << "damage_mult=" << s.damage_mult << "\n";
    oss << "action_seq=" << s.action_seq << "\n";
    oss << "action_name=" << SanitizeSingleLine(s.action_name) << "\n";
    oss << "action_arg=" << SanitizeSingleLine(s.action_arg) << "\n";

    std::wstring tmp_path = ui_to_lua_path_ + L".tmp";
    {
        std::ofstream ofs(tmp_path, std::ios::binary | std::ios::trunc);
        if (!ofs.is_open()) {
            return;
        }
        std::string payload = oss.str();
        ofs.write(payload.data(), static_cast<std::streamsize>(payload.size()));
    }
    MoveFileExW(tmp_path.c_str(), ui_to_lua_path_.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH);
}

bool IpcBridge::PollTelemetry(GameTelemetry& out) {
    uint64_t now = GetTickCount64();
    if (now - last_poll_tick_ < 50) {
        return false;
    }
    last_poll_tick_ = now;

    std::lock_guard<std::mutex> lock(mutex_);
    if (lua_to_ui_path_.empty()) {
        return false;
    }

    std::ifstream ifs(lua_to_ui_path_, std::ios::binary);
    if (!ifs.is_open()) {
        return false;
    }

    std::string line;
    while (std::getline(ifs, line)) {
        size_t eq = line.find('=');
        if (eq == std::string::npos) {
            continue;
        }
        std::string k = Trim(line.substr(0, eq));
        std::string v = Trim(line.substr(eq + 1));
        try {
            if (k == "connected") out.connected = (v == "1");
            else if (k == "map_raw") out.map_raw = v;
            else if (k == "map") out.map_name = v;
            else if (k == "life") out.life = std::stoi(v);
            else if (k == "life_max") out.life_max = std::stoi(v);
            else if (k == "flasks") out.flasks = std::stoi(v);
            else if (k == "energi") out.energi = std::stoi(v);
            else if (k == "ammo") out.ammo = std::stoi(v);
            else if (k == "ammo_max") out.ammo_max = std::stoi(v);
            else if (k == "pos_x") out.pos_x = std::stof(v);
            else if (k == "pos_y") out.pos_y = std::stof(v);
            else if (k == "pos_z") out.pos_z = std::stof(v);
            else if (k == "yaw") out.yaw = std::stof(v);
            else if (k == "status_msg") out.status_msg = v;
            else if (k == "slot_1") out.slot_info[0] = v;
            else if (k == "slot_2") out.slot_info[1] = v;
            else if (k == "slot_3") out.slot_info[2] = v;
        } catch (...) {
        }
    }
    return true;
}
