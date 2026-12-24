// SPDX-License-Identifier: LGPL-2.1-or-later

#include <App/DocumentObject.h>
#include <App/GeoFeatureGroupExtension.h>
#include <Base/Exception.h>
#include <Base/Placement.h>
#include <Mod/Part/App/Tools.h>

#include "GroupLocations.h"

using namespace Surface;

namespace
{
Base::Placement globalPlacement(const App::DocumentObject* group)
{
    if (!group) {
        return {};
    }
    return group->getExtensionByType<App::GeoFeatureGroupExtension>()->globalGroupPlacement();
}

/// Placement of group in the coordinates of targetGroup, null stands for global coordinates
Base::Placement relativePlacement(
    const App::DocumentObject* group,
    const App::DocumentObject* targetGroup
)
{
    if (group == targetGroup) {
        return {};
    }
    const auto placement = globalPlacement(group);
    return targetGroup ? globalPlacement(targetGroup).inverse() * placement : placement;
}
}  // namespace

GroupLocations::GroupLocations(const App::DocumentObject* user)
    : targetGroup(App::GeoFeatureGroupExtension::getGroupOfObject(user))
{}

const TopLoc_Location& GroupLocations::of(const App::DocumentObject* object)
{
    auto group = App::GeoFeatureGroupExtension::getGroupOfObject(object);
    auto found = locations.find(group);
    if (found == locations.end()) {
        TopLoc_Location location;
        if (group != targetGroup) {
            location = Part::Tools::fromPlacement(relativePlacement(group, targetGroup));
        }
        found = locations.emplace(group, location).first;
    }
    return found->second;
}

std::vector<Base::Placement> Surface::groupPlacements(
    const App::DocumentObject* user,
    const std::vector<App::DocumentObject*>& inputs
)
{
    const auto targetGroup = App::GeoFeatureGroupExtension::getGroupOfObject(user);
    std::vector<Base::Placement> result;
    for (const auto* input : inputs) {
        if (input) {
            result.push_back(relativePlacement(
                App::GeoFeatureGroupExtension::getGroupOfObject(input),
                targetGroup
            ));
        }
    }
    return result;
}

bool Surface::haveGroupsMoved(
    const App::DocumentObject* user,
    const std::vector<App::DocumentObject*>& inputs,
    const std::vector<Base::Placement>& placements
)
{
    try {
        const auto current = groupPlacements(user, inputs);
        // Another number of inputs touches the feature anyway.
        if (current.size() == placements.size()) {
            for (size_t i = 0; i < current.size(); ++i) {
                // The tolerance of a rotation applies to the square of its angle.
                if (!current[i].getPosition().IsEqual(placements[i].getPosition(), 1e-7)
                    || !current[i].getRotation().isSame(placements[i].getRotation(), 1e-14)) {
                    return true;
                }
            }
        }
    }
    catch (const Base::Exception&) {
        // The groups contain each other, or are being recomputed.
    }
    return false;
}
