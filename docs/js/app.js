/**
 * 100% client-side Statement Ledger browser application.
 * Parses bank PDFs in-browser with PDF.js, verifies row-by-row balance math,
 * and generates formatted .xlsx downloads using ExcelJS — zero server calls.
 */

import * as pdfjsLib from "https://cdn.jsdelivr.net/npm/pdfjs-dist@4.10.38/build/pdf.min.mjs";
import { buildExcelBuffer } from "./exporter.js";
import { parseStatementBuffer } from "./parsers/index.js";
import { formatINR, paiseToDecimalString } from "./utils.js";

pdfjsLib.GlobalWorkerOptions.workerSrc =
  "https://cdn.jsdelivr.net/npm/pdfjs-dist@4.10.38/build/pdf.worker.min.mjs";

const dropzone = document.getElementById("dropzone");
const fileInput = document.getElementById("file-input");
const queueSection = document.getElementById("queue-section");
const queueCount = document.getElementById("queue-count");
const fileListEl = document.getElementById("file-list");
const clearQueueBtn = document.getElementById("clear-queue-btn");
const convertBtn = document.getElementById("convert-btn");
const convertBtnLabel = document.getElementById("convert-btn-label");
const optChronological = document.getElementById("opt-chronological");
const optBank = document.getElementById("opt-bank");

const resultsSection = document.getElementById("results-section");
const resultsHeading = document.getElementById("results-heading");
const downloadCombinedBtn = document.getElementById("download-combined-btn");
const errorsContainer = document.getElementById("errors-container");
const statementListEl = document.getElementById("statement-list");

/** @type {File[]} */
let queuedFiles = [];
/** @type {object[]} */
let lastParsedStatements = [];
let lastChronological = true;
let isConverting = false;

window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => e.preventDefault());

dropzone.addEventListener("click", () => {
  if (!isConverting) fileInput.click();
});

dropzone.addEventListener("keydown", (e) => {
  if ((e.key === "Enter" || e.key === " ") && !isConverting) {
    e.preventDefault();
    fileInput.click();
  }
});

dropzone.addEventListener("dragenter", (e) => {
  e.preventDefault();
  dropzone.classList.add("is-dragover");
});

dropzone.addEventListener("dragover", (e) => {
  e.preventDefault();
  dropzone.classList.add("is-dragover");
});

dropzone.addEventListener("dragleave", (e) => {
  if (!dropzone.contains(e.relatedTarget)) {
    dropzone.classList.remove("is-dragover");
  }
});

dropzone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropzone.classList.remove("is-dragover");
  if (isConverting) return;
  if (e.dataTransfer?.files) {
    addFiles(Array.from(e.dataTransfer.files));
  }
});

fileInput.addEventListener("change", () => {
  if (fileInput.files) {
    addFiles(Array.from(fileInput.files));
    fileInput.value = "";
  }
});

clearQueueBtn.addEventListener("click", () => {
  if (isConverting) return;
  queuedFiles = [];
  renderQueue();
});

convertBtn.addEventListener("click", runConversion);

downloadCombinedBtn.addEventListener("click", async () => {
  if (lastParsedStatements.length < 2) return;
  await triggerExcelDownload(
    lastParsedStatements,
    "combined_bank_statements.xlsx",
    lastChronological
  );
});

function addFiles(incoming) {
  const existingKeys = new Set(queuedFiles.map((f) => `${f.name}:${f.size}`));
  for (const file of incoming) {
    if (!file.name.toLowerCase().endsWith(".pdf")) continue;
    const key = `${file.name}:${file.size}`;
    if (!existingKeys.has(key)) {
      queuedFiles.push(file);
      existingKeys.add(key);
    }
  }
  renderQueue();
}

function removeFile(index) {
  queuedFiles.splice(index, 1);
  renderQueue();
}

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function renderQueue() {
  const count = queuedFiles.length;
  queueSection.classList.toggle("has-files", count > 0);
  queueCount.textContent = `${count} ${count === 1 ? "PDF" : "PDFs"} ready`;
  convertBtn.disabled = count === 0 || isConverting;

  fileListEl.innerHTML = "";
  queuedFiles.forEach((file, idx) => {
    const li = document.createElement("li");
    li.className = "file-item";
    li.innerHTML = `
      <div class="file-meta">
        <span class="file-badge">PDF</span>
        <span class="file-name" title="${escapeHtml(file.name)}">${escapeHtml(file.name)}</span>
        <span class="file-size">${formatBytes(file.size)}</span>
      </div>
      <button type="button" class="btn-remove" aria-label="Remove ${escapeHtml(file.name)}">Remove</button>
    `;
    li.querySelector(".btn-remove").addEventListener("click", () => removeFile(idx));
    fileListEl.appendChild(li);
  });
}

async function triggerExcelDownload(statements, filename, chronological) {
  const ExcelJS = window.ExcelJS;
  if (!ExcelJS) {
    throw new Error("ExcelJS library failed to load. Please check your internet connection and reload.");
  }
  const buffer = await buildExcelBuffer(statements, ExcelJS, { chronological });
  const blob = new Blob([buffer], {
    type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

async function runConversion() {
  if (queuedFiles.length === 0 || isConverting) return;
  isConverting = true;
  convertBtn.disabled = true;
  convertBtnLabel.innerHTML = `<span class="spinner" aria-hidden="true"></span><span>Verifying in browser...</span>`;
  errorsContainer.innerHTML = "";

  const chronological = optChronological.checked;
  const bankOverride = optBank.value;
  lastChronological = chronological;
  lastParsedStatements = [];

  const parsed = [];
  const errors = [];

  try {
    for (let i = 0; i < queuedFiles.length; i++) {
      const file = queuedFiles[i];
      convertBtnLabel.innerHTML = `<span class="spinner" aria-hidden="true"></span><span>Parsing ${i + 1}/${queuedFiles.length}: ${escapeHtml(file.name)}</span>`;
      try {
        const buffer = await file.arrayBuffer();
        const stmt = await parseStatementBuffer(buffer, file.name, pdfjsLib, bankOverride);
        parsed.push(stmt);
      } catch (err) {
        errors.push({ source_file: file.name, error: err?.message || String(err) });
      }
    }
    lastParsedStatements = parsed;
    renderResults(parsed, errors, chronological);
  } finally {
    isConverting = false;
    convertBtnLabel.textContent = "Verify & Convert to Excel";
    convertBtn.disabled = queuedFiles.length === 0;
  }
}

function renderResults(statements, errors, chronological) {
  resultsSection.classList.add("is-visible");
  errorsContainer.innerHTML = "";
  statementListEl.innerHTML = "";

  const totalTxns = statements.reduce((sum, s) => sum + (s.reconciliation?.transaction_count || 0), 0);
  const passedCount = statements.filter((s) => s.reconciliation?.passed).length;

  resultsHeading.textContent = `Reconciliation Results — ${passedCount}/${statements.length} Passed (${totalTxns.toLocaleString("en-IN")} transactions)`;
  downloadCombinedBtn.style.display = statements.length > 1 ? "inline-flex" : "none";

  for (const err of errors) {
    const div = document.createElement("div");
    div.className = "error-banner";
    div.innerHTML = `<strong>${escapeHtml(err.source_file)}:</strong> ${escapeHtml(err.error)}`;
    errorsContainer.appendChild(div);
  }

  statements.forEach((stmt, idx) => {
    statementListEl.appendChild(buildStatementCard(stmt, idx, chronological));
  });

  resultsSection.scrollIntoView({ behavior: "smooth", block: "start" });
}

function buildStatementCard(stmt, idx, chronological) {
  const meta = stmt.metadata;
  const rec = stmt.reconciliation;
  const passed = Boolean(rec && rec.passed);
  const periodText =
    meta.period_from && meta.period_to ? `${meta.period_from} to ${meta.period_to}` : "Period not stated";

  const orderedTxns =
    chronological && meta.order === "reverse" ? [...stmt.transactions].reverse() : [...stmt.transactions];
  const previewLimit = 100;
  const previewRows = orderedTxns.slice(0, previewLimit).map((t, i) => ({
    sno: i + 1,
    txn_date: t.txn_date,
    narration: t.narration,
    ref_no: t.ref_no,
    debit_paise: t.debit_paise,
    credit_paise: t.credit_paise,
    balance_paise: t.balance_paise,
    debit_str: t.debit_paise > 0 ? paiseToDecimalString(t.debit_paise) : "",
    credit_str: t.credit_paise > 0 ? paiseToDecimalString(t.credit_paise) : "",
  }));

  const card = document.createElement("article");
  card.className = "statement-card";

  const auditItemsHtml = (rec.summary_checks || [])
    .map(
      (chk) => `
      <li class="audit-row">
        <span>${escapeHtml(chk.label)}</span>
        <span>
          <span class="${chk.passed ? "audit-ok" : "audit-fail"}">${chk.passed ? "PASS" : "FAIL"}</span>
          <span class="mono" style="margin-left: 8px; color: var(--ink-secondary); font-size: 12px;">${escapeHtml(chk.detail)}</span>
        </span>
      </li>
    `
    )
    .join("");

  const issuesHtml = (rec.issues || [])
    .map(
      (iss) => `
      <li class="audit-row" style="border-color: hsla(4, 76%, 40%, 0.25); background: var(--status-fail-bg);">
        <span><strong>${escapeHtml(iss.code)}</strong>: ${escapeHtml(iss.message)}</span>
        <span class="audit-fail">Page ${iss.page_number ?? "-"}</span>
      </li>
    `
    )
    .join("");

  const downloadName = `${meta.source_file.replace(/\.pdf$/i, "")}.xlsx`;

  card.innerHTML = `
    <div class="statement-top">
      <div class="statement-identity">
        <div class="statement-title-row">
          <span class="statement-bank">${escapeHtml(meta.bank_name)}</span>
          <span class="status-tag ${passed ? "pass" : "fail"}">
            ${passed ? "RECONCILED · 100%" : "DISCREPANCY DETECTED"}
          </span>
        </div>
        <div class="statement-sub">
          <span>File: <strong>${escapeHtml(meta.source_file)}</strong></span>
          ${meta.account_number ? `<span>A/c: <span class="mono">${escapeHtml(meta.account_number)}</span></span>` : ""}
          <span>${escapeHtml(periodText)}</span>
          <span>${meta.total_pages} pages</span>
        </div>
      </div>
      <button type="button" class="btn btn-secondary btn-sm btn-dl-single">
        Download .xlsx
      </button>
    </div>

    <div class="metrics-strip">
      <div class="metric-cell">
        <div class="metric-label">Transactions</div>
        <div class="metric-value">${rec.transaction_count.toLocaleString("en-IN")}</div>
        <div class="metric-sub">${rec.debit_count} Dr · ${rec.credit_count} Cr</div>
      </div>
      <div class="metric-cell">
        <div class="metric-label">Balance Chain</div>
        <div class="metric-value">${rec.row_checks_passed} / ${rec.row_checks_total}</div>
        <div class="metric-sub">Row-by-row checks</div>
      </div>
      <div class="metric-cell">
        <div class="metric-label">Opening Balance</div>
        <div class="metric-value">${formatINR(rec.opening_balance_paise)}</div>
      </div>
      <div class="metric-cell">
        <div class="metric-label">Total Debits</div>
        <div class="metric-value">${formatINR(rec.total_debits_paise)}</div>
      </div>
      <div class="metric-cell">
        <div class="metric-label">Total Credits</div>
        <div class="metric-value">${formatINR(rec.total_credits_paise)}</div>
      </div>
      <div class="metric-cell">
        <div class="metric-label">Closing Balance</div>
        <div class="metric-value">${formatINR(rec.closing_balance_paise)}</div>
      </div>
    </div>

    <div class="card-details">
      <div class="details-tabs">
        <button type="button" class="tab-btn ${!passed ? "active" : ""}" data-tab="audit">
          Audit Checks (${(rec.summary_checks || []).length + (rec.issues || []).length})
        </button>
        <button type="button" class="tab-btn" data-tab="preview">
          Preview Rows (${orderedTxns.length.toLocaleString("en-IN")})
        </button>
      </div>

      <div class="tab-panel ${!passed ? "active" : ""}" data-panel="audit">
        <ul class="audit-list">
          ${auditItemsHtml || `<li class="audit-row"><span>Row-by-row running balance check</span><span class="audit-ok">${rec.row_checks_passed}/${rec.row_checks_total} PASS</span></li>`}
          ${issuesHtml}
        </ul>
      </div>

      <div class="tab-panel" data-panel="preview">
        <div class="preview-controls">
          <input
            type="search"
            class="preview-search"
            id="search-stmt-${idx}"
            placeholder="Filter narration, date, or ref..."
            aria-label="Filter preview rows"
          />
          <span class="preview-note">
            ${orderedTxns.length > previewLimit ? `Showing first ${previewRows.length} of ${orderedTxns.length.toLocaleString("en-IN")} rows (full ledger in Excel)` : `Showing all ${orderedTxns.length} rows`}
          </span>
        </div>
        <div class="table-scroll">
          <table class="ledger-table">
            <thead>
              <tr>
                <th>#</th>
                <th>Txn Date</th>
                <th>Narration</th>
                <th>Ref / Chq</th>
                <th class="num">Debit</th>
                <th class="num">Credit</th>
                <th class="num">Balance</th>
              </tr>
            </thead>
            <tbody></tbody>
          </table>
        </div>
      </div>
    </div>
  `;

  card.querySelector(".btn-dl-single").addEventListener("click", async () => {
    await triggerExcelDownload(stmt, downloadName, chronological);
  });

  const tabBtns = card.querySelectorAll(".tab-btn");
  const panels = card.querySelectorAll(".tab-panel");
  tabBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.tab;
      const alreadyActive = btn.classList.contains("active");
      tabBtns.forEach((b) => b.classList.remove("active"));
      panels.forEach((p) => p.classList.remove("active"));
      if (!alreadyActive) {
        btn.classList.add("active");
        card.querySelector(`[data-panel="${target}"]`).classList.add("active");
      }
    });
  });

  const tbody = card.querySelector("tbody");
  const searchInput = card.querySelector(".preview-search");

  function renderRows(filterText) {
    const q = (filterText || "").trim().toLowerCase();
    const filtered = q
      ? previewRows.filter(
          (r) =>
            r.narration.toLowerCase().includes(q) ||
            r.txn_date.toLowerCase().includes(q) ||
            r.ref_no.toLowerCase().includes(q) ||
            r.debit_str.includes(q) ||
            r.credit_str.includes(q)
        )
      : previewRows;

    tbody.innerHTML = filtered
      .map(
        (r) => `
        <tr>
          <td class="mono">${r.sno}</td>
          <td class="date-col">${escapeHtml(r.txn_date)}</td>
          <td class="narr-col">${escapeHtml(r.narration)}</td>
          <td class="mono">${escapeHtml(r.ref_no || "—")}</td>
          <td class="num debit-val">${r.debit_paise > 0 ? formatINR(r.debit_paise) : ""}</td>
          <td class="num credit-val">${r.credit_paise > 0 ? formatINR(r.credit_paise) : ""}</td>
          <td class="num">${formatINR(r.balance_paise)}</td>
        </tr>
      `
      )
      .join("");
  }

  renderRows("");
  searchInput.addEventListener("input", () => renderRows(searchInput.value));

  return card;
}
