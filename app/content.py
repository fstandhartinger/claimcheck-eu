from __future__ import annotations

from typing import Any

# Verified primary-source facts only (per AGENTS.d/public-voice.md & research #16)
# Directive (EU) 2024/825 (EmpCo) applies from 27 September 2026 (European Commission).
# Distinct from the separate Green Claims Directive proposal COM(2023) 166.

EXAMPLES: dict[str, dict[str, str]] = {
    "de_high_risk": {
        "label": "Beispiel: Bio-Sneaker (Hochrisiko)",
        "lang": "de",
        "text": (
            "Unser neuer UrbanLeaf Sneaker ist 100 % klimaneutral dank zertifizierter Waldschutz-Kompensation. "
            "Hergestellt als rundum nachhaltiger, umweltfreundlicher Schuh für ein grünes Gewissen. "
            "Ausgezeichnet mit unserem eigenen GreenChoice-Öko-Siegel. "
            "Bis 2030 werden wir komplett emissionsfrei produzieren."
        ),
    },
    "de_balanced": {
        "label": "Beispiel: Differenziert & belegorientiert",
        "lang": "de",
        "text": (
            "Die Faltschachtel dieses Artikels besteht zu 85 % aus Altpapier (FSC-Mix-zertifiziert, Lizenznummer FSC-C000000) "
            "und ist im Altpapier recycelbar. Der Artikel selbst wird in Portugal gefertigt und wiegt 420 g. "
            "Das Netzteil ist modular austauschbar; Ersatzteile halten wir 5 Jahre lang bereit."
        ),
    },
    "de_klimaneutral": {
        "label": "Beispiel: Klimaneutraler Versand & Eigen-Siegel",
        "lang": "de",
        "text": (
            "Wir liefern jedes Paket 100 % CO2-neutral durch Ausgleich über Klimaschutzprojekte. "
            "Alle Produkte tragen unser hauseigenes EcoStar-Nachhaltigkeitssiegel für umweltbewusste Qualität. "
            "Nachhaltig verpackt für eine bessere Zukunft."
        ),
    },
    "en_high_risk": {
        "label": "Example: Eco Sneaker Copy (High Risk)",
        "lang": "en",
        "text": (
            "Our UrbanLeaf Sneaker is 100% climate neutral through verified carbon offset projects. "
            "Built as an eco-friendly, green, and fully sustainable everyday shoe. "
            "Proudly carrying our in-house EcoTrust sustainability badge. "
            "We will be net-zero across our entire supply chain by 2030."
        ),
    },
    "en_balanced": {
        "label": "Example: Scoped Factual Copy",
        "lang": "en",
        "text": (
            "The outer shipping box uses 85% post-consumer recycled cardboard (FSC Mix certified, licence code on pack). "
            "The housing weighs 420 g and uses replaceable Torx screws for battery serviceability."
        ),
    },
}

EMPCO_CRITERIA: dict[str, dict[str, Any]] = {
    "offsetting_neutrality": {
        "code": "RL (EU) 2024/825, Anhang I Nr. 4c",
        "code_en": "Directive (EU) 2024/825, Annex I No. 4c",
        "title_de": "Klimaneutralität / CO2-Reduktion auf Kompensationsbasis",
        "title_en": "GHG neutrality / reduction claim based on offsetting",
        "proof_de": "Kompensationsbasierte Neutralitäts-Claims für Produkte sind nach Anhang I Nr. 4c pauschal unzulässig; zulässig sind nur klar getrennte Angaben zu echten Lebenszyklus-Reduktionen oder finanziellen Beiträgen außerhalb der Wertschöpfungskette ohne Neutralitätsversprechen.",
        "proof_en": "Product-level neutral/reduced/positive GHG impact claims based on emissions offsetting are blacklisted under Annex I No. 4c. Separate factual disclosures of actual lifecycle reductions or external climate contributions without neutrality claims.",
        "checklist_de": [
            "Begriffe wie „klimaneutral“, „CO2-neutral“ oder „klimapositiv“ für das Produkt streichen, wenn sie auf Kompensation beruhen.",
            "Stattdessen konkrete, gemessene Einsparungen im eigenen Produktlebenszyklus nennen (inkl. Scope & Messmethode).",
            "Finanzielle Beiträge zu Klimaschutzprojekten getrennt und ohne Neutralitätswirkung darstellen.",
        ],
        "checklist_en": [
            "Remove product-level 'climate neutral', 'carbon neutral', or 'climate positive' wording if reliant on offsets.",
            "Replace with measured lifecycle emissions reductions specifying exact scope and methodology.",
            "Disclose external climate project funding separately without claiming product neutrality.",
        ],
    },
    "generic_claim": {
        "code": "RL (EU) 2024/825, Anhang I Nr. 4a",
        "code_en": "Directive (EU) 2024/825, Annex I No. 4a",
        "title_de": "Allgemeine Umweltaussage ohne anerkannte hervorragende Umweltleistung",
        "title_en": "Generic environmental claim without recognised excellent environmental performance",
        "proof_de": "Nachweis einer anerkannten hervorragenden Umweltleistung (z. B. EU-Ecolabel, Blauer Engel / Typ-I-Umweltzeichen nach EN ISO 14024 oder einschlägige EU-Bestleistung) ODER präzise Konkretisierung direkt im selben Medium.",
        "proof_en": "Recognised excellent environmental performance (e.g. EU Ecolabel, EN ISO 14024 Type I ecolabel, or top EU environmental performance) OR clear, prominent specification directly on the same medium.",
        "checklist_de": [
            "Pauschale Wörter („nachhaltig“, „umweltfreundlich“, „grün“, „öko“) durch eine konkrete, messbare Eigenschaft ersetzen.",
            "Konkretisierung klar und hervorgehoben im selben Medium (nicht erst im Footer oder PDF) platzieren.",
            "Für die konkrete Eigenschaft prüfbare Belege (Materialzertifikat, Prüfbericht, Lebenszyklusdaten) vorhalten.",
        ],
        "checklist_en": [
            "Replace vague labels ('sustainable', 'eco-friendly', 'green') with one specific, measurable product attribute.",
            "Place the concrete qualification prominently on the same medium (not buried in a footnote or separate page).",
            "Retain verifiable product-specific evidence (test report, certificate, lifecycle data) for legal sign-off.",
        ],
    },
    "sustainability_label": {
        "code": "RL (EU) 2024/825, Anhang I Nr. 2a",
        "code_en": "Directive (EU) 2024/825, Annex I No. 2a",
        "title_de": "Nachhaltigkeitssiegel ohne Zertifizierungssystem / Behördenbasis",
        "title_en": "Sustainability label not based on a certification scheme or public authority",
        "proof_de": "Nachweis, dass das Siegel entweder von staatlichen Stellen eingeführt wurde oder auf einem transparenten Zertifizierungssystem mit unabhängiger Drittprüfung (Art. 2 lit. r UGP-RL) beruht.",
        "proof_en": "Proof that the label is established by public authorities or backed by an open, transparent third-party certification scheme (Art. 2(r) UCPD).",
        "checklist_de": [
            "Eigene, selbst gestaltete Öko-/Nachhaltigkeits-Badges ohne unabhängige Drittzertifizierung entfernen.",
            "Nur anerkannte Dritt-Siegel (inkl. gültiger Lizenz-/Prüfnummer und Geltungsbereich) verwenden.",
            "Prüfen, ob das Zertifikat für das konkrete Produkt bzw. die aktuelle Charge gültig ist.",
        ],
        "checklist_en": [
            "Remove self-created or in-house eco/sustainability badges lacking independent third-party certification.",
            "Display only recognised third-party schemes with valid licence ID and defined scope.",
            "Verify certificate validity for the exact SKU and production period before publishing.",
        ],
    },
    "future_commitment": {
        "code": "RL (EU) 2024/825, Art. 6 Abs. 2 lit. d UGP-RL",
        "code_en": "Directive (EU) 2024/825, Art. 6(2)(d) UCPD",
        "title_de": "Zukunftsbezogene Umweltaussage ohne öffentlichen Umsetzungsplan",
        "title_en": "Future environmental performance claim without verifiable implementation plan",
        "proof_de": "Öffentlich zugänglicher, detaillierter und realistischer Umsetzungsplan mit messbaren, zeitgebundenen Zwischenzielen, Ressourcenplanung sowie regelmäßiger Überprüfung durch einen unabhängigen Dritten (Ergebnisse für Verbraucher einsehbar).",
        "proof_en": "Publicly available, detailed, realistic implementation plan with measurable time-bound targets, allocated resources, and regular independent third-party verification accessible to consumers.",
        "checklist_de": [
            "Zukunftsziele („bis 2030 klimaneutral / emissionsfrei“) direkt mit dem öffentlichen Umsetzungsplan verlinken.",
            "Prüfen, ob messbare Zwischenziele, Budget/Ressourcen und ein unabhängiger Drittprüfer dokumentiert sind.",
            "Ohne verifizierten Plan die Zukunfts-Aussage bis zur Rechtsfreigabe aus Werbetexten entfernen.",
        ],
        "checklist_en": [
            "Link future targets ('net-zero by 2030') directly to a public, detailed implementation plan.",
            "Confirm measurable interim milestones, committed resources, and an independent third-party verifier.",
            "Hold the claim from ad/shop copy until counsel confirms the plan and verification trail.",
        ],
    },
    "partial_or_legal_requirement": {
        "code": "RL (EU) 2024/825, Anhang I Nr. 4b / 10a",
        "code_en": "Directive (EU) 2024/825, Annex I No. 4b / 10a",
        "title_de": "Teil-Aussage als Gesamtprodukt oder gesetzliche Pflicht als Besonderheit",
        "title_en": "Partial-aspect claim presented as whole product or legal duty as distinctive feature",
        "proof_de": "Klare Eingrenzung auf den betroffenen Produktteil (z. B. nur Verpackung, nicht Gesamtprodukt) sowie Prüfung, dass die beworbene Eigenschaft über gesetzliche Mindestanforderungen (z. B. Stoffverbote) hinausgeht.",
        "proof_en": "Explicit scope limitation to the actual component (e.g. outer box only, not whole product) and confirmation that the claim goes beyond statutory EU/national requirements.",
        "checklist_de": [
            "Geltungsbereich exakt benennen (z. B. „Faltschachtel aus 85 % Altpapier“ statt „nachhaltiges Produkt“).",
            "Prüfen, ob gesetzlich ohnehin vorgeschriebene Standards (z. B. FCKW-frei, gesetzliche Gewährleistung) als Besonderheit beworben werden.",
            "Materialanteil und Bezugsgröße (Gewicht/Volumen) transparent angeben.",
        ],
        "checklist_en": [
            "Scope the claim to the exact component (e.g. 'shipping carton uses 85% recycled paper' rather than 'sustainable product').",
            "Verify the advertised feature is not already mandatory under EU or national law.",
            "Specify exact material share and measurement basis (weight/volume).",
        ],
    },
    "other_or_factual": {
        "code": "Sachliche Produktangabe (niedriges EmpCo-Risiko)",
        "code_en": "Factual product statement (low EmpCo risk)",
        "title_de": "Konkrete, sachliche oder eingegrenzte Angabe",
        "title_en": "Specific, factual, or clearly scoped statement",
        "proof_de": "Reguläre Nachweisbarkeit der faktischen Angabe (z. B. Lieferanten-Spezifikation, gültige Zertifikatsnummer) für interne Dokumentation vorhalten.",
        "proof_en": "Maintain standard factual substantiation (supplier spec, active licence number) in internal product documentation.",
        "checklist_de": [
            "Prüfen, ob genannte Zahlen/Prozentwerte und Zertifikatsnummern mit der aktuellen Lieferanten-Spezifikation übereinstimmen.",
            "Im Kontext prüfen, dass angrenzende Überschriften oder Badges die Aussage nicht unzulässig verallgemeinern.",
        ],
        "checklist_en": [
            "Verify stated percentages, weights, and licence numbers against current supplier specifications.",
            "Check nearby headlines and badges so they do not over-generalise this factual statement.",
        ],
    },
}

COMPETITOR_ROWS_DE: list[dict[str, str]] = [
    {
        "name": "ClaimCheck EU (dieses Tool)",
        "price": "0 € Sofort-Check · 29 €/Mo Shop · 79 €/Mo Agentur (netto)",
        "self_serve": "Ja — ohne Login sofort starten",
        "agency": "Multi-Client-Workspaces, CSV/CMS-Export & Prüfprotokoll",
        "privacy": "EU-TEE Verarbeitung (reax-1.5), Zero-Retention für Prüftexte",
        "highlight": "1",
    },
    {
        "name": "GreenClaims Scanner",
        "price": "Pro 29 €/Mo · Business 79 €/Mo zzgl. USt. (Stand 11/2026)",
        "self_serve": "Ja — Web-Scanner mit Plan-Limits",
        "agency": "Business-Plan mit 5 Sites & API; ohne Agentur-Freigabe-Queue",
        "privacy": "Standard-Cloud-Scanner (kein EU-TEE-Nachweis genannt)",
        "highlight": "0",
    },
    {
        "name": "Adclear",
        "price": "Keine öffentlichen Preise (Enterprise / Demo-Wall)",
        "self_serve": "Nein — Demo-Buchung & mehrwöchiges Pilotprojekt",
        "agency": "Fokus auf reguliertes Finanzmarketing (UK/EU)",
        "privacy": "Enterprise-Onboarding nach Demo",
        "highlight": "0",
    },
]

COMPETITOR_ROWS_EN: list[dict[str, str]] = [
    {
        "name": "ClaimCheck EU (this tool)",
        "price": "€0 instant check · €29/mo Shop · €79/mo Agency (excl. VAT)",
        "self_serve": "Yes — instant zero-login scan above the fold",
        "agency": "Multi-client workspaces, CSV/CMS export & review log",
        "privacy": "EU-TEE processing (reax-1.5), zero-retention for scanned copy",
        "highlight": "1",
    },
    {
        "name": "GreenClaims Scanner",
        "price": "Pro €29/mo · Business €79/mo excl. VAT (observed Nov 2026)",
        "self_serve": "Yes — web scanner with tiered scan limits",
        "agency": "Business plan covers 5 sites & API; no multi-client sign-off queue",
        "privacy": "Standard cloud scanner (no EU-TEE attestation published)",
        "highlight": "0",
    },
    {
        "name": "Adclear",
        "price": "No public pricing (demo-gated enterprise sales)",
        "self_serve": "No — sales demo & multi-week pilot",
        "agency": "Built primarily for regulated financial marketing compliance",
        "privacy": "Enterprise onboarding after demo",
        "highlight": "0",
    },
]

HOME_FAQS_DE: list[dict[str, str]] = [
    {
        "q": "Ist der ClaimCheck EU Report eine Rechtsberatung?",
        "a": "Nein. ClaimCheck EU ist ein technisches Vorprüf- und Workflow-Werkzeug für Marketing, E-Commerce und Agenturen. Es markiert potenziell kritische Umweltaussagen mit kalibrierten Risiko-Wahrscheinlichkeiten und EmpCo-Kriterien, damit Rechtsabteilung oder Kanzlei gezielt prüfen können. Die finale Freigabe liegt immer bei einem Menschen.",
    },
    {
        "q": "Was ist der Unterschied zwischen EU-EmpCo (2024/825) und der Green-Claims-Richtlinie?",
        "a": "Die EmpCo-Richtlinie (RL (EU) 2024/825 zur Stärkung der Verbraucher für den ökologischen Wandel) ist geltendes EU-Recht und ab 27. September 2026 anzuwenden — sie ergänzt die schwarze Liste der UGP-Richtlinie (u. a. Verbot kompensationsbasierter Klimaneutralitäts-Claims, allgemeiner Umweltaussagen ohne Nachweis und nicht zertifizierter Eigen-Siegel). Der separate Green-Claims-Richtlinienvorschlag (COM(2023) 166) ist ein eigenständiges Gesetzgebungsverfahren und wird von ClaimCheck EU sauber getrennt behandelt.",
    },
    {
        "q": "Werden meine Produkttexte oder Shop-Seiten gespeichert?",
        "a": "Nein. Im kostenlosen Sofort-Check und bei Einzelprüfungen gilt Zero-Retention: Eingereichte Produkttexte und abgerufene URL-Inhalte werden ausschließlich im Arbeitsspeicher für die EU-TEE-Auswertung mit reax-1.5 verarbeitet und nicht in Datenbanken, Logs oder für KI-Training gespeichert.",
    },
    {
        "q": "Wie unterscheidet sich ClaimCheck EU von einem einfachen Keyword-Filter?",
        "a": "Reine Wortlisten schlagen auch bei sachlich zulässigen Angaben Alarm („Faltschachtel aus 85 % FSC-Mix-Altpapier“). ClaimCheck EU kombiniert eine deterministische EmpCo-Segmentierung mit dem EU-TEE-Entscheidungsmodell reax-1.5: Jeder Fund erhält eine kalibrierte Risiko-Wahrscheinlichkeit, das konkrete EmpCo-Kriterium, den fehlenden Beleg-Typ und eine exportierbare Prüfliste.",
    },
    {
        "q": "Wie funktioniert die Kündigung im Shop- oder Agentur-Plan?",
        "a": "Beide Pläne (29 €/Monat netto Shop, 79 €/Monat netto Agentur) laufen über Stripe Checkout als monatliches Abo ohne Mindestlaufzeit und sind jederzeit zum Ende des Abrechnungszeitraums kündbar. B2B-Kunden mit gültiger USt-IdNr. erhalten eine ordnungsgemäße Rechnung mit automatischer Steuerprüfung.",
    },
]

HOME_FAQS_EN: list[dict[str, str]] = [
    {
        "q": "Is ClaimCheck EU legal advice or a compliance certificate?",
        "a": "No. ClaimCheck EU is a preflight and review-workflow tool for e-commerce operations and agencies. It flags risky environmental claims with calibrated probabilities, Directive (EU) 2024/825 references, and missing evidence types so legal counsel can review faster. Final sign-off always stays with a human reviewer.",
    },
    {
        "q": "How does Directive (EU) 2024/825 (EmpCo) differ from the Green Claims proposal?",
        "a": "Directive (EU) 2024/825 (Empowering Consumers for the Green Transition, EmpCo) is adopted EU law applying from 27 September 2026. It amends the Unfair Commercial Practices Directive (UCPD) to blacklist offset-based neutrality claims, unsubstantiated generic environmental claims, and uncertified sustainability labels. The separate Green Claims Directive proposal (COM(2023) 166) is a distinct legislative track and is never conflated here.",
    },
    {
        "q": "Do you store or train on my product copy or shop URLs?",
        "a": "No. Submitted copy and fetched page text are processed in memory under zero-retention using Decision Models' reax-1.5 EU-TEE endpoint. Copy is never written to application logs, stored in anonymous scans, or used for model training.",
    },
    {
        "q": "How does the €29 Shop or €79 Agency subscription work?",
        "a": "Both plans bill monthly via Stripe Checkout (excl. VAT, with automatic EU VAT / Reverse Charge handling via VAT ID). Cancel anytime before the next billing period. Agency plans include multi-client workspaces, batch CSV/CMS export, and structured review status logs.",
    },
]

SEO_PAGES: dict[str, dict[str, Any]] = {
    "/de/greenwashing-check-webseite": {
        "lang": "de",
        "default_tab": "url",
        "default_example": "de_high_risk",
        "title": "Greenwashing-Check für Webseiten & Online-Shops (EU-EmpCo 2026) | ClaimCheck EU",
        "description": "Kostenloser Online-Greenwashing-Check für Shop-URLs & Produktseiten nach EU-Richtlinie 2024/825 (EmpCo). Sofortiger Claim-für-Claim-Report ohne Login — EU-TEE Zero-Retention.",
        "h1": "Kostenloser Greenwashing-Check für Webseiten & Online-Shops",
        "eyebrow": "EU-EmpCo-Vorprüfung · Online-Scanner ohne Login",
        "lead": (
            "Einfach Shop-URL eingeben oder Produkttext einfügen: ClaimCheck EU prüft Ihre Webseite in Sekunden "
            "auf abmahngefährdete Umweltaussagen nach geltender EU-EmpCo-Richtlinie (EU) 2024/825 — mit Ampel, "
            "Fundstelle, fehlendem Beleg-Typ und CSV-Prüfliste."
        ),
        "sections": [
            {
                "h2": "Warum Online-Shops ihre Produktseiten 2026 systematisch vorprüfen müssen",
                "body": (
                    "Seit dem 27. September 2026 gilt die EU-EmpCo-Richtlinie (RL (EU) 2024/825) überall im EU-Verbrauchergeschäft. "
                    "Sie verschärft die schwarze Liste der UGP-Richtlinie erheblich: Pauschale Begriffe wie „nachhaltig“, „grün“ oder "
                    "„umweltfreundlich“, Produkt-Claims wie „klimaneutral durch Kompensation“ sowie eigene Öko-Badges ohne unabhängige "
                    "Zertifizierung sind regelmäßig unzulässig. Gerade in Online-Shops mit Hunderten Produktseiten, Kategorie-Bannern "
                    "und Checkout-Hinweisen („klimaneutraler Versand“) schlummern schnell Dutzende Alt-Formulierungen."
                ),
            },
            {
                "h2": "Was der Webseiten-Check auf jeder Shop-URL automatisch prüft",
                "bullets": [
                    "Allgemeine Umweltaussagen (Anhang I Nr. 4a): „umweltfreundlich“, „öko“, „grün“, „nachhaltig“ ohne direkte Konkretisierung oder anerkanntes Typ-I-Umweltzeichen.",
                    "Kompensations-Claims (Anhang I Nr. 4c): „klimaneutral“, „CO2-neutral“, „klimapositiv“ auf Basis von Ausgleichsprojekten.",
                    "Nachhaltigkeitssiegel (Anhang I Nr. 2a): Selbst gestaltete Badges oder Haus-Siegel ohne drittzertifiziertes System.",
                    "Teil- vs. Gesamtprodukt (Anhang I Nr. 4b): Wenn sich die Umweltangabe nur auf die Verpackung bezieht, aber wie eine Aussage zum Gesamtprodukt klingt.",
                    "Zukunftsversprechen (Art. 6 Abs. 2 lit. d UGP-RL): „Bis 2030 klimaneutral“ ohne verlinkten, öffentlichen und drittgeprüften Umsetzungsplan.",
                ],
            },
            {
                "h2": "Ablauf für E-Commerce-Verantwortliche & Shop-Agenturen (Shopify, Shopware, WooCommerce)",
                "body": (
                    "Starten Sie oben mit einem kostenlosen URL-Scan oder 3 Textprüfungen ohne Registrierung. Exportieren Sie den "
                    "Claim-für-Claim-Report direkt als CSV oder Markdown-Prüfprotokoll für Redaktion und Rechtsfreigabe. "
                    "Im Agentur-Plan (79 €/Mo netto) verwalten Sie mehrere Kunden-Shops in getrennten Workspaces und prüfen Produktkataloge "
                    "vor jedem Kampagnen-Launch in Serie — verarbeitet in der EU-TEE (reax-1.5) mit Zero-Retention."
                ),
            },
        ],
        "faqs": [
            {
                "q": "Kann ich jede öffentliche Produkt- oder Kategorie-URL scannen?",
                "a": "Ja. Geben Sie einfach die öffentliche https://-Adresse einer Produktseite, Startseite oder Landingpage ein. ClaimCheck EU liest die sichtbaren Produkt- und Werbetexte sicher aus (ohne Login-Bereiche zu umgehen) und prüft die gefundenen Umweltaussagen direkt gegen EU-EmpCo 2024/825.",
            },
            {
                "q": "Wie unterscheidet sich der Check von einer anwaltlichen Prüfung?",
                "a": "ClaimCheck EU ersetzt keine Rechtsberatung, sondern spart Redaktion und Kanzlei stundenlange manuelle Sichtung: Kritische Fundstellen werden mit Risiko-Wahrscheinlichkeit und EmpCo-Kriterium vorsortiert, damit die Rechtsfreigabe fokussiert erfolgen kann.",
            },
            {
                "q": "Was kostet die laufende Prüfung für meinen Shop oder meine Agentur?",
                "a": "1 URL-Scan oder 3 Produkttext-Checks sind ohne Login kostenlos. Für laufende Katalog- und Kampagnenprüfungen kostet der Shop-Plan 29 €/Monat netto (500 Seiten/Texte) und der Agentur-Plan 79 €/Monat netto (Multi-Client-Workspaces, 2.500 Seiten/Texte, CSV/CMS-Export).",
            },
        ],
    },
    "/de/empco-richtlinie-pruefen": {
        "lang": "de",
        "default_tab": "text",
        "default_example": "de_high_risk",
        "title": "EU-EmpCo-Richtlinie (2024/825) prüfen: Welche Umweltaussagen 2026 riskant sind | ClaimCheck EU",
        "description": "Praxis-Guide & kostenloser Sofort-Scanner zur EU-EmpCo-Richtlinie (EU) 2024/825. Saubere Trennung zur Green-Claims-Vorlage, Anhang-I-Verbote & Checkliste für Marketing.",
        "h1": "EU-EmpCo-Richtlinie (EU) 2024/825 prüfen: Welche Umweltaussagen 2026 abmahngefährdet sind",
        "eyebrow": "Praxis-Leitfaden & Sofort-Check · RL (EU) 2024/825",
        "lead": (
            "Die EU-Richtlinie 2024/825 (EmpCo) ändert das Wettbewerbsrecht (UGP-RL / UWG) für Produkttexte, "
            "Verpackungen und Online-Werbung ab 27. September 2026. Prüfen Sie Ihre Texte direkt hier gegen die "
            "zentralen EmpCo-Tatbestände — sauber getrennt vom separaten Green-Claims-Richtlinienvorschlag."
        ),
        "sections": [
            {
                "h2": "Wichtige Abgrenzung: EmpCo (RL (EU) 2024/825) vs. Green-Claims-Vorschlag",
                "body": (
                    "In vielen Artikeln werden zwei Rechtsakte vermischt. EmpCo — die Richtlinie (EU) 2024/825 "
                    "„zur Stärkung der Verbraucher für den ökologischen Wandel“ — ist bereits verabschiedet und ab "
                    "27. September 2026 verbindlich anzuwenden. Sie fügt neue Per-se-Verbote in Anhang I der "
                    "UGP-Richtlinie ein. Der separate Entwurf einer „Green Claims Directive“ (COM(2023) 166) ist dagegen "
                    "ein eigenständiges Gesetzgebungsverfahren. ClaimCheck EU prüft Ihre Texte gezielt anhand der "
                    "geltenden EmpCo-Kriterien der RL (EU) 2024/825."
                ),
            },
            {
                "h2": "Die 5 häufigsten EmpCo-Risiken in Produkttexten & Online-Werbung",
                "bullets": [
                    "Anhang I Nr. 4c — Kompensations-Neutralität: Aussagen, ein Produkt habe wegen Treibhausgas-Kompensation eine neutrale, verringerte oder positive Umweltauswirkung (z. B. „klimaneutraler Artikel“).",
                    "Anhang I Nr. 4a — Allgemeine Umweltaussagen: Unspezifische Begriffe („umweltfreundlich“, „grün“, „ökologisch“, „nachhaltig“) ohne nachweisbare anerkannte hervorragende Umweltleistung oder präzise Konkretisierung im selben Medium.",
                    "Anhang I Nr. 2a — Nachhaltigkeitssiegel: Verwendung eines Nachhaltigkeitssiegels, das nicht auf einem Zertifizierungssystem beruht oder nicht von staatlichen Stellen festgesetzt wurde.",
                    "Anhang I Nr. 4b & 10a — Geltungsbereich & Selbstverständlichkeiten: Umweltclaim für das gesamte Produkt, obwohl nur die Verpackung betroffen ist, oder Werbung mit gesetzlichen Pflichten.",
                    "Art. 6 Abs. 2 lit. d UGP-RL — Zukunfts-Claims: Versprechen künftiger Umweltleistung („net-zero 2030“) ohne öffentlichen, realistischen Umsetzungsplan und regelmäßige unabhängige Drittprüfung.",
                ],
            },
            {
                "h2": "Sauberer Vorprüf-Prozess statt pauschaler KI-Freigabe",
                "body": (
                    "Kein KI-Tool kann im Alleingang prüfen, ob Ihre Lieferantenzertifikate echt sind oder nationale "
                    "Rechtsprechung im Einzelfall abdeckt. Deshalb liefert ClaimCheck EU bewusst keinen pauschalen "
                    "„100 %-rechtssicher“-Stempel, sondern eine dokumentierte Vorprüf-Liste mit kalibrierten "
                    "Wahrscheinlichkeiten (reax-1.5 EU-TEE), konkretem EmpCo-Bezug und fehlendem Beleg-Typ für die "
                    "finale menschliche bzw. anwaltliche Freigabe."
                ),
            },
        ],
        "faqs": [
            {
                "q": "Ab wann gilt die EU-EmpCo-Richtlinie 2024/825?",
                "a": "Laut Europäischer Kommission ist die Richtlinie (EU) 2024/825 ab dem 27. September 2026 in den Mitgliedstaaten anzuwenden. Betroffen sind auch bereits bestehende Produktseiten und Verpackungstexte im laufenden Verkauf.",
            },
            {
                "q": "Darf man gar nicht mehr mit Nachhaltigkeit werben?",
                "a": "Doch — konkrete, belegbare und eindeutig eingegrenzte Aussagen bleiben möglich (z. B. „Versandkarton aus 85 % Altpapier, FSC-Mix-zertifiziert“). Risiko entsteht vor allem bei pauschalen Schlagwörtern, unzertifizierten Eigen-Siegeln und kompensationsbasierter „Klimaneutralität“.",
            },
            {
                "q": "Für wen lohnt sich der Shop- oder Agentur-Plan?",
                "a": "Sobald Sie mehr als einzelne Texte prüfen — etwa komplette Shop-Kategorien, Produktfeeds, Newsletter-Kampagnen oder mehrere Kundenmandate — spart die strukturierte Vorprüf-Queue (29 €/Mo Shop bzw. 79 €/Mo Agentur netto) erhebliche Abstimmungszeit vor der Rechtsfreigabe.",
            },
        ],
    },
    "/eu-green-claims-checker": {
        "lang": "en",
        "default_tab": "text",
        "default_example": "en_high_risk",
        "title": "Free EU Green Claims & Directive 2024/825 (EmpCo) Copy Preflight Checker | ClaimCheck EU",
        "description": "Free instant preflight checker for EU Directive 2024/825 (EmpCo). Scan product copy or shop URLs for greenwashing risks, offset neutrality claims & uncertified eco badges — EU-TEE zero retention.",
        "h1": "Free EU Green Claims & Directive 2024/825 (EmpCo) Copy Preflight Checker",
        "eyebrow": "EU Directive 2024/825 (EmpCo) · Instant Zero-Login Scanner",
        "lead": (
            "Paste product copy or scan a live shop URL in seconds. ClaimCheck EU flags high-risk environmental "
            "statements under Directive (EU) 2024/825 using EU-TEE decision model reax-1.5 — returning calibrated risk "
            "probabilities, exact legal anchors, missing proof types, and an exportable CSV/Markdown review checklist."
        ),
        "sections": [
            {
                "h2": "Built for EU Directive (EU) 2024/825 — clearly separated from the Green Claims proposal",
                "body": (
                    "Directive (EU) 2024/825 (Empowering Consumers for the Green Transition, 'EmpCo') applies from "
                    "27 September 2026 across the EU single market. It adds strict blacklist items to the Unfair Commercial "
                    "Practices Directive (UCPD), banning offset-based product 'climate neutral' claims, unsubstantiated generic "
                    "environmental terms ('eco-friendly', 'green', 'sustainable'), and self-created sustainability badges without "
                    "third-party certification. ClaimCheck EU evaluates copy against adopted Directive 2024/825 criteria and "
                    "never conflates it with the separate Green Claims legislative proposal (COM(2023) 166)."
                ),
            },
            {
                "h2": "What every ClaimCheck EU preflight report includes",
                "bullets": [
                    "Claim-by-claim traffic light (High Risk / Missing Evidence / Low Risk) with calibrated probabilities from reax-1.5 (EU-TEE).",
                    "Exact source highlight in your copy so editors and counsel jump directly to the risky phrasing.",
                    "Specific Directive (EU) 2024/825 anchor (Annex I No. 2a, 4a, 4b, 4c, 10a, or Art. 6(2)(d) UCPD).",
                    "Required substantiation checklist (certification scheme, lifecycle scope, public implementation plan) plus safer-wording prompts.",
                    "One-click CSV and Markdown review log export for Shopify/CMS workflows and legal sign-off.",
                ],
            },
            {
                "h2": "Transparent self-serve pricing without enterprise demo walls",
                "body": (
                    "Start with 1 free URL scan or 3 product-copy checks right above — no signup required. "
                    "Upgrade in one click via Stripe Checkout to the Shop Plan (€29/month excl. VAT, up to 500 checks/month) "
                    "or Agency Plan (€79/month excl. VAT, multi-client workspaces, 2,500 checks/month, CSV/CMS export & review status logs). "
                    "Note: ClaimCheck EU is a preflight workflow tool, not legal advice; final approval always remains with human reviewers and legal counsel."
                ),
            },
        ],
        "faqs": HOME_FAQS_EN,
    },
    "/de/klimaneutral-werbung-pruefen": {
        "lang": "de",
        "default_tab": "text",
        "default_example": "de_klimaneutral",
        "title": "Klimaneutral-Werbung & Nachhaltigkeitssiegel prüfen (EU-EmpCo Anhang I Nr. 4c & 2a) | ClaimCheck EU",
        "description": "Prüfen Sie „klimaneutral“, „CO2-neutral“, Kompensations-Claims und eigene Öko-Siegel kostenlos gegen EU-EmpCo 2024/825. Sofortiger Report mit Formulierungshinweisen.",
        "h1": "„Klimaneutral“-Werbung & Nachhaltigkeitssiegel vor Veröffentlichung prüfen",
        "eyebrow": "Spezial-Check · Anhang I Nr. 4c (Kompensation) & Nr. 2a (Siegel)",
        "lead": (
            "Werbung mit „klimaneutral“, „CO2-neutral“ oder hauseigenen Öko-Badges gehört 2026 zu den größten "
            "Abmahnfallen im DACH-E-Commerce. Prüfen Sie Ihre Produkt- und Versandtexte sofort auf kritische "
            "Kompensations-Claims und nicht zertifizierte Siegel."
        ),
        "sections": [
            {
                "h2": "Warum „klimaneutral durch Kompensation“ nach EU-EmpCo besonders kritisch ist",
                "body": (
                    "Anhang I Nr. 4c der Richtlinie (EU) 2024/825 verbietet ausdrücklich die Behauptung, ein Produkt habe "
                    "aufgrund der Kompensation von Treibhausgasemissionen eine neutrale, verringerte oder positive "
                    "Auswirkung auf die Umwelt. Das betrifft typische Shop-Formulierungen wie „100 % klimaneutraler Sneaker "
                    "dank Waldschutz-Ausgleich“ oder „CO2-neutrales Produkt durch Klimazertifikate“ — unabhängig davon, "
                    "wie prominent das Kompensationsprojekt auf einer Unterseite erklärt wird."
                ),
            },
            {
                "h2": "Selbst gestaltete Nachhaltigkeits-Badges: Das Ende von Eigen-Siegeln (Anhang I Nr. 2a)",
                "body": (
                    "Viele Online-Shops und Marken nutzen eigene Icons wie „EcoChoice“, „Green Standard“ oder "
                    "„100 % nachhaltig geprüft“. Nach Anhang I Nr. 2a ist die Anbringung eines Nachhaltigkeitssiegels "
                    "unzulässig, wenn es weder von staatlichen Stellen festgesetzt wurde noch auf einem transparenten "
                    "Zertifizierungssystem mit unabhängiger Drittprüfung basiert. ClaimCheck EU erkennt solche "
                    "Siegel- und Zertifizierungs-Claims direkt im Text und markiert den fehlenden Nachweistyp."
                ),
            },
            {
                "h2": "Sicherere Alternativen für Marketing & Produktseiten (Checkliste für die Rechtsfreigabe)",
                "bullets": [
                    "Statt „klimaneutrales Produkt“: Konkrete, gemessene Einsparung im eigenen Produktionsprozess mit Bezugsgröße nennen (z. B. „Strombedarf am Werkstandort X zu 100 % aus Herkunftsnachweisen“).",
                    "Statt „CO2-Ausgleich = neutral“: Finanzielle Förderung von Klimaschutzprojekten klar als zusätzlichen Beitrag ohne Neutralitätswirkung darstellen.",
                    "Statt Eigen-Siegel: Nur gültige Dritt-Zertifikate (z. B. EU-Ecolabel, Blauer Engel, FSC mit Lizenznummer) exakt für den zertifizierten Produktteil verwenden.",
                ],
            },
        ],
        "faqs": [
            {
                "q": "Gilt das Kompensations-Verbot auch für „klimaneutraler Versand“?",
                "a": "Sobald eine Geschäftspraktik den Eindruck erweckt, ein Produkt oder eine Dienstleistung habe durch Kompensation eine neutrale oder positive Treibhausgas-Bilanz, greift Anhang I Nr. 4c. Formulieren Sie Versand-Beiträge besser sachlich über konkrete Maßnahmen oder getrennte Förderbeiträge und lassen Sie Standard-Banner rechtlich freigeben.",
            },
            {
                "q": "Erkennt ClaimCheck EU auch englische und deutsche Kompensations-Formulierungen?",
                "a": "Ja. Der Scanner prüft sowohl deutsche („klimaneutral“, „CO2-kompensiert“, „klimapositiv“, „Eigen-Siegel“) als auch englische Formulierungen („carbon neutral“, „climate positive“, „offsetting“, „eco badge“) mit reax-1.5 im EU-TEE-Modus.",
            },
        ],
    },
}
