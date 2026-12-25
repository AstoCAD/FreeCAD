#include <gtest/gtest.h>
#include <array>
#include <cmath>
#include <Base/Exception.h>
#include <Base/NumericFormatting.h>
#include <Base/Quantity.h>
#include "Base/UnitsApi.h"
#include <QLocale>
#include <src/LocaleTestHelpers.h>

using Base::ParserError;
using Base::Quantity;
using Base::Unit;
using Base::UnitsMismatchError;


TEST(BaseQuantity, TestValid)
{
    const Quantity q1 {1.0, Unit::Length};
    Quantity q2 {1.0, Unit::Area};
    q2.setInvalid();

    EXPECT_EQ(q1.isValid(), true);
    EXPECT_EQ(q2.isValid(), false);
}

TEST(BaseQuantity, TestParse)
{
    const Quantity q1 = Quantity::parse("1,234 kg");
    constexpr auto val {1.2340};
    EXPECT_EQ(q1, Quantity(val, Unit::Mass));
    EXPECT_THROW(auto rew [[maybe_unused]] = Quantity::parse("1,234,500.12 kg"), ParserError);
}

TEST(BaseQuantity, TestLocalizedUserInput)
{
    const Base::NumericLocaleContext enUs {"en_US", ".", ",", "+", "-", 3, 3, "0"};
    const Base::NumericLocaleContext enIn {"en_IN", ".", ",", "+", "-", 3, 2, "0"};

    EXPECT_EQ(Quantity::parseUserInput("12,345.67 mm", enUs), Quantity(12345.67, Unit::Length));
    EXPECT_THROW(Quantity::parseUserInput("12,34,567 mm", enUs), ParserError);
    EXPECT_EQ(Quantity::parseUserInput("12,34,567 mm", enIn), Quantity(1234567, Unit::Length));
}

TEST(BaseQuantity, TestLocalizedUserInputPreservesComments)
{
    const Base::NumericLocaleContext enUs {"en_US", ".", ",", "+", "-", 3, 3, "0"};

    EXPECT_EQ(
        Quantity::parseUserInput("1 mm [original input 12,34,567]", enUs),
        Quantity(1, Unit::Length)
    );
    EXPECT_EQ(Quantity::parseUserInput("1 mm [original input 12 345]", enUs), Quantity(1, Unit::Length));
    EXPECT_EQ(
        Quantity::parseUserInput("1 mm [original input 1.234,5]", enUs),
        Quantity(1, Unit::Length)
    );
    EXPECT_THROW(Quantity::parseUserInput("1 mm [original input 12,34", enUs), ParserError);
    EXPECT_EQ(Quantity::parseUserInput("1 mm", enUs), Quantity(1, Unit::Length));
}

TEST(BaseQuantity, TestNoDim)
{
    const Quantity q1 {};

    EXPECT_EQ(q1.pow(2), Quantity {0});
    EXPECT_EQ(q1.isDimensionless(), true);
}

TEST(BaseQuantity, TestPowEQ1)
{
    const Quantity q1 {2, Unit::Area};
    const auto expect = Quantity {2, Unit::Area};
    EXPECT_EQ(q1.pow(1), expect);
}

TEST(BaseQuantity, TestPowEQ0)
{
    const Quantity q1 {2, Unit::Area};
    EXPECT_EQ(q1.pow(0), Quantity {1});
}

TEST(BaseQuantity, TestPowGT1)
{
    constexpr auto v2 {2};
    constexpr auto v4 {4};
    const Quantity q1 {v2, Unit::Length};
    EXPECT_EQ(q1.pow(v2), Quantity(v4, Unit::Area));
}

TEST(BaseQuantity, TestPowLT1)
{
    constexpr auto v8 {8};
    constexpr auto v2 {2};
    constexpr auto v3 {3.0};
    const Quantity q1 {v8, Unit::Volume};
    EXPECT_EQ(q1.pow(1.0 / v3), Quantity(v2, Unit::Length));
}

TEST(BaseQuantity, TestPow3DIV2)
{
    constexpr auto v2 {2.0};
    constexpr auto v3 {3.0};
    constexpr auto v8 {8};
    const Quantity unit {v8, Unit::Volume};
    EXPECT_THROW(unit.pow(v3 / v2), UnitsMismatchError);
}

TEST(BaseQuantity, TestString)
{
    constexpr auto v2 {2};
    const Quantity q1 {v2, "kg*m/s^2"};
    EXPECT_EQ(q1.getUnit(), Unit::Force);

    const Quantity q2 {v2, "kg*m^2/s^2"};
    EXPECT_EQ(q2.getUnit(), Unit::Work);
}

TEST(BaseQuantityFormat, NumberOptionsAreBaseOwnedBitmask)
{
    Base::QuantityFormat fmt;
    EXPECT_EQ(
        fmt.option,
        Base::QuantityFormat::OmitGroupSeparator | Base::QuantityFormat::RejectGroupSeparator
    );

    fmt.option = Base::QuantityFormat::None;
    EXPECT_EQ(fmt.option, Base::QuantityFormat::None);
}

TEST(BaseQuantity, TestCopy)
{
    const Quantity q1 {1.0, Unit::Length};

    EXPECT_EQ(Quantity {q1}, q1);
}

TEST(BaseQuantity, TestEqual)
{
    const Quantity q1 {1.0, Unit::Force};
    const Quantity q2 {1.0, "kg*mm/s^2"};

    EXPECT_EQ(q1 == q1, true);
    EXPECT_EQ(q1 == q2, true);
}

TEST(BaseQuantity, TestNotEqual)
{
    constexpr auto v2 {2.0};
    const Quantity q1 {1.0, Unit::Force};
    const Quantity q2 {v2, "kg*m/s^2"};
    const Quantity q3 {1.0, Unit::Work};

    EXPECT_EQ(q1 != q2, true);
    EXPECT_EQ(q1 != q3, true);
}

TEST(BaseQuantity, TestLessOrGreater)
{
    constexpr auto v2 {2.0};
    Quantity q1 {1.0, Unit::Force};
    Quantity q2 {v2, "kg*m/s^2"};
    Quantity q3 {v2, Unit::Work};

    EXPECT_EQ(q1 < q2, true);
    EXPECT_EQ(q1 > q2, false);
    EXPECT_EQ(q1 <= q1, true);
    EXPECT_EQ(q1 >= q1, true);
    EXPECT_THROW(auto res [[maybe_unused]] = (q1 < q3), UnitsMismatchError);
    EXPECT_THROW(auto res [[maybe_unused]] = (q1 > q3), UnitsMismatchError);
    EXPECT_THROW(auto res [[maybe_unused]] = (q1 <= q3), UnitsMismatchError);
    EXPECT_THROW(auto res [[maybe_unused]] = (q1 >= q3), UnitsMismatchError);
}

TEST(BaseQuantity, TestAdd)
{
    Quantity q1 {1.0, Unit::Length};
    Quantity q2 {1.0, Unit::Area};
    EXPECT_THROW(q1 + q2, UnitsMismatchError);
    EXPECT_THROW(q1 += q2, UnitsMismatchError);
    EXPECT_EQ(q1 + q1, Quantity(2, Unit::Length));
    EXPECT_EQ(q1 += q1, Quantity(2, Unit::Length));
}

TEST(BaseQuantity, TestSub)
{
    Quantity q1 {1.0, Unit::Length};
    Quantity q2 {1.0, Unit::Area};
    EXPECT_THROW(q1 - q2, UnitsMismatchError);
    EXPECT_THROW(q1 -= q2, UnitsMismatchError);
    EXPECT_EQ(q1 - q1, Quantity(0, Unit::Length));
    EXPECT_EQ(q1 -= q1, Quantity(0, Unit::Length));
}

TEST(BaseQuantity, TestAddSubMismatchMessageNamesUnits)
{
    // https://github.com/FreeCAD/FreeCAD/issues/17850
    const Quantity length {1.0, Unit::Length};
    const Quantity area {1.0, Unit::Area};
    const Quantity number {1.0};
    auto messageOf = [](auto&& operation) -> std::string {
        try {
            operation();
        }
        catch (const UnitsMismatchError& e) {
            return e.what();
        }
        return {};
    };
    EXPECT_EQ(
        messageOf([&] { return length + number; }),
        "Quantity::operator +(): Unit mismatch in plus operation (left: mm, right: unitless)"
    );
    EXPECT_EQ(
        messageOf([&] { return length - area; }),
        "Quantity::operator -(): Unit mismatch in minus operation (left: mm, right: mm^2)"
    );
    EXPECT_EQ(
        messageOf([&] {
            Quantity q {number};
            return q += length;
        }),
        "Quantity::operator +=(): Unit mismatch in plus operation (left: unitless, right: mm)"
    );
    EXPECT_EQ(
        messageOf([&] {
            Quantity q {area};
            return q -= length;
        }),
        "Quantity::operator -=(): Unit mismatch in minus operation (left: mm^2, right: mm)"
    );
}

TEST(BaseQuantity, TestNeg)
{
    const Quantity q1 {1.0, Unit::Length};
    EXPECT_EQ(-q1, Quantity(-1.0, Unit::Length));
}

TEST(BaseQuantity, TestMult)
{
    const Quantity q1 {1.0, Unit::Length};
    const Quantity q2 {1.0, Unit::Area};
    EXPECT_EQ(q1 * q2, Quantity(1.0, Unit::Volume));
    EXPECT_EQ(q1 * 2.0, Quantity(2.0, Unit::Length));
}

TEST(BaseQuantity, TestDiv)
{
    const Quantity q1 {1.0, Unit::Length};
    const Quantity q2 {1.0, Unit::Area};
    EXPECT_EQ(q1 / q2, Quantity(1.0, Unit::InverseLength));
    EXPECT_EQ(q1 / 2.0, Quantity(0.5, Unit::Length));
}

TEST(BaseQuantity, TestPow)
{
    constexpr auto v2 {2.0};
    constexpr auto v4 {4};

    Quantity q1 {v2, Unit::Length};
    Quantity q2 {v2, Unit::Area};
    Quantity q3 {0.0};
    EXPECT_EQ(q1.pow(q3), Quantity {1});
    EXPECT_EQ(q1.pow(v2), Quantity(v4, Unit::Area));
    EXPECT_THROW(q1.pow(q2), UnitsMismatchError);
}

TEST(BaseQuantity, TestPowQuantityExponentOutOfRange)
{
    // the exponent used to be cast to signed char unchecked: 1 mm ** 256 gave One
    Quantity mm {1.0, Unit::Length};
    EXPECT_THROW(mm.pow(Quantity {200.0}), Base::OverflowError);
    EXPECT_THROW(mm.pow(Quantity {256.0}), Base::OverflowError);
    EXPECT_THROW(mm.pow(Quantity {1e300}), Base::OverflowError);
    EXPECT_THROW(mm.pow(Quantity {-200.0}), Base::UnderflowError);
    // in range exponents are unchanged
    EXPECT_EQ(mm.pow(Quantity {7.0}).getUnit(), Unit(7));
    EXPECT_EQ(mm.pow(Quantity {-8.0}).getUnit(), Unit(-8));
    // the unit takes the exact exponent, as with a double exponent (it was truncated)
    EXPECT_THROW(mm.pow(Quantity {2.5}), UnitsMismatchError);
    EXPECT_THROW(mm.pow(Quantity {-0.5}), UnitsMismatchError);
    EXPECT_EQ(Quantity(4.0, Unit::Area).pow(Quantity {0.5}), Quantity(2.0, Unit::Length));
    // dimensionless bases take any exponent
    EXPECT_EQ(Quantity {2.0}.pow(Quantity {1000.0}).getUnit(), Unit::One);
}

class BaseQuantityLoc: public ::testing::Test
{
protected:
    void SetUp() override
    {
        QLocale loc(QLocale::C);
        QLocale::setDefault(loc);
    }
    void TearDown() override
    {}
};

TEST_F(BaseQuantityLoc, psi_parse_spaced)
{
    const auto qParsed = Quantity::parse("1 psi");
    EXPECT_EQ(qParsed.getValue(), 6.8947572931683609);
}

TEST_F(BaseQuantityLoc, psi_parse_no_space)
{
    const auto qParsed = Quantity::parse("1psi");
    EXPECT_EQ(qParsed.getValue(), 6.8947572931683609);
}

TEST_F(BaseQuantityLoc, psi_parse_user_str)
{
    Base::UnitsApi::setSchema("Internal");
    auto qParsed = Quantity::parse("1 psi");
    auto format = qParsed.getFormat();
    format.setPrecision(2);
    qParsed.setFormat(format);
    EXPECT_EQ(qParsed.getUserString(), "6894.76 Pa");
}

TEST_F(BaseQuantityLoc, psi_parse_safe_user_str)
{
    Base::UnitsApi::setSchema("Internal");
    auto qParsed = Quantity::parse("1 psi");
    auto format = qParsed.getFormat();
    format.setPrecision(2);
    qParsed.setFormat(format);
    EXPECT_EQ(qParsed.getSafeUserString(), "6894.76 Pa");
}

TEST_F(BaseQuantityLoc, exact_user_str_keeps_the_value)
{
    // The settings of the user may have other decimals
    const int decimals = Base::UnitsApi::getDecimals();
    Base::UnitsApi::setDecimals(2);
    const std::array units {
        Base::Unit::Length,
        Base::Unit::Pressure,
        Base::Unit::Angle,
        Base::Unit::Temperature,
        Base::Unit::ThermalTransferCoefficient,
        Base::Unit::One,
    };
    for (const auto* language : {"C", "de_DE", "ar_EG"}) {
        const tests::ScopedLocaleEnvironment localeState {{.formattingLocale = language}};
        for (const auto* schema : {"Internal", "Imperial", "ImperialBuilding", "ImperialCivil"}) {
            Base::UnitsApi::setSchema(schema);
            for (const double value : {10.0, 0.0145, 10.12345, -1.0 / 3.0, 1.5e-7, 1234.5, 0.0}) {
                for (const auto& unit : units) {
                    const auto text = Quantity(value, unit).getExactUserString();
                    const auto parsed = Quantity::parse(text);
                    EXPECT_NEAR(parsed.getValue(), value, 1e-12 * std::abs(value)) << text;
                    EXPECT_EQ(parsed.getUnit(), value == 0.0 ? parsed.getUnit() : unit) << text;
                }
            }
        }
    }
    Base::UnitsApi::setSchema("Internal");
    {
        const tests::ScopedLocaleEnvironment localeState {{.formattingLocale = "de_DE"}};
        EXPECT_EQ(Quantity(10.0, Base::Unit::Length).getExactUserString(), "10,00 mm");
    }
    {
        // the reader of the properties does not know these digits
        const tests::ScopedLocaleEnvironment localeState {{.formattingLocale = "ar_EG"}};
        EXPECT_NE(Quantity(10.0, Base::Unit::Length).getUserString(), "10.00 mm");
        EXPECT_EQ(Quantity(10.0, Base::Unit::Length).getExactUserString(), "10 mm");
    }
    EXPECT_EQ(Quantity(10.0, Base::Unit::Length).getExactUserString(), "10.00 mm");
    Base::UnitsApi::setDecimals(decimals);
}

TEST_F(BaseQuantityLoc, psi_parse_unit_type)
{
    const auto qParsed = Quantity::parse("1 psi");
    EXPECT_EQ(qParsed.getUnit().getTypeString(), "Pressure");
}

TEST_F(BaseQuantityLoc, psi_to_Pa)
{
    const auto result = Quantity::parse("1 psi").getValueAs(Quantity::Pascal);
    const auto expect = 6894.7572931683608;

    EXPECT_EQ(result, expect);
}

TEST_F(BaseQuantityLoc, psi_to_KPa)
{
    const auto result = Quantity::parse("1 psi").getValueAs(Quantity::KiloPascal);
    const auto expect = 6.8947572931683609;

    EXPECT_EQ(result, expect);
}

TEST_F(BaseQuantityLoc, psi_to_MPa)
{
    const auto result = Quantity::parse("1 psi").getValueAs(Quantity::MegaPascal);
    const auto expect = 0.0068947572931683607;

    EXPECT_EQ(result, expect);
}

TEST_F(BaseQuantityLoc, voltage_unit)
{
    const auto qq = Quantity::parse("1e20 V");

    EXPECT_EQ(qq.getUnit(), Unit::ElectricPotential);
}

TEST_F(BaseQuantityLoc, voltage_val)
{
    const auto qq = Quantity::parse("1e20 V");

    EXPECT_EQ(qq.getValue(), 1e+26);
}

TEST_F(BaseQuantityLoc, voltage_val_smaller)
{
    const auto qq = Quantity::parse("1e3 V");

    EXPECT_EQ(qq.getValue(), 1e+9);
}
