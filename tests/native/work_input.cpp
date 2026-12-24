// Run the shipping script on a Windows fiber with a simulated SDK and game
// window. This exercises its frame loop, real file tailing and acknowledgements.
#include <windows.h>
#include <types.h>
#include <array>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <string>
#include <string_view>
#include <vector>

namespace fixture {
void* driverFiber;
void* inputFiber;
const Entity player{0x1234567800000000ull, 0x225566778899aabbull};
const Entity truck{0x1234567800000015ull, 0xbbaa998877665544ull};
Entity ped = player, vehicle{}, driver = player;
uint64_t model = 0, native = 0, timeMs = 0;
uint32_t weapon = 0;
std::vector<uint64_t> args;
std::vector<std::string> hints;
std::vector<std::pair<uint32_t, float>> axes;
std::array<bool, 256> pressed{};
bool work = false, menu = false, focus = true, title = true, f5Held = false, fallback = false;
bool larp = false, ignoreMessage = false, partialKeyboard = false, fishingAvailable = true;
HANDLE lease = nullptr;
bool pilotLease = false;
HANDLE helperProcess = nullptr;
unsigned pilotStarts = 0;
BOOL grant(LPCWSTR key, HANDLE value) {
    pilotLease = !wcscmp(key,L"GTA6Club.PilotKeys.Frame");
    lease = value;
    return TRUE;
}
HANDLE releaseLease() {
    if (helperProcess) SetEvent(helperProcess);
    helperProcess = nullptr;
    pilotLease = false;
    return lease = nullptr;
}
int attempts = 0, releases = 0, keyboardRetries = 0;
std::wstring logPath;
void log(const std::string& s) { std::ofstream(logPath.c_str(), std::ios::app) << s; }
void toggle() {
    work = !work;
    const std::string target = larp ? "mouse: mouse: " : "mnk: mouse and keyboard: ";
    log("INFO larp_hle::modules::gameinput::" + target + "force on-foot mode toggled (F5) "
        "\x1b[3mactive\x1b[0m\x1b[2m=\x1b[0m" + std::string(work ? "true" : "false") + "\n");
}
HWND window() { return reinterpret_cast<HWND>(static_cast<UINT_PTR>(focus ? 1 : 2)); }
DWORD process(HWND, DWORD* pid) { *pid = GetCurrentProcessId() + (focus ? 0 : 1); return 1; }
HANDLE property(HWND h, LPCWSTR key) {
    if (!wcscmp(key, L"GTA6Club.WorkKeys.Ready") && lease) return reinterpret_cast<HANDLE>(99);
    return title && !fallback && wcscmp(key,L"larp.wndproc")==0 ? h : nullptr;
}
BOOL startHelper(LPCWSTR path, LPWSTR cmd, LPSECURITY_ATTRIBUTES, LPSECURITY_ATTRIBUTES, BOOL inherit,
                 DWORD flags, LPVOID, LPCWSTR, LPSTARTUPINFOW, LPPROCESS_INFORMATION info) {
    assert(!wcscmp(path,L"test-helper.exe") && !inherit && flags == CREATE_NO_WINDOW);
    assert(!wcscmp(cmd,pilotLease ? L"\"test-helper.exe\" 1 pilot" : L"\"test-helper.exe\" 1"));
    if (pilotLease) ++pilotStarts;
    info->dwProcessId = 99;
    info->hProcess = CreateEventW(nullptr, TRUE, FALSE, nullptr);
    helperProcess = info->hProcess;
    info->hThread = CreateEventW(nullptr, TRUE, FALSE, nullptr);
    return TRUE;
}
BOOL capture(PCURSORINFO info) { info->flags = menu ? CURSOR_SHOWING : 0; return TRUE; }
BOOL noClip(LPRECT) { return FALSE; }
int windowClass(HWND, LPWSTR out, int n) { return wcscpy_s(out,n,fallback ? L"larp" : L"OtherPanel") == 0; }
UINT rawDevices(PRAWINPUTDEVICE, PUINT, UINT) { return 0; }
SHORT keyState(int key) { return (key == VK_F5 ? f5Held : pressed.at(key)) ? static_cast<SHORT>(0x8000) : 0; }
LRESULT message(HWND h, UINT msg, WPARAM key, LPARAM bits, UINT, UINT, PDWORD_PTR) {
    assert(h == window() && focus && key == VK_F5);
    if (msg == WM_KEYDOWN) {
        assert((bits & (1 << 30)) == 0);
        ++attempts;
        if (!menu && !ignoreMessage) toggle();
    } else { assert(msg == WM_KEYUP); ++releases; }
    return 1;
}
UINT sendKeys(UINT count, LPINPUT events, int size) {
    assert(focus && size == sizeof(INPUT) && (count == 1 || count == 2));
    for (UINT i = 0; i < count; ++i)
        assert(events[i].type == INPUT_KEYBOARD && events[i].ki.wVk == VK_F5);
    if (count == 2) {
        assert(events[0].ki.dwFlags == 0 && events[1].ki.dwFlags == KEYEVENTF_KEYUP);
        ++attempts; ++keyboardRetries;
        if (!menu) toggle();
        if (partialKeyboard) return 1;
    } else assert(events[0].ki.dwFlags == KEYEVENTF_KEYUP);
    ++releases;
    return count;
}
}

#define VICE_IMPORT
#define GetForegroundWindow fixture::window
#define GetWindowThreadProcessId fixture::process
#define GetPropW fixture::property
#define SetPropW(h,k,v) fixture::grant(k,v)
#define RemovePropW(h,k) fixture::releaseLease()
#define GetClipCursor fixture::noClip
#define GetCursorInfo fixture::capture
#define CreateProcessW fixture::startHelper
#define GetClassNameW fixture::windowClass
#define GetRegisteredRawInputDevices fixture::rawDevices
#define IsChild(parent,child) FALSE
#define IsWindowVisible(h) TRUE
#define IsIconic(h) FALSE
#define GetTickCount64() fixture::timeMs
#define GetAsyncKeyState fixture::keyState
#define SendMessageTimeoutW fixture::message
#define SendInput fixture::sendKeys
#include "../../desktop/work-input/WorkInput.cpp"

extern "C" void scriptRegister(HMODULE, void (*)()) {}
extern "C" void scriptUnregister(HMODULE) {}
extern "C" void scriptWait(DWORD ms) { assert(ms == 0); SwitchToFiber(fixture::driverFiber); }
extern "C" uint32_t getGameVersion() { return 1794606036; }
extern "C" BOOL nativeExists(uint64_t id) {
    return id == playerPed || id == currentVehicle || id == vehicleDriver || id == entityModel ||
        (fixture::fishingAvailable && (id == currentWeapon || id == setControl));
}
extern "C" void nativeInit(uint64_t id) { fixture::native = id; fixture::args.clear(); }
extern "C" void nativePush64(uint64_t arg) { fixture::args.push_back(arg); }
extern "C" uint64_t* nativeCall() {
    using namespace fixture;
    static std::array<uint64_t, 2> result;
    result = {};
    if (native == playerPed) { assert(args.empty()); result = {ped.a, ped.b}; }
    else if (native == currentVehicle) {
        assert(ped.valid() && (args == std::vector<uint64_t>{ped.a, ped.b, 0}));
        result = {vehicle.a, vehicle.b};
    } else if (native == currentWeapon) {
        assert(fishingAvailable && args.size() == 5 && args[0] == ped.a && args[1] == ped.b && args[3] == 0 && args[4] == 0);
        *reinterpret_cast<uint64_t*>(args[2]) = weapon;
        result[0] = 1;
    } else if (native == setControl) {
        assert(fishingAvailable && weapon == rodHash && focus && args.size() == 3 && args[0] == 0 && args[2] <= UINT32_MAX);
        float value;
        std::memcpy(&value, &args[2], sizeof(value));
        axes.emplace_back(static_cast<uint32_t>(args[1]), value);
        result[0] = 1;
    }
    else {
        assert(vehicle.valid() && (args == std::vector<uint64_t>{vehicle.a, vehicle.b}));
        assert(native == vehicleDriver || native == entityModel);
        result = native == vehicleDriver ? std::array<uint64_t, 2>{driver.a, driver.b} : std::array<uint64_t, 2>{model, 0};
    }
    return result.data();
}
extern "C" void showNotification(const char* text) { fixture::hints.emplace_back(text); }

int wmain(int argc, wchar_t** argv) {
    using namespace fixture;
    assert(argc == 3 || argc == 4);
    {
        MapFeed feed;
        feed.open();
        wchar_t name[64];
        swprintf_s(name, L"Local\\GTA6Club.Map.v1.%lu", GetCurrentProcessId());
        auto channel = OpenFileMappingW(FILE_MAP_WRITE, FALSE, name);
        assert(channel);
        auto record = static_cast<DWORD*>(MapViewOfFile(channel, FILE_MAP_WRITE, 0, 0, 20));
        assert(record && record[1] == 0);
        timeMs = 500;
        record[0] = static_cast<DWORD>(GetTickCount64());
        feed.update([] { return Vector3{-375.25f, 42.5f, 3, 0}; });
        float xy[2];
        std::memcpy(xy, &record[2], sizeof(xy));
        assert(record[1] == 2 && record[4] && xy[0] == -375.25f && xy[1] == 42.5f);
        timeMs += 2200;
        feed.update([] { return Vector3{}; });
        assert(record[1] == 2);
        timeMs = 0;
        UnmapViewOfFile(record);
        CloseHandle(channel);
    }
    larp = argc == 4;
    const bool rr = larp && !wcscmp(argv[3], L"rr");
    fishingAvailable = argc != 4 || wcscmp(argv[3], L"no-fishing") != 0;
    SetEnvironmentVariableW(L"GTA6CLUB_RR_INPUT", rr ? L"1" : nullptr);
    logPath = argv[1];
    std::ofstream(logPath.c_str()) << (larp ? "INFO larp_hle::modules::gameinput::mouse: mouse & keyboard config ready\n" :
        "INFO larp_hle::modules::gameinput::mnk: mouse and keyboard: on, as bindings.ini binds them\n");
    std::ofstream(argv[2]) << "# Club\nMoveUp=T, W\nMoveDown=G\nRT=Mouse1\nLT=Mouse2\nRB=none\nRB=P, Mouse5\nLookUp=Num8\nLookDown=Num2\nLookLeft=Num4\nLookRight=Num6\n";
    SetEnvironmentVariableW(L"GTA6CLUB_INPUT_LOG", argv[1]);
    SetEnvironmentVariableW(L"LARP_MNK_BINDINGS", larp ? nullptr : argv[2]);
    SetEnvironmentVariableW(L"GTA6CLUB_WORK_HELPER", L"test-helper.exe");
    SetEnvironmentVariableW(L"GTA6CLUB_FLIGHT_BINDINGS", larp ? nullptr : L"57/53/A0A1/A2A3/0120/57530102/7C7D7E7F80");
    SetEnvironmentVariableW(L"GTA6CLUB_WORK_KEYS", larp ? L"油门 T　刹车 / 倒车 G　抬臂 鼠标左键　降臂 鼠标右键　绳索 P" : nullptr);
    // Left stick uses custom T/G/F/H with W as an alternate. Right is I/K/J/L.
    SetEnvironmentVariableW(L"GTA6CLUB_FISHING_KEYS", L"5457/47/46/48/49/4B/4A/4C");
    driverFiber = ConvertThreadToFiber(nullptr);
    inputFiber = CreateFiber(0, [](void*) { run(); std::abort(); }, nullptr);
    assert(driverFiber && inputFiber);
    SwitchToFiber(inputFiber);
    if (rr) {
        auto seated = [&](Entity who, uint64_t hash, bool expected) {
            vehicle = truck; driver = who; model = hash;
            SwitchToFiber(inputFiber);
            wchar_t value[8];
            assert((GetEnvironmentVariableW(L"GTA6CLUB_WORK_VEHICLE_ACTIVE", value, 8)==1) == expected);
            assert(attempts == 0);
        };
        seated(ped, 0x1234, false);
        for (auto id : {0xC5D7B9CD1CA9D5DEull, 0xF93024C990FA5BEEull, 0xE335F1738A073FEBull,
                        0x1E24E10BAA8F013Aull, 0xDB4399E43A1C19DEull}) {
            seated(ped, id, true);
            seated(Entity{}, id, false);
        }
        assert(hints.size()==5);
        weapon = rodHash; pressed['I'] = true;
        seated(ped, 0x1234, true);
        assert(axes.size() == 2 && axes[1].first == 0x95F2F193 && axes[1].second == -1.0f);
        weapon = 0; axes.clear();
        seated(ped, 0x1234, false);
        assert(axes.empty() && hints.size() == 5);
        DeleteFiber(inputFiber);
        assert(ConvertFiberToThread());
        std::puts("RR input: driver detection and direct layer selection passed");
        return 0;
    }
    auto tick = [&](bool expected, int messages, int elapsed = 1000) {
        const int before = attempts;
        timeMs += elapsed;
        SwitchToFiber(inputFiber);
        assert(work == expected && attempts == before + messages && attempts == releases);
    };
    tick(false, 0);                                    // on foot
    vehicle = truck; model = 0x1234; tick(false, 0);    // regular car
    assert(!lease);
    model = 0x964E35F77D2E6F77; driver = {}; tick(false, 0); assert(!lease);
    driver = player; tick(false, 0);
    assert(pilotLease == !larp && pilotStarts == unsigned(!larp));
    menu = true; tick(false, 0); assert(!lease);
    menu = false; tick(false, 0); assert(pilotLease == !larp);
    focus = false; tick(false, 0); assert(!lease);
    focus = true; model = 0x58FC7079F9A30ABA; tick(false, 0); assert(pilotLease == !larp);
    driver = {}; tick(false, 0); assert(!lease);
    driver = player; model = 0x6C0088BE0B1440A1; tick(false, 0); assert(!lease); // fixed-wing
    model = 0x7261F9EAA39B720E; tick(false, 0); assert(pilotLease == !larp);
    vehicle = {}; tick(false, 0); assert(!lease && hints.empty());
    vehicle = truck;
    model = 0xC5D7B9CD1CA9D5DE; driver = {ped.a, ped.b + 1}; tick(false, 0);
    driver = ped; tick(true, 1); tick(true, 0);          // digger driver
    assert(lease && hints.size() == (larp ? 1u : 2u));
    assert(hints[0].find(larp ? "抬臂 鼠标左键" : "支臂 Mouse1 / Mouse2") != std::string::npos);
    assert(hints[0].find("P") != std::string::npos && (larp || hints[1].find("Num6") != std::string::npos));
    toggle(); tick(true, 1);                           // a physical F5
    model = 0xF93024C990FA5BEE; tick(true, 0);          // crane to crane mode
    model = 0; menu = true; tick(true, 1); tick(true, 0, 10);
    focus = false; tick(true, 0); assert(!lease);        // no keys to another process
    menu = false; focus = true; tick(false, 1);         // normal after pause
    for (auto id : {0xF93024C990FA5BEEull, 0xE335F1738A073FEBull, 0x1E24E10BAA8F013Aull, 0xDB4399E43A1C19DEull}) {
        driver = ped; model = id; tick(true, 1);
        driver = {}; tick(false, 1); assert(!lease);     // change seat
    }
    driver = ped; model = 0x000000001CA9D5DE; tick(false, 0); // full 64-bit identifier
    model = 0xC5D7B9CD1CA9D5DE; title = false; tick(false, 0);
    fallback = true; log("incomplete shader line"); tick(true, 1); // partial log cannot stall scene changes
    tick(true, 0);
    toggle(); f5Held = true; tick(false, 0);
    f5Held = false; tick(true, 1);
    ped = {}; tick(false, 1);                          // load a different save
    tick(false, 0);

    // Use the game window reported by the active engine even with a different
    // class and no discoverable raw-input target. Retry only after a missing ack.
    fallback = false;
    log("INFO larp_hle::modules::gameinput::mouse: mouse: Raw Input registered for KB+M camera control hwnd=0x1\n");
    ped = player; ignoreMessage = true;
    tick(false, 1);
    const int beforeRetry = keyboardRetries;
    tick(false, 0, 10);
    pressed[VK_CONTROL] = true; tick(false, 0);
    pressed[VK_CONTROL] = false; focus = false; tick(false, 0);
    focus = true; partialKeyboard = true; tick(true, 1);
    assert(keyboardRetries == beforeRetry + 1);
    partialKeyboard = false; ignoreMessage = false;
    vehicle = {}; tick(false, 1);

    weapon = rodHash; pressed['W'] = true; pressed['I'] = true; pressed['L'] = true;
    auto sample = [&](bool expectedMode, int messages, std::vector<std::pair<uint32_t, float>> expectedAxes) {
        axes.clear(); tick(expectedMode, messages);
        assert(axes.size() == expectedAxes.size());
        for (size_t i = 0; i < axes.size(); ++i)
            assert(axes[i].first == expectedAxes[i].first && std::abs(axes[i].second - expectedAxes[i].second) < 0.0001f);
    };
    if (fishingAvailable) {
        sample(false, 0, {{0x69B10623,0.0f}, {0x09BF4645,-1.0f}, {0x4FD4E558,0.7071f}, {0x95F2F193,-0.7071f}});
        focus = false; sample(false, 0, {}); focus = true;
        pressed = {};
        for (const auto [key,x,y] : std::array<std::array<int,3>,4>{{{'I',0,-1},{'L',1,0},{'K',0,1},{'J',-1,0}}}) {
            pressed[key] = true;
            sample(false, 0, {{0x4FD4E558,float(x)}, {0x95F2F193,float(y)}});
            pressed[key] = false;
        }
        pressed['J'] = pressed['L'] = true;
        sample(false, 0, {{0x4FD4E558,0.0f}, {0x95F2F193,0.0f}});
        pressed = {}; sample(false, 0, {});             // hand the sticks back to the mouse
        vehicle = truck; driver = ped; model = 0x1234;
        sample(true, 1, {});                           // rod in a vehicle, drive again after stowing it
        weapon = 0; pressed['I'] = true; sample(false, 1, {});
    } else {
        sample(false, 0, {});                          // unrelated work mode still worked without fishing natives
    }
    DeleteFiber(inputFiber);
    assert(ConvertFiberToThread());
    std::puts("Club work input: scene, window, acknowledgement and custom hint tests passed");
}
