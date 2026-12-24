// GTA 6 Club's story-mode keyboard adapter, using the public ViceHook SDK.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <types.h>
#include <array>
#include <charconv>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <initializer_list>
#include <string>
#include <string_view>
#include <vector>
#include "WorkKeyMap.h"
#include "WorkWindow.h"
#include "MapFeed.h"

#ifndef VICE_IMPORT
#define VICE_IMPORT __declspec(dllimport)
#endif
extern "C" {
VICE_IMPORT void scriptRegister(HMODULE, void (*)());
VICE_IMPORT void scriptUnregister(HMODULE);
VICE_IMPORT void scriptWait(DWORD);
VICE_IMPORT BOOL nativeExists(uint64_t);
VICE_IMPORT void nativeInit(uint64_t);
VICE_IMPORT void nativePush64(uint64_t);
VICE_IMPORT uint64_t* nativeCall();
VICE_IMPORT uint32_t getGameVersion();
VICE_IMPORT void showNotification(const char*);
}

namespace {
constexpr uint64_t entityCoords = 0x6C660BB25792A0F9; // ViceHook ENTITY::GET_ENTITY_COORDS
constexpr uint64_t playerPed = 0x6471F11FF69D8A77;
constexpr uint64_t currentVehicle = 0xE5D157829F6B52FE;
constexpr uint64_t vehicleDriver = 0x9C8175D8D69C4A3E;
constexpr uint64_t entityModel = 0x6DEF2C9A2589560C;
constexpr uint64_t currentWeapon = 0x465FE2ABC5781BB4;
constexpr uint64_t setControl = 0x045C4FA1175DA798;
constexpr uint32_t rodHash = 0xCCCA787D;

uint64_t* invoke(uint64_t native, std::initializer_list<uint64_t> cells) {
    nativeInit(native);
    for (auto cell : cells) nativePush64(cell);
    return nativeCall();
}

Entity entity(uint64_t native, std::initializer_list<uint64_t> cells = {}) {
    const auto result = invoke(native, cells);
    return result ? Entity{result[0], result[1]} : Entity{};
}

bool isEquipment(uint64_t model) {
    switch (model) {
        case 0xC5D7B9CD1CA9D5DE: // B3000 digger
        case 0xF93024C990FA5BEE: // CR5013 crane
        case 0xE335F1738A073FEB: // TH42 telehandler
        case 0x1E24E10BAA8F013A: // forklift
        case 0xDB4399E43A1C19DE: // bulldozer
            return true;
        default:
            return false;
    }
}

// Full model keys from the 1794606036 vehicle table, cross-checked against
// the GHST helicopter category. Never infer flight from a generic driver seat.
bool isHelicopter(uint64_t model) {
    switch (model) {
        case 0x964E35F77D2E6F77: // Buzzard
        case 0x27169B29EB40B641: // Cargobob
        case 0x785D0AEFE4DFABBB: // Crake
        case 0xA63BAA8E11CBBCFF: // DZY200
        case 0x82626DC593D0A997: // DZY80
        case 0x7261F9EAA39B720E: // Maverick
        case 0x58FC7079F9A30ABA: // Police Maverick
        case 0xA71A14DE62ABC578: // Sea Sparrow
        case 0x1B71D2901009EB57: // SuperVolito
        case 0x82DB2B6C2C21A79A: // Swift
        case 0x8BE72B3190F3264E: // Valkyrie
        case 0xD1AC77F0E14DBC67: // Volatus
            return true;
        default:
            return false;
    }
}

struct Scene {
    uint64_t model = 0;
    bool driver = false;
    bool fishing = false;

    bool work() const { return driver && isEquipment(model); }
    bool pilot() const { return driver && !fishing && isHelicopter(model); }
    bool useStickAtWheel() const { return driver && (isEquipment(model) || fishing); }
};

Scene currentScene(bool canFish, const Entity& ped) {
    Scene scene;
    if (!ped.valid()) return scene;
    const Entity vehicle = entity(currentVehicle, {ped.a, ped.b, 0});
    if (vehicle.valid()) {
        scene.driver = entity(vehicleDriver, {vehicle.a, vehicle.b}) == ped;
        // The model key occupies a full VM cell despite the generated SDK's Hash typedef.
        const auto result = invoke(entityModel, {vehicle.a, vehicle.b});
        scene.model = result ? result[0] : 0;
    }
    if (canFish && !scene.work()) {
        std::array<uint64_t, 4> weapon{};
        invoke(currentWeapon, {ped.a, ped.b, reinterpret_cast<uint64_t>(weapon.data()), 0, 0});
        scene.fishing = static_cast<uint32_t>(weapon[0]) == rodHash;
    }
    return scene;
}

// Up, down, left, right for each stick. Each group contains the two-digit VKs
// of the active profile's alternatives. An empty group is an unbound direction.
using StickKeys = std::array<std::vector<int>, 8>;

StickKeys fishingKeys() {
    char raw[4096];
    const auto n = GetEnvironmentVariableA("GTA6CLUB_FISHING_KEYS", raw, sizeof(raw));
    StickKeys keys;
    if (!n || n >= sizeof(raw)) return keys;
    std::string_view groups(raw, n);
    for (size_t direction = 0; direction < keys.size(); ++direction) {
        const auto slash = groups.find('/');
        if ((slash == groups.npos) != (direction + 1 == keys.size())) return {};
        auto group = groups.substr(0, slash);
        while (!group.empty()) {
            if (group.size() < 2) return {};
            int vk = 0;
            const auto end = group.data() + 2;
            const auto parsed = std::from_chars(group.data(), end, vk, 16);
            if (parsed.ec != std::errc{} || parsed.ptr != end || vk == 0) return {};
            keys[direction].push_back(vk);
            group.remove_prefix(2);
        }
        if (slash != groups.npos) groups.remove_prefix(slash + 1);
    }
    return keys;
}

bool held(int vk) { return (GetAsyncKeyState(vk) & 0x8000) != 0; }

bool anyHeld(const std::vector<int>& keys) {
    for (auto vk : keys) if (held(vk)) return true;
    return false;
}

bool setFishingAxis(uint32_t action, float value) {
    uint32_t bits;
    std::memcpy(&bits, &value, sizeof(bits));
    const auto result = invoke(setControl, {0, action, bits});
    return result && (result[0] & 0xFF) != 0;
}

void fish(const StickKeys& keys, std::array<int, 2>& reported) {
    // GET_CONTROL_NORMAL's Y grows downwards. Each override lasts one game
    // frame. A stick with no held directions stays available to mouse drag.
    constexpr uint32_t axes[][2] = {{0x69B10623, 0x09BF4645}, {0x4FD4E558, 0x95F2F193}};
    for (size_t stick = 0; stick < 2; ++stick) {
        const auto base = stick * 4;
        const bool up = anyHeld(keys[base]), down = anyHeld(keys[base + 1]);
        const bool left = anyHeld(keys[base + 2]), right = anyHeld(keys[base + 3]);
        if (!(up || down || left || right)) continue;
        const int x = int(right) - int(left), y = int(down) - int(up);
        const float scale = x && y ? 0.70710678f : 1.0f;
        const bool acceptedX = setFishingAxis(axes[stick][0], x * scale);
        const bool acceptedY = setFishingAxis(axes[stick][1], y * scale);
        const int acceptance = int(acceptedX) + 2 * int(acceptedY);
        if (reported[stick] != acceptance) {
            std::fprintf(stderr, "Club work input: fishing %s stick, game accepted X=%d Y=%d\n",
                stick ? "right" : "left", acceptedX, acceptedY);
            reported[stick] = acceptance;
        }
    }
}

// F5 in the unmodified engine is a toggle. Read this process's own session
// log, including manual F5 events and the initial MnK activation. Never
// derive the new state just from successfully sending a window message.
struct EngineMode {
    std::ifstream log;
    std::string pending;
    bool ready = false;
    bool work = false;
    HWND inputWindow = nullptr;

    void line(std::string& text) {
        // The same tracing subscriber can emit ANSI styles under a terminal.
        for (auto pos = text.find("\x1b["); pos != text.npos; pos = text.find("\x1b[", pos)) {
            const auto end = text.find('m', pos + 2);
            if (end == text.npos) break;
            text.erase(pos, end - pos + 1);
        }
        const std::string_view s(text);
        const bool vodka = s.find("larp_hle::modules::gameinput::mnk:") != s.npos;
        const bool larp = s.find("larp_hle::modules::gameinput::mouse:") != s.npos;
        if (!vodka && !larp) return;
        const auto hwnd = s.find("hwnd=0x");
        if (s.find("Raw Input registered") != s.npos && hwnd != s.npos) {
            uintptr_t value = 0;
            if (std::from_chars(s.data() + hwnd + 7, s.data() + s.size(), value, 16).ec == std::errc{})
                inputWindow = reinterpret_cast<HWND>(value);
        }
        if ((vodka && s.find("mouse and keyboard: on, as bindings.ini binds them") != s.npos) ||
            (larp && s.find("mouse & keyboard config ready") != s.npos)) {
            ready = true;
        } else if (s.find("force on-foot mode toggled (F5)") != s.npos) {
            if (s.find("active=true") != s.npos) work = true;
            if (s.find("active=false") != s.npos) work = false;
        }
    }

    bool catchUp() {
        char buffer[16384];
        // Bound I/O per frame even if the engine is writing verbose shader logs.
        for (int block = 0; block < 8; ++block) {
            log.clear();
            log.read(buffer, sizeof(buffer));
            const auto n = log.gcount();
            // Ignore unrelated oversized shader lines rather than buffering them.
            for (std::streamsize i = 0; i < n; ++i) {
                if (buffer[i] == '\n') {
                    line(pending);
                    pending.clear();
                } else if (pending.size() < 4096) {
                    pending.push_back(buffer[i]);
                }
            }
            if (n < sizeof(buffer)) return log.eof();
        }
        return false;
    }
};

HWND foregroundGame(HWND registered) {
    HWND window = GetForegroundWindow();
    DWORD pid = 0;
    GetWindowThreadProcessId(window, &pid);
    if (pid != GetCurrentProcessId() || !IsWindowVisible(window) || IsIconic(window)) return nullptr;
    if (window == registered) return window;
    if (registered && IsChild(window, registered)) {
        GetWindowThreadProcessId(registered, &pid);
        if (pid == GetCurrentProcessId()) return registered;
    }
    // VODKA marks the actual title window; its fallback rendering window uses
    // the "larp" class. Other top-level windows can belong to game extensions.
    if (GetPropW(window, L"larp.wndproc")) return window;
    wchar_t name[64];
    if (GetClassNameW(window, name, _countof(name)) && !wcscmp(name, L"larp")) return window;
    RAWINPUTDEVICE devices[32];
    UINT count = _countof(devices);
    const UINT found = GetRegisteredRawInputDevices(devices, &count, sizeof(RAWINPUTDEVICE));
    if (found <= _countof(devices)) {
        for (UINT i = 0; i < found; ++i)
            if (devices[i].usUsagePage == 1 && devices[i].usUsage == 2 && devices[i].hwndTarget == window)
                return window;
    }
    return nullptr;
}

void requestStickMode(HWND window, bool keyboardFallback) {
    if (keyboardFallback) {
        // A focused title can receive keyboard hotkeys through its normal input
        // queue when a synchronous message was ignored. Never emit a chord.
        if (GetForegroundWindow() != window) return;
        INPUT keys[2]{};
        keys[0].type = keys[1].type = INPUT_KEYBOARD;
        keys[0].ki.wVk = keys[1].ki.wVk = VK_F5;
        keys[0].ki.wScan = keys[1].ki.wScan = static_cast<WORD>(MapVirtualKeyW(VK_F5, MAPVK_VK_TO_VSC));
        keys[1].ki.dwFlags = KEYEVENTF_KEYUP;
        if (SendInput(2, keys, sizeof(INPUT)) == 1) SendInput(1, &keys[1], sizeof(INPUT));
        return;
    }
    DWORD_PTR ignored = 0;
    constexpr UINT flags = SMTO_ABORTIFHUNG | SMTO_ERRORONEXIT | SMTO_BLOCK;
    const LPARAM down = 1 | (static_cast<LPARAM>(MapVirtualKeyW(VK_F5, MAPVK_VK_TO_VSC)) << 16);
    if (SendMessageTimeoutW(window, WM_KEYDOWN, VK_F5, down, flags, 40, &ignored))
        SendMessageTimeoutW(window, WM_KEYUP, VK_F5, down | 0xC0000000u, flags, 40, &ignored);
}

struct WorkSession {
    HWND owner = nullptr;
    const wchar_t* lease = workkeys::leaseProperty;
    PROCESS_INFORMATION helper{};
    ULONGLONG nextStart = 0;
    bool failed = false;

    bool update(HWND window, bool pilot) {
        if (window && !workkeys::captured(window)) window = nullptr;
        const auto desired = pilot ? workkeys::pilotProperty : workkeys::leaseProperty;
        if (owner != window || lease != desired) {
            if (owner) RemovePropW(owner, lease);
            owner = window;
            lease = desired;
            nextStart = 0;
        }
        if (!window) return false;
        const auto now = GetTickCount64();
        if (!SetPropW(window, lease, reinterpret_cast<HANDLE>(now + 1))) return false;
        if (helper.hProcess && WaitForSingleObject(helper.hProcess, 0) == WAIT_OBJECT_0) {
            CloseHandle(helper.hProcess);
            helper = {};
        }
        if (!helper.hProcess && now >= nextStart) {
            nextStart = now + 1000;
            wchar_t path[32768], handle[32];
            const auto n = GetEnvironmentVariableW(L"GTA6CLUB_WORK_HELPER", path, _countof(path));
            if (!n || n >= _countof(path)) return false;
            swprintf_s(handle, L"%llx", static_cast<unsigned long long>(reinterpret_cast<uintptr_t>(window)));
            std::wstring command = L"\"" + std::wstring(path) + L"\" " + handle;
            if (pilot) command += L" pilot";
            STARTUPINFOW startup{};
            startup.cb = sizeof(startup);
            if (!CreateProcessW(path, command.data(), nullptr, nullptr, FALSE, CREATE_NO_WINDOW,
                                nullptr, nullptr, &startup, &helper)) {
                if (!failed) std::fprintf(stderr, "Club work input: could not start work keys (Windows %lu)\n", GetLastError());
                failed = true;
                return false;
            }
            CloseHandle(helper.hThread);
            helper.hThread = nullptr;
            failed = false;
        }
        return helper.hProcess && reinterpret_cast<ULONG_PTR>(GetPropW(window, workkeys::readyProperty)) == helper.dwProcessId;
    }

    ~WorkSession() {
        if (owner) RemovePropW(owner, lease);
        if (helper.hProcess) CloseHandle(helper.hProcess);
    }
};

std::string trim(const std::string& str) {
    const auto first = str.find_first_not_of(" \t\r\n");
    return first == str.npos ? "" : str.substr(first, str.find_last_not_of(" \t\r\n") - first + 1);
}

void showWorkKeys() {
    wchar_t hint[1024];
    const auto hintLength = GetEnvironmentVariableW(L"GTA6CLUB_WORK_KEYS", hint, _countof(hint));
    const bool provided = hintLength && hintLength < _countof(hint);
    if (provided) {
        if (!wcscmp(hint, L"off")) return;
        char utf8[4096];
        if (WideCharToMultiByte(CP_UTF8, 0, hint, -1, utf8, sizeof(utf8), nullptr, nullptr)) showNotification(utf8);
    }
    wchar_t path[32768];
    const auto n = GetEnvironmentVariableW(L"LARP_MNK_BINDINGS", path, _countof(path));
    if (!n || n >= _countof(path)) return;
    std::ifstream ini(path, std::ios::binary);
    if (!ini.is_open()) return;
    const char* const names[] = {"RT", "LT", "RB", "LookUp", "LookDown", "LookLeft", "LookRight", "MoveUp", "MoveDown"};
    std::array<std::string, _countof(names)> keys;
    std::string line, prompts;
    while (std::getline(ini, line)) {
        if (line.compare(0, 3, "\xEF\xBB\xBF") == 0) line.erase(0, 3);
        line = line.substr(0, line.find('#'));
        const auto eq = line.find('=');
        if (eq == line.npos) continue;
        const auto name = trim(line.substr(0, eq));
        const auto value = trim(line.substr(eq + 1));
        if (!_stricmp(name.c_str(), "Prompts")) prompts = value;
        const auto key = trim(value.substr(0, value.find(',')));
        if (key.empty() || !_stricmp(key.c_str(), "none") || !_stricmp(key.c_str(), "off") ||
            !_stricmp(key.c_str(), "unbound")) continue;
        for (size_t i = 0; i < keys.size(); ++i) {
            if (keys[i].empty() && !_stricmp(name.c_str(), names[i])) keys[i] = key;
        }
    }
    if (!_stricmp(prompts.c_str(), "xbox") || !_stricmp(prompts.c_str(), "playstation") ||
        !_stricmp(prompts.c_str(), "ps") || !_stricmp(prompts.c_str(), "dualsense")) return;
    for (auto& key : keys) if (key.empty()) key = "未绑定";
    const auto arm = "油门 / 刹车 " + keys[7] + " / " + keys[8] + "   支臂 " + keys[0] + " / " + keys[1] + "   绳索 " + keys[2];
    const auto stick = "右摇杆  ↑ " + keys[3] + "  ↓ " + keys[4] + "  ← " + keys[5] + "  → " + keys[6];
    if (!provided) showNotification(arm.c_str());
    showNotification(stick.c_str());
}

void run() {
    // Without a Club launch there is no session to control, even if the user
    // starts the engine directly from the same player directory.
    wchar_t path[32768];
    const auto count = GetEnvironmentVariableW(L"GTA6CLUB_INPUT_LOG", path, _countof(path));
    if (!count || count >= _countof(path)) return;
    if (getGameVersion() != 1794606036 || !nativeExists(playerPed) ||
        !nativeExists(currentVehicle) || !nativeExists(vehicleDriver) || !nativeExists(entityModel)) {
        std::fputs("Club work input: unsupported game build or vehicle API\n", stderr);
        return;
    }
    wchar_t mode[8];
    const bool rr = GetEnvironmentVariableW(L"GTA6CLUB_RR_INPUT", mode, _countof(mode)) == 1 && mode[0] == L'1';
    const bool flight = !rr && GetEnvironmentVariableW(L"GTA6CLUB_FLIGHT_BINDINGS", nullptr, 0) > 1;
    static MapFeed map;
    if (GetEnvironmentVariableW(L"GTA6CLUB_MAP", mode, _countof(mode)) == 1 && mode[0] == L'1' &&
        nativeExists(entityCoords)) map.open();
    const StickKeys keys = fishingKeys();
    const bool canFish = nativeExists(currentWeapon) && nativeExists(setControl);
    // A plugin reload discards the script fiber. Module ownership also closes
    // the log on unload, and a new instance can replay the current session.
    static EngineMode engine;
    if (rr) {
        SetEnvironmentVariableW(L"GTA6CLUB_WORK_VEHICLE_ACTIVE", nullptr);
    } else {
        engine.log.open(path, std::ios::binary);
        if (!engine.log.is_open()) {
            std::fputs("Club work input: session log is unavailable\n", stderr);
            return;
        }
    }
    std::fprintf(stderr, "Club work input: vehicle detection ready; fishing API=%s\n", canFish ? "ready" : "unavailable");
    ULONGLONG nextAttempt = 0;
    unsigned attempts = 0;
    Scene previous;
    std::array<int, 2> reportedAxes{-1, -1};
    static WorkSession workKeys;
    bool showedKeys = false, acknowledged = false, pilotReady = false;
    for (;;) {
        scriptWait(0);
        const bool caughtUp = rr || engine.catchUp();
        const Entity ped = entity(playerPed);
        map.update([&ped] {
            Vector3 position{};
            if (ped.valid()) {
                const auto result = invoke(entityCoords, {ped.a, ped.b, 1});
                if (result) std::memcpy(&position, result, sizeof(position));
            }
            return position;
        });
        if (!rr && !engine.ready) continue;
        const auto scene = currentScene(canFish, ped);
        const bool desired = scene.useStickAtWheel();
        if (scene.model != previous.model || scene.driver != previous.driver || scene.fishing != previous.fishing) {
            std::fprintf(stderr, "Club work input: model=%016llX driver=%d equipment=%d fishing=%d\n",
                static_cast<unsigned long long>(scene.model), scene.driver, scene.work(), scene.fishing);
        }
        if (desired != previous.useStickAtWheel()) {
            attempts = 0;
            nextAttempt = 0;
            if (rr) SetEnvironmentVariableW(L"GTA6CLUB_WORK_VEHICLE_ACTIVE", desired ? L"1" : nullptr);
        }
        previous = scene;
        if (!scene.work()) showedKeys = false;
        if (!scene.fishing) reportedAxes = {-1, -1};
        if (acknowledged != engine.work) {
            acknowledged = engine.work;
            std::fprintf(stderr, "Club work input: engine acknowledged stick mode=%d\n", acknowledged);
        }
        const HWND window = foregroundGame(engine.inputWindow);
        const bool pilot = flight && scene.pilot() && !engine.work;
        const bool equipment = scene.work() && (rr || engine.work);
        const bool swapped = workKeys.update(equipment || pilot ? window : nullptr, pilot);
        if (pilotReady != (swapped && pilot)) {
            pilotReady = swapped && pilot;
            std::fprintf(stderr, "Club work input: helicopter pilot keys active=%d\n", pilotReady);
        }
        if (!window) continue;
        if (scene.fishing) fish(keys, reportedAxes);
        if (swapped && equipment && !showedKeys) {
            std::fputs("Club work input: work keys active (move=pedals, triggers=arm)\n", stderr);
            showWorkKeys();
            showedKeys = true;
        }
        if (rr || !caughtUp) continue;
        if (desired == engine.work) {
            attempts = 0;
            nextAttempt = 0;
            continue;
        }
        const auto now = GetTickCount64();
        if (now < nextAttempt || held(VK_F5) || held(VK_CONTROL) || held(VK_MENU) || held(VK_SHIFT) ||
            held(VK_LWIN) || held(VK_RWIN) || foregroundGame(engine.inputWindow) != window) continue;
        if (attempts < 2)
            std::fprintf(stderr, "Club work input: request stick mode=%d (%s)\n", desired, attempts ? "keyboard retry" : "title window");
        requestStickMode(window, attempts == 1);
        ++attempts;
        nextAttempt = now + 900;
    }
}
} // namespace

BOOL WINAPI DllMain(HINSTANCE module, DWORD why, LPVOID) {
    if (why == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(module);
        scriptRegister(module, run);
    } else if (why == DLL_PROCESS_DETACH) {
        scriptUnregister(module);
    }
    return TRUE;
}
