/**
 * Unambiguous bank statement detector using PDF header/footer branding and metadata.
 */

export function detectBank(extractedPdf) {
  const pages = extractedPdf.pages || [];
  const sampleIndices = [];
  for (let i = 0; i < Math.min(4, pages.length); i++) sampleIndices.push(i);
  if (pages.length > 4) sampleIndices.push(pages.length - 1);

  const combined = sampleIndices.map((i) => pages[i].fullText).join("\n");
  const upper = combined.toUpperCase();
  const upperFlat = upper.replace(/\s+/g, " ");
  const creator = String(extractedPdf.creator || "").toUpperCase();

  if (
    upper.includes("HDFC BANK LIMITED") ||
    upper.includes("HDFCBANK.COM") ||
    upper.includes("HDFC BANK GSTIN") ||
    (upper.includes("STATEMENT OF ACCOUNT") && upper.includes("STATEMENT SUMMARY :-"))
  ) {
    return "hdfc";
  }

  if (
    upper.includes("CANARABANK.NET.IN") ||
    upper.includes("CANARA BANK DOES NOT SEEK") ||
    /IFSC\s+CODE\s+CNRB0\d{6}/.test(upperFlat)
  ) {
    return "canara";
  }

  if (
    upper.includes("WWW.ICICI.BANK.IN") ||
    upper.includes("ICICI BANK TOWERS") ||
    upper.includes("STATEMENT SUMMARY FOR CUSTOMER ID:")
  ) {
    return "icici";
  }

  if (
    upper.includes("STATEMENT OF AXIS ACCOUNT") ||
    upper.includes("AXIS BANK LTD") ||
    upper.includes("WWW.AXIS.BANK.IN")
  ) {
    return "axis";
  }

  if (
    upper.includes("UNION BANK OF INDIA") &&
    (creator.includes("OPTRANSACTIONHISTORYLSTNTXNUX3") ||
      upper.includes("1800 2222 44") ||
      upper.includes("ULOAN"))
  ) {
    return "ubi";
  }

  if (
    creator.includes("OPTRANSACTIONHISTORYUX5") ||
    upper.includes("RBL BANK") ||
    (combined.includes("+91 22 6232 7777") && upper.includes("TRANSACTIONS LIST -"))
  ) {
    return "rbl";
  }

  if (
    (upper.includes("INDUSIND BANK") &&
      upper.includes("ACCOUNT STATEMENT") &&
      upper.includes("PAYMENT NARRATION")) ||
    (creator.includes("PDFMAKE") &&
      upperFlat.includes("BANK REFERENCE") &&
      upperFlat.includes("PAYMENT NARRATION") &&
      upperFlat.includes("AVAILABLE BALANCE"))
  ) {
    return "indusind";
  }

  throw new Error(
    `Could not detect bank for "${extractedPdf.fileName}". Supported banks: Axis, Canara, HDFC, ICICI, IndusInd, RBL, Union Bank of India.`
  );
}
