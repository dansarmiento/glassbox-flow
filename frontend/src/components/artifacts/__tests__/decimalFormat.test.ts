import { describe, expect, it } from "vitest";
import {
  formatDecimalString,
  formatMetricPointValue,
  formatUsdDecimalString,
  isDecimalString,
  isUsdField,
  isZeroDecimalString,
  parseDecimalSign,
} from "../decimalFormat";

describe("decimalFormat (pure string monetary & numeric formatting)", () => {
  it("validates strict decimal_str strings without float coercion", () => {
    expect(isDecimalString("0")).toBe(true);
    expect(isDecimalString("0.00")).toBe(true);
    expect(isDecimalString("41250800.25")).toBe(true);
    expect(isDecimalString("-1234.50")).toBe(true);
    expect(isDecimalString("+42.5")).toBe(true);
    expect(isDecimalString("99999999999999999.99")).toBe(true);

    expect(isDecimalString("")).toBe(false);
    expect(isDecimalString("   ")).toBe(false);
    expect(isDecimalString("$41,250,800.25")).toBe(false);
    expect(isDecimalString("1,234.50")).toBe(false);
    expect(isDecimalString("1e5")).toBe(false);
    expect(isDecimalString("NaN")).toBe(false);
    expect(isDecimalString("Infinity")).toBe(false);
    expect(isDecimalString(".5")).toBe(false);
    expect(isDecimalString("5.")).toBe(false);
    expect(isDecimalString("0 leaks")).toBe(false);
  });

  it("determines exact decimal signs and zero checks", () => {
    expect(parseDecimalSign("0")).toBe(0);
    expect(parseDecimalSign("0.00")).toBe(0);
    expect(parseDecimalSign("-0.00")).toBe(0);
    expect(parseDecimalSign("+0.0000")).toBe(0);
    expect(parseDecimalSign("0.0001")).toBe(1);
    expect(parseDecimalSign("-0.0001")).toBe(-1);
    expect(parseDecimalSign("99999999999999999.99")).toBe(1);
    expect(parseDecimalSign("-99999999999999999.99")).toBe(-1);
    expect(parseDecimalSign("not-a-number")).toBe(0);

    expect(isZeroDecimalString("0.00")).toBe(true);
    expect(isZeroDecimalString("-0.00")).toBe(true);
    expect(isZeroDecimalString("0")).toBe(true);
    expect(isZeroDecimalString("0.01")).toBe(false);
    expect(isZeroDecimalString("abc")).toBe(false);
  });

  it("formats non-USD decimal_str values with exact precision and optional grouping", () => {
    expect(formatDecimalString("48.16")).toBe("48.16");
    expect(formatDecimalString("28.00")).toBe("28.00");
    expect(formatDecimalString("41250800.25")).toBe("41,250,800.25");
    expect(formatDecimalString("41250800.25", { grouping: false })).toBe(
      "41250800.25",
    );
    expect(formatDecimalString("0001234.500")).toBe("1,234.500");
    expect(formatDecimalString("-0.00")).toBe("0.00");
    expect(formatDecimalString("-1234.50")).toBe("-1,234.50");
    expect(formatDecimalString("123456789012345678.95")).toBe(
      "123,456,789,012,345,678.95",
    );
    expect(formatDecimalString("0 leaks")).toBe("0 leaks");
  });

  it("detects USD fields case-insensitively and formats exact USD strings beyond float64 limits", () => {
    expect(isUsdField("total_allowed_usd")).toBe(true);
    expect(isUsdField("parity_delta_usd")).toBe(true);
    expect(isUsdField("amount", "USD")).toBe(true);
    expect(isUsdField("Total Dollar Impact")).toBe(true);
    expect(isUsdField("payout", "currency")).toBe(true);
    expect(isUsdField("wall_clock", "seconds")).toBe(false);
    expect(isUsdField("patient_count", "rows")).toBe(false);

    expect(formatUsdDecimalString("41250800.25")).toBe("$41,250,800.25");
    expect(formatUsdDecimalString("0.00")).toBe("$0.00");
    expect(formatUsdDecimalString("-0.00")).toBe("$0.00");
    expect(formatUsdDecimalString("-1234.50")).toBe("-$1,234.50");
    expect(formatUsdDecimalString("99999999999999999.99")).toBe(
      "$99,999,999,999,999,999.99",
    );
    expect(formatUsdDecimalString("<10 (Suppressed)")).toBe("<10 (Suppressed)");
  });

  it("formats MetricPoint values for decimal_str, integer, and float without monetary coercion", () => {
    expect(
      formatMetricPointValue(
        {
          label: "Baseline Unoptimized Spark",
          value: "48.16",
          value_type: "decimal_str",
        },
        "seconds",
      ),
    ).toBe("48.16");

    expect(
      formatMetricPointValue(
        {
          label: "Aggregate Claims Exposure",
          value: "99999999999999999.99",
          value_type: "decimal_str",
        },
        "USD",
      ),
    ).toBe("$99,999,999,999,999,999.99");

    expect(
      formatMetricPointValue(
        {
          label: "Processed Rows",
          value: 1200000,
          value_type: "integer",
        },
        "rows",
      ),
    ).toBe("1,200,000");

    expect(
      formatMetricPointValue(
        {
          label: "Delta File Skip",
          value: 71.4,
          value_type: "float",
        },
        "%",
      ),
    ).toBe("71.4");

    expect(
      formatMetricPointValue(
        {
          label: "Invalid Float",
          value: Number.NaN,
          value_type: "float",
        },
        "ms",
      ),
    ).toBe("—");
  });
});
