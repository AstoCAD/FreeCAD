// SPDX-License-Identifier: LGPL-2.1-or-later

#pragma once

#include <map>
#include <vector>

#include <Base/Placement.h>
#include <TopLoc_Location.hxx>

namespace App
{
class DocumentObject;
}

namespace Surface
{

/** Locations that bring the shapes of referenced objects into one coordinate system.
 *
 * The placement of an object is relative to the group, such as a Part or Body, that contains it.
 * A feature referencing objects of other groups must therefore bring their shapes into the
 * coordinates of its own group, where the feature stores its result.
 *
 * Shapes from the same group get the same location, so that TopoDS_Shape::IsSame() still
 * recognizes a shape which is referenced twice.
 */
class GroupLocations
{
public:
    /// Use the coordinates of the group containing user, or global coordinates without user.
    explicit GroupLocations(const App::DocumentObject* user = nullptr);

    /// Location to apply in addition to the placement of object.
    const TopLoc_Location& of(const App::DocumentObject* object);

private:
    App::DocumentObject* targetGroup;
    std::map<App::DocumentObject*, TopLoc_Location> locations;
};

/** Placements of the groups containing the inputs, relative to the group containing user.
 *
 * Moving a group, or an object into another group, touches neither the feature nor its inputs. A
 * feature that keeps the placements of its last calculation finds out with haveGroupsMoved() that
 * the result does not fit any more.
 */
std::vector<Base::Placement> groupPlacements(
    const App::DocumentObject* user,
    const std::vector<App::DocumentObject*>& inputs
);

/// Compare with the placements of the last calculation, which are empty in older files.
bool haveGroupsMoved(
    const App::DocumentObject* user,
    const std::vector<App::DocumentObject*>& inputs,
    const std::vector<Base::Placement>& placements
);

}  // namespace Surface
