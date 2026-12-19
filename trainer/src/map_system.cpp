#include "map_system.h"

#include "imgui.h"

#include <windows.h>
#include <shellapi.h>
#include <wincodec.h>
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <fstream>
#include <sstream>
#include <vector>

namespace {

constexpr float kPi = 3.14159265358979323846f;
constexpr float kDegToRad = kPi / 180.0f;
constexpr float kZIndicatorThreshold = 260.0f; // >2.6m above/below player shows up/down arrow

std::wstring Utf8ToWide(const std::string& s) {
    if (s.empty()) return L"";
    int n = MultiByteToWideChar(CP_UTF8, 0, s.c_str(), static_cast<int>(s.size()), nullptr, 0);
    if (n <= 0) return L"";
    std::wstring out(static_cast<size_t>(n), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, s.c_str(), static_cast<int>(s.size()), &out[0], n);
    return out;
}

std::vector<std::string> SplitPipe(const std::string& line) {
    std::vector<std::string> parts;
    size_t start = 0;
    while (true) {
        size_t pos = line.find('|', start);
        if (pos == std::string::npos) {
            parts.push_back(line.substr(start));
            break;
        }
        parts.push_back(line.substr(start, pos - start));
        start = pos + 1;
    }
    return parts;
}

float WrapAngleDeg(float deg) {
    while (deg > 180.0f) deg -= 360.0f;
    while (deg < -180.0f) deg += 360.0f;
    return deg;
}

float LerpAngleDeg(float a, float b, float t) {
    float diff = WrapAngleDeg(b - a);
    return a + diff * t;
}

ImU32 PoiColor(const std::string& type) {
    if (type == "portal")  return IM_COL32(82, 232, 206, 255);  // cyan-teal
    if (type == "upgrade") return IM_COL32(250, 210, 78, 255);  // gold
    if (type == "flask")   return IM_COL32(118, 230, 128, 255); // fresh green
    if (type == "zipline") return IM_COL32(248, 152, 74, 255);  // amber orange
    if (type == "weapon")  return IM_COL32(204, 134, 252, 255); // violet
    if (type == "spawn")   return IM_COL32(160, 205, 245, 220); // pale sky
    return IM_COL32(220, 220, 220, 230);
}

void DrawPoiGlyph(ImDrawList* dl, ImVec2 p, const std::string& type, float scale = 1.0f) {
    ImU32 col = PoiColor(type);
    ImU32 outline = IM_COL32(14, 16, 20, 220);
    if (type == "portal") {
        float r = 5.5f * scale;
        dl->AddCircleFilled(p, r + 1.2f, outline, 16);
        dl->AddCircle(p, r, col, 16, 2.2f * scale);
        dl->AddCircleFilled(p, 2.2f * scale, col, 12);
    } else if (type == "upgrade") {
        float r = 5.8f * scale;
        ImVec2 pts[4] = {
            ImVec2(p.x, p.y - r),
            ImVec2(p.x + r, p.y),
            ImVec2(p.x, p.y + r),
            ImVec2(p.x - r, p.y),
        };
        dl->AddConvexPolyFilled(pts, 4, col);
        dl->AddPolyline(pts, 4, outline, ImDrawFlags_Closed, 1.5f);
    } else if (type == "flask") {
        float r = 4.2f * scale;
        dl->AddCircleFilled(p, r + 1.2f, outline, 12);
        dl->AddLine(ImVec2(p.x - r, p.y), ImVec2(p.x + r, p.y), col, 2.2f * scale);
        dl->AddLine(ImVec2(p.x, p.y - r), ImVec2(p.x, p.y + r), col, 2.2f * scale);
    } else if (type == "zipline") {
        float r = 5.2f * scale;
        ImVec2 pts[3] = {
            ImVec2(p.x, p.y - r),
            ImVec2(p.x + r * 0.9f, p.y + r * 0.75f),
            ImVec2(p.x - r * 0.9f, p.y + r * 0.75f),
        };
        dl->AddTriangleFilled(pts[0], pts[1], pts[2], col);
        dl->AddTriangle(pts[0], pts[1], pts[2], outline, 1.4f);
    } else if (type == "weapon") {
        float r = 4.6f * scale;
        dl->AddRectFilled(ImVec2(p.x - r, p.y - r), ImVec2(p.x + r, p.y + r), col, 1.5f);
        dl->AddRect(ImVec2(p.x - r, p.y - r), ImVec2(p.x + r, p.y + r), outline, 1.5f, 0, 1.4f);
    } else {
        float r = 3.6f * scale;
        dl->AddCircleFilled(p, r + 1.0f, outline, 12);
        dl->AddCircleFilled(p, r, col, 12);
    }
}

void DrawElevationIndicator(ImDrawList* dl, ImVec2 p, float dz, float scale = 1.0f) {
    if (std::abs(dz) < kZIndicatorThreshold) {
        return;
    }
    const float w = 3.6f * scale;
    const float h = 3.6f * scale;
    const float offset = 8.0f * scale;
    ImU32 fill = IM_COL32(246, 248, 252, 245);
    ImU32 outline = IM_COL32(12, 14, 18, 240);

    if (dz > 0.0f) {
        // Above player: small upward triangle above icon
        ImVec2 tip(p.x, p.y - offset - h);
        ImVec2 bl(p.x - w, p.y - offset);
        ImVec2 br(p.x + w, p.y - offset);
        dl->AddTriangleFilled(tip, bl, br, fill);
        dl->AddTriangle(tip, bl, br, outline, 1.1f);
    } else {
        // Below player: small downward triangle below icon
        ImVec2 tip(p.x, p.y + offset + h);
        ImVec2 tl(p.x - w, p.y + offset);
        ImVec2 tr(p.x + w, p.y + offset);
        dl->AddTriangleFilled(tip, tl, tr, fill);
        dl->AddTriangle(tip, tl, tr, outline, 1.1f);
    }
}

void DrawEnemyArrow(ImDrawList* dl, ImVec2 center, float yaw_deg, float dz, float scale = 1.0f) {
    float rad = yaw_deg * kDegToRad;
    float c = std::cos(rad);
    float s = std::sin(rad);

    // Subtle red facing cone
    float cone_len = 16.0f * scale;
    float half_fov = 28.0f * kDegToRad;
    ImVec2 left_pt(center.x + std::cos(rad - half_fov) * cone_len,
                   center.y + std::sin(rad - half_fov) * cone_len);
    ImVec2 right_pt(center.x + std::cos(rad + half_fov) * cone_len,
                    center.y + std::sin(rad + half_fov) * cone_len);
    dl->AddTriangleFilled(center, left_pt, right_pt, IM_COL32(242, 68, 68, 62));

    auto rot = [&](float lx, float ly) -> ImVec2 {
        return ImVec2(center.x + (lx * c - ly * s) * scale,
                      center.y + (lx * s + ly * c) * scale);
    };
    ImVec2 tip = rot(6.8f, 0.0f);
    ImVec2 wing_l = rot(-4.8f, -4.3f);
    ImVec2 notch = rot(-2.2f, 0.0f);
    ImVec2 wing_r = rot(-4.8f, 4.3f);

    ImVec2 pts[4] = {tip, wing_l, notch, wing_r};
    dl->AddTriangleFilled(tip, wing_l, notch, IM_COL32(248, 78, 78, 255));
    dl->AddTriangleFilled(tip, notch, wing_r, IM_COL32(214, 42, 42, 255));
    dl->AddPolyline(pts, 4, IM_COL32(18, 10, 10, 240), ImDrawFlags_Closed, 1.35f);

    DrawElevationIndicator(dl, center, dz, scale * 0.92f);
}

void DrawPlayerArrow(ImDrawList* dl, ImVec2 center, float yaw_deg, float scale = 1.0f) {
    // UE4 top-down: +X is right (0 deg), +Y is down (+90 deg)
    float rad = yaw_deg * kDegToRad;
    float c = std::cos(rad);
    float s = std::sin(rad);

    // Subtle directional view cone
    float cone_len = 34.0f * scale;
    float half_fov = 34.0f * kDegToRad;
    ImVec2 left_pt(center.x + std::cos(rad - half_fov) * cone_len,
                   center.y + std::sin(rad - half_fov) * cone_len);
    ImVec2 right_pt(center.x + std::cos(rad + half_fov) * cone_len,
                    center.y + std::sin(rad + half_fov) * cone_len);
    dl->AddTriangleFilled(center, left_pt, right_pt, IM_COL32(240, 205, 110, 48));

    // Crisp arrow polygon
    auto rot = [&](float lx, float ly) -> ImVec2 {
        return ImVec2(center.x + (lx * c - ly * s) * scale,
                      center.y + (lx * s + ly * c) * scale);
    };
    ImVec2 tip = rot(9.5f, 0.0f);
    ImVec2 wing_l = rot(-6.5f, -5.8f);
    ImVec2 notch = rot(-3.2f, 0.0f);
    ImVec2 wing_r = rot(-6.5f, 5.8f);

    ImVec2 outline_pts[4] = {tip, wing_l, notch, wing_r};
    dl->AddTriangleFilled(tip, wing_l, notch, IM_COL32(252, 218, 108, 255));
    dl->AddTriangleFilled(tip, notch, wing_r, IM_COL32(236, 184, 68, 255));
    dl->AddPolyline(outline_pts, 4, IM_COL32(18, 16, 12, 240), ImDrawFlags_Closed, 1.6f);
}

void DrawCustomPin(ImDrawList* dl, ImVec2 p, float scale = 1.0f) {
    float r = 6.5f * scale;
    dl->AddCircleFilled(p, r + 2.0f, IM_COL32(20, 12, 12, 220), 16);
    dl->AddCircleFilled(p, r, IM_COL32(238, 76, 76, 255), 16);
    dl->AddCircleFilled(p, r * 0.38f, IM_COL32(255, 236, 236, 255), 12);
}

void WorldToUV(const MapLevelInfo& info, float wx, float wy, float& u, float& v) {
    float dx = std::max(1.0f, info.max_x - info.min_x);
    float dy = std::max(1.0f, info.max_y - info.min_y);
    u = (wx - info.min_x) / dx;
    v = (wy - info.min_y) / dy;
}

void UVToWorld(const MapLevelInfo& info, float u, float v, float& wx, float& wy) {
    wx = info.min_x + u * (info.max_x - info.min_x);
    wy = info.min_y + v * (info.max_y - info.min_y);
}

ImU32 TrailColorForZ(float z, float z_min, float z_max, uint8_t alpha) {
    float t = (z - z_min) / std::max(100.0f, z_max - z_min);
    t = std::clamp(t, 0.0f, 1.0f);
    // Low elevation: cool aqua; high elevation: warm gold-cream
    uint8_t r = static_cast<uint8_t>(110 + 135 * t);
    uint8_t g = static_cast<uint8_t>(195 + 35 * t);
    uint8_t b = static_cast<uint8_t>(225 - 95 * t);
    return IM_COL32(r, g, b, alpha);
}

} // namespace

void MapSystem::Init(const std::wstring& mod_root) {
    mod_root_ = mod_root;
    maps_dir_ = mod_root + L"\\maps";
    trails_dir_ = mod_root + L"\\runtime\\trails";
    prefs_path_ = mod_root + L"\\runtime\\map_prefs.cfg";
    enemies_path_ = mod_root + L"\\runtime\\map_enemies.cfg";
    CreateDirectoryW((mod_root + L"\\runtime").c_str(), nullptr);
    CreateDirectoryW(trails_dir_.c_str(), nullptr);
    LoadManifest();
    LoadPrefs();
}

void MapSystem::PollEnemies() {
    uint64_t now = GetTickCount64();
    if (now - last_enemy_poll_tick_ < 50) {
        return;
    }
    last_enemy_poll_tick_ = now;

    if (enemies_path_.empty()) return;
    std::ifstream ifs(enemies_path_, std::ios::binary);
    if (!ifs.is_open()) {
        // Keep previous frame's enemies if file is momentarily locked by Lua writer
        return;
    }

    std::vector<LiveEnemy> parsed;
    bool complete = false;
    std::string line;
    while (std::getline(ifs, line)) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (line.empty()) continue;
        if (line == "END") {
            complete = true;
            break;
        }
        auto parts = SplitPipe(line);
        if (parts.size() >= 4) {
            try {
                LiveEnemy e;
                e.x = std::stof(parts[0]);
                e.y = std::stof(parts[1]);
                e.z = std::stof(parts[2]);
                e.yaw = std::stof(parts[3]);
                parsed.push_back(e);
            } catch (...) {
            }
        }
    }
    // Only commit when EOF sentinel "END" was read; prevents flicker on truncated mid-write reads
    if (complete) {
        live_enemies_ = std::move(parsed);
    }
}

void MapSystem::LoadPrefs() {
    std::ifstream ifs(prefs_path_, std::ios::binary);
    if (!ifs.is_open()) return;
    std::string line;
    while (std::getline(ifs, line)) {
        size_t eq = line.find('=');
        if (eq == std::string::npos) continue;
        std::string k = line.substr(0, eq);
        std::string v = line.substr(eq + 1);
        if (!v.empty() && v.back() == '\r') v.pop_back();
        try {
            if (k == "corner") {
                int c = std::clamp(std::stoi(v), 0, 3);
                minimap_corner_ = static_cast<MinimapCorner>(c);
            } else if (k == "size") {
                minimap_size_ = std::clamp(std::stof(v), 160.0f, 340.0f);
            } else if (k == "zoom") {
                minimap_zoom_ = std::clamp(std::stof(v), 1.2f, 6.0f);
            } else if (k == "visible") {
                minimap_visible_ = (v == "1");
            } else if (k == "enemies") {
                show_enemies_ = (v == "1");
            }
        } catch (...) {
        }
    }
}

void MapSystem::SavePrefs() {
    if (prefs_path_.empty()) return;
    std::ofstream ofs(prefs_path_, std::ios::binary | std::ios::trunc);
    if (!ofs.is_open()) return;
    ofs << "corner=" << static_cast<int>(minimap_corner_) << "\n";
    ofs << "size=" << minimap_size_ << "\n";
    ofs << "zoom=" << minimap_zoom_ << "\n";
    ofs << "visible=" << (minimap_visible_ ? 1 : 0) << "\n";
    ofs << "enemies=" << (show_enemies_ ? 1 : 0) << "\n";
}

void MapSystem::Shutdown() {
    ReleaseTexture();
}

void MapSystem::SetWorldMapOpen(bool open) {
    world_map_open_ = open;
    if (open) {
        world_centered_once_ = false;
    }
}

void MapSystem::ReleaseTexture() {
    if (map_srv_) {
        map_srv_->Release();
        map_srv_ = nullptr;
    }
    loaded_tex_level_.clear();
}

void MapSystem::LoadManifest() {
    levels_.clear();
    std::wstring path = maps_dir_ + L"\\maps_manifest.txt";
    std::ifstream ifs(path, std::ios::binary);
    if (!ifs.is_open()) {
        return;
    }

    std::string line;
    while (std::getline(ifs, line)) {
        if (!line.empty() && line.back() == '\r') {
            line.pop_back();
        }
        if (line.empty()) continue;
        auto parts = SplitPipe(line);
        try {
            if (parts[0] == "LEVEL" && parts.size() >= 11) {
                MapLevelInfo info;
                info.id = parts[1];
                info.cn_name = parts[2];
                info.image_file = parts[3];
                info.mode = parts[4];
                info.min_x = std::stof(parts[5]);
                info.max_x = std::stof(parts[6]);
                info.min_y = std::stof(parts[7]);
                info.max_y = std::stof(parts[8]);
                info.z_min = std::stof(parts[9]);
                info.z_max = std::stof(parts[10]);
                levels_[info.id] = std::move(info);
            } else if (parts[0] == "POI" && parts.size() >= 7) {
                auto it = levels_.find(parts[1]);
                if (it != levels_.end()) {
                    MapPoi poi;
                    poi.type = parts[2];
                    poi.label = parts[3];
                    poi.x = std::stof(parts[4]);
                    poi.y = std::stof(parts[5]);
                    poi.z = std::stof(parts[6]);
                    it->second.pois.push_back(std::move(poi));
                }
            }
        } catch (...) {
        }
    }
}

bool MapSystem::LoadPngToSRV(ID3D11Device* device, const std::wstring& path, ID3D11ShaderResourceView** out_srv) {
    if (!device || !out_srv) return false;
    *out_srv = nullptr;

    HRESULT com_hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    bool com_inited = (com_hr == S_OK || com_hr == S_FALSE);

    IWICImagingFactory* factory = nullptr;
    IWICBitmapDecoder* decoder = nullptr;
    IWICBitmapFrameDecode* frame = nullptr;
    IWICFormatConverter* converter = nullptr;
    bool ok = false;

    HRESULT hr = CoCreateInstance(
        CLSID_WICImagingFactory, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&factory)
    );
    if (SUCCEEDED(hr) && factory) {
        hr = factory->CreateDecoderFromFilename(
            path.c_str(), nullptr, GENERIC_READ, WICDecodeMetadataCacheOnLoad, &decoder
        );
    }
    if (SUCCEEDED(hr) && decoder) {
        hr = decoder->GetFrame(0, &frame);
    }
    if (SUCCEEDED(hr) && frame) {
        hr = factory->CreateFormatConverter(&converter);
    }
    if (SUCCEEDED(hr) && converter) {
        hr = converter->Initialize(
            frame, GUID_WICPixelFormat32bppRGBA,
            WICBitmapDitherTypeNone, nullptr, 0.0f, WICBitmapPaletteTypeCustom
        );
    }

    UINT width = 0, height = 0;
    if (SUCCEEDED(hr) && converter) {
        hr = converter->GetSize(&width, &height);
    }

    if (SUCCEEDED(hr) && width > 0 && height > 0 && width <= 4096 && height <= 4096) {
        std::vector<uint8_t> pixels(static_cast<size_t>(width) * height * 4);
        hr = converter->CopyPixels(
            nullptr, width * 4, static_cast<UINT>(pixels.size()), pixels.data()
        );
        if (SUCCEEDED(hr)) {
            D3D11_TEXTURE2D_DESC desc = {};
            desc.Width = width;
            desc.Height = height;
            desc.MipLevels = 1;
            desc.ArraySize = 1;
            desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
            desc.SampleDesc.Count = 1;
            desc.Usage = D3D11_USAGE_IMMUTABLE;
            desc.BindFlags = D3D11_BIND_SHADER_RESOURCE;

            D3D11_SUBRESOURCE_DATA init_data = {};
            init_data.pSysMem = pixels.data();
            init_data.SysMemPitch = width * 4;

            ID3D11Texture2D* tex = nullptr;
            if (SUCCEEDED(device->CreateTexture2D(&desc, &init_data, &tex)) && tex) {
                D3D11_SHADER_RESOURCE_VIEW_DESC srv_desc = {};
                srv_desc.Format = desc.Format;
                srv_desc.ViewDimension = D3D11_SRV_DIMENSION_TEXTURE2D;
                srv_desc.Texture2D.MipLevels = 1;
                if (SUCCEEDED(device->CreateShaderResourceView(tex, &srv_desc, out_srv))) {
                    ok = true;
                }
                tex->Release();
            }
        }
    }

    if (converter) converter->Release();
    if (frame) frame->Release();
    if (decoder) decoder->Release();
    if (factory) factory->Release();
    if (com_inited) CoUninitialize();
    return ok;
}

void MapSystem::EnsureLevelTexture(ID3D11Device* device, const std::string& level_id) {
    if (level_id == loaded_tex_level_) {
        return;
    }
    ReleaseTexture();
    loaded_tex_level_ = level_id;

    auto it = levels_.find(level_id);
    if (it == levels_.end() || it->second.image_file.empty()) {
        return;
    }
    std::wstring png_path = maps_dir_ + L"\\" + Utf8ToWide(it->second.image_file);
    LoadPngToSRV(device, png_path, &map_srv_);
}

void MapSystem::LoadTrail(const std::string& level_id) {
    if (trail_loaded_[level_id]) return;
    trail_loaded_[level_id] = true;
    auto& vec = trails_[level_id];
    vec.clear();

    std::wstring path = trails_dir_ + L"\\" + Utf8ToWide(level_id) + L".txt";
    std::ifstream ifs(path, std::ios::binary);
    if (!ifs.is_open()) return;

    float x, y, z;
    while (ifs >> x >> y >> z) {
        vec.push_back({x, y, z});
        if (vec.size() >= 6000) break;
    }
}

void MapSystem::AppendTrailPoint(const std::string& level_id, const TrailPoint& pt) {
    std::wstring path = trails_dir_ + L"\\" + Utf8ToWide(level_id) + L".txt";
    std::ofstream ofs(path, std::ios::binary | std::ios::app);
    if (ofs.is_open()) {
        ofs << pt.x << " " << pt.y << " " << pt.z << "\n";
    }
}

void MapSystem::ClearTrail(const std::string& level_id) {
    trails_[level_id].clear();
    std::wstring path = trails_dir_ + L"\\" + Utf8ToWide(level_id) + L".txt";
    DeleteFileW(path.c_str());
}

void MapSystem::RecordTrail(const std::string& level_id, float x, float y, float z) {
    if (level_id.empty()) return;
    LoadTrail(level_id);
    auto& vec = trails_[level_id];
    if (!vec.empty()) {
        const auto& last = vec.back();
        float dx = x - last.x;
        float dy = y - last.y;
        float dz = z - last.z;
        float dist2 = dx * dx + dy * dy + dz * dz;
        if (dist2 < 180.0f * 180.0f) {
            return;
        }
    }
    TrailPoint pt{x, y, z};
    vec.push_back(pt);
    AppendTrailPoint(level_id, pt);
}

void MapSystem::UpdateAndRender(ID3D11Device* device, const GameTelemetry& telemetry, bool trainer_menu_open) {
    if (!telemetry.connected || telemetry.map_raw.empty()) {
        return;
    }

    // Hide minimap automatically on splash screen and main menu
    if (telemetry.map_raw == "Logo" || telemetry.map_raw == "Menu" || telemetry.map_raw == "Entry") {
        if (world_map_open_) {
            world_map_open_ = false;
        }
        return;
    }

    const MapLevelInfo* info = nullptr;
    auto it = levels_.find(telemetry.map_raw);
    if (it != levels_.end()) {
        info = &it->second;
    }

    // Smoothly interpolate player telemetry at render framerate
    if (!smooth_init_ || last_world_level_ != telemetry.map_raw) {
        smooth_x_ = telemetry.pos_x;
        smooth_y_ = telemetry.pos_y;
        smooth_z_ = telemetry.pos_z;
        smooth_yaw_ = telemetry.yaw;
        smooth_init_ = true;
        if (last_world_level_ != telemetry.map_raw) {
            last_world_level_ = telemetry.map_raw;
            world_centered_once_ = false;
        }
    } else {
        float dx = telemetry.pos_x - smooth_x_;
        float dy = telemetry.pos_y - smooth_y_;
        // Snap immediately on teleport (>1500 units)
        if (dx * dx + dy * dy > 1500.0f * 1500.0f) {
            smooth_x_ = telemetry.pos_x;
            smooth_y_ = telemetry.pos_y;
            smooth_z_ = telemetry.pos_z;
            smooth_yaw_ = telemetry.yaw;
        } else {
            float dt = ImGui::GetIO().DeltaTime;
            float alpha = std::clamp(dt * 18.0f, 0.12f, 0.85f);
            smooth_x_ += (telemetry.pos_x - smooth_x_) * alpha;
            smooth_y_ += (telemetry.pos_y - smooth_y_) * alpha;
            smooth_z_ += (telemetry.pos_z - smooth_z_) * alpha;
            smooth_yaw_ = LerpAngleDeg(smooth_yaw_, telemetry.yaw, std::clamp(dt * 22.0f, 0.15f, 0.9f));
        }
    }

    RecordTrail(telemetry.map_raw, telemetry.pos_x, telemetry.pos_y, telemetry.pos_z);
    PollEnemies();
    if (info && device) {
        EnsureLevelTexture(device, info->id);
    }

    if (minimap_visible_ && !world_map_open_) {
        RenderMinimap(telemetry, info);
    }
    if (world_map_open_) {
        RenderWorldMap(telemetry, info);
    }
    (void)trainer_menu_open;
}

void MapSystem::RenderMinimap(const GameTelemetry& telemetry, const MapLevelInfo* info) {
    ImGuiIO& io = ImGui::GetIO();
    const float pad_x = 18.0f;
    const float top_left_y = std::max(54.0f, io.DisplaySize.y * 0.055f);
    const float top_right_y = std::max(64.0f, io.DisplaySize.y * 0.065f);
    const float bottom_left_y = std::max(78.0f, io.DisplaySize.y * 0.082f);
    const float bottom_right_y = std::max(126.0f, io.DisplaySize.y * 0.125f);
    const float header_h = 24.0f;
    const float footer_h = 22.0f;
    const float win_w = minimap_size_ + 16.0f;
    const float win_h = minimap_size_ + header_h + footer_h + 14.0f;

    float pos_x = pad_x;
    float pos_y = top_left_y;
    switch (minimap_corner_) {
        case MinimapCorner::TopLeft:
            pos_x = pad_x;
            pos_y = top_left_y;
            break;
        case MinimapCorner::TopRight:
            pos_x = io.DisplaySize.x - win_w - pad_x;
            pos_y = top_right_y;
            break;
        case MinimapCorner::BottomLeft:
            pos_x = pad_x;
            pos_y = io.DisplaySize.y - win_h - bottom_left_y;
            break;
        case MinimapCorner::BottomRight:
            pos_x = io.DisplaySize.x - win_w - pad_x;
            pos_y = io.DisplaySize.y - win_h - bottom_right_y;
            break;
    }

    ImGui::SetNextWindowPos(ImVec2(pos_x, pos_y), ImGuiCond_Always);
    ImGui::SetNextWindowSize(ImVec2(win_w, win_h), ImGuiCond_Always);
    ImGui::SetNextWindowBgAlpha(minimap_alpha_);

    ImGuiWindowFlags flags = ImGuiWindowFlags_NoDecoration | ImGuiWindowFlags_NoInputs |
                             ImGuiWindowFlags_NoNav | ImGuiWindowFlags_NoSavedSettings |
                             ImGuiWindowFlags_NoFocusOnAppearing;

    ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(8.0f, 6.0f));
    ImGui::PushStyleVar(ImGuiStyleVar_WindowRounding, 8.0f);
    ImGui::PushStyleColor(ImGuiCol_Border, ImVec4(0.55f, 0.48f, 0.30f, 0.78f));

    if (ImGui::Begin("##NJMinimap", nullptr, flags)) {
        // Header: level name + hotkey hint
        ImGui::TextColored(ImVec4(0.90f, 0.78f, 0.44f, 1.0f), "%s",
                           info ? info->cn_name.c_str() : telemetry.map_name.c_str());
        ImGui::SameLine(win_w - 58.0f);
        ImGui::TextDisabled("[M/N]");

        ImVec2 canvas_p0 = ImGui::GetCursorScreenPos();
        ImVec2 canvas_sz(minimap_size_, minimap_size_);
        ImVec2 canvas_p1(canvas_p0.x + canvas_sz.x, canvas_p0.y + canvas_sz.y);
        ImVec2 center(canvas_p0.x + canvas_sz.x * 0.5f, canvas_p0.y + canvas_sz.y * 0.5f);

        ImDrawList* dl = ImGui::GetWindowDrawList();
        dl->AddRectFilled(canvas_p0, canvas_p1, IM_COL32(15, 19, 25, 245), 4.0f);
        dl->PushClipRect(canvas_p0, canvas_p1, true);

        if (info) {
            float pu = 0.5f, pv = 0.5f;
            WorldToUV(*info, smooth_x_, smooth_y_, pu, pv);
            float half_uv = 0.5f / std::max(1.0f, minimap_zoom_);

            // Draw cropped topographic base texture
            if (map_srv_) {
                float u0 = pu - half_uv;
                float v0 = pv - half_uv;
                float u1 = pu + half_uv;
                float v1 = pv + half_uv;

                // Clamp UV rect to [0,1] and compute matching screen rect so edges stay crisp
                float cu0 = std::clamp(u0, 0.0f, 1.0f);
                float cv0 = std::clamp(v0, 0.0f, 1.0f);
                float cu1 = std::clamp(u1, 0.0f, 1.0f);
                float cv1 = std::clamp(v1, 0.0f, 1.0f);
                if (cu1 > cu0 && cv1 > cv0) {
                    float sx0 = canvas_p0.x + (cu0 - u0) / (u1 - u0) * canvas_sz.x;
                    float sy0 = canvas_p0.y + (cv0 - v0) / (v1 - v0) * canvas_sz.y;
                    float sx1 = canvas_p0.x + (cu1 - u0) / (u1 - u0) * canvas_sz.x;
                    float sy1 = canvas_p0.y + (cv1 - v0) / (v1 - v0) * canvas_sz.y;
                    dl->AddImage((ImTextureID)(intptr_t)map_srv_, ImVec2(sx0, sy0), ImVec2(sx1, sy1),
                                 ImVec2(cu0, cv0), ImVec2(cu1, cv1));
                }
            }

            auto world_to_screen = [&](float wx, float wy) -> ImVec2 {
                float u = 0.0f, v = 0.0f;
                WorldToUV(*info, wx, wy, u, v);
                float sx = center.x + (u - pu) / (2.0f * half_uv) * canvas_sz.x;
                float sy = center.y + (v - pv) / (2.0f * half_uv) * canvas_sz.y;
                return ImVec2(sx, sy);
            };

            // Draw explored trail
            if (show_trail_) {
                auto tit = trails_.find(info->id);
                if (tit != trails_.end() && tit->second.size() >= 2) {
                    const auto& pts = tit->second;
                    for (size_t i = 1; i < pts.size(); ++i) {
                        float ddx = pts[i].x - pts[i - 1].x;
                        float ddy = pts[i].y - pts[i - 1].y;
                        if (ddx * ddx + ddy * ddy > 1800.0f * 1800.0f) continue; // skip teleport jumps
                        ImVec2 a = world_to_screen(pts[i - 1].x, pts[i - 1].y);
                        ImVec2 b = world_to_screen(pts[i].x, pts[i].y);
                        dl->AddLine(a, b, TrailColorForZ(pts[i].z, info->z_min, info->z_max, 185), 2.0f);
                    }
                }
            }

            // Draw static POIs with relative Z elevation arrows
            for (const auto& poi : info->pois) {
                if (poi.type == "portal" && !show_portals_) continue;
                if (poi.type == "upgrade" && !show_upgrades_) continue;
                if (poi.type == "flask" && !show_flasks_) continue;
                if (poi.type == "zipline" && !show_ziplines_) continue;
                if (poi.type == "weapon" && !show_weapons_) continue;
                ImVec2 sp = world_to_screen(poi.x, poi.y);
                if (sp.x >= canvas_p0.x - 10 && sp.x <= canvas_p1.x + 10 &&
                    sp.y >= canvas_p0.y - 10 && sp.y <= canvas_p1.y + 10) {
                    DrawPoiGlyph(dl, sp, poi.type, 0.88f);
                    DrawElevationIndicator(dl, sp, poi.z - smooth_z_, 0.85f);
                }
            }

            // Draw live enemies (facing arrow + Z indicator)
            if (show_enemies_) {
                for (const auto& en : live_enemies_) {
                    ImVec2 sp = world_to_screen(en.x, en.y);
                    if (sp.x >= canvas_p0.x - 12 && sp.x <= canvas_p1.x + 12 &&
                        sp.y >= canvas_p0.y - 12 && sp.y <= canvas_p1.y + 12) {
                        DrawEnemyArrow(dl, sp, en.yaw, en.z - smooth_z_, 0.92f);
                    }
                }
            }

            // Draw custom pin (clamp to minimap border if outside so it acts as a waypoint!)
            auto pit = custom_pins_.find(info->id);
            if (pit != custom_pins_.end() && pit->second.active) {
                ImVec2 sp = world_to_screen(pit->second.x, pit->second.y);
                sp.x = std::clamp(sp.x, canvas_p0.x + 8.0f, canvas_p1.x - 8.0f);
                sp.y = std::clamp(sp.y, canvas_p0.y + 8.0f, canvas_p1.y - 8.0f);
                DrawCustomPin(dl, sp, 0.85f);
            }
        }

        // Player arrow at center
        DrawPlayerArrow(dl, center, smooth_yaw_, 1.0f);

        // Compass labels
        dl->AddText(ImVec2(center.x - 4.0f, canvas_p0.y + 3.0f), IM_COL32(230, 218, 185, 200), "N");
        dl->AddText(ImVec2(canvas_p1.x - 14.0f, center.y - 7.0f), IM_COL32(200, 195, 175, 165), "E");
        dl->AddText(ImVec2(center.x - 4.0f, canvas_p1.y - 17.0f), IM_COL32(200, 195, 175, 165), "S");
        dl->AddText(ImVec2(canvas_p0.x + 4.0f, center.y - 7.0f), IM_COL32(200, 195, 175, 165), "W");

        dl->PopClipRect();
        dl->AddRect(canvas_p0, canvas_p1, IM_COL32(145, 128, 84, 190), 4.0f, 0, 1.5f);

        ImGui::Dummy(canvas_sz);

        // Footer coordinates
        ImGui::TextDisabled("X:%.0f  Y:%.0f  高:%.0f", telemetry.pos_x, telemetry.pos_y, telemetry.pos_z);
    }
    ImGui::End();
    ImGui::PopStyleColor();
    ImGui::PopStyleVar(2);
}

void MapSystem::RenderWorldMap(const GameTelemetry& telemetry, const MapLevelInfo* info) {
    ImGuiIO& io = ImGui::GetIO();
    float win_w = std::min(io.DisplaySize.x * 0.86f, 1140.0f);
    float win_h = std::min(io.DisplaySize.y * 0.86f, 820.0f);
    ImGui::SetNextWindowPos(ImVec2((io.DisplaySize.x - win_w) * 0.5f, (io.DisplaySize.y - win_h) * 0.5f),
                            ImGuiCond_Appearing);
    ImGui::SetNextWindowSize(ImVec2(win_w, win_h), ImGuiCond_Appearing);

    bool open = world_map_open_;
    std::string title = "《北方之旅》世界地形图 — " + (info ? info->cn_name : telemetry.map_name) + "###NJWorldMap";
    ImGui::PushStyleColor(ImGuiCol_WindowBg, ImVec4(0.06f, 0.08f, 0.10f, 0.96f));
    if (!ImGui::Begin(title.c_str(), &open, ImGuiWindowFlags_NoCollapse)) {
        ImGui::End();
        ImGui::PopStyleColor();
        world_map_open_ = open;
        return;
    }
    world_map_open_ = open;

    if (info && !world_centered_once_) {
        WorldToUV(*info, smooth_x_, smooth_y_, world_pan_u_, world_pan_v_);
        world_centered_once_ = true;
    }

    float sidebar_w = 240.0f;
    ImVec2 avail = ImGui::GetContentRegionAvail();
    float map_w = std::max(260.0f, avail.x - sidebar_w - 12.0f);
    float map_h = std::max(260.0f, avail.y);

    // Left: Interactive map canvas
    ImGui::BeginChild("##WorldMapCanvas", ImVec2(map_w, map_h), true,
                      ImGuiWindowFlags_NoScrollbar | ImGuiWindowFlags_NoScrollWithMouse);
    {
        ImVec2 p0 = ImGui::GetCursorScreenPos();
        ImVec2 sz = ImGui::GetContentRegionAvail();
        ImVec2 p1(p0.x + sz.x, p0.y + sz.y);
        float base_px = std::min(sz.x, sz.y);
        float scale_px = base_px * world_zoom_;

        ImGui::InvisibleButton("##MapInteract", sz,
                               ImGuiButtonFlags_MouseButtonLeft | ImGuiButtonFlags_MouseButtonRight);
        bool hovered = ImGui::IsItemHovered();

        // Zoom with mouse wheel around cursor
        if (hovered && std::abs(io.MouseWheel) > 0.01f) {
            float old_scale = scale_px;
            float u_mouse = world_pan_u_ + (io.MousePos.x - (p0.x + sz.x * 0.5f)) / old_scale;
            float v_mouse = world_pan_v_ + (io.MousePos.y - (p0.y + sz.y * 0.5f)) / old_scale;
            float factor = (io.MouseWheel > 0.0f) ? 1.18f : (1.0f / 1.18f);
            world_zoom_ = std::clamp(world_zoom_ * factor, 0.75f, 8.5f);
            scale_px = base_px * world_zoom_;
            world_pan_u_ = u_mouse - (io.MousePos.x - (p0.x + sz.x * 0.5f)) / scale_px;
            world_pan_v_ = v_mouse - (io.MousePos.y - (p0.y + sz.y * 0.5f)) / scale_px;
        }

        // Pan with left drag
        if (hovered && ImGui::IsMouseDragging(ImGuiMouseButton_Left, 1.0f)) {
            world_pan_u_ -= io.MouseDelta.x / scale_px;
            world_pan_v_ -= io.MouseDelta.y / scale_px;
        }
        world_pan_u_ = std::clamp(world_pan_u_, -0.15f, 1.15f);
        world_pan_v_ = std::clamp(world_pan_v_, -0.15f, 1.15f);

        auto uv_to_screen = [&](float u, float v) -> ImVec2 {
            return ImVec2(
                p0.x + sz.x * 0.5f + (u - world_pan_u_) * scale_px,
                p0.y + sz.y * 0.5f + (v - world_pan_v_) * scale_px
            );
        };

        auto screen_to_uv = [&](ImVec2 sp, float& u, float& v) {
            u = world_pan_u_ + (sp.x - (p0.x + sz.x * 0.5f)) / scale_px;
            v = world_pan_v_ + (sp.y - (p0.y + sz.y * 0.5f)) / scale_px;
        };

        // Right-click context menu for custom pin / teleport
        if (info && hovered && ImGui::IsMouseClicked(ImGuiMouseButton_Right)) {
            float cu = 0.5f, cv = 0.5f;
            screen_to_uv(io.MousePos, cu, cv);
            UVToWorld(*info, cu, cv, ctx_world_x_, ctx_world_y_);
            ctx_world_z_ = telemetry.pos_z + 180.0f;
            ImGui::OpenPopup("##MapContextMenu");
        }

        ImDrawList* dl = ImGui::GetWindowDrawList();
        dl->AddRectFilled(p0, p1, IM_COL32(13, 17, 22, 255));
        dl->PushClipRect(p0, p1, true);

        if (info) {
            ImVec2 img_p0 = uv_to_screen(0.0f, 0.0f);
            ImVec2 img_p1 = uv_to_screen(1.0f, 1.0f);
            if (map_srv_) {
                dl->AddImage((ImTextureID)(intptr_t)map_srv_, img_p0, img_p1);
            }
            dl->AddRect(img_p0, img_p1, IM_COL32(145, 128, 84, 150), 0.0f, 0, 1.5f);

            // Draw trail
            if (show_trail_) {
                auto tit = trails_.find(info->id);
                if (tit != trails_.end() && tit->second.size() >= 2) {
                    const auto& pts = tit->second;
                    for (size_t i = 1; i < pts.size(); ++i) {
                        float ddx = pts[i].x - pts[i - 1].x;
                        float ddy = pts[i].y - pts[i - 1].y;
                        if (ddx * ddx + ddy * ddy > 1800.0f * 1800.0f) continue;
                        float u0, v0, u1, v1;
                        WorldToUV(*info, pts[i - 1].x, pts[i - 1].y, u0, v0);
                        WorldToUV(*info, pts[i].x, pts[i].y, u1, v1);
                        dl->AddLine(uv_to_screen(u0, v0), uv_to_screen(u1, v1),
                                    TrailColorForZ(pts[i].z, info->z_min, info->z_max, 210), 2.3f);
                    }
                }
            }

            // Draw POIs & check hover tooltip
            const MapPoi* hovered_poi = nullptr;
            const LiveEnemy* hovered_enemy = nullptr;
            float best_d2 = 14.0f * 14.0f;
            for (const auto& poi : info->pois) {
                if (poi.type == "portal" && !show_portals_) continue;
                if (poi.type == "upgrade" && !show_upgrades_) continue;
                if (poi.type == "flask" && !show_flasks_) continue;
                if (poi.type == "zipline" && !show_ziplines_) continue;
                if (poi.type == "weapon" && !show_weapons_) continue;
                float u, v;
                WorldToUV(*info, poi.x, poi.y, u, v);
                ImVec2 sp = uv_to_screen(u, v);
                DrawPoiGlyph(dl, sp, poi.type, 1.15f);
                DrawElevationIndicator(dl, sp, poi.z - smooth_z_, 1.05f);
                if (hovered) {
                    float dx = io.MousePos.x - sp.x;
                    float dy = io.MousePos.y - sp.y;
                    float d2 = dx * dx + dy * dy;
                    if (d2 < best_d2) {
                        best_d2 = d2;
                        hovered_poi = &poi;
                        hovered_enemy = nullptr;
                    }
                }
            }

            // Draw live enemies on world map
            if (show_enemies_) {
                for (const auto& en : live_enemies_) {
                    float u, v;
                    WorldToUV(*info, en.x, en.y, u, v);
                    ImVec2 sp = uv_to_screen(u, v);
                    DrawEnemyArrow(dl, sp, en.yaw, en.z - smooth_z_, 1.10f);
                    if (hovered) {
                        float dx = io.MousePos.x - sp.x;
                        float dy = io.MousePos.y - sp.y;
                        float d2 = dx * dx + dy * dy;
                        if (d2 < best_d2) {
                            best_d2 = d2;
                            hovered_enemy = &en;
                            hovered_poi = nullptr;
                        }
                    }
                }
            }

            // Draw custom pin
            auto pit = custom_pins_.find(info->id);
            if (pit != custom_pins_.end() && pit->second.active) {
                float u, v;
                WorldToUV(*info, pit->second.x, pit->second.y, u, v);
                DrawCustomPin(dl, uv_to_screen(u, v), 1.15f);
            }

            // Draw player
            float pu, pv;
            WorldToUV(*info, smooth_x_, smooth_y_, pu, pv);
            DrawPlayerArrow(dl, uv_to_screen(pu, pv), smooth_yaw_, 1.28f);

            auto z_tag = [](float dz) -> const char* {
                if (dz > kZIndicatorThreshold) return "上方 ▲";
                if (dz < -kZIndicatorThreshold) return "下方 ▼";
                return "同层";
            };

            if (hovered_enemy) {
                float ddx = hovered_enemy->x - telemetry.pos_x;
                float ddy = hovered_enemy->y - telemetry.pos_y;
                float dist_m = std::sqrt(ddx * ddx + ddy * ddy) / 100.0f;
                float dz = hovered_enemy->z - telemetry.pos_z;
                ImGui::BeginTooltip();
                ImGui::TextColored(ImVec4(0.98f, 0.42f, 0.42f, 1.0f), "存活敌人");
                ImGui::Text("距离: %.0f 米 | 高差: %+.0f 米 (%s)", dist_m, dz / 100.0f, z_tag(dz));
                ImGui::TextDisabled("朝向: %.0f°", WrapAngleDeg(hovered_enemy->yaw));
                ImGui::EndTooltip();
            } else if (hovered_poi) {
                float ddx = hovered_poi->x - telemetry.pos_x;
                float ddy = hovered_poi->y - telemetry.pos_y;
                float dist_m = std::sqrt(ddx * ddx + ddy * ddy) / 100.0f;
                float dz = hovered_poi->z - telemetry.pos_z;
                ImGui::BeginTooltip();
                ImGui::TextColored(ImVec4(0.95f, 0.84f, 0.48f, 1.0f), "%s", hovered_poi->label.c_str());
                ImGui::Text("距离: %.0f 米 | 高差: %+.0f 米 (%s)", dist_m, dz / 100.0f, z_tag(dz));
                ImGui::TextDisabled("坐标: (%.0f, %.0f, %.0f)", hovered_poi->x, hovered_poi->y, hovered_poi->z);
                ImGui::EndTooltip();
            }
        } else {
            dl->AddText(ImVec2(p0.x + 24, p0.y + 24), IM_COL32(220, 180, 110, 255),
                        "当前关卡暂无离线地形底图，仅显示实时坐标。");
        }

        // Compass badge in top-right of canvas
        dl->AddText(ImVec2(p1.x - 28.0f, p0.y + 10.0f), IM_COL32(235, 222, 185, 220), "N ↑");

        dl->PopClipRect();

        // Context popup (custom pin only)
        if (info && ImGui::BeginPopup("##MapContextMenu")) {
            ImGui::TextDisabled("坐标: %.0f, %.0f", ctx_world_x_, ctx_world_y_);
            ImGui::Separator();
            if (ImGui::MenuItem("在此放置自定义标记")) {
                custom_pins_[info->id] = CustomPin{true, ctx_world_x_, ctx_world_y_, ctx_world_z_};
            }
            if (custom_pins_[info->id].active && ImGui::MenuItem("清除自定义标记")) {
                custom_pins_[info->id].active = false;
            }
            ImGui::EndPopup();
        }
    }
    ImGui::EndChild();

    ImGui::SameLine();

    // Right: Legend, controls, filters
    ImGui::BeginChild("##WorldMapSidebar", ImVec2(sidebar_w, map_h), true);
    {
        ImGui::TextColored(ImVec4(0.90f, 0.78f, 0.44f, 1.0f), "当前位置");
        ImGui::Separator();
        ImGui::Text("关卡: %s", info ? info->cn_name.c_str() : telemetry.map_name.c_str());
        if (info) {
            ImGui::TextDisabled("类型: %s", info->mode == "landscape" ? "地形等高线图" : "建筑/洞窟结构图");
        }
        ImGui::Text("坐标: %.0f, %.0f", telemetry.pos_x, telemetry.pos_y);
        ImGui::Text("海拔: %.0f  朝向: %.0f°", telemetry.pos_z, WrapAngleDeg(smooth_yaw_));
        if (info) {
            size_t tcnt = trails_.count(info->id) ? trails_[info->id].size() : 0;
            ImGui::TextDisabled("探索足迹: %zu | 存活敌人: %zu", tcnt, live_enemies_.size());
        }

        ImGui::Spacing();
        ImGui::TextColored(ImVec4(0.90f, 0.78f, 0.44f, 1.0f), "视图控制");
        ImGui::Separator();
        if (ImGui::Button("居中到玩家", ImVec2(-1, 0)) && info) {
            WorldToUV(*info, smooth_x_, smooth_y_, world_pan_u_, world_pan_v_);
        }
        if (ImGui::Button("重置全局视角", ImVec2(-1, 0))) {
            world_zoom_ = 1.0f;
            world_pan_u_ = 0.5f;
            world_pan_v_ = 0.5f;
        }
        bool prefs_changed = false;
        if (ImGui::Checkbox("显示小地图 (N)", &minimap_visible_)) {
            prefs_changed = true;
        }

        ImGui::TextDisabled("小地图位置:");
        const char* corner_names[4] = {"左上", "右上", "左下", "右下"};
        for (int c = 0; c < 4; ++c) {
            if (c % 2 != 0) ImGui::SameLine();
            bool selected = (static_cast<int>(minimap_corner_) == c);
            if (selected) {
                ImGui::PushStyleColor(ImGuiCol_Button, ImVec4(0.32f, 0.44f, 0.38f, 1.0f));
            }
            if (ImGui::Button(corner_names[c], ImVec2(104.0f, 24.0f))) {
                minimap_corner_ = static_cast<MinimapCorner>(c);
                prefs_changed = true;
            }
            if (selected) {
                ImGui::PopStyleColor();
            }
        }

        if (ImGui::SliderFloat("小地图缩放", &minimap_zoom_, 1.2f, 6.0f, "%.1fx")) {
            prefs_changed = true;
        }
        if (ImGui::SliderFloat("小地图尺寸", &minimap_size_, 160.0f, 340.0f, "%.0f px")) {
            prefs_changed = true;
        }
        if (prefs_changed) {
            SavePrefs();
        }

        ImGui::Spacing();
        ImGui::TextColored(ImVec4(0.90f, 0.78f, 0.44f, 1.0f), "图例与筛选");
        ImGui::Separator();
        ImGui::Checkbox("探索足迹 (按高度着色)", &show_trail_);
        if (ImGui::Checkbox("存活敌人 (红色朝向箭头)", &show_enemies_)) {
            SavePrefs();
        }
        ImGui::Checkbox("关卡出口 (青色圆环)", &show_portals_);
        ImGui::Checkbox("生命上限/护盾币 (金色菱形)", &show_upgrades_);
        ImGui::Checkbox("应急药水 (绿色十字)", &show_flasks_);
        ImGui::Checkbox("滑索起点 (橙色三角)", &show_ziplines_);
        ImGui::Checkbox("装备/武器拾取 (紫色方块)", &show_weapons_);
        ImGui::TextDisabled("图标 ▲ 表示高于你 · ▼ 表示低于你");

        ImGui::Spacing();
        if (info && ImGui::Button("清空本关探索足迹", ImVec2(-1, 0))) {
            ClearTrail(info->id);
        }

        ImGui::Spacing();
        ImGui::Separator();
        ImGui::TextWrapped("操作: 滚轮缩放 · 左键拖拽 · 右键放置/清除标记 · M 开关大地图 · N 开关小地图");
        ImGui::Spacing();
        ImGui::TextDisabled("作者：伯翎飞云");
        {
            const char* url = "https://blog.blfy.cc/";
            ImGui::PushStyleColor(ImGuiCol_Text, ImVec4(0.45f, 0.78f, 0.98f, 1.0f));
            ImGui::TextUnformatted(url);
            ImGui::PopStyleColor();
            ImVec2 min_p = ImGui::GetItemRectMin();
            ImVec2 max_p = ImGui::GetItemRectMax();
            bool link_hov = ImGui::IsItemHovered();
            ImU32 line_col = link_hov ? IM_COL32(150, 220, 255, 255) : IM_COL32(115, 198, 250, 180);
            ImGui::GetWindowDrawList()->AddLine(ImVec2(min_p.x, max_p.y), ImVec2(max_p.x, max_p.y), line_col, 1.0f);
            if (link_hov) {
                ImGui::SetMouseCursor(ImGuiMouseCursor_Hand);
                ImGui::SetTooltip("点击在浏览器中打开 %s", url);
            }
            if (ImGui::IsItemClicked(ImGuiMouseButton_Left)) {
                ShellExecuteW(nullptr, L"open", L"https://blog.blfy.cc/", nullptr, nullptr, SW_SHOWNORMAL);
            }
        }
    }
    ImGui::EndChild();

    ImGui::End();
    ImGui::PopStyleColor();
}
