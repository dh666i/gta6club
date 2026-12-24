#pragma once
#include <array>
#include <bitset>
#include <charconv>
#include <string_view>
#include <vector>

namespace workkeys {
inline constexpr wchar_t leaseProperty[] = L"GTA6Club.WorkKeys.Frame";
inline constexpr wchar_t pilotProperty[] = L"GTA6Club.PilotKeys.Frame";
inline constexpr wchar_t readyProperty[] = L"GTA6Club.WorkKeys.Ready";

// The engine is in its confirmed stick mode. Translate physical inputs before
// it samples them, so the former output is replaced even when inputs overlap.
struct Bindings {
    using Keys = std::bitset<256>;
    // Work: pedals, arms. Pilot: pitch pair, lift pair, fire, suppressed
    // fallbacks, and the five independent keyboard outputs (VODKA only).
    std::array<std::vector<int>, 7> groups;
    Keys watched;
    bool pilot = false;

    bool parse(std::string_view text, bool flight = false) {
        pilot = flight;
        const size_t count = pilot ? 7 : 4;
        for (size_t i = 0; i < count; ++i) {
            const size_t end = text.find('/');
            if ((end == text.npos) != (i == count - 1)) return false;
            auto group = text.substr(0, end);
            while (!group.empty()) {
                if (group.size() < 2) return false;
                int vk = 0;
                auto parsed = std::from_chars(group.data(), group.data() + 2, vk, 16);
                if (parsed.ec != std::errc{} || parsed.ptr != group.data() + 2 || vk == 0 || vk == 255) return false;
                groups[i].push_back(vk);
                group.remove_prefix(2);
            }
            if (end != text.npos) text.remove_prefix(end + 1);
        }
        for (size_t i = 0; i < (pilot ? 6u : 4u); ++i)
            for (auto vk : groups[i]) watched.set(vk);
        if (pilot) {
            const auto& outputs = groups[6];
            // Native LARP already routes the flight controls. A player who
            // moves fire off Mouse1 only needs the unclaimed hard RT masked.
            if (outputs.empty()) {
                for (size_t i = 0; i < 5; ++i) if (!groups[i].empty()) return false;
                return groups[5].size() == 1 && groups[5][0] == 1;
            }
            if (outputs.size() != 5) return false;
            Keys used = watched;
            for (int vk : outputs) {
                if (vk < 0x7C || vk > 0x87 || used.test(vk)) return false;
                used.set(vk);
            }
        }
        return watched.any();
    }

    Keys translate(const Keys& physical) const {
        Keys output;
        const size_t actions = pilot ? groups[6].size() : 4;
        for (size_t i = 0; i < actions; ++i) {
            if (!pilot && groups[i ^ 2].empty()) continue;
            const int target = pilot ? groups[6][i] : groups[i ^ 2].front();
            for (int vk : groups[i]) {
                if (physical.test(vk)) { output.set(target); break; }
            }
        }
        return output;
    }
};
}
