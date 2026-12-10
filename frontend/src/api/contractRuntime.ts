/**
 * Runtime helpers for the precompiled ajv validators (scripts/gen-contracts.mjs).
 * Behaviour matches ajv's ucs2length and ajv-formats' full "date-time" format;
 * src/test/contractRuntime.test.ts checks that against the real libraries.
 */

/** Length in Unicode code points, as JSON Schema maxLength/minLength count it. */
export function ucs2length(str: string): number {
  let length = 0;
  let pos = 0;
  while (pos < str.length) {
    length++;
    const value = str.charCodeAt(pos++);
    if (value >= 0xd800 && value <= 0xdbff && pos < str.length) {
      const next = str.charCodeAt(pos);
      if ((next & 0xfc00) === 0xdc00) pos++;
    }
  }
  return length;
}

const DATE = /^(\d\d\d\d)-(\d\d)-(\d\d)$/;
const TIME = /^(\d\d):(\d\d):(\d\d(?:\.\d+)?)(z|([+-])(\d\d)(?::?(\d\d))?)$/i;
const DAYS = [0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];

function isLeap(year: number): boolean {
  return year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
}

function validDate(s: string): boolean {
  const m = DATE.exec(s);
  if (!m) return false;
  const year = Number(m[1]);
  const month = Number(m[2]);
  const day = Number(m[3]);
  const max = month === 2 && isLeap(year) ? 29 : (DAYS[month] ?? 0);
  return month >= 1 && month <= 12 && day >= 1 && day <= max;
}

function validTime(s: string): boolean {
  const m = TIME.exec(s);
  if (!m) return false;
  const hr = Number(m[1]);
  const min = Number(m[2]);
  const sec = Number(m[3]);
  const tz = m[4];
  if (tz === undefined) return false; // RFC 3339: offset is mandatory
  const sign = m[5] === "-" ? -1 : 1;
  const tzH = Number(m[6] ?? 0);
  const tzM = Number(m[7] ?? 0);
  if (tzH > 23 || tzM > 59) return false;
  if (hr <= 23 && min <= 59 && sec < 60) return true;
  // leap second: only valid at 23:59:60 UTC
  const utcMin = min - tzM * sign;
  const utcHr = hr - tzH * sign - (utcMin < 0 ? 1 : 0);
  return (utcHr === 23 || utcHr === -1) && (utcMin === 59 || utcMin === -1) && sec < 61;
}

export const dateTimeFormat = {
  validate(s: string): boolean {
    const parts = s.split(/t|\s/i);
    return parts.length === 2 && validDate(parts[0] ?? "") && validTime(parts[1] ?? "");
  },
};

export const dateFormat = {
  validate(s: string): boolean {
    return validDate(s);
  },
};
