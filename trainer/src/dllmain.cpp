#include <windows.h>
#include "overlay.h"

static HMODULE g_module = nullptr;

extern "C" __declspec(dllexport) int StartNJTrainerModule(void* /*lua_state*/) {
    NJOverlay::EnableTrainer(g_module);
    return 0;
}

extern "C" __declspec(dllexport) int StartNJMapModule(void* /*lua_state*/) {
    NJOverlay::EnableMap(g_module);
    return 0;
}

// Backward compatibility alias
extern "C" __declspec(dllexport) int StartNJTrainerUI(void* lua_state) {
    return StartNJTrainerModule(lua_state);
}

BOOL APIENTRY DllMain(HMODULE hModule, DWORD ul_reason_for_call, LPVOID /*lpReserved*/) {
    if (ul_reason_for_call == DLL_PROCESS_ATTACH) {
        g_module = hModule;
        DisableThreadLibraryCalls(hModule);
    } else if (ul_reason_for_call == DLL_PROCESS_DETACH) {
        NJOverlay::Shutdown();
    }
    return TRUE;
}
