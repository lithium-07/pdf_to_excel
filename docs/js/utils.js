/**
 * Exact integer-paise currency math, date normalization, and text helpers.
 * All currency values are represented internally as exact integer paise
 * (1 INR = 100 paise) so mathematical reconciliation has zero floating-point error.
 */

const MONTHS = {
  jan: 1, january: 1,
  feb: 2, february: 2,
  mar: 3, march: 3,
  apr: 4, april: 4,
  may: 5,
  jun: 6, june: 6,
  jul: 7, july: 7,
  aug: 8, august: 8,
  sep: 9, sept: 9, september: 9,
  oct: 10, october: 10,
  nov: 11, november: 11,
  dec: 12, december: 12,
};

/**
 * Parse Indian/standard currency string into exact integer paise (or null if empty/invalid).
 * Handles Indian grouping ("43,87,796.32"), negative signs ("-24,99,416.06"),
 * rupee prefixes ("₹", "Rs."), and trailing DR/CR markers.
 * @param {string | null | undefined} raw
 * @returns {number | null}
 */
export function parsePaise(raw) {
  if (raw === null || raw === undefined) return null;
  let s = String(raw).trim();
  if (!s || s === "-" || s === "--" || /^(nil|na|n\/a)$/i.test(s)) return null;

  s = s.replace(/\s*(DR|CR)\s*$/i, "").trim();
  s = s.replace(/[₹,\s]|Rs\.?/gi, "");
  if (!s || s === "-" || s === ".") return null;

  const m = s.match(/^([+-])?(\d+)(?:\.(\d+))?$/);
  if (!m) return null;

  const sign = m[1] === "-" ? -1 : 1;
  const whole = Number.parseInt(m[2], 10);
  const fracRaw = m[3] || "";
  const fracPadded = (fracRaw + "00").slice(0, 2);
  const frac = Number.parseInt(fracPadded, 10);
  if (Number.isNaN(whole) || Number.isNaN(frac)) return null;

  return sign * (whole * 100 + frac);
}

/**
 * Parse currency string to exact integer paise, defaulting to 0.
 * @param {string | null | undefined} raw
 * @returns {number}
 */
export function parsePaiseOrZero(raw) {
  const v = parsePaise(raw);
  return v === null ? 0 : v;
}

/**
 * Format exact integer paise into plain decimal string (e.g., 438779632 -> "4387796.32").
 * @param {number | null | undefined} paise
 * @returns {string}
 */
export function paiseToDecimalString(paise) {
  if (paise === null || paise === undefined) return "";
  const neg = paise < 0;
  const abs = Math.abs(paise);
  const whole = Math.floor(abs / 100);
  const frac = String(abs % 100).padStart(2, "0");
  return `${neg ? "-" : ""}${whole}.${frac}`;
}

/**
 * Format exact integer paise as Indian currency (e.g., 438779632 -> "₹43,87,796.32").
 * @param {number | null | undefined} paise
 * @returns {string}
 */
export function formatINR(paise) {
  if (paise === null || paise === undefined) return "—";
  const neg = paise < 0;
  const abs = Math.abs(paise);
  const wholeStr = String(Math.floor(abs / 100));
  const fracStr = String(abs % 100).padStart(2, "0");
  let formatted = wholeStr;
  if (wholeStr.length > 3) {
    const last3 = wholeStr.slice(-3);
    const rest = wholeStr.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",");
    formatted = `${rest},${last3}`;
  }
  return `${neg ? "-" : ""}₹${formatted}.${fracStr}`;
}

/**
 * Parse common Indian bank statement dates into ISO "YYYY-MM-DD" (or null).
 * @param {string | null | undefined} raw
 * @returns {string | null}
 */
export function parseDateISO(raw) {
  if (!raw) return null;
  let text = String(raw).trim().replace(/^'+/, "").trim();
  const parts = text.split(/\s+/);
  if (parts.length >= 2 && /^\d{1,2}:\d{2}(:\d{2})?$/.test(parts[parts.length - 1])) {
    parts.pop();
  }
  text = parts.join(" ");

  // DD-MM-YYYY, DD/MM/YYYY, DD/MM/YY, DD-MM-YY
  let m = text.match(/^(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})$/);
  if (m) {
    const d = Number(m[1]);
    const mo = Number(m[2]);
    let y = Number(m[3]);
    if (y < 100) y += 2000;
    return formatISODate(y, mo, d);
  }

  // DD MMM YYYY or DD-MMM-YY or DD-MMM-YYYY
  m = text.match(/^(\d{1,2})[\s-]+([A-Za-z]{3,9})[\s-]+(\d{2,4})$/);
  if (m) {
    const d = Number(m[1]);
    const mo = MONTHS[m[2].toLowerCase()];
    let y = Number(m[3]);
    if (y < 100) y += 2000;
    if (mo) return formatISODate(y, mo, d);
  }

  // Month DD, YYYY (e.g. "April 01, 2025")
  m = text.match(/^([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(\d{4})$/);
  if (m) {
    const mo = MONTHS[m[1].toLowerCase()];
    const d = Number(m[2]);
    const y = Number(m[3]);
    if (mo) return formatISODate(y, mo, d);
  }

  // YYYY-MM-DD
  m = text.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (m) {
    return formatISODate(Number(m[1]), Number(m[2]), Number(m[3]));
  }

  return null;
}

function formatISODate(y, mo, d) {
  if (mo < 1 || mo > 12 || d < 1 || d > 31 || y < 1900 || y > 2100) return null;
  return `${String(y).padStart(4, "0")}-${String(mo).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
}

/**
 * Extract HH:MM:SS or HH:MM time token from a string.
 * @param {string | null | undefined} raw
 * @returns {string}
 */
export function extractTime(raw) {
  if (!raw) return "";
  const m = String(raw).match(/\b(\d{1,2}:\d{2}(?::\d{2})?)\b/);
  return m ? m[1] : "";
}

/**
 * Normalize multi-line narration into clean single-line text.
 * @param {string | string[]} input
 * @returns {string}
 */
export function cleanNarration(input) {
  if (!input) return "";
  const text = Array.isArray(input) ? input.join(" ") : String(input);
  return text.replace(/[\r\n]+/g, " ").replace(/\s{2,}/g, " ").trim();
}

/**
 * Clean wrapped cheque/reference numbers (strips whitespace and leading apostrophes).
 * @param {string | string[]} input
 * @returns {string}
 */
export function cleanRef(input) {
  if (!input) return "";
  const text = Array.isArray(input) ? input.join("") : String(input);
  const cleaned = text.replace(/\s+/g, "").replace(/^'+/, "");
  return cleaned === "-" || cleaned === "--" ? "" : cleaned;
}

/**
 * Group page text items by visual Y line (top-down coordinates).
 * @param {Array<{x0:number, y0:number, x1:number, str:string}>} items
 * @param {number} yTol
 */
export function groupItemsByY(items, yTol = 2.5) {
  const sorted = [...items].sort((a, b) => {
    const dy = Math.round(a.y0 * 10) - Math.round(b.y0 * 10);
    return dy !== 0 ? dy : a.x0 - b.x0;
  });
  const lines = [];
  for (const it of sorted) {
    if (lines.length && Math.abs(it.y0 - lines[lines.length - 1].y) <= yTol) {
      lines[lines.length - 1].items.push(it);
    } else {
      lines.push({ y: it.y0, items: [it] });
    }
  }
  for (const ln of lines) {
    ln.items.sort((a, b) => a.x0 - b.x0);
  }
  return lines;
}
