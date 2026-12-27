/**
 * Union Bank of India (UBI) client-side PDF.js parser (stream-ordered + record-count verification).
 */

import {
  cleanNarration,
  cleanRef,
  extractTime,
  parseDateISO,
  parsePaise,
} from "../utils.js";

const DATE_RE = /^\d{2}-\d{2}-\d{4}$/;
const TIME_RE = /^\d{2}:\d{2}:\d{2}$/;

export const UBI_BANK_NAME = "Union Bank of India";

export function parseUBI(pdf) {
  const p0Text = pdf.pages[0]?.fullText || "";
  const lines0 = p0Text.split("\n").map((s) => s.trim()).filter(Boolean);
  let holder = "";
  for (let i = 0; i < lines0.length - 1; i++) {
    if (lines0[i].toUpperCase() === "STATEMENT OF ACCOUNT") {
      holder = lines0[i + 1];
      break;
    }
  }

  const accM = p0Text.match(/Account\s+No\s*\n?\s*(\d+)/i);
  const ifscM = p0Text.match(/IFSC\s+Code\s*\n?\s*([A-Z]{4}0[A-Z0-9]{6})/i);
  const periodM = p0Text.match(
    /Statement\s+Period\s+From\s*-?\s*([\d/]+)\s+To\s*-?\s*([\d/]+)/i
  );

  const summary = {};
  const recM = p0Text.match(/Records\s+from\s+(\d+)\s+to\s+(\d+)/i);
  if (recM) {
    summary.total_records = Number.parseInt(recM[2], 10) - Number.parseInt(recM[1], 10) + 1;
  }

  const metadata = {
    bank_code: "ubi",
    bank_name: UBI_BANK_NAME,
    source_file: pdf.fileName,
    account_number: accM ? accM[1] : "",
    account_holder: holder,
    ifsc: ifscM ? ifscM[1] : "",
    currency: "INR",
    period_from: periodM ? parseDateISO(periodM[1]) : null,
    period_to: periodM ? parseDateISO(periodM[2]) : null,
    order: "chronological",
    total_pages: pdf.totalPages,
  };

  const transactions = [];
  let rowCounter = 0;

  for (const page of pdf.pages) {
    const items = page.items;
    let startIdx = 0;

    // On page 1, advance past the column header ("Balance" at x > 640)
    for (let i = 0; i < items.length; i++) {
      if (items[i].str === "Balance" && items[i].x0 > 640) {
        startIdx = i + 1;
        break;
      }
    }

    let current = null;

    const flush = () => {
      if (!current) return;
      rowCounter++;

      const tranId = cleanRef(current.tran_id);
      const utrJoined = cleanNarration(current.utr).replace(/^Sender\s*No\s*:\s*/i, "");
      const utrClean = cleanRef(utrJoined);
      const instrId = cleanRef(current.instr_id);

      const refs = [];
      for (const r of [tranId, utrClean, instrId]) {
        if (r && !refs.includes(r)) refs.push(r);
      }

      transactions.push({
        txn_date: current.txn_date,
        value_date: null,
        txn_time: current.txn_time,
        narration: cleanNarration(current.remarks),
        ref_no: refs.join(" | "),
        mode_or_branch: "",
        debit_paise: current.debit_paise,
        credit_paise: current.credit_paise,
        balance_paise: current.balance_paise,
        page_number: page.pageNumber,
        row_index: rowCounter,
      });
      current = null;
    };

    for (let i = startIdx; i < items.length; i++) {
      const { x0, x1, str } = items[i];

      if (
        str.startsWith("Records from") ||
        str.startsWith("Page No") ||
        str.startsWith("For any queries") ||
        str.startsWith("This is a system generated")
      ) {
        flush();
        break;
      }

      if (x0 < 95 && DATE_RE.test(str)) {
        flush();
        const dt = parseDateISO(str);
        if (dt) {
          current = {
            txn_date: dt,
            txn_time: "",
            remarks: [],
            tran_id: [],
            utr: [],
            instr_id: [],
            debit_paise: 0,
            credit_paise: 0,
            balance_paise: null,
          };
        }
        continue;
      }

      if (!current) continue;

      if (x0 < 95 && TIME_RE.test(str)) {
        current.txn_time = extractTime(str);
      } else if (x0 >= 95 && x0 < 210) {
        current.remarks.push(str);
      } else if (x0 >= 210 && x0 < 275) {
        current.tran_id.push(str);
      } else if (x0 >= 275 && x0 < 375) {
        current.utr.push(str);
      } else if (x0 >= 375 && x0 < 455) {
        current.instr_id.push(str);
      } else if (x0 >= 455 && x1 <= 555) {
        const amt = parsePaise(str);
        if (amt !== null) current.debit_paise = amt;
      } else if (x0 >= 555 && x1 <= 650) {
        const amt = parsePaise(str);
        if (amt !== null) current.credit_paise = amt;
      } else if (x0 >= 650) {
        const bal = parsePaise(str);
        if (bal !== null) current.balance_paise = bal;
      }
    }

    flush();
  }

  return { metadata, transactions, summary, page_totals: [] };
}
