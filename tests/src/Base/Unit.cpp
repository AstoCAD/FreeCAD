#include "Base/Unit.h"
#include <gtest/gtest.h>
#include <Base/Exception.h>
#include <cmath>
#include <limits>

// NOLINTBEGIN
using namespace Base;

TEST(Unit, string_simple_numerator_no_denominator)
{
    EXPECT_EQ(Unit::Length.getString(), "mm");
}

TEST(Unit, string_complex_numerator_no_denominator)
{
    EXPECT_EQ(Unit::Area.getString(), "mm^2");
}

TEST(Unit, string_complex_single_denominator)
{
    EXPECT_EQ(Unit::DissipationRate.getString(), "mm^2/s^3");
}

TEST(Unit, string_no_numerator)
{
    EXPECT_EQ(Unit::InverseArea.getString(), "1/mm^2");
}

TEST(Unit, string_complex_multi_denominator)
{
    EXPECT_EQ(Unit::MagneticFlux.getString(), "mm^2*kg/(s^2*A)");
}

TEST(Unit, type_string)
{
    EXPECT_EQ(Unit::MagneticFlux.getTypeString(), "MagneticFlux");
}

TEST(Unit, TestEqual)
{
    EXPECT_TRUE(Unit::Length == Unit::Length);
}

TEST(Unit, TestNotEqual)
{
    EXPECT_TRUE(Unit::Length != Unit::Area);
}

TEST(Unit, multiply_One_is_One)
{
    EXPECT_EQ(Unit::One * Unit::One, Unit::One);
}

TEST(Unit, TestMult)
{
    constexpr UnitExponents arr {1, 1, 0, 0, 0, 0, 0, 0};
    EXPECT_EQ(Unit::Mass * Unit::Length, Unit {arr});
}

TEST(Unit, div)
{
    EXPECT_EQ(Unit::Area / Unit::Length, Unit::Length);
}

TEST(Unit, div_by_One_does_nothing)
{
    EXPECT_EQ(Unit::Area / Unit::One, Unit::Area);
}

TEST(Unit, pow_0_is_One)
{
    EXPECT_EQ(Unit::Area.pow(0), Unit::One);
}

TEST(Unit, pow_1_leaves_unit_unchanged)
{
    EXPECT_EQ(Unit::Area.pow(1), Unit::Area);
}

TEST(Unit, pow_2_is_squared)
{
    EXPECT_EQ(Unit::Length.pow(2), Unit::Area);
}

TEST(Unit, pow_3_is_cubed)
{
    EXPECT_EQ(Unit::Length.pow(3), Unit::Volume);
}

TEST(Unit, pow_less_than_one)
{
    EXPECT_EQ(Unit::Volume.pow(1.0 / 3.0), Unit::Length);
}

TEST(Unit, one_still_one_after_pow)
{
    EXPECT_EQ(Unit::One.pow(2), Unit::One);
}

TEST(Unit, square_root)
{
    EXPECT_EQ(Unit::Area.root(2), Unit::Length);
}

TEST(Unit, cube_root)
{
    EXPECT_EQ(Unit::Volume.root(3), Unit::Length);
}

TEST(Unit, zero_root)
{
    EXPECT_THROW([[maybe_unused]] auto res = Unit::Area.root(0), UnitsMismatchError);
}

TEST(Unit, one_root)
{
    EXPECT_EQ(Unit::Area.root(1), Unit::Area);
}

TEST(Unit, TestPow3div2)
{
    EXPECT_THROW([[maybe_unused]] auto res = Unit::Volume.pow(3.0 / 2.0), UnitsMismatchError);
}

TEST(Unit, pow_out_of_range_throws)
{
    // the exponents used to be cast to int8_t unchecked: Length.pow(256) gave One
    EXPECT_THROW([[maybe_unused]] auto res = Unit::Length.pow(200), OverflowError);
    EXPECT_THROW([[maybe_unused]] auto res = Unit::Length.pow(256), OverflowError);
    EXPECT_THROW([[maybe_unused]] auto res = Unit::Length.pow(-200), UnderflowError);
    EXPECT_THROW([[maybe_unused]] auto res = Unit::Length.pow(8), OverflowError);
    EXPECT_THROW(
        [[maybe_unused]] auto res = Unit::Length.pow(std::numeric_limits<double>::infinity()),
        OverflowError
    );
    EXPECT_THROW(
        [[maybe_unused]] auto res = Unit::Length.pow(std::numeric_limits<double>::quiet_NaN()),
        UnitsMismatchError
    );
    EXPECT_EQ(Unit::Length.pow(7), Unit(7));
    EXPECT_EQ(Unit::Length.pow(-8), Unit(-8));
    // zero exponents stay zero for any power
    EXPECT_EQ(Unit::One.pow(std::numeric_limits<double>::infinity()), Unit::One);
    EXPECT_EQ(Unit::One.pow(std::numeric_limits<double>::quiet_NaN()), Unit::One);
    EXPECT_EQ(Unit::One.pow(1000), Unit::One);
}

TEST(Unit, pow_product_just_below_integer_keeps_exponent)
{
    // 2 * 0.49999999999999994 is 1 - 2^-53: it passes the exactness check and must be
    // stored as 1, not truncated to 0
    EXPECT_EQ(Unit::Area.pow(std::nextafter(0.5, 0.0)), Unit::Length);
    EXPECT_EQ(Unit::Length.pow(std::nextafter(1.0, 0.0)), Unit::Length);
    EXPECT_EQ(Unit::Length.pow(-std::nextafter(1.0, 0.0)), Unit::InverseLength);
}

TEST(Unit, overflow)
{
    constexpr UnitExponents arr {99, 0, 0, 0, 0, 0, 0, 0};
    EXPECT_THROW([[maybe_unused]] auto res = Unit {arr}, OverflowError);
}

TEST(Unit, underflow)
{
    constexpr UnitExponents arr {-99, 0, 0, 0, 0, 0, 0, 0};
    EXPECT_THROW([[maybe_unused]] auto res = Unit {arr}, UnderflowError);
}

TEST(Unit, representation_simple)
{
    const std::string expect {"Unit: mm (1,0,0,0,0,0,0,0) [Length]"};
    const auto actual = Unit::Length.representation();
    EXPECT_EQ(actual, expect);
}

TEST(Unit, representation_complex)
{
    const std::string expect {"Unit: mm^2*kg/(s^2*A) (2,1,-2,-1,0,0,0,0) [MagneticFlux]"};
    const auto actual = Unit::MagneticFlux.representation();
    EXPECT_EQ(actual, expect);
}

TEST(Unit, representation_no_name)
{
    constexpr Unit unit {{1, 1}};
    const std::string expect {"Unit: mm*kg (1,1,0,0,0,0,0,0)"};
    const auto actual = unit.representation();
    EXPECT_EQ(actual, expect);
}
// NOLINTEND
