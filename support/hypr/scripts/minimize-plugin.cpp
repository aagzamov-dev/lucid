#include <hyprland/src/desktop/state/WindowState.hpp>
#include <hyprland/src/desktop/view/window/Window.hpp>
#include <hyprland/src/desktop/view/window/WindowFullscreenPolicy.hpp>
#include <hyprland/src/plugins/PluginAPI.hpp>

#include <stdexcept>
#include <string_view>
#include <unordered_map>

#ifndef LUCID_MINIMIZE_VERSION
#define LUCID_MINIMIZE_VERSION "1.0"
#endif

namespace {
CHyprSignalListener opened;
CHyprSignalListener closed;
struct WindowWatch {
    CHyprSignalListener listener;
    bool suppressedMaximize;
};
std::unordered_map<const Desktop::View::CWindow*, WindowWatch> requests;

void unwatchWindow(const PHLWINDOW& window) {
    const auto it = requests.find(window.get());
    if (it == requests.end())
        return;
    auto suppression = window->fullscreenPolicy().requestSuppression();
    suppression.maximize = it->second.suppressedMaximize;
    window->fullscreenPolicy().setRequestSuppression(suppression);
    requests.erase(it);
}

void watchWindow(const PHLWINDOW& window) {
    if (!window || requests.contains(window.get()))
        return;

    // Keep the compositor from also maximizing a window we are about to float.
    auto suppression = window->fullscreenPolicy().requestSuppression();
    auto listener = window->backend().m_events.stateRequest.listen(
        [weak = PHLWINDOWREF{window}](const Desktop::View::SBackendStateRequest& request) {
            const auto window = weak.lock();
            if (!window || !window->mapped())
                return;
            if (request.minimized.value_or(false))
                Event::bus()->m_events.window.minimize.emit(window, true);
            else if (request.maximized.has_value())
                HyprlandAPI::invokeHyprctlCommand("eval", std::format(
                    "require('modules.desktop_modes').square('0x{:x}', {})", window, *request.maximized));
        });
    requests.emplace(window.get(), WindowWatch{std::move(listener), suppression.maximize});
    suppression.maximize = true;
    window->fullscreenPolicy().setRequestSuppression(suppression);
}
}

APICALL EXPORT std::string PLUGIN_API_VERSION() {
    return HYPRLAND_API_VERSION;
}

APICALL EXPORT PLUGIN_DESCRIPTION_INFO PLUGIN_INIT(HANDLE) {
    if (std::string_view(__hyprland_api_get_hash()) != __hyprland_api_get_client_hash())
        throw std::runtime_error("Lucid minimize must be built for the running Hyprland version");

    auto& windows = Event::bus()->m_events.window;
    opened = windows.open.listen(watchWindow);
    closed = windows.close.listen(unwatchWindow);
    for (const auto& window : Desktop::windowState()->windows()) {
        if (window->mapped())
            watchWindow(window);
    }

    return {"lucid-minimize", "Forward title-bar requests to Lucid", "Lucid", LUCID_MINIMIZE_VERSION};
}

APICALL EXPORT void PLUGIN_EXIT() {
    closed.reset();
    opened.reset();
    for (const auto& window : Desktop::windowState()->windows())
        unwatchWindow(window);
    requests.clear();
}
