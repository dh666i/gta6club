// Foreground-only keyboard/mouse remap for Club equipment drivers and pilots.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <cstdint>
#include <cwchar>
#include "WorkKeyMap.h"
#include "WorkWindow.h"

namespace {
using Keys = workkeys::Bindings::Keys;
workkeys::Bindings bindings;
HWND window;
const wchar_t* lease = workkeys::leaseProperty;
Keys physical, sent;
constexpr ULONG_PTR ownEvent = 0x434c5542574b4559ULL;

bool foreground() {
    return GetAncestor(window, GA_ROOT) == GetForegroundWindow() && !IsIconic(GetForegroundWindow());
}

bool playing() {
    const auto stamp = reinterpret_cast<ULONG_PTR>(GetPropW(window, lease));
    return stamp && GetTickCount64() - (stamp - 1) <= 750 && foreground() && workkeys::captured(window);
}

struct MouseButton {
    int vk;
    UINT down, up, mask, xbutton;
    DWORD downFlag, upFlag;
};
constexpr MouseButton mouse[] = {
    {VK_LBUTTON, WM_LBUTTONDOWN, WM_LBUTTONUP, MK_LBUTTON, 0, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP},
    {VK_RBUTTON, WM_RBUTTONDOWN, WM_RBUTTONUP, MK_RBUTTON, 0, MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP},
    {VK_MBUTTON, WM_MBUTTONDOWN, WM_MBUTTONUP, MK_MBUTTON, 0, MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP},
    {VK_XBUTTON1, WM_XBUTTONDOWN, WM_XBUTTONUP, MK_XBUTTON1, XBUTTON1, MOUSEEVENTF_XDOWN, MOUSEEVENTF_XUP},
    {VK_XBUTTON2, WM_XBUTTONDOWN, WM_XBUTTONUP, MK_XBUTTON2, XBUTTON2, MOUSEEVENTF_XDOWN, MOUSEEVENTF_XUP}
};

bool sendKey(int vk, bool down, bool toWindow) {
    INPUT input{};
    for (const auto& button : mouse) {
        if (button.vk != vk) continue;
        if (toWindow) {
            POINT point{};
            GetCursorPos(&point);
            ScreenToClient(window, &point);
            UINT flags = 0;
            for (const auto& other : mouse)
                if (other.vk == vk ? down : sent.test(other.vk)) flags |= other.mask;
            return PostMessageW(window, down ? button.down : button.up, MAKEWPARAM(flags, button.xbutton),
                                MAKELPARAM(point.x, point.y)) != FALSE;
        }
        input.type = INPUT_MOUSE;
        input.mi.dwFlags = down ? button.downFlag : button.upFlag;
        input.mi.mouseData = button.xbutton;
        input.mi.dwExtraInfo = ownEvent;
        return SendInput(1, &input, sizeof(input)) == 1;
    }
    const auto scan = MapVirtualKeyW(vk, MAPVK_VK_TO_VSC_EX);
    input.type = INPUT_KEYBOARD;
    input.ki.wVk = static_cast<WORD>(vk);
    input.ki.wScan = static_cast<WORD>(scan & 255);
    input.ki.dwFlags = (down ? 0 : KEYEVENTF_KEYUP) | ((scan >> 8) == 0xe0 ? KEYEVENTF_EXTENDEDKEY : 0);
    input.ki.dwExtraInfo = ownEvent;
    return SendInput(1, &input, sizeof(input)) == 1;
}

void sync(const Keys& desired) {
    const auto changed = sent ^ desired;
    for (int vk = 1; vk < 255; ++vk)
        if (changed.test(vk) && sendKey(vk, desired.test(vk), true)) sent.set(vk, desired.test(vk));
}

bool translate(int vk, bool down) {
    if (vk <= 0 || vk >= 255 || !bindings.watched.test(vk)) return false;
    if (!playing()) {
        if (!down) physical.reset(vk);
        return false;
    }
    physical.set(vk, down);
    sync(bindings.translate(physical));
    return true;
}

void restore() {
    sync({});
    // Never replay an aircraft weapon press when changing seats or opening UI.
    if (!bindings.pilot && !GetPropW(window, lease) && workkeys::captured(window))
        for (int vk = 1; vk < 255; ++vk)
            if (physical.test(vk) && foreground()) sendKey(vk, true, true);
    physical.reset();
}

LRESULT CALLBACK keyboard(int code, WPARAM message, LPARAM lparam) {
    if (code == HC_ACTION) {
        const auto& key = *reinterpret_cast<KBDLLHOOKSTRUCT*>(lparam);
        if (key.dwExtraInfo != ownEvent && translate(key.vkCode, message == WM_KEYDOWN || message == WM_SYSKEYDOWN)) return 1;
    }
    return CallNextHookEx(nullptr, code, message, lparam);
}

LRESULT CALLBACK pointer(int code, WPARAM message, LPARAM lparam) {
    if (code == HC_ACTION && message != WM_MOUSEMOVE) {
        const auto& event = *reinterpret_cast<MSLLHOOKSTRUCT*>(lparam);
        if (event.dwExtraInfo != ownEvent)
            for (const auto& b : mouse)
                if ((message == b.down || message == b.up) && (!b.xbutton || b.xbutton == HIWORD(event.mouseData)) &&
                    translate(b.vk, message == b.down)) return 1;
    }
    return CallNextHookEx(nullptr, code, message, lparam);
}
}

int WINAPI wWinMain(HINSTANCE module, HINSTANCE, PWSTR argument, int) {
    wchar_t* end = nullptr;
    window = reinterpret_cast<HWND>(wcstoull(argument, &end, 16));
    const bool pilot = end && !wcscmp(end, L" pilot");
    if (pilot) lease = workkeys::pilotProperty;
    DWORD pid = 0;
    if (!window || !end || (*end && !pilot) || !GetWindowThreadProcessId(window, &pid) || !playing()) return 1;
    char text[4096];
    const auto n = GetEnvironmentVariableA(pilot ? "GTA6CLUB_FLIGHT_BINDINGS" : "GTA6CLUB_WORK_BINDINGS", text, sizeof(text));
    if (!n || n >= sizeof(text) || !bindings.parse({text, n}, pilot)) return 2;
    HANDLE game = OpenProcess(SYNCHRONIZE, FALSE, pid);
    if (!game) return 3;
    HHOOK kb = SetWindowsHookExW(WH_KEYBOARD_LL, keyboard, module, 0);
    HHOOK mb = SetWindowsHookExW(WH_MOUSE_LL, pointer, module, 0);
    if (kb && mb && playing()) {
        // Adopt any keys held across the seat change. Remove their old logical
        // press before sending the new one. Mouse gameplay output is posted to
        // the title's own window, so accelerating can never click another app.
        for (int vk = 1; vk < 255; ++vk)
            if (bindings.watched.test(vk) && GetAsyncKeyState(vk) < 0) physical.set(vk);
        for (int vk = 1; vk < 255; ++vk)
            if (physical.test(vk)) sendKey(vk, false, false);
        sync(bindings.translate(physical));
        SetPropW(window, workkeys::readyProperty, reinterpret_cast<HANDLE>(static_cast<ULONG_PTR>(GetCurrentProcessId())));
        while (playing() && MsgWaitForMultipleObjects(1, &game, FALSE, 16, QS_ALLINPUT) != WAIT_OBJECT_0) {
            MSG msg;
            while (PeekMessageW(&msg, nullptr, 0, 0, PM_REMOVE)) {
                TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
            if (playing()) sync(bindings.translate(physical));
        }
        RemovePropW(window, workkeys::readyProperty);
        // Back in the same foreground title, a held physical key resumes its
        // normal meaning. Focus loss only releases generated outputs.
        restore();
    }
    if (mb) UnhookWindowsHookEx(mb);
    if (kb) UnhookWindowsHookEx(kb);
    CloseHandle(game);
    return 0;
}
