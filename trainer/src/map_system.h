#pragma once

#include "ipc_bridge.h"

#include <d3d11.h>
#include <string>
#include <unordered_map>
#include <vector>

enum class MinimapCorner {
    TopLeft = 0,
    TopRight = 1,
    BottomLeft = 2,
    BottomRight = 3,
};

struct MapPoi {
    std::string type;   // spawn, portal, upgrade, flask, zipline, weapon
    std::string label;
    float x = 0.0f;
    float y = 0.0f;
    float z = 0.0f;
};

struct MapLevelInfo {
    std::string id;
    std::string cn_name;
    std::string image_file;
    std::string mode; // landscape or mesh
    float min_x = -10000.0f;
    float max_x = 10000.0f;
    float min_y = -10000.0f;
    float max_y = 10000.0f;
    float z_min = 0.0f;
    float z_max = 1000.0f;
    std::vector<MapPoi> pois;
};

struct TrailPoint {
    float x = 0.0f;
    float y = 0.0f;
    float z = 0.0f;
};

struct CustomPin {
    bool active = false;
    float x = 0.0f;
    float y = 0.0f;
    float z = 0.0f;
};

struct LiveEnemy {
    float x = 0.0f;
    float y = 0.0f;
    float z = 0.0f;
    float yaw = 0.0f;
};

class MapSystem {
public:
    void Init(const std::wstring& mod_root);
    void Shutdown();

    bool IsWorldMapOpen() const { return world_map_open_; }
    void SetWorldMapOpen(bool open);
    void ToggleWorldMap() { SetWorldMapOpen(!world_map_open_); }

    bool IsMinimapVisible() const { return minimap_visible_; }
    void ToggleMinimap() { minimap_visible_ = !minimap_visible_; }

    // Called every frame inside ImGui NewFrame..Render
    void UpdateAndRender(ID3D11Device* device, const GameTelemetry& telemetry, bool trainer_menu_open);

private:
    void LoadManifest();
    void LoadPrefs();
    void SavePrefs();
    void PollEnemies();
    void EnsureLevelTexture(ID3D11Device* device, const std::string& level_id);
    void ReleaseTexture();
    bool LoadPngToSRV(ID3D11Device* device, const std::wstring& path, ID3D11ShaderResourceView** out_srv);

    void RecordTrail(const std::string& level_id, float x, float y, float z);
    void LoadTrail(const std::string& level_id);
    void AppendTrailPoint(const std::string& level_id, const TrailPoint& pt);
    void ClearTrail(const std::string& level_id);

    void RenderMinimap(const GameTelemetry& telemetry, const MapLevelInfo* info);
    void RenderWorldMap(const GameTelemetry& telemetry, const MapLevelInfo* info);

    std::wstring mod_root_;
    std::wstring maps_dir_;
    std::wstring trails_dir_;
    std::wstring prefs_path_;
    std::wstring enemies_path_;

    std::unordered_map<std::string, MapLevelInfo> levels_;
    std::string loaded_tex_level_;
    ID3D11ShaderResourceView* map_srv_ = nullptr;

    std::unordered_map<std::string, std::vector<TrailPoint>> trails_;
    std::unordered_map<std::string, bool> trail_loaded_;
    std::unordered_map<std::string, CustomPin> custom_pins_;
    std::vector<LiveEnemy> live_enemies_;
    uint64_t last_enemy_poll_tick_ = 0;

    bool minimap_visible_ = true;
    bool world_map_open_ = false;

    // Minimap settings (default TopLeft to avoid top-right flask HUD)
    MinimapCorner minimap_corner_ = MinimapCorner::TopLeft;
    float minimap_size_ = 225.0f;
    float minimap_zoom_ = 2.8f;
    float minimap_alpha_ = 0.88f;

    // World map view state
    float world_zoom_ = 1.15f;
    float world_pan_u_ = 0.5f;
    float world_pan_v_ = 0.5f;
    bool world_centered_once_ = false;
    std::string last_world_level_;

    // Smoothed player telemetry for fluid rendering
    bool smooth_init_ = false;
    float smooth_x_ = 0.0f;
    float smooth_y_ = 0.0f;
    float smooth_z_ = 0.0f;
    float smooth_yaw_ = 0.0f;

    // Filter toggles
    bool show_trail_ = true;
    bool show_enemies_ = true;
    bool show_portals_ = true;
    bool show_upgrades_ = true;
    bool show_flasks_ = true;
    bool show_ziplines_ = true;
    bool show_weapons_ = true;

    // Context menu target in world map
    float ctx_world_x_ = 0.0f;
    float ctx_world_y_ = 0.0f;
    float ctx_world_z_ = 0.0f;
};
