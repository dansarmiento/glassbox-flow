import type { MetricPoint } from "../../contracts/generated";

const DECIMAL_STRING_RE = /^[+-]?\d+(?:\.\d+)?$/;
const ZERO_UNSIGNED_RE = /^0+(?:\.0+)?$/;
const USD_KEYWORDS = ["_usd", "usd", "dollar", "currency"] as const;

export function isDecimalString(raw: string): boolean {
  return DECIMAL_STRING_RE.test(raw.trim());
}

export function parseDecimalSign(raw: string): -1 | 0 | 1 {
  const trimmed = raw.trim();
  if (!DECIMAL_STRING_RE.test(trimmed)) {
    return 0;
  }
  const isNegative = trimmed.startsWith("-");
  const unsigned =
    isNegative || trimmed.startsWith("+") ? trimmed.slice(1) : trimmed;
  if (ZERO_UNSIGNED_RE.test(unsigned)) {
    return 0;
  }
  return isNegative ? -1 : 1;
}

export function isZeroDecimalString(raw: string): boolean {
  return isDecimalString(raw) && parseDecimalSign(raw) === 0;
}

export function formatDecimalString(
  raw: string,
  opts?: { readonly grouping?: boolean },
): string {
  const trimmed = raw.trim();
  if (!DECIMAL_STRING_RE.test(trimmed)) {
    return raw;
  }

  const grouping = opts?.grouping ?? true;
  const sign = parseDecimalSign(trimmed);
  const unsigned =
    trimmed.startsWith("-") || trimmed.startsWith("+")
      ? trimmed.slice(1)
      : trimmed;

  const dotIdx = unsigned.indexOf(".");
  const rawInt = dotIdx === -1 ? unsigned : unsigned.slice(0, dotIdx);
  const fracPart = dotIdx === -1 ? null : unsigned.slice(dotIdx + 1);

  const normalizedInt = rawInt.replace(/^0+(?=\d)/, "");
  const formattedInt = grouping
    ? normalizedInt.replace(/\B(?=(\d{3})+(?!\d))/g, ",")
    : normalizedInt;

  const prefix = sign === -1 ? "-" : "";
  return fracPart !== null
    ? `${prefix}${formattedInt}.${fracPart}`
    : `${prefix}${formattedInt}`;
}

export function isUsdField(fieldName: string, unitOrLabel?: string): boolean {
  const haystack = `${fieldName} ${unitOrLabel ?? ""}`.toLowerCase();
  return USD_KEYWORDS.some((token) => haystack.includes(token));
}

export function formatUsdDecimalString(raw: string): string {
  if (!isDecimalString(raw)) {
    return raw;
  }
  const formatted = formatDecimalString(raw, { grouping: true });
  if (formatted.startsWith("-")) {
    return `-$${formatted.slice(1)}`;
  }
  return `$${formatted}`;
}

export function formatMetricPointValue(
  point: MetricPoint,
  unit?: string,
): string {
  const usd = isUsdField(point.label, unit);

  if (point.value_type === "decimal_str") {
    const raw = String(point.value);
    return usd ? formatUsdDecimalString(raw) : formatDecimalString(raw);
  }

  if (point.value_type === "integer") {
    if (typeof point.value === "number") {
      if (!Number.isFinite(point.value)) {
        return "—";
      }
      const truncated = Math.trunc(point.value);
      const formatted = Math.abs(truncated).toLocaleString("en-US");
      const neg = truncated < 0;
      if (usd) {
        return neg ? `-$${formatted}` : `$${formatted}`;
      }
      return neg ? `-${formatted}` : formatted;
    }
    return usd
      ? formatUsdDecimalString(point.value)
      : formatDecimalString(point.value);
  }

  // value_type === "float"
  if (typeof point.value === "number") {
    if (!Number.isFinite(point.value)) {
      return "—";
    }
    const neg = point.value < 0;
    const formatted = Math.abs(point.value).toLocaleString("en-US", {
      maximumFractionDigits: 4,
    });
    if (usd) {
      return neg ? `-$${formatted}` : `$${formatted}`;
    }
    return neg ? `-${formatted}` : formatted;
  }

  return usd
    ? formatUsdDecimalString(point.value)
    : formatDecimalString(point.value);
}
