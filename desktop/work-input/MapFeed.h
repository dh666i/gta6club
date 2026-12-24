#pragma once

#include <cmath>

// Local Club telemetry, not a persistent position history. The map sends a
// heartbeat only while visible. The SDK supplies one x/y pair per sample.
class MapFeed {
    struct Sample {
        volatile DWORD requested;
        volatile LONG sequence;
        float x, y;
        DWORD updated;
    };
    static_assert(sizeof(Sample) == 20, "See launcher/world_map.py");
    HANDLE channel = nullptr;
    Sample* sample = nullptr;
    ULONGLONG next = 0;
public:
    ~MapFeed() {
        if (sample) UnmapViewOfFile(sample);
        if (channel) CloseHandle(channel);
    }
    void open() {
        if (channel) return;
        wchar_t name[64];
        swprintf_s(name, L"Local\\GTA6Club.Map.v1.%lu", GetCurrentProcessId());
        channel = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0, sizeof(Sample), name);
        if (channel)
            sample = static_cast<Sample*>(MapViewOfFile(channel, FILE_MAP_WRITE, 0, 0, sizeof(Sample)));
    }
    template<class ReadCoords>
    void update(ReadCoords read) {
        if (!sample) return;
        const auto now = GetTickCount64();
        if (now < next) return;
        next = now + 250;
        const DWORD requested = sample->requested;
        if (!requested || static_cast<DWORD>(now) - requested > 2000) return;
        const Vector3 coords = read();
        const bool valid = std::abs(coords.x) < 16384 && std::abs(coords.y) < 16384 &&
                           (coords.x != 0 || coords.y != 0 || coords.z != 0);
        InterlockedIncrement(&sample->sequence);
        sample->x = coords.x;
        sample->y = coords.y;
        sample->updated = valid ? static_cast<DWORD>(now) : 0;
        InterlockedIncrement(&sample->sequence);
    }
};
