/**
 * Unified client-side parser registry and parseStatement entry point.
 */

import { detectBank } from "../detector.js";
import { extractPdfPages } from "../pdf_extract.js";
import { verifyStatement } from "../verifier.js";
import { AXIS_BANK_NAME, parseAxis } from "./axis.js";
import { CANARA_BANK_NAME, parseCanara } from "./canara.js";
import { HDFC_BANK_NAME, parseHDFC } from "./hdfc.js";
import { ICICI_BANK_NAME, parseICICI } from "./icici.js";
import { INDUSIND_BANK_NAME, parseIndusInd } from "./indusind.js";
import { RBL_BANK_NAME, parseRBL } from "./rbl.js";
import { UBI_BANK_NAME, parseUBI } from "./ubi.js";

export const BANK_PARSERS = {
  axis: { name: AXIS_BANK_NAME, parse: parseAxis },
  canara: { name: CANARA_BANK_NAME, parse: parseCanara },
  hdfc: { name: HDFC_BANK_NAME, parse: parseHDFC },
  icici: { name: ICICI_BANK_NAME, parse: parseICICI },
  indusind: { name: INDUSIND_BANK_NAME, parse: parseIndusInd },
  rbl: { name: RBL_BANK_NAME, parse: parseRBL },
  ubi: { name: UBI_BANK_NAME, parse: parseUBI },
};

/**
 * Parse a bank statement PDF buffer completely client-side and verify 100% reconciliation.
 * @param {Uint8Array | ArrayBuffer} bytes
 * @param {string} fileName
 * @param {object} pdfjsLib
 * @param {string | null} bankOverride
 */
export async function parseStatementBuffer(bytes, fileName, pdfjsLib, bankOverride = null) {
  const extracted = await extractPdfPages(bytes, fileName, pdfjsLib);
  const bankCode =
    bankOverride && bankOverride !== "auto" ? bankOverride.toLowerCase() : detectBank(extracted);

  const entry = BANK_PARSERS[bankCode];
  if (!entry) {
    throw new Error(`Unsupported bank "${bankCode}".`);
  }

  const statement = entry.parse(extracted);
  statement.reconciliation = verifyStatement(statement);
  return statement;
}
