# ClaimCheck EU — EU EmpCo (Directive 2024/825) Green Claims Preflight Scanner

Live URL: https://claimcheck.decisionmodels.io (legacy alias: https://greenclaims.app.mintapis.com)

Minimalist FastAPI + Jinja2 SSR web application for preflighting product copy, shop URLs, and ad copy against adopted **EU Directive (EU) 2024/825 (EmpCo)** (applying since 27 September 2026) using Decision Models `reax-1.5` (EU-TEE, zero-retention).

## Features
- **Above-the-fold zero-login instant check (DE + EN):** 3 product-copy checks & 1 public URL scan per 24h without signup.
- **No keyword blind spots:** Evaluates every deduplicated sentence (up to 12 free / 30 paid) directly via `reax-1.5` EU-TEE (3 typed questions per sentence in one `/v1/systemone` request) and transparently reports coverage (`checked / total`).
- **Claim-by-claim report & exports:** Unicode-safe inline highlighted copy, traffic lights, exact Directive (EU) 2024/825 legal anchors (distinguishing Annex I per-se prohibitions from claims needing substantiation), CSV (formula-safe), Markdown, and Print/PDF checklist export.
- **Self-Serve Stripe Checkout & Portal:** Shop Plan (€29/mo net, 500 checks, approval log) & Agency Plan (€79/mo net, 2,500 checks, multi-client folders, series batch scanner with inline findings), single-use checkout activation, email magic-link re-login, live subscription status verification, and 1-click cancellation via Stripe Customer Portal.
- **SEO & Legal:** Crawlable SSR HTML, JSON-LD (`SoftwareApplication` + `FAQPage`), `/sitemap.xml`, `/robots.txt`, 4 dedicated DE/EN high-intent SEO pages, Impressum (§ 5 DDG), full DSGVO Datenschutz, B2B AGB & integrated Art. 28 GDPR AVV/DPA.

## Disclaimer
ClaimCheck EU is a technical preflight and review-workflow tool aligned to EU Directive (EU) 2024/825 (distinct from the separate Green Claims Directive legislative proposal). It does not provide legal advice; human/legal sign-off is always required.
