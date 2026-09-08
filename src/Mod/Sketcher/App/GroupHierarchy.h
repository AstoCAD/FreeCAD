// SPDX-License-Identifier: LGPL-2.1-or-later

#pragma once

#include <map>
#include <set>
#include <vector>

#include "Constraint.h"

namespace Sketcher
{

/// Groups form a forest: a member has one parent, and a child group is represented by its handle.
/// Links that break this are left out: the first group that lists a member owns it. Files can hold
/// such groups, because merging or copying sketches used to leave stale members in them.
class GroupHierarchy
{
public:
    explicit GroupHierarchy(const std::vector<Constraint*>& constraints, bool activeOnly = true)
    {
        addGroups(constraints, true);
        if (!activeOnly) {
            // An inactive group must not take a member from an active one.
            addGroups(constraints, false);
        }
    }

    std::set<int> descendants(int handle) const
    {
        std::set<int> result;
        std::vector<int> pending {handle};
        while (!pending.empty()) {
            const int current = pending.back();
            pending.pop_back();
            if (auto it = children.find(current); it != children.end()) {
                for (int member : it->second) {
                    if (member != handle && result.insert(member).second) {
                        pending.push_back(member);
                    }
                }
            }
        }
        return result;
    }

    /// False when a link was left out or two groups have the same handle.
    bool valid = true;
    std::map<int, int> parents;
    std::map<int, std::vector<int>> children;

private:
    void addGroups(const std::vector<Constraint*>& constraints, bool active)
    {
        for (const auto* c : constraints) {
            if (c->isActive != active || (c->Type != Group && c->Type != Text)) {
                continue;
            }
            const int handle = c->getGeoId(0);
            if (handle < 0) {
                valid = false;
                continue;
            }
            const auto [group, inserted] = children.try_emplace(handle);
            if (!inserted) {
                valid = false;
            }
            for (int i = 1; c->hasElement(i); ++i) {
                const int member = c->getGeoId(i);
                // Older constraint records pad the first three slots with GeoUndef.
                if (member == GeoEnum::GeoUndef) {
                    continue;
                }
                if (member < 0 || isSameOrAncestor(member, handle)
                    || !parents.emplace(member, handle).second) {
                    valid = false;
                    continue;
                }
                group->second.push_back(member);
            }
        }
    }

    bool isSameOrAncestor(int geoId, int handle) const
    {
        while (handle != geoId) {
            const auto it = parents.find(handle);
            if (it == parents.end()) {
                return false;
            }
            handle = it->second;
        }
        return true;
    }
};

}  // namespace Sketcher
