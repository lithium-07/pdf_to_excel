/**
 * RBL Bank client-side PDF.js parser (stream-ordered, reverse-chronological + summary verification).
 */

import {
  cleanNarration,
  cleanRef,
  parseDateISO,
  parsePaise,
} from "../utils.js";

const DATE_RE = /^\d{2}\/\d{2}\/\d{4}$/;

export const RBL_BANK_NAME = "RBL Bank";

export function parseRBL(pdf) {
  const p0Text = pdf.pages[0]?.fullText || "";
  const fullText = pdf.pages.map((p) => p.fullText).join("\n");

  const holderM = p0Text.match(/Accountholder\s+Name:\s*\n?\s*([^\n]+)/i);
  const accM = p0Text.match(/Account\s+Number:\s*(\d+)/i);
  const periodM = p0Text.match(/Period:\s*([\d/]+)\s+to\s+([\d/]+)/i);

  const metadata = {
    bank_code: "rbl",
    bank_name: RBL_BANK_NAME,
    source_file: pdf.fileName,
    account_number: accM ? accM[1] : "",
    account_holder: holderM ? holderM[1].trim() : "",
    ifsc: "",
    currency: "INR",
    period_from: periodM ? parseDateISO(periodM[1]) : null,
    period_to: periodM ? parseDateISO(periodM[2]) : null,
    order: "reverse",
    total_pages: pdf.totalPages,
  };

  const summary = {};
  const openM = fullText.match(/Opening\s+Balance:\s*\n?\s*₹?\s*([-\d,]+\.\d{2})/i);
  const closeM = fullText.match(/Closing\s+Balance:\s*\n?\s*₹?\s*([-\d,]+\.\d{2})/i);
  const drCntM = fullText.match(/Count\s+Of\s+Debit:\s*\n?\s*(\d+)/i);
  const crCntM = fullText.match(/Count\s+Of\s+Credit:\s*\n?\s*(\d+)/i);

  if (openM) summary.opening_balance_paise = parsePaise(openM[1]);
  if (closeM) summary.closing_balance_paise = parsePaise(closeM[1]);
  if (drCntM) summary.debit_count = Number.parseInt(drCntM[1], 10);
  if (crCntM) summary.credit_count = Number.parseInt(crCntM[1], 10);

  const transactions = [];
  let rowCounter = 0;

  for (const page of pdf.pages) {
    const items = page.items;
    let startIdx = 0;

    // On page 1 (or any page with the header), skip up to the table header ("Value Date")
    for (let i = 0; i < items.length; i++) {
      if (items[i].str === "Value Date" && items[i].x0 > 350) {
        startIdx = i + 1;
        break;
      }
    }

    let current = null;

    const flush = () => {
      if (!current) return;
      rowCounter++;
      transactions.push({
        txn_date: current.txn_date,
        value_date: current.value_date,
        txn_time: "",
        narration: cleanNarration(current.details),
        ref_no: cleanRef(current.cheque_id),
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

      if (str === "Statement Summary" || str.startsWith("Date and Time:")) {
        flush();
        break;
      }

      if (x0 < 92 && DATE_RE.test(str)) {
        flush();
        const dt = parseDateISO(str);
        if (dt) {
          current = {
            txn_date: dt,
            value_date: null,
            details: [],
            cheque_id: [],
            debit_paise: 0,
            credit_paise: 0,
            balance_paise: null,
          };
        }
        continue;
      }

      if (!current) continue;

      if (x0 >= 92 && x0 < 308) {
        current.details.push(str);
      } else if (x0 >= 308 && x0 < 366) {
        current.cheque_id.push(str);
      } else if (x0 >= 366 && x0 < 440 && DATE_RE.test(str)) {
        current.value_date = parseDateISO(str);
      } else if (x0 >= 440 && x1 <= 550) {
        const amt = parsePaise(str);
        if (amt !== null) current.debit_paise = amt;
      } else if (x0 >= 550 && x1 <= 655) {
        const amt = parsePaise(str);
        if (amt !== null) current.credit_paise = amt;
      } else if (x0 >= 655) {
        const bal = parsePaise(str);
        if (bal !== null) current.balance_paise = bal;
      }
    }

    flush();
  }

  return { metadata, transactions, summary, page_totals: [] };
}
