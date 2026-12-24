#include <hyprland/src/helpers/time/Time.hpp>
#include <hyprland/src/managers/SeatManager.hpp>
#include <hyprland/src/managers/SessionLockManager.hpp>
#include <hyprland/src/managers/input/InputManager.hpp>
#include <hyprland/src/plugins/PluginAPI.hpp>
#include <hyprland/src/protocols/InputCapture.hpp>

#include <lua.hpp>

#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <fstream>
#include <limits>
#include <stdexcept>

#ifndef LUCID_SCROLL_VERSION
#define LUCID_SCROLL_VERSION "1.0"
#endif

namespace {
constexpr int DEFAULT_MULTIPLIER = 4;
constexpr int MAX_MULTIPLIER = 10;
constexpr int AXIS_VALUE_PER_DETENT = 120;
constexpr int AXIS_UNITS_PER_DETENT = 15;

int multiplier = DEFAULT_MULTIPLIER;
CHyprSignalListener wheelListener;
CHyprSignalListener reloadListener;

void readMultiplier() {
    multiplier = DEFAULT_MULTIPLIER;
    const auto* home = std::getenv("HOME");
    if (!home || !*home)
        return;

    std::ifstream config(std::string(home) + "/.config/lucid/scroll-multiplier");
    int value = 0;
    if (config >> value && value >= 1 && value <= MAX_MULTIPLIER && (config >> std::ws).eof())
        multiplier = value;
}

bool sendWheel(uint32_t timeMs, double delta, int32_t value120, wl_pointer_axis_relative_direction relativeDirection) {
    if (!g_pSeatManager || !g_pInputManager || !g_pSessionLockManager || g_pSessionLockManager->isSessionLocked() ||
        (PROTO::inputCapture && PROTO::inputCapture->isCaptured()))
        return false;

    auto& seat = *g_pSeatManager;
    const auto keyboard = seat.m_keyboard.lock();
    if (!keyboard || !seat.m_state.pointerFocus || !seat.m_state.pointerFocusResource)
        return false;

    // Only change the client's modifier state. The compositor's physical key state is untouched.
    const auto modifiers = keyboard->m_modifiersState;
    const auto depressed = modifiers.depressed | g_pInputManager->hyprlandModsToXkb(keyboard, g_pInputManager->getModsFromAllKBs());
    seat.sendKeyboardMods(0, 0, modifiers.locked, modifiers.group);
    const auto detents = static_cast<int32_t>(std::lround(static_cast<double>(value120) / AXIS_VALUE_PER_DETENT));
    seat.sendPointerAxis(timeMs, WL_POINTER_AXIS_VERTICAL_SCROLL, delta, detents, value120, WL_POINTER_AXIS_SOURCE_WHEEL, relativeDirection);
    seat.sendPointerFrame();
    seat.sendKeyboardMods(depressed, modifiers.latched, modifiers.locked, modifiers.group);
    return true;
}

int scroll(lua_State* lua) {
    const auto direction = luaL_checkinteger(lua, 1);
    luaL_argcheck(lua, direction == -1 || direction == 1, 1, "expected -1 (up) or 1 (down)");

    const int steps = static_cast<int>(direction) * multiplier;
    const auto timeMs = static_cast<uint32_t>(Time::millis(Time::steadyNow()));
    lua_pushboolean(lua, sendWheel(timeMs, steps * AXIS_UNITS_PER_DETENT, steps * AXIS_VALUE_PER_DETENT, WL_POINTER_AXIS_RELATIVE_DIRECTION_IDENTICAL));
    return 1;
}

void onWheel(const IPointer::SAxisEvent& event, Event::SCallbackInfo& info) {
    constexpr auto chord = Input::HL_MODIFIER_ALT;
    if (info.cancelled || event.source != WL_POINTER_AXIS_SOURCE_WHEEL || event.axis != WL_POINTER_AXIS_VERTICAL_SCROLL ||
        !g_pInputManager || g_pInputManager->getModsFromAllKBs() != chord)
        return;

    const auto value120 = static_cast<int64_t>(event.deltaDiscrete) * multiplier;
    const auto clamped = static_cast<int32_t>(std::clamp<int64_t>(value120, std::numeric_limits<int32_t>::min(), std::numeric_limits<int32_t>::max()));
    if (sendWheel(event.timeMs, event.delta * multiplier, clamped, event.relativeDirection))
        info.cancelled = true;
}
}

APICALL EXPORT std::string PLUGIN_API_VERSION() {
    return HYPRLAND_API_VERSION;
}

APICALL EXPORT PLUGIN_DESCRIPTION_INFO PLUGIN_INIT(HANDLE handle) {
    if (std::string_view(__hyprland_api_get_hash()) != __hyprland_api_get_client_hash())
        throw std::runtime_error("Lucid scroll must be built for the running Hyprland version");
    if (!HyprlandAPI::addLuaFunction(handle, "lucid_scroll", "scroll", scroll))
        throw std::runtime_error("Could not register Lucid scroll");

    readMultiplier();
    wheelListener = Event::bus()->m_events.input.mouse.axis.listen(onWheel);
    reloadListener = Event::bus()->m_events.config.reloaded.listen(readMultiplier);
    return {"lucid-scroll", "Modified wheel acceleration for Lucid", "Lucid", LUCID_SCROLL_VERSION};
}

APICALL EXPORT void PLUGIN_EXIT() {
    reloadListener.reset();
    wheelListener.reset();
}
