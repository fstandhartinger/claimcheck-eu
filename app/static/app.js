(function () {
  "use strict";

  const lang = document.body.dataset.lang || "de";
  const pagePath = document.body.dataset.path || "/";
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

  // ---------- Scanner Widget ----------
  const scanForm = document.getElementById("scan-form");
  let activeTab = scanForm ? (scanForm.dataset.defaultTab || "text") : "text";
  let lastReport = null;

  if (scanForm) {
    const tabBtns = document.querySelectorAll(".tab-btn");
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

    tabBtns.forEach((b) => b.addEventListener("click", () => setTab(b.dataset.tab)));

    document.querySelectorAll(".chip-btn[data-example]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.dataset.example;
        const ex = (window.CLAIMCHECK_EXAMPLES || {})[key];
        if (!ex) return;
        setTab("text");
        if (copyInput) copyInput.value = ex.text;
        track("example_clicked");
      });
    });

    function showError(msg) {
      if (!errorBox) return;
      errorBox.textContent = msg;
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
      // Build non-overlapping sorted intervals from findings
      const spans = (findings || [])
        .filter((f) => typeof f.start === "number" && typeof f.end === "number" && f.end > f.start && f.end <= text.length)
        .sort((a, b) => a.start - b.start);

      let html = "";
      let cursor = 0;
      for (const sp of spans) {
        if (sp.start < cursor) continue;
        html += escHtml(text.slice(cursor, sp.start));
        html += `<a href="#finding-${sp.index}" class="hl hl-${escHtml(sp.risk_level)}"><span class="hl-num">#${sp.index}</span>${escHtml(text.slice(sp.start, sp.end))}</a>`;
        cursor = sp.end;
      }
      html += escHtml(text.slice(cursor));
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
          ? (isEn ? "Evidence Missing" : "Beleg fehlt")
          : (isEn ? "Low Risk" : "Unkritisch");

      document.getElementById("overall-title").textContent = report.overall.label;
      document.getElementById("kpi-high").textContent = String(report.counts.high_risk);
      document.getElementById("kpi-evidence").textContent = String(report.counts.evidence_needed);
      document.getElementById("kpi-low").textContent = String(report.counts.low_risk);
      document.getElementById("kpi-latency").textContent = `${(report.engine.total_latency_ms / 1000).toFixed(1)} s`;
      document.getElementById("kpi-engine").textContent = `${report.engine.model} · ${(report.engine.tier || "eu").toUpperCase()}-TEE`;

      renderHighlightedCopy(report.analyzed_text_preview, report.findings);

      const list = document.getElementById("findings-list");
      list.innerHTML = (report.findings || []).map((f) => {
        const steps = (f.checklist || []).map((s) => `<li>${escHtml(s)}</li>`).join("");
        return `
          <article id="finding-${f.index}" class="finding-card sev-${escHtml(f.risk_level)}">
            <div class="finding-top">
              <span class="traffic-badge badge-${escHtml(f.risk_level)}">#${f.index} · ${escHtml(f.risk_label)} (${f.risk_probability_pct} %)</span>
              <span class="finding-meta">${escHtml(f.empco_code)}</span>
            </div>
            <blockquote class="finding-quote">„${escHtml(f.quote)}“</blockquote>
            <p class="finding-detail"><strong>${isEn ? "Criterion" : "Kriterium"}:</strong> ${escHtml(f.empco_title)}</p>
            <p class="finding-detail"><strong>${isEn ? "Missing Proof Probability" : "Beleg-fehlt-Wahrscheinlichkeit"}:</strong> ${f.missing_evidence_pct} % — ${escHtml(f.required_proof)}</p>
            <ul class="finding-checklist">${steps}</ul>
          </article>
        `;
      }).join("");

      document.getElementById("result-legal-note").textContent = report.legal_notice || "";

      if (report.free_remaining && meterText) {
        meterText.innerHTML = isEn
          ? `Free (0 login): <strong>${report.free_remaining.text}</strong> text · <strong>${report.free_remaining.url}</strong> URL left`
          : `Kostenlos (0 Login): <strong>${report.free_remaining.text}</strong> Texte · <strong>${report.free_remaining.url}</strong> URL frei`;
      }

      resultBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }

    scanForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      clearError();

      const payload = { mode: activeTab, lang };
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
          showError(data.error || (isEn ? "Scan failed. Please try again." : "Prüfung fehlgeschlagen. Bitte erneut versuchen."));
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
        const blob = new Blob(["\uFEFF" + lastReport.exports.csv], { type: "text/csv;charset=utf-8;" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "claimcheck-eu-empco-report.csv";
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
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
  }

  // ---------- Stripe Checkout ----------
  const checkoutBtns = document.querySelectorAll(".checkout-btn[data-plan]");
  const b2bCheck = document.getElementById("checkout-b2b-check");
  const checkoutErr = document.getElementById("checkout-error");

  checkoutBtns.forEach((btn) => {
    btn.addEventListener("click", async () => {
      if (checkoutErr) {
        checkoutErr.classList.add("hidden");
        checkoutErr.textContent = "";
      }
      if (!b2bCheck || !b2bCheck.checked) {
        if (checkoutErr) {
          checkoutErr.textContent = isEn
            ? "Please tick the B2B & Terms confirmation box above before starting Stripe Checkout."
            : "Bitte bestätigen Sie oben das B2B- & AGB/AVV-Kästchen vor dem Start von Stripe Checkout.";
          checkoutErr.classList.remove("hidden");
        }
        return;
      }

      const plan = btn.dataset.plan;
      btn.disabled = true;
      track("checkout_clicked", plan);

      try {
        const res = await fetch("/api/checkout", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            plan,
            lang,
            b2b_confirmed: true,
            terms_accepted: true,
          }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.checkout_url) {
          if (checkoutErr) {
            checkoutErr.textContent = data.detail || data.error || "Checkout konnte nicht gestartet werden.";
            checkoutErr.classList.remove("hidden");
          }
          btn.disabled = false;
          return;
        }
        window.location.href = data.checkout_url;
      } catch (_err) {
        if (checkoutErr) {
          checkoutErr.textContent = "Netzwerkfehler beim Starten von Stripe Checkout.";
          checkoutErr.classList.remove("hidden");
        }
        btn.disabled = false;
      }
    });
  });

  // ---------- Workspace Actions ----------
  const addClientForm = document.getElementById("add-client-form");
  if (addClientForm) {
    addClientForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(addClientForm);
      const res = await fetch("/api/workspace/clients", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          client_name: String(fd.get("client_name") || "").trim(),
          domain_hint: String(fd.get("domain_hint") || "").trim(),
        }),
      });
      if (res.ok) window.location.reload();
    });
  }

  document.querySelectorAll(".review-status-select").forEach((sel) => {
    sel.addEventListener("change", async () => {
      const id = sel.dataset.reviewId;
      await fetch(`/api/workspace/reviews/${encodeURIComponent(id)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: sel.value, reviewer_note: "" }),
      });
    });
  });

  const batchForm = document.getElementById("batch-scan-form");
  if (batchForm) {
    batchForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const raw = (document.getElementById("batch-input").value || "").trim();
      const folderId = document.getElementById("ws-client-select").value || "";
      const out = document.getElementById("batch-output");
      const lines = raw.split(/\r?\n/).map((l) => l.trim()).filter(Boolean).slice(0, 10);
      const items = lines.map((line, i) => {
        const parts = line.split("|");
        if (parts.length >= 2) return { label: parts[0].trim(), text: parts.slice(1).join("|").trim() };
        return { label: `Artikel #${i + 1}`, text: line };
      }).filter((it) => it.text.length >= 12);

      if (!items.length) {
        out.textContent = "Bitte mindestens eine Zeile mit >= 12 Zeichen Text eingeben.";
        return;
      }
      out.textContent = "Batch-Prüfung über EU-TEE (reax-1.5) läuft...";
      const res = await fetch("/api/workspace/batch-scan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ client_folder_id: folderId, lang: "de", items }),
      });
      if (res.ok) {
        window.location.reload();
      } else {
        const err = await res.json().catch(() => ({}));
        out.textContent = err.detail || "Batch-Prüfung fehlgeschlagen.";
      }
    });
  }
})();
