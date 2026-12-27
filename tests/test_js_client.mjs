/**
 * Pure Node.js unit tests for the client-side ES modules in docs/js/.
 * Run with: node --test tests/test_js_client.mjs
 */

import assert from "node:assert/strict";
import test from "node:test";

import {
  cleanNarration,
  cleanRef,
  extractTime,
  formatINR,
  paiseToDecimalString,
  parseDateISO,
  parsePaise,
} from "../docs/js/utils.js";
import { verifyStatement } from "../docs/js/verifier.js";

test("parsePaise handles Indian grouping, negatives, and rupee prefixes", () => {
  assert.equal(parsePaise("43,87,796.32"), 438779632);
  assert.equal(parsePaise("-24,99,416.06"), -249941606);
  assert.equal(parsePaise("Rs. 18,66,022.65"), 186602265);
  assert.equal(parsePaise("₹ 2,670.94"), 267094);
  assert.equal(parsePaise("-"), null);
  assert.equal(parsePaise(""), null);
  assert.equal(paiseToDecimalString(438779632), "4387796.32");
  assert.equal(formatINR(438779632), "₹43,87,796.32");
  assert.equal(formatINR(-249941606), "-₹24,99,416.06");
});

test("parseDateISO normalizes Indian bank statement date formats", () => {
  assert.equal(parseDateISO("01-08-2026\n16:14:22"), "2026-08-01");
  assert.equal(parseDateISO("'01-AUG-26 08:27:59"), "2026-08-01");
  assert.equal(parseDateISO("01/06/26"), "2026-06-01");
  assert.equal(parseDateISO("31/10/2026"), "2026-10-31");
  assert.equal(parseDateISO("April 01, 2025"), "2025-04-01");
  assert.equal(extractTime("'01-AUG-26 08:27:59"), "08:27:59");
  assert.equal(cleanNarration("NEFT  DR\n  ACME   CORP"), "NEFT DR ACME CORP");
  assert.equal(cleanRef("'BARBV262133468\n29"), "BARBV26213346829");
});

test("verifyStatement passes exact chronological & reverse statements and catches dropped rows", () => {
  const mkStmt = (order) => {
    const txns = [
      { txn_date: "2026-08-01", narration: "Cr", debit_paise: 0, credit_paise: 50000, balance_paise: 150000, page_number: 1, row_index: 1 },
      { txn_date: "2026-08-02", narration: "Dr", debit_paise: 25050, credit_paise: 0, balance_paise: 124950, page_number: 1, row_index: 2 },
      { txn_date: "2026-08-03", narration: "Sweep", debit_paise: 200000, credit_paise: 0, balance_paise: -75050, page_number: 2, row_index: 3 },
    ];
    return {
      metadata: { bank_code: "test", bank_name: "Test", order },
      transactions: order === "reverse" ? [...txns].reverse() : txns,
      summary: {
        opening_balance_paise: 100000,
        closing_balance_paise: -75050,
        total_debits_paise: 225050,
        total_credits_paise: 50000,
        debit_count: 2,
        credit_count: 1,
        total_records: 3,
      },
      page_totals: [],
    };
  };

  assert.equal(verifyStatement(mkStmt("chronological")).passed, true);
  assert.equal(verifyStatement(mkStmt("reverse")).passed, true);

  const broken = mkStmt("chronological");
  broken.transactions.splice(1, 1);
  const rep = verifyStatement(broken);
  assert.equal(rep.passed, false);
  assert.ok(rep.issues.some((i) => i.code === "BALANCE_CHAIN_BREAK"));
});
