// SPDX-License-Identifier: LGPL-2.1-or-later

#include <algorithm>
#include <iterator>
#include <memory>
#include <string>

#include <gtest/gtest.h>

#include "Base/Exception.h"
#include "Base/Quantity.h"

#include "App/Application.h"
#include "App/Document.h"
#include "App/DocumentObject.h"
#include "App/Expression.h"
#include "App/ObjectIdentifier.h"
#include "App/PropertyExpressionEngine.h"
#include "App/PropertyLinks.h"
#include "App/PropertyStandard.h"

#include "src/App/InitApplication.h"

// clang-format off

class PropertyExpressionEngineTest: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }

    void SetUp() override
    {
        _doc_name = App::GetApplication().getUniqueDocumentName("test");
        _this_doc = App::GetApplication().newDocument(_doc_name.c_str(), "testUser");
        _this_obj = _this_doc -> addObject("Sketcher::SketchObject");
        _source_name = std::string("this_origin");
        _source_prop = _this_obj -> addDynamicProperty("App::PropertyString", _source_name.c_str()); // property with length as string
        _target_name = std::string("this_length");
        _target_prop = _this_obj -> addDynamicProperty("App::PropertyLength", _target_name.c_str()); // property with reference to source
    }

    void TearDown() override
    {
        App::GetApplication().closeDocument(_doc_name.c_str());
    }

    std::string doc_name() { return _doc_name; }
    App::Document* this_doc() { return _this_doc; }
    App::DocumentObject* this_obj() { return _this_obj; }
    std::string source_name() { return _source_name; }
    App::Property* source_prop() { return _source_prop; }
    std::string target_name() { return _target_name; }
    App::Property* target_prop() { return _target_prop; }

private:
    std::string _doc_name;
    App::Document* _this_doc {};
    App::DocumentObject* _this_obj {};
    std::string _source_name;
    App::Property* _source_prop {};
    std::string _target_name;
    App::Property* _target_prop {};
};

// https://github.com/FreeCAD/FreeCAD/issues/11965
TEST_F(PropertyExpressionEngineTest, executeCrossPropertyReference)
{
    auto source_text = std::string("1.5 m"); // provided in source
    auto target_text = std::string("1500 mm"); // expected in target

    auto source_path = App::ObjectIdentifier::parse(this_obj(), source_name());
    source_prop()->setPathValue(source_path, source_text);

    auto target_expr = "parsequant(" + source_name() + ")"; // Solution B: parsequant() function

    auto target_path = App::ObjectIdentifier::parse(this_obj(), target_name());
    std::shared_ptr<App::Expression> target_rule(App::Expression::parse(this_obj(), target_expr));
    this_obj()->setExpression(target_path, target_rule);

    this_obj() -> ExpressionEngine.execute();

    auto source_entry = source_prop() -> getPathValue(source_path);
    ASSERT_TRUE(source_entry.type() == typeid(std::string));
    auto source_value = App::any_cast<std::string>(source_entry);

    auto target_entry = target_prop() -> getPathValue(target_path);
    ASSERT_TRUE(target_entry.type() == typeid(Base::Quantity));
    auto target_quant = App::any_cast<Base::Quantity>(target_entry);
    auto target_value = target_quant.getValue();
    auto target_unit = target_quant.getUnit().getString();

    auto verify_quant = Base::Quantity::parse(target_text);

    EXPECT_EQ(target_quant, verify_quant) << ""
        "expecting equal: source_text='" + source_text + "' target_text='" + target_text + "'"
        "instead produced: target_value='" + std::to_string(target_value) + "' target_unit='" + target_unit + "'"
    ;
}

// clang-format on

class ExpressionDependencyLifetimeTest: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }

    void SetUp() override
    {
        documentName = App::GetApplication().getUniqueDocumentName("ExpressionDependencyLifetime");
        document = App::GetApplication().newDocument(documentName.c_str(), "testUser");
        source = document->addObject("App::FeaturePython", "Source");
        source->addDynamicProperty("App::PropertyFloat", "Value");
    }

    void TearDown() override
    {
        App::GetApplication().closeDocument(documentName.c_str());
    }

    App::DocumentObject* addDependent(const char* name)
    {
        auto* dependent = document->addObject("App::FeaturePython", name);
        dependent->addDynamicProperty("App::PropertyFloat", "Value");
        const auto path = App::ObjectIdentifier::parse(dependent, "Value");
        dependent->setExpression(
            path,
            std::shared_ptr<App::Expression>(App::Expression::parse(dependent, "Source.Value"))
        );
        return dependent;
    }

    std::string documentName;
    App::Document* document {};
    App::DocumentObject* source {};
};

// The out list holds one entry per link, as the in list holds one back link per link. The
// expression engine, itself a link property, was listed a second time.
TEST_F(ExpressionDependencyLifetimeTest, OutListListsExpressionLinksOnce)
{
    auto* dependent = addDependent("Dependent");
    auto countSource = [this](const std::vector<App::DocumentObject*>& list) {
        return std::ranges::count(list, source);
    };
    EXPECT_EQ(countSource(dependent->getOutList()), 1);
    EXPECT_EQ(source->getInList().size(), 1);

    auto* link = dynamic_cast<App::PropertyLink*>(
        dependent->addDynamicProperty("App::PropertyLink", "Base")
    );
    ASSERT_NE(link, nullptr);
    link->setValue(source);

    EXPECT_EQ(countSource(dependent->getOutList()), 2);
    EXPECT_EQ(source->getInList().size(), 2);
    EXPECT_EQ(countSource(dependent->getOutList(App::DocumentObject::OutListNoHidden)), 2);
    // only the link property is left without the expression engine
    EXPECT_EQ(countSource(dependent->getOutList(App::DocumentObject::OutListNoExpression)), 1);
    link->setValue(nullptr);
    EXPECT_TRUE(dependent->getOutList(App::DocumentObject::OutListNoExpression).empty());
}

// A property of the same object may be spelled with the local property dot ('.Width') or
// without it ('Width'), in the path of a binding as in an expression. Both spellings must give
// the same evaluation order and the same cycle detection.
class LocalPropertyReferenceTest: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }

    void SetUp() override
    {
        documentName = App::GetApplication().getUniqueDocumentName("LocalPropertyReference");
        document = App::GetApplication().newDocument(documentName.c_str(), "testUser");
        object = document->addObject("App::FeaturePython", "Object");
        width = dynamic_cast<App::PropertyFloat*>(
            object->addDynamicProperty("App::PropertyFloat", "Width")
        );
        height = dynamic_cast<App::PropertyFloat*>(
            object->addDynamicProperty("App::PropertyFloat", "Height")
        );
    }

    void TearDown() override
    {
        App::GetApplication().closeDocument(documentName.c_str());
    }

    void bind(const char* path, const char* expression)
    {
        object->setExpression(
            App::ObjectIdentifier::parse(object, path),
            std::shared_ptr<App::Expression>(App::Expression::parse(object, expression))
        );
    }

    std::string documentName;
    App::Document* document {};
    App::DocumentObject* object {};
    App::PropertyFloat* width {};
    App::PropertyFloat* height {};
};

TEST_F(LocalPropertyReferenceTest, ReferenceWithDotIsEvaluatedAfterTheBinding)
{
    ASSERT_NE(width, nullptr);
    ASSERT_NE(height, nullptr);
    bind("Width", "5 * 4");
    bind("Height", ".Width * 2");

    object->ExpressionEngine.execute();

    EXPECT_DOUBLE_EQ(width->getValue(), 20.0);
    EXPECT_DOUBLE_EQ(height->getValue(), 40.0);
}

TEST_F(LocalPropertyReferenceTest, BindingWithDotIsEvaluatedBeforeTheReference)
{
    ASSERT_NE(width, nullptr);
    ASSERT_NE(height, nullptr);
    bind(".Width", "5 * 4");
    bind(".Height", "Width * 2");

    object->ExpressionEngine.execute();

    EXPECT_DOUBLE_EQ(width->getValue(), 20.0);
    EXPECT_DOUBLE_EQ(height->getValue(), 40.0);
    // the bindings keep their spelling
    const auto expressions = object->ExpressionEngine.getExpressions();
    ASSERT_EQ(expressions.size(), 2);
    EXPECT_EQ(expressions.begin()->first.toString(), ".Height");
    EXPECT_EQ(std::next(expressions.begin())->first.toString(), ".Width");
}

TEST_F(LocalPropertyReferenceTest, CycleThroughTheOtherSpellingIsRejected)
{
    EXPECT_THROW(bind("Width", ".Width + 1"), Base::RuntimeError);
    bind("Width", "Height + 1");
    EXPECT_THROW(bind("Height", ".Width + 1"), Base::RuntimeError);
    EXPECT_THROW(bind(".Height", "Width + 1"), Base::RuntimeError);
    EXPECT_EQ(object->ExpressionEngine.numExpressions(), 1);
}

// A property name may be quoted ('<<Pos>>.Base.x'). It is still the path 'Pos.Base.x': one
// binding, written without the quotes, which would read back as a sub-object 'Pos'.
TEST_F(LocalPropertyReferenceTest, QuotedPropertyNameIsTheSamePath)
{
    auto* pos = object->addDynamicProperty("App::PropertyPlacement", "Pos");
    ASSERT_NE(pos, nullptr);
    const auto quoted = App::ObjectIdentifier::parse(object, "<<Pos>>.Base.x");
    const auto plain = App::ObjectIdentifier::parse(object, "Pos.Base.x");
    EXPECT_EQ(quoted.toString(), plain.toString());
    EXPECT_EQ(quoted.toPersistentString(), plain.toPersistentString());
    EXPECT_EQ(quoted, plain);

    bind("<<Pos>>.Base.x", "1 mm");
    bind("Pos.Base.x", "2 mm");
    const auto expressions = object->ExpressionEngine.getExpressions();
    ASSERT_EQ(expressions.size(), 1);
    const auto& path = expressions.begin()->first;
    EXPECT_EQ(path.toString(), ".Pos.Base.x");
    EXPECT_EQ(expressions.begin()->second->toString(), "2 mm");
    // the saved path reads back as the same property
    EXPECT_EQ(App::ObjectIdentifier::parse(object, path.toPersistentString()).getProperty(), pos);

    // the same in the text of an expression
    std::unique_ptr<App::Expression> expression(App::Expression::parse(object, "<<Pos>>.Base.x * 2"));
    EXPECT_EQ(expression->toString().find("<<"), std::string::npos) << expression->toString();
}
