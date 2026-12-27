(() => {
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
  let isConverting = false;

  // Prevent browser from navigating away if user drops slightly outside dropzone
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
    if (e.dataTransfer && e.dataTransfer.files) {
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

  function formatINR(raw) {
    if (raw === null || raw === undefined || raw === "") return "—";
    const num = Number(raw);
    if (Number.isNaN(num)) return String(raw);
    const neg = num < 0;
    const absStr = Math.abs(num).toFixed(2);
    const [intPart, decPart] = absStr.split(".");
    let formattedInt = intPart;
    if (intPart.length > 3) {
      const last3 = intPart.slice(-3);
      const rest = intPart.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",");
      formattedInt = `${rest},${last3}`;
    }
    return `${neg ? "-" : ""}₹${formattedInt}.${decPart}`;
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

  async function runConversion() {
    if (queuedFiles.length === 0 || isConverting) return;
    isConverting = true;
    convertBtn.disabled = true;
    convertBtnLabel.innerHTML = `<span class="spinner" aria-hidden="true"></span><span>Verifying &amp; converting...</span>`;
    errorsContainer.innerHTML = "";

    const formData = new FormData();
    for (const file of queuedFiles) {
      formData.append("files", file);
    }
    formData.append("chronological", optChronological.checked ? "true" : "false");
    formData.append("bank", optBank.value);

    try {
      const resp = await fetch("/api/convert", {
        method: "POST",
        body: formData,
      });
      const payload = await resp.json();
      if (!resp.ok) {
        throw new Error(payload.detail || "Conversion failed.");
      }
      renderResults(payload);
    } catch (err) {
      resultsSection.classList.add("is-visible");
      statementListEl.innerHTML = "";
      downloadCombinedBtn.style.display = "none";
      errorsContainer.innerHTML = `<div class="error-banner">${escapeHtml(err.message)}</div>`;
    } finally {
      isConverting = false;
      convertBtnLabel.textContent = "Verify & Convert to Excel";
      convertBtn.disabled = queuedFiles.length === 0;
    }
  }

  function renderResults(data) {
    resultsSection.classList.add("is-visible");
    errorsContainer.innerHTML = "";
    statementListEl.innerHTML = "";

    const totalTxns = (data.statements || []).reduce(
      (sum, s) => sum + (s.reconciliation?.transaction_count || 0),
      0
    );
    const passedCount = (data.statements || []).filter((s) => s.reconciliation?.passed).length;
    resultsHeading.textContent =
      `Reconciliation Results — ${passedCount}/${data.statements.length} Passed (${totalTxns.toLocaleString("en-IN")} transactions)`;

    if (data.combined_download) {
      downloadCombinedBtn.style.display = "inline-flex";
      downloadCombinedBtn.href = `/api/download/${encodeURIComponent(data.combined_download.download_id)}`;
      downloadCombinedBtn.setAttribute("download", data.combined_download.download_name);
    } else {
      downloadCombinedBtn.style.display = "none";
    }

    if (data.errors && data.errors.length > 0) {
      data.errors.forEach((err) => {
        const div = document.createElement("div");
        div.className = "error-banner";
        div.innerHTML = `<strong>${escapeHtml(err.source_file)}:</strong> ${escapeHtml(err.error)}`;
        errorsContainer.appendChild(div);
      });
    }

    (data.statements || []).forEach((stmt, idx) => {
      statementListEl.appendChild(buildStatementCard(stmt, idx));
    });

    resultsSection.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function buildStatementCard(stmt, idx) {
    const rec = stmt.reconciliation;
    const passed = Boolean(rec && rec.passed);
    const periodText =
      stmt.period_from && stmt.period_to
        ? `${stmt.period_from} to ${stmt.period_to}`
        : "Period not stated";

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

    card.innerHTML = `
      <div class="statement-top">
        <div class="statement-identity">
          <div class="statement-title-row">
            <span class="statement-bank">${escapeHtml(stmt.bank_name)}</span>
            <span class="status-tag ${passed ? "pass" : "fail"}">
              ${passed ? "RECONCILED · 100%" : "DISCREPANCY DETECTED"}
            </span>
          </div>
          <div class="statement-sub">
            <span>File: <strong>${escapeHtml(stmt.source_file)}</strong></span>
            ${stmt.account_number ? `<span>A/c: <span class="mono">${escapeHtml(stmt.account_number)}</span></span>` : ""}
            <span>${escapeHtml(periodText)}</span>
            <span>${stmt.total_pages} pages</span>
          </div>
        </div>
        <a
          class="btn btn-secondary btn-sm"
          href="/api/download/${encodeURIComponent(stmt.download_id)}"
          download="${escapeHtml(stmt.download_name)}"
        >
          Download .xlsx
        </a>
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
          <div class="metric-value">${formatINR(rec.opening_balance)}</div>
        </div>
        <div class="metric-cell">
          <div class="metric-label">Total Debits</div>
          <div class="metric-value">${formatINR(rec.total_debits)}</div>
        </div>
        <div class="metric-cell">
          <div class="metric-label">Total Credits</div>
          <div class="metric-value">${formatINR(rec.total_credits)}</div>
        </div>
        <div class="metric-cell">
          <div class="metric-label">Closing Balance</div>
          <div class="metric-value">${formatINR(rec.closing_balance)}</div>
        </div>
      </div>

      <div class="card-details">
        <div class="details-tabs">
          <button type="button" class="tab-btn ${!passed ? "active" : ""}" data-tab="audit">
            Audit Checks (${(rec.summary_checks || []).length + (rec.issues || []).length})
          </button>
          <button type="button" class="tab-btn" data-tab="preview">
            Preview Rows (${stmt.total_rows.toLocaleString("en-IN")})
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
              ${stmt.preview_truncated ? `Showing first ${stmt.preview_rows.length} of ${stmt.total_rows.toLocaleString("en-IN")} rows (full ledger in Excel)` : `Showing all ${stmt.total_rows} rows`}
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

    // Wire expandable tabs (clicking an active tab collapses it cleanly)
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

    // Populate and filter preview rows
    const tbody = card.querySelector("tbody");
    const searchInput = card.querySelector(".preview-search");

    function renderRows(filterText) {
      const q = (filterText || "").trim().toLowerCase();
      const filtered = q
        ? stmt.preview_rows.filter(
            (r) =>
              r.narration.toLowerCase().includes(q) ||
              r.txn_date.toLowerCase().includes(q) ||
              r.ref_no.toLowerCase().includes(q) ||
              r.debit.includes(q) ||
              r.credit.includes(q)
          )
        : stmt.preview_rows;

      tbody.innerHTML = filtered
        .map(
          (r) => `
          <tr>
            <td class="mono">${r.sno}</td>
            <td class="date-col">${escapeHtml(r.txn_date)}</td>
            <td class="narr-col">${escapeHtml(r.narration)}</td>
            <td class="mono">${escapeHtml(r.ref_no || "—")}</td>
            <td class="num debit-val">${r.debit ? formatINR(r.debit) : ""}</td>
            <td class="num credit-val">${r.credit ? formatINR(r.credit) : ""}</td>
            <td class="num">${formatINR(r.balance)}</td>
          </tr>
        `
        )
        .join("");
    }

    renderRows("");
    searchInput.addEventListener("input", () => renderRows(searchInput.value));

    return card;
  }
})();
