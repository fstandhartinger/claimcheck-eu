# ClaimCheck EU — EU EmpCo (Directive 2024/825) Green Claims Preflight Scanner

Live URL: https://greenclaims.app.mintapis.com

Minimalist FastAPI + Jinja2 SSR web application for preflighting product copy, shop URLs, and ad copy against adopted **EU Directive (EU) 2024/825 (EmpCo)** using Decision Models `reax-1.5` (EU-TEE, zero-retention).

## Features
- **Above-the-fold zero-login instant check (DE + EN):** 1 public URL scan or 3 product-copy checks per 24h without signup.
- **Live `reax-1.5` EU-TEE scoring:** 3 typed questions per candidate claim (`risk_level` choice, `empco_category` choice, `missing_evidence` noul) in one `/v1/systemone` request with calibrated probabilities.
- **Claim-by-claim report & exports:** Inline highlighted copy, traffic light (High Risk / Evidence Missing / Low Risk), exact Directive (EU) 2024/825 legal anchor, missing substantiation checklist, CSV & Markdown export.
- **Self-Serve Stripe Checkout:** Shop Plan (€29/mo net, 500 checks) & Agency Plan (€79/mo net, 2,500 checks, multi-client workspaces, batch queue & CSV review log).
- **SEO & Legal:** Crawlable SSR HTML, JSON-LD (`SoftwareApplication` + `FAQPage`), `/sitemap.xml`, `/robots.txt`, 4 dedicated DE/EN high-intent SEO pages, Impressum (§ 5 DDG), Datenschutz (Zero-Retention), B2B AGB & AVV notice.

## Disclaimer
ClaimCheck EU is a technical preflight and review-workflow tool aligned to EU Directive (EU) 2024/825 (distinct from the separate Green Claims Directive legislative proposal). It does not provide legal advice; human/legal sign-off is always required.
