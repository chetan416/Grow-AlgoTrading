import { describe, expect, it } from "vitest";
import ucs2lengthRef from "ajv/dist/runtime/ucs2length.js";
import { fullFormats } from "ajv-formats/dist/formats.js";
import { dateFormat, dateTimeFormat, ucs2length } from "../api/contractRuntime";

const refUcs = (ucs2lengthRef as unknown as { default?: (s: string) => number }).default ?? (ucs2lengthRef as unknown as (s: string) => number);
const refDateTime = fullFormats["date-time"] as { validate: (s: string) => boolean };
const refDate = fullFormats.date as { validate: (s: string) => boolean };

describe("contract runtime helpers match ajv", () => {
  it.each(["", "abc", "₹100", "😀", "a😀b", "\uD83D", "\uD83Dx"])("ucs2length(%j)", (s) => {
    expect(ucs2length(s)).toBe(refUcs(s));
  });

  it.each([
    "2026-12-10T08:00:00Z",
    "2026-12-10T08:00:00.123456+05:30",
    "2026-12-10t08:00:00z",
    "2026-12-10 08:00:00Z",
    "2026-12-10T08:00:00",
    "2026-02-29T00:00:00Z",
    "2024-02-29T00:00:00Z",
    "2026-13-01T00:00:00Z",
    "2026-12-10T24:00:00Z",
    "2016-12-31T23:59:60Z",
    "2016-12-31T23:59:60+01:00",
    "2026-12-10T08:00:00+0530",
    "2026-12-10T08:00:00+05",
    "not a date",
  ])("date-time %j", (s) => {
    expect(dateTimeFormat.validate(s)).toBe(refDateTime.validate(s));
  });

  it.each(["2026-12-09", "2024-02-29", "2026-02-29", "2026-13-01", "2026-12-32", "2026-1-01", "20261209", "2026-12-09T00:00:00Z"])(
    "date %j",
    (s) => {
      expect(dateFormat.validate(s)).toBe(refDate.validate(s));
    },
  );
});
