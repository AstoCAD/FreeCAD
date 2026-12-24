// SPDX-License-Identifier: LGPL-2.1-or-later

#pragma once

#include <App/PropertyGeo.h>
#include <App/PropertyLinks.h>
#include <Mod/Part/App/PartFeature.h>
#include <Mod/Surface/SurfaceGlobal.h>

namespace Surface
{

class SurfaceExport IntersectionCurve: public Part::Feature
{
    PROPERTY_HEADER_WITH_OVERRIDE(Surface::IntersectionCurve);

public:
    IntersectionCurve();

    App::PropertyLinkSub Curve1;
    App::PropertyLinkSub Curve2;
    App::PropertyEnumeration Mode;
    App::PropertyVector Direction1;
    App::PropertyVector Direction2;
    App::PropertyPlacementList InputGroupPlacements;

    short mustExecute() const override;
    App::DocumentObjectExecReturn* execute() override;
    const char* getViewProviderName() const override
    {
        return "SurfaceGui::ViewProviderIntersectionCurve";
    }

protected:
    void handleChangedPropertyType(
        Base::XMLReader& reader,
        const char* typeName,
        App::Property* prop
    ) override;
};

}  // namespace Surface
