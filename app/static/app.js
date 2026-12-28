(function () {
  "use strict";

  const lang = document.body.dataset.lang || "de";
  const pagePath = document.body.dataset.path || "/";
  const defaultFolderId = document.body.dataset.folderId || "";
  const isEn = lang === "en";
  const isInternal = new URLSearchParams(window.location.search).get("internal") === "1";

  // Consented minimal funnel telemetry (no cookies, no text, opt-in via localStorage)
  const consentBox = document.getElementById("telemetry-consent");
  const CONSENT_KEY = "claimcheck_telemetry_optin";
  if (consentBox) {
    consentBox.checked = localStorage.getItem(CONSENT_KEY) === "1";
    consentBox.addEventListener("change", () => {
      localStorage.setItem(CONSENT_KEY, consentBox.checked ? "1" : "0");
    });
  }

  function track(eventName, plan) {
    if (isInternal || localStorage.getItem(CONSENT_KEY) !== "1") return;
    fetch("/api/metrics/event", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ event_name: eventName, page_path: pagePath, lang, plan: plan || "" }),
      keepalive: true,
    }).catch(() => {});
  }

  track("page_view");

  function escHtml(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function extractErrMsg(data, fallback) {
    if (!data) return fallback;
    if (typeof data.error === "string" && data.error) return data.error;
    if (typeof data.detail === "string" && data.detail) return data.detail;
    if (Array.isArray(data.detail) && data.detail.length) {
      return data.detail.map((d) => d.msg || "").filter(Boolean).join("; ") || fallback;
    }
    return fallback;
  }

  function renderFindingCardHtml(f, enMode) {
    const steps = (f.checklist || []).map((s) => `<li>${escHtml(s)}</li>`).join("");
    const proofLine = f.per_se_ban
      ? `<strong>${enMode ? "Per-se Prohibition" : "Per-se-Verbot"}:</strong> ${escHtml(f.required_proof)}`
      : `<strong>${enMode ? "Missing Proof Probability" : "Beleg-fehlt-Wahrscheinlichkeit"}:</strong> ${f.missing_evidence_pct} % — ${escHtml(f.required_proof)}`;
    return `
      <article id="finding-${f.index}" class="finding-card sev-${escHtml(f.risk_level)}">
        <div class="finding-top">
          <span class="traffic-badge badge-${escHtml(f.risk_level)}">#${f.index} · ${escHtml(f.risk_label)} (${f.risk_probability_pct} %)</span>
          <span class="finding-meta">${escHtml(f.empco_code)}</span>
        </div>
        <blockquote class="finding-quote">„${escHtml(f.quote)}“</blockquote>
        <p class="finding-detail"><strong>${enMode ? "Criterion" : "Kriterium"}:</strong> ${escHtml(f.empco_title)}</p>
        <p class="finding-detail">${proofLine}</p>
        <ul class="finding-checklist">${steps}</ul>
      </article>
    `;
  }

  function triggerCsvDownload(csvText, filename) {
    const blob = new Blob(["\uFEFF" + csvText], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  // ---------- Main Scanner Widget ----------
  const scanForm = document.getElementById("scan-form");
  let activeTab = scanForm ? (scanForm.dataset.defaultTab || "text") : "text";
  let lastReport = null;

  if (scanForm) {
    const tabBtns = Array.from(document.querySelectorAll(".tab-btn"));
    const panels = document.querySelectorAll(".tab-panel");
    const copyInput = document.getElementById("copy-input");
    const urlInput = document.getElementById("url-input");
    const submitBtn = document.getElementById("scan-submit");
    const errorBox = document.getElementById("scan-error");
    const resultBox = document.getElementById("scan-result");
    const meterText = document.getElementById("free-meter-text");

    function setTab(mode) {
      activeTab = mode;
      tabBtns.forEach((b) => {
        const on = b.dataset.tab === mode;
        b.classList.toggle("active", on);
        b.setAttribute("aria-selected", on ? "true" : "false");
      });
      panels.forEach((p) => p.classList.toggle("active", p.dataset.panel === mode));
    }

    tabBtns.forEach((b, idx) => {
      b.addEventListener("click", () => setTab(b.dataset.tab));
      b.addEventListener("keydown", (ev) => {
        if (ev.key === "ArrowRight" || ev.key === "ArrowLeft") {
          ev.preventDefault();
          const next = tabBtns[(idx + 1) % tabBtns.length];
          setTab(next.dataset.tab);
          next.focus();
        }
      });
    });

    const chipBtns = document.querySelectorAll(".chip-btn[data-example]");
    chipBtns.forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.dataset.example;
        const ex = (window.CLAIMCHECK_EXAMPLES || {})[key];
        if (!ex) return;
        chipBtns.forEach((c) => c.classList.remove("active"));
        btn.classList.add("active");
        setTab("text");
        if (copyInput) {
          copyInput.value = ex.text;
          copyInput.focus();
        }
        track("example_clicked");
      });
    });

    function showError(msg, upgradeCta) {
      if (!errorBox) return;
      errorBox.classList.remove("alert-error", "alert-upgrade");
      if (upgradeCta) {
        errorBox.classList.add("alert-upgrade");
        errorBox.innerHTML = `<div class="alert-row"><span>${escHtml(msg)}</span><a href="#pricing" class="btn btn-sm btn-primary">${isEn ? "Upgrade Now (from €29/mo) →" : "Zu den Plänen (ab 29 €/Mo) →"}</a></div>`;
      } else {
        errorBox.classList.add("alert-error");
        errorBox.textContent = msg;
      }
      errorBox.classList.remove("hidden");
    }

    function clearError() {
      if (!errorBox) return;
      errorBox.textContent = "";
      errorBox.classList.add("hidden");
    }

    function renderHighlightedCopy(text, findings) {
      const container = document.getElementById("highlighted-copy");
      if (!container) return;
      if (!text) {
        container.textContent = "";
        return;
      }
      // Unicode codepoint array matches Python character offsets even with emojis (fixes M6!)
      const chars = Array.from(text);
      const spans = (findings || [])
        .filter((f) => typeof f.start === "number" && typeof f.end === "number" && f.end > f.start && f.end <= chars.length)
        .sort((a, b) => a.start - b.start);

      let html = "";
      let cursor = 0;
      for (const sp of spans) {
        if (sp.start < cursor) continue;
        html += escHtml(chars.slice(cursor, sp.start).join(""));
        html += `<a href="#finding-${sp.index}" class="hl hl-${escHtml(sp.risk_level)}"><span class="hl-num">#${sp.index}</span>${escHtml(chars.slice(sp.start, sp.end).join(""))}</a>`;
        cursor = sp.end;
      }
      html += escHtml(chars.slice(cursor).join(""));
      container.innerHTML = html;
    }

    function renderReport(report) {
      lastReport = report;
      if (!resultBox) return;
      resultBox.classList.remove("hidden");

      const badge = document.getElementById("overall-badge");
      badge.className = `traffic-badge badge-${report.overall.level}`;
      badge.textContent = report.overall.level === "high_risk"
        ? (isEn ? "High Risk" : "Hochrisiko")
        : report.overall.level === "evidence_needed"
          ? (isEn ? "Review / Partial" : "Prüfung / Beleg nötig")
          : (isEn ? "Low Risk" : "Unkritisch");

      document.getElementById("overall-title").textContent = report.overall.label;

      const covEl = document.getElementById("coverage-note");
      if (covEl && report.coverage) {
        const c = report.coverage;
        const isPaid = Boolean(report.workspace_usage) || (c.max_claims && c.max_claims >= 30);
        const truncNote = c.truncated
          ? (isEn ? " — source truncated at fetch/character limit (partial check)" : " — Quelle am Abruf-/Zeichenlimit gekürzt (Teilprüfung)")
          : "";
        if (c.complete && !c.truncated) {
          covEl.textContent = isEn
            ? `Coverage: ${c.checked} of ${c.total} segments checked (complete)`
            : `Prüfabdeckung: ${c.checked} von ${c.total} Abschnitten geprüft (vollständig)`;
        } else if (isPaid) {
          covEl.textContent = isEn
            ? `Coverage: ${c.checked} of ${c.total} segments checked (partial — max ${c.max_claims || 30} segments/scan)${truncNote}`
            : `Prüfabdeckung: ${c.checked} von ${c.total} Abschnitten geprüft (Teilprüfung — max. ${c.max_claims || 30} Abschnitte/Prüfung)${truncNote}`;
        } else {
          covEl.textContent = isEn
            ? `Coverage: ${c.checked} of ${c.total} segments checked (partial — up to 30 segments/scan from Shop Plan)${truncNote}`
            : `Prüfabdeckung: ${c.checked} von ${c.total} Abschnitten geprüft (Teilprüfung — bis 30 Abschnitte/Prüfung ab Shop-Plan)${truncNote}`;
        }
      }

      document.getElementById("kpi-high").textContent = String(report.counts.high_risk);
      document.getElementById("kpi-evidence").textContent = String(report.counts.evidence_needed);
      document.getElementById("kpi-low").textContent = String(report.counts.low_risk);
      document.getElementById("kpi-latency").textContent = `${(report.engine.total_latency_ms / 1000).toFixed(1)} s`;
      const teeTag = report.engine.tee ? "-TEE" : "";
      document.getElementById("kpi-engine").textContent = `${report.engine.model} · ${(report.engine.tier || "eu").toUpperCase()}${teeTag}`;

      renderHighlightedCopy(report.analyzed_text_preview, report.findings);

      const list = document.getElementById("findings-list");
      list.innerHTML = (report.findings || []).map((f) => renderFindingCardHtml(f, isEn)).join("");

      document.getElementById("result-legal-note").textContent = report.legal_notice || "";

      if (report.free_remaining && meterText) {
        meterText.innerHTML = isEn
          ? `Free (no login): <strong>${report.free_remaining.text}</strong> texts &amp; <strong>${report.free_remaining.url}</strong> URL left`
          : `Kostenlos: <strong>${report.free_remaining.text}</strong> Texte &amp; <strong>${report.free_remaining.url}</strong> URL frei`;
      }

      // Uses scroll-margin-top: 84px so result header is NEVER hidden behind sticky header (fixes M5!)
      resultBox.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    scanForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      clearError();

      const payload = { mode: activeTab, lang };
      if (defaultFolderId) payload.client_folder_id = defaultFolderId;
      if (activeTab === "url") {
        payload.url = (urlInput ? urlInput.value : "").trim();
        if (!payload.url) {
          showError(isEn ? "Please enter a public https:// shop URL." : "Bitte eine öffentliche https://-Shop-URL eingeben.");
          return;
        }
      } else {
        payload.text = (copyInput ? copyInput.value : "").trim();
        if (payload.text.length < 12) {
          showError(isEn ? "Please enter at least 12 characters of copy." : "Bitte mindestens 12 Zeichen Produkt- oder Werbetext eingeben.");
          return;
        }
      }

      submitBtn.disabled = true;
      submitBtn.classList.add("loading");
      track("scan_started");

      try {
        const res = await fetch("/api/scan", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          showError(
            extractErrMsg(data, isEn ? "Scan failed. Please try again." : "Prüfung fehlgeschlagen. Bitte erneut versuchen."),
            res.status === 429 || data.code === "free_limit_reached"
          );
          return;
        }
        renderReport(data);
        track("scan_completed");
      } catch (_err) {
        showError(isEn ? "Network error while contacting the scanner." : "Netzwerkfehler bei der Verbindung zum Scanner.");
      } finally {
        submitBtn.disabled = false;
        submitBtn.classList.remove("loading");
      }
    });

    const csvBtn = document.getElementById("btn-export-csv");
    if (csvBtn) {
      csvBtn.addEventListener("click", () => {
        if (!lastReport || !lastReport.exports) return;
        triggerCsvDownload(lastReport.exports.csv, "claimcheck-eu-empco-report.csv");
        track("export_clicked");
      });
    }

    const mdBtn = document.getElementById("btn-copy-md");
    if (mdBtn) {
      mdBtn.addEventListener("click", async () => {
        if (!lastReport || !lastReport.exports) return;
        try {
          await navigator.clipboard.writeText(lastReport.exports.markdown);
          const orig = mdBtn.textContent;
          mdBtn.textContent = isEn ? "Copied!" : "Kopiert!";
          setTimeout(() => { mdBtn.textContent = orig; }, 1800);
          track("export_clicked");
        } catch (_err) {}
      });
    }

    const printBtn = document.getElementById("btn-print-report");
    if (printBtn) {
      printBtn.addEventListener("click", () => {
        window.print();
        track("export_clicked");
      });
    }
  }

  // ---------- Stripe Checkout (fixes M2!) ----------
  const checkoutBtns = document.querySelectorAll(".checkout-btn[data-plan]");
  const b2bCheck = document.getElementById("checkout-b2b-check");
  const consentBar = document.getElementById("consent-bar");
  const checkoutErr = document.getElementById("checkout-error");

  if (b2bCheck && consentBar) {
    b2bCheck.addEventListener("change", () => {
      if (b2bCheck.checked) {
        consentBar.classList.remove("has-error");
        if (checkoutErr) checkoutErr.classList.add("hidden");
        document.querySelectorAll(".btn-inline-error").forEach((el) => el.classList.add("hidden"));
      }
    });
  }

  checkoutBtns.forEach((btn) => {
    btn.addEventListener("click", async () => {
      const plan = btn.dataset.plan;
      const inlineErr = document.querySelector(`[data-btn-err="${plan}"]`);
      if (checkoutErr) { checkoutErr.classList.add("hidden"); checkoutErr.textContent = ""; }
      if (inlineErr) { inlineErr.classList.add("hidden"); inlineErr.textContent = ""; }

      if (!b2bCheck || !b2bCheck.checked) {
        const msg = isEn
          ? "Please tick the B2B & Terms/DPA confirmation box above before starting Stripe Checkout."
          : "Bitte bestätigen Sie oben das B2B- & AGB/AVV-Kästchen vor dem Start von Stripe Checkout.";
        if (inlineErr) { inlineErr.textContent = msg; inlineErr.classList.remove("hidden"); }
        if (checkoutErr) { checkoutErr.textContent = msg; checkoutErr.classList.remove("hidden"); }
        if (consentBar) {
          consentBar.classList.add("has-error");
          consentBar.scrollIntoView({ behavior: "smooth", block: "center" });
        }
        return;
      }

      btn.disabled = true;
      track("checkout_clicked", plan);

      try {
        const res = await fetch("/api/checkout", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ plan, lang, b2b_confirmed: true, terms_accepted: true }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.checkout_url) {
          const msg = extractErrMsg(data, isEn ? "Could not start checkout." : "Checkout konnte nicht gestartet werden.");
          if (inlineErr) { inlineErr.textContent = msg; inlineErr.classList.remove("hidden"); }
          if (checkoutErr) { checkoutErr.textContent = msg; checkoutErr.classList.remove("hidden"); }
          btn.disabled = false;
          return;
        }
        window.location.href = data.checkout_url;
      } catch (_err) {
        const msg = isEn ? "Network error starting Stripe Checkout." : "Netzwerkfehler beim Starten von Stripe Checkout.";
        if (inlineErr) { inlineErr.textContent = msg; inlineErr.classList.remove("hidden"); }
        btn.disabled = false;
      }
    });
  });

  // ---------- Workspace Actions (fixes C2, C3, M7!) ----------
  const magicForm = document.getElementById("magic-link-form");
  if (magicForm) {
    magicForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const status = document.getElementById("magic-link-status");
      const email = (document.getElementById("magic-email").value || "").trim();
      status.textContent = "Sende Einmal-Link...";
      const res = await fetch("/api/workspace/magic-link", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, lang }),
      });
      const data = await res.json().catch(() => ({}));
      status.textContent = data.message || extractErrMsg(data, "Anfrage verarbeitet.");
    });
  }

  const portalBtn = document.getElementById("btn-billing-portal");
  if (portalBtn) {
    portalBtn.addEventListener("click", async () => {
      const errEl = document.getElementById("portal-error");
      if (errEl) errEl.classList.add("hidden");
      portalBtn.disabled = true;
      try {
        const res = await fetch("/api/workspace/billing-portal", { method: "POST" });
        const data = await res.json().catch(() => ({}));
        if (res.ok && data.portal_url) {
          window.location.href = data.portal_url;
        } else {
          if (errEl) {
            errEl.textContent = extractErrMsg(data, "Kundenportal konnte nicht geöffnet werden.");
            errEl.classList.remove("hidden");
          }
          portalBtn.disabled = false;
        }
      } catch (_err) {
        portalBtn.disabled = false;
      }
    });
  }

  const logoutBtn = document.getElementById("btn-ws-logout");
  if (logoutBtn) {
    logoutBtn.addEventListener("click", async () => {
      await fetch("/api/workspace/logout", { method: "POST" });
      window.location.reload();
    });
  }

  function bindReviewSelect(sel) {
    sel.addEventListener("change", async () => {
      const id = sel.dataset.reviewId;
      await fetch(`/api/workspace/reviews/${encodeURIComponent(id)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: sel.value, reviewer_note: "" }),
      });
    });
  }
  document.querySelectorAll(".review-status-select").forEach(bindReviewSelect);

  function formatCoverageMeta(cov) {
    if (!cov) return { text: "Vollständig", isPartial: false, bannerHtml: "" };
    const isPartial = !cov.complete || Boolean(cov.truncated);
    const trunc = Boolean(cov.truncated);
    const label = isPartial
      ? `Teilprüfung (${cov.checked}/${cov.total}${trunc ? ", gekürzt" : ""})`
      : `Vollständig (${cov.checked}/${cov.total})`;
    const bannerHtml = isPartial
      ? `<div class="alert-box alert-upgrade" style="margin: 0.5rem 0;"><strong>Teilprüfung${trunc ? " — Quelle gekürzt" : ""}:</strong> Es wurden ${cov.checked} von ${cov.total} Abschnitten geprüft${trunc ? "; die Quelle wurde am Abruf-/Zeichenlimit gekürzt" : ""}. Nicht geprüfte Passagen können weitere kritische Aussagen enthalten.</div>`
      : "";
    return { text: label, isPartial, bannerHtml };
  }

  function prependReviewRow(item) {
    const tbody = document.getElementById("review-log-tbody");
    if (!tbody) return;
    const emptyRow = tbody.querySelector(".empty-row");
    if (emptyRow) emptyRow.remove();
    const covMeta = formatCoverageMeta(item.coverage);
    const covCell = covMeta.isPartial
      ? `<span class="pill" style="background:#fef3c7;color:#92400e;">${escHtml(covMeta.text)}</span>`
      : `<span>${escHtml(covMeta.text)}</span>`;
    const tr = document.createElement("tr");
    tr.dataset.folderId = item.folder_id || "";
    tr.innerHTML = `
      <td><span class="pill pill-neutral">${escHtml(item.folder_name || "Standard-Shop")}</span></td>
      <td><strong>${escHtml(item.label)}</strong></td>
      <td>${escHtml(item.source || "batch")}</td>
      <td>${covCell}</td>
      <td>${item.counts.high_risk}</td>
      <td>${item.counts.evidence_needed}</td>
      <td>${item.counts.low_risk}</td>
      <td>
        <select class="review-status-select" data-review-id="${escHtml(item.review_id)}">
          <option value="open" selected>Offen</option>
          <option value="legal_review">Rechtsprüfung</option>
          <option value="revised">Überarbeitet</option>
          <option value="approved">Freigegeben</option>
        </select>
      </td>
      <td>${escHtml(item.updated_at || "gerade eben")}</td>
    `;
    tbody.prepend(tr);
    const sel = tr.querySelector(".review-status-select");
    if (sel) bindReviewSelect(sel);
    applyFolderFilter();
  }

  const folderFilterSel = document.getElementById("review-folder-filter");
  const wsExportCsvLink = document.getElementById("ws-export-csv-link");
  function applyFolderFilter(fromUserChange) {
    if (!folderFilterSel) return;
    const val = folderFilterSel.value || "";
    const totalPages = Number(folderFilterSel.dataset.totalPages || "1");
    const q = new URLSearchParams(window.location.search);
    if (fromUserChange && (totalPages > 1 || q.has("folder") || q.has("page"))) {
      window.location.href = val ? `/workspace?folder=${encodeURIComponent(val)}` : "/workspace";
      return;
    }
    document.querySelectorAll("#review-log-tbody tr[data-folder-id]").forEach((tr) => {
      tr.classList.toggle("hidden", Boolean(val && tr.dataset.folderId !== val));
    });
    if (wsExportCsvLink) {
      wsExportCsvLink.href = val
        ? `/api/workspace/export.csv?folder=${encodeURIComponent(val)}`
        : "/api/workspace/export.csv";
    }
  }
  if (folderFilterSel) {
    folderFilterSel.addEventListener("change", () => applyFolderFilter(true));
    applyFolderFilter(false);
  }

  const wsSingleForm = document.getElementById("ws-single-form");
  if (wsSingleForm) {
    wsSingleForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const out = document.getElementById("ws-single-output");
      const btn = document.getElementById("ws-single-submit");
      const mode = document.getElementById("ws-single-mode").value;
      const folderId = document.getElementById("ws-single-folder").value;
      const label = (document.getElementById("ws-single-label").value || "").trim();
      const raw = (document.getElementById("ws-single-input").value || "").trim();

      const payload = { mode, lang: "de", client_folder_id: folderId, item_label: label, from_workspace: true };
      if (mode === "url") payload.url = raw;
      else payload.text = raw;

      btn.disabled = true;
      out.innerHTML = "<p>Prüfung über EU-TEE (reax-1.5) läuft...</p>";
      try {
        const res = await fetch("/api/scan", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          out.innerHTML = `<div class="alert-box alert-error">${escHtml(extractErrMsg(data, "Prüfung fehlgeschlagen."))}</div>`;
          return;
        }
        const cards = (data.findings || []).map((f) => renderFindingCardHtml(f, false)).join("");
        const covMeta = formatCoverageMeta(data.coverage);
        const savedNote = data.review_log_id ? " · im Protokoll gespeichert" : "";
        out.innerHTML = `
          <div class="batch-item-card">
            <div class="result-header">
              <div>
                <span class="traffic-badge badge-${escHtml(data.overall.level)}">${escHtml(data.overall.label)}</span>
                <p class="coverage-note">${escHtml(covMeta.text)}${savedNote}</p>
              </div>
              <div class="export-actions">
                <button type="button" class="btn btn-sm btn-secondary ws-dl-csv">CSV laden</button>
                <button type="button" class="btn btn-sm btn-secondary ws-cp-md">Markdown kopieren</button>
              </div>
            </div>
            ${covMeta.bannerHtml}
            <div class="findings-list">${cards}</div>
          </div>
        `;
        out.querySelector(".ws-dl-csv").addEventListener("click", () => triggerCsvDownload(data.exports.csv, "claimcheck-single-report.csv"));
        out.querySelector(".ws-cp-md").addEventListener("click", () => navigator.clipboard.writeText(data.exports.markdown).catch(() => {}));
        if (data.workspace_usage) {
          const qEl = document.getElementById("ws-quota-counter");
          if (qEl) qEl.textContent = `${data.workspace_usage.used} / ${data.workspace_usage.quota}`;
        }
        if (data.review_log_id) {
          prependReviewRow({
            label: label || (mode === "url" ? (data.source.title || "URL-Prüfung") : "Einzeltext-Prüfung"),
            source: mode,
            folder_id: data.folder_id || folderId,
            folder_name: data.folder_name || "Standard-Shop",
            coverage: data.coverage,
            counts: data.counts,
            review_id: data.review_log_id,
            updated_at: data.updated_at,
          });
        }
      } finally {
        btn.disabled = false;
      }
    });
  }

  const addClientForm = document.getElementById("add-client-form");
  if (addClientForm) {
    addClientForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(addClientForm);
      const msgEl = document.getElementById("add-client-msg");
      const res = await fetch("/api/workspace/clients", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          client_name: String(fd.get("client_name") || "").trim(),
          domain_hint: String(fd.get("domain_hint") || "").trim(),
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.id) {
        // Update folder list & all folder dropdowns dynamically without reloading (preserves inline batch results!)
        const list = document.getElementById("client-list");
        if (list) {
          const li = document.createElement("li");
          li.innerHTML = `<strong>${escHtml(data.client_name)}</strong>${data.domain_hint ? ` <span>(${escHtml(data.domain_hint)})</span>` : ""}`;
          list.appendChild(li);
        }
        document.querySelectorAll(".folder-select, .folder-filter-select").forEach((sel) => {
          const opt = document.createElement("option");
          opt.value = data.id;
          opt.textContent = data.client_name;
          sel.appendChild(opt);
        });
        addClientForm.reset();
        if (msgEl) msgEl.textContent = `Ordner „${data.client_name}“ angelegt.`;
      } else if (msgEl) {
        msgEl.textContent = extractErrMsg(data, "Ordner konnte nicht angelegt werden.");
      }
    });
  }

  // Batch scan: renders ALL findings inline WITHOUT reload (fixes C2!)
  const batchForm = document.getElementById("batch-scan-form");
  if (batchForm) {
    batchForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const raw = (document.getElementById("batch-input").value || "").trim();
      const folderId = document.getElementById("ws-client-select").value || "";
      const out = document.getElementById("batch-output");
      const btn = document.getElementById("batch-submit");
      const allLines = raw.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
      if (allLines.length > 10) {
        out.innerHTML = `<div class="alert-box alert-error">Maximal 10 Artikel pro Batch-Lauf (aktuell ${allLines.length} Zeilen). Bitte aufteilen.</div>`;
        return;
      }
      const parsed = allLines.map((line, i) => {
        const parts = line.split("|");
        if (parts.length >= 2) return { label: parts[0].trim(), text: parts.slice(1).join("|").trim() };
        return { label: `Artikel #${i + 1}`, text: line };
      });
      const tooShort = parsed.filter((it) => it.text.length < 12);
      if (tooShort.length) {
        out.innerHTML = `<div class="alert-box alert-error">${tooShort.length} Zeile(n) enthalten weniger als 12 Zeichen Produkttext (${escHtml(tooShort.map((x) => x.label).join(", "))}). Bitte ergänzen oder entfernen.</div>`;
        return;
      }
      const items = parsed;

      if (!items.length) {
        out.innerHTML = `<div class="alert-box alert-error">Bitte mindestens eine Zeile mit mindestens 12 Zeichen Text eingeben.</div>`;
        return;
      }

      btn.disabled = true;
      out.innerHTML = "<p>Batch-Prüfung über EU-TEE (reax-1.5) läuft...</p>";
      try {
        const res = await fetch("/api/workspace/batch-scan", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ client_folder_id: folderId, lang: "de", items }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          out.innerHTML = `<div class="alert-box alert-error">${escHtml(extractErrMsg(data, "Batch-Prüfung fehlgeschlagen."))}</div>`;
          return;
        }
        if (data.workspace_usage) {
          const qEl = document.getElementById("ws-quota-counter");
          if (qEl) qEl.textContent = `${data.workspace_usage.used} / ${data.workspace_usage.quota}`;
        }

        out.innerHTML = "";
        (data.items || []).forEach((it) => {
          const card = document.createElement("div");
          card.className = "batch-item-card";
          if (!it.ok) {
            card.innerHTML = `<strong>${escHtml(it.label)}</strong><div class="alert-box alert-error">${escHtml(it.error || "Fehler")}</div>`;
            out.appendChild(card);
            return;
          }
          const findingsHtml = (it.findings || []).map((f) => renderFindingCardHtml(f, false)).join("");
          const covMeta = formatCoverageMeta(it.coverage);
          card.innerHTML = `
            <div class="result-header">
              <div>
                <strong>${escHtml(it.label)}</strong> ·
                <span class="traffic-badge badge-${escHtml(it.overall.level)}">${escHtml(it.overall.label)}</span>
                <p class="coverage-note">${escHtml(covMeta.text)} · Hochrisiko: ${it.counts.high_risk}, Beleg fehlt: ${it.counts.evidence_needed}, Unkritisch: ${it.counts.low_risk}</p>
              </div>
              <div class="export-actions">
                <button type="button" class="btn btn-sm btn-secondary b-csv">CSV laden</button>
                <button type="button" class="btn btn-sm btn-secondary b-md">Markdown kopieren</button>
              </div>
            </div>
            ${covMeta.bannerHtml}
            <div class="findings-list">${findingsHtml}</div>
          `;
          card.querySelector(".b-csv").addEventListener("click", () => triggerCsvDownload(it.exports.csv, `claimcheck-${it.label.replace(/[^a-zA-Z0-9_-]/g, "_")}.csv`));
          card.querySelector(".b-md").addEventListener("click", () => navigator.clipboard.writeText(it.exports.markdown).catch(() => {}));
          out.appendChild(card);
          prependReviewRow({
            label: it.label,
            source: "batch",
            folder_id: it.folder_id || folderId,
            folder_name: it.folder_name || "Standard-Shop",
            coverage: it.coverage,
            counts: it.counts,
            review_id: it.review_id,
            updated_at: it.updated_at,
          });
        });
      } finally {
        btn.disabled = false;
      }
    });
  }
})();
