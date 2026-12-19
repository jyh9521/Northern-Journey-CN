#pragma once

#include <windows.h>

namespace NJOverlay {
    bool EnableTrainer(HMODULE module_handle);
    bool EnableMap(HMODULE module_handle);
    void Shutdown();
}
