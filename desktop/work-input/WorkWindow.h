#pragma once
#include <windows.h>

namespace workkeys {
inline bool captured(HWND window) {
    // The engine menu can share the game's HWND. Gameplay uses a hidden cursor
    // or a clip inside the client (LARP pins the centre, VODKA insets the edges).
    CURSORINFO cursor{};
    cursor.cbSize = sizeof(cursor);
    if (GetCursorInfo(&cursor) && !(cursor.flags & CURSOR_SHOWING)) return true;
    RECT clip{}, client{};
    if (!GetClipCursor(&clip) || !GetClientRect(window, &client)) return false;
    MapWindowPoints(window, nullptr, reinterpret_cast<POINT*>(&client), 2);
    return clip.left >= client.left && clip.top >= client.top && clip.right <= client.right &&
           clip.bottom <= client.bottom && (clip.right - clip.left < client.right - client.left ||
                                            clip.bottom - clip.top < client.bottom - client.top);
}
}
