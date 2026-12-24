// Exercise the actual Windows remapper, including event suppression. The
// released test window and all generated input stay on a private desktop.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <array>
#include <cassert>
#include <cstdio>
#include <string>
#include <fstream>
#include "../../desktop/work-input/WorkKeyMap.h"

// Drive the shipping callbacks on the private desktop. Model the asynchronous
// key state there rather than sending synthetic keyboard input to the player.
namespace fixture {
HWND focused;
std::array<bool,256> async{};
bool clipped = true;
BOOL cursor(PCURSORINFO info) { info->flags = clipped ? 0 : CURSOR_SHOWING; return TRUE; }
UINT send(UINT count, LPINPUT events, int size) {
    assert(size == sizeof(INPUT) && count == 1 && events[0].type == INPUT_KEYBOARD);
    const auto& event = events[0].ki;
    assert(event.dwExtraInfo && (event.dwFlags & KEYEVENTF_SCANCODE) == 0);
    async.at(event.wVk) = (event.dwFlags & KEYEVENTF_KEYUP) == 0;
    return 1;
}
}
#define GetForegroundWindow() fixture::focused
#define GetCursorInfo fixture::cursor
#define SendInput fixture::send
#define CallNextHookEx(h,c,m,l) 0
#include "../../desktop/work-input/WorkKeys.cpp"
#undef GetForegroundWindow
#undef GetCursorInfo
#undef SendInput
#undef CallNextHookEx

namespace {
unsigned buttons = 0;
unsigned changes = 0;
LRESULT CALLBACK readButtons(HWND hwnd, UINT message, WPARAM wp, LPARAM lp) {
    switch (message) {
        case WM_LBUTTONDOWN: buttons |= 1; ++changes; break;
        case WM_LBUTTONUP: buttons &= ~1u; ++changes; break;
        case WM_RBUTTONDOWN: buttons |= 2; ++changes; break;
        case WM_RBUTTONUP: buttons &= ~2u; ++changes; break;
    }
    return DefWindowProcW(hwnd, message, wp, lp);
}

void checkMap() {
    workkeys::Bindings b;
    assert(b.parse("5754/53/0158/02"));
    for (int mask = 0; mask < 16; ++mask) {
        const std::array<int,4> inputs{'W','S',VK_LBUTTON,VK_RBUTTON};
        workkeys::Bindings::Keys held;
        for (size_t i = 0; i < inputs.size(); ++i) held.set(inputs[i], (mask & (1 << i)) != 0);
        auto mapped = b.translate(held);
        for (size_t i = 0; i < inputs.size(); ++i) assert(mapped.test(inputs[i ^ 2]) == held.test(inputs[i]));
    }
    workkeys::Bindings::Keys held;
    held.set('T'); held.set('X'); held.set('Q');
    assert(b.translate(held).test(VK_LBUTTON) && b.translate(held).test('W') && !b.watched.test('Q'));
}

void pump();
bool key(int vk, bool down, ULONG_PTR tag = 0);
bool click(int vk, bool down);

void checkFlight(const std::wstring& helper) {
    for (const auto invalid : {"57/53/A0/A2/01/01/7C7D7E7F", "57/53/A0/A2/01/01/7C7D7E7F7C",
                               "57/53/A0/A2/01/01/7C7D7E7F01", "57/53/A0/A2/01/01/"}) {
        assert(!workkeys::Bindings{}.parse(invalid, true));
    }
    workkeys::Bindings mute;
    assert(mute.parse("/////01/", true) && mute.watched.count() == 1 && mute.watched.test(1));
    assert(mute.translate(mute.watched).none());
    bindings = {};
    lease = workkeys::pilotProperty;
    assert(bindings.parse("57/53/A0A1/A2A3/0120/57530102A0A1A2A3/7C7D7E7F80", true));
    assert(SetPropW(window, lease, reinterpret_cast<HANDLE>(GetTickCount64()+1)));
    fixture::async = {};
    const std::array<int,5> inputs{'W','S',VK_LSHIFT,VK_RCONTROL,VK_LBUTTON};
    std::ofstream samples((helper + L".pilot.samples").c_str());
    assert(samples);
    int previous = 0;
    for (int i = 0; i <= 32; ++i) {
        const int mask = i == 32 ? 0 : (i ^ (i >> 1));
        for (size_t j = 0; j < inputs.size(); ++j) {
            if (!((previous ^ mask) & (1 << j))) continue;
            const bool down = (mask & (1 << j)) != 0;
            assert(j == 4 ? click(inputs[j], down) : key(inputs[j], down));
        }
        assert((sent & bindings.watched).none());
        samples << mask;
        for (size_t j = 0; j < inputs.size(); ++j) {
            assert(fixture::async[VK_F13 + j] == bool(mask & (1 << j)));
            if (fixture::async[VK_F13 + j]) samples << ' ' << (VK_F13 + j);
        }
        samples << '\n';
        previous = mask;
    }
    assert(key(VK_RSHIFT, true) && key(VK_LSHIFT, true) && key(VK_RSHIFT, false));
    assert(fixture::async[VK_F15] && !key('A',true) && !key('D',true));
    assert(click(VK_LBUTTON,true) && key(VK_SPACE,true) && click(VK_LBUTTON,false));
    assert(fixture::async[VK_F17] && key(VK_SPACE,false) && !fixture::async[VK_F17]);
    assert(click(VK_LBUTTON,true) && key('W',true));
    RemovePropW(window, lease);
    assert(!key('S',true) && !click(VK_LBUTTON,false));
    restore(); pump();
    assert(sent.none() && physical.none() && !fixture::async[VK_F13] && !fixture::async[VK_F15] && !fixture::async[VK_F17]);
    assert(SetPropW(window, lease, reinterpret_cast<HANDLE>(GetTickCount64()+1)));
    assert(key(VK_LCONTROL,true) && fixture::async[VK_F16]);
    fixture::focused = nullptr;
    assert(!key('W',true) && !click(VK_LBUTTON,true));
    restore();
    assert(!fixture::async[VK_F16]);
    fixture::focused = window;
    RemovePropW(window, lease);
    std::puts("Club flight: 32 combinations, modifier sides, alternates, seat exit and focus loss passed");
}

void pump() {
    MSG msg;
    while (PeekMessageW(&msg, nullptr, 0, 0, PM_REMOVE)) DispatchMessageW(&msg);
}

bool key(int vk, bool down, ULONG_PTR tag) {
    KBDLLHOOKSTRUCT event{};
    event.vkCode = vk;
    event.dwExtraInfo = tag;
    return keyboard(HC_ACTION, down ? WM_KEYDOWN : WM_KEYUP, reinterpret_cast<LPARAM>(&event)) == 1;
}

bool click(int vk, bool down) {
    MSLLHOOKSTRUCT event{};
    const auto& b = mouse[vk == VK_LBUTTON ? 0 : 1];
    return pointer(HC_ACTION, down ? b.down : b.up, reinterpret_cast<LPARAM>(&event)) == 1;
}
}

int wmain(int argc, wchar_t** argv) {
    assert(argc == 2);
    checkMap();
    // Leave the user's interactive desktop active. Windows permits real hook
    // and message testing here; global asynchronous keys require the input
    // desktop, so those are covered separately by the deterministic driver.
    const std::wstring name = L"ClubWorkKeysTest-" + std::to_wstring(GetCurrentProcessId());
    HDESK desk = CreateDesktopW(name.c_str(), nullptr, nullptr, 0, GENERIC_ALL, nullptr);
    assert(desk && SetThreadDesktop(desk));
    WNDCLASSW wc{};
    wc.lpfnWndProc = readButtons;
    wc.hInstance = GetModuleHandleW(nullptr);
    wc.lpszClassName = L"ClubWorkKeysTest";
    assert(RegisterClassW(&wc));
    window = CreateWindowW(wc.lpszClassName, L"Club input fixture", WS_POPUP, 0, 0, 160, 120,
                           nullptr, nullptr, wc.hInstance, nullptr);
    assert(window);
    ShowWindow(window, SW_SHOW);
    SetForegroundWindow(window);
    SetFocus(window);
    fixture::focused = window;
    assert(bindings.parse("5754/53/0158/02"));
    assert(SetPropW(window, workkeys::leaseProperty, reinterpret_cast<HANDLE>(GetTickCount64()+1)));
    std::ofstream samples((std::wstring(argv[1]) + L".samples").c_str());
    assert(samples);
    int previous = 0;
    for (int i = 0; i <= 16; ++i) {
        const int mask = i == 16 ? 0 : (i ^ (i >> 1));
        for (int j = 0; j < 4; ++j) {
            if (!((previous ^ mask) & (1 << j))) continue;
            const bool down = (mask & (1 << j)) != 0;
            assert(j < 2 ? key(j == 0 ? 'W' : 'S', down) : click(j == 2 ? VK_LBUTTON : VK_RBUTTON, down));
        }
        pump();
        assert(buttons == (unsigned(mask) & 3) && fixture::async['W'] == bool(mask & 4) && fixture::async['S'] == bool(mask & 8));
        samples << mask << ' ' << buttons << ' ' << fixture::async['W'] << ' ' << fixture::async['S'] << '\n';
        previous = mask;
    }
    assert(!key('Q',true) && !key('A',true) && !key('W',true,ownEvent));
    assert(key('T',true) && key('W',true)); pump();
    unsigned before = changes;
    assert(key('T',false)); pump(); assert(buttons == 1 && before == changes);
    assert(click(VK_LBUTTON,true) && fixture::async['W']);
    fixture::focused = nullptr;
    assert(!key('W',false));
    restore(); pump();
    assert(!fixture::async['W'] && buttons == 0);
    fixture::focused = window;
    assert(key('S',true) && click(VK_RBUTTON,true));
    RemovePropW(window, workkeys::leaseProperty);
    assert(!key('W',true) && !click(VK_LBUTTON,true));
    restore(); pump();
    assert(buttons == 2 && fixture::async['S']);
    checkFlight(argv[1]);
    // Start the production helper with an invalid window lease. It must exit
    // before touching any input source, even if launched outside Club.
    STARTUPINFOW startup{};
    startup.cb = sizeof(startup);
    std::wstring desktopName = L"WinSta0\\" + name;
    startup.lpDesktop = desktopName.data();
    PROCESS_INFORMATION child{};
    std::wstring command = L"\"" + std::wstring(argv[1]) + L"\" 0";
    assert(CreateProcessW(argv[1], command.data(), nullptr, nullptr, FALSE, CREATE_NO_WINDOW,
                          nullptr, nullptr, &startup, &child));
    assert(WaitForSingleObject(child.hProcess, 3000) == WAIT_OBJECT_0);
    DWORD result = 0;
    assert(GetExitCodeProcess(child.hProcess, &result) && result == 1);
    CloseHandle(child.hProcess);
    CloseHandle(child.hThread);
    DestroyWindow(window);
    std::puts("Work keys: Windows callbacks, 16 pedal/arm combinations, alternatives, focus loss, seat exit and helper startup passed");
}
