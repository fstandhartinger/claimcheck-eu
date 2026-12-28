from __future__ import annotations

from typing import Any

# Verified primary-source facts only (AGENTS.d/public-voice.md & research #16)
# Directive (EU) 2024/825 (EmpCo) applies since 27 September 2026 (European Commission).
# Distinct from the separate Green Claims Directive legislative proposal COM(2023) 166.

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
        "per_se_ban": True,
        "title_de": "Klimaneutralität / CO2-Reduktion auf Kompensationsbasis",
        "title_en": "GHG neutrality / reduction claim based on offsetting",
        "proof_de": "Per-se-Verbot nach Anhang I Nr. 4c — ein Kompensations-Zertifikat heilt diesen Claim für Produkte nicht. Zulässig sind nur klar getrennte Angaben zu echten Lebenszyklus-Reduktionen oder Förderbeiträgen ohne Neutralitätsversprechen.",
        "proof_en": "Per-se prohibition under Annex I No. 4c — an offset certificate does not make a product-level neutrality claim lawful. Separate factual disclosures of actual lifecycle reductions or external climate contributions without neutrality wording.",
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
        "per_se_ban": False,
        "title_de": "Allgemeine Umweltaussage ohne anerkannte hervorragende Umweltleistung",
        "title_en": "Generic environmental claim without recognised excellent environmental performance",
        "proof_de": "Nachweis einer anerkannten hervorragenden Umweltleistung (z. B. EU-Ecolabel, Blauer Engel / Typ-I-Umweltzeichen nach EN ISO 14024) ODER präzise Konkretisierung direkt im selben Medium.",
        "proof_en": "Recognised excellent environmental performance (e.g. EU Ecolabel, EN ISO 14024 Type I ecolabel) OR clear, prominent specification directly on the same medium.",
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
        "per_se_ban": True,
        "title_de": "Nachhaltigkeitssiegel ohne Zertifizierungssystem / Behördenbasis",
        "title_en": "Sustainability label not based on a certification scheme or public authority",
        "proof_de": "Per-se-Verbot für eigene / nicht zertifizierte Siegel nach Anhang I Nr. 2a. Erlaubt sind nur staatliche Siegel oder transparente Zertifizierungssysteme mit unabhängiger Drittprüfung (Art. 2 lit. r UGP-RL).",
        "proof_en": "Per-se prohibition for self-created or uncertified eco badges under Annex I No. 2a. Only public-authority labels or open, transparent third-party certification schemes (Art. 2(r) UCPD) are permitted.",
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
        "per_se_ban": False,
        "title_de": "Zukunftsbezogene Umweltaussage ohne öffentlichen Umsetzungsplan",
        "title_en": "Future environmental performance claim without verifiable implementation plan",
        "proof_de": "Öffentlich zugänglicher, detaillierter und realistischer Umsetzungsplan mit messbaren, zeitgebundenen Zwischenzielen, Ressourcenplanung sowie regelmäßiger Überprüfung durch einen unabhängigen Dritten.",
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
        "per_se_ban": False,
        "title_de": "Teil-Aussage als Gesamtprodukt oder gesetzliche Pflicht als Besonderheit",
        "title_en": "Partial-aspect claim presented as whole product or legal duty as distinctive feature",
        "proof_de": "Klare Eingrenzung auf den betroffenen Produktteil (z. B. nur Verpackung, nicht Gesamtprodukt) sowie Prüfung, dass die beworbene Eigenschaft über gesetzliche Mindestanforderungen hinausgeht.",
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
        "per_se_ban": False,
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

# Balanced, factual, primary-source verified comparison (observed Nov 2026)
COMPETITOR_ROWS_DE: list[dict[str, str]] = [
    {
        "name": "ClaimCheck EU (dieses Tool)",
        "price": "0 € Sofort-Check · 29 €/Mo Shop · 79 €/Mo Agentur (netto)",
        "scope": "500 (Shop) bzw. 2.500 (Agentur) Text-/URL-Prüfungen pro Monat; Satz-für-Satz-Prüfung ohne Keyword-Blindfleck",
        "workflow": "Multi-Client-Ordner & Serien-Batch (Agentur), Freigabe-Status, CSV-/Markdown-/Druck-Prüfliste",
        "privacy": "EU-TEE-Verarbeitung (reax-1.5), Zero-Retention für Prüftexte",
        "highlight": "1",
    },
    {
        "name": "GreenClaims Scanner (greenclaims-scanner.com)",
        "price": "Pro 29 €/Mo · Business 79 €/Mo zzgl. USt. (Preisliste 11/2026)",
        "scope": "Pro: bis 50 Scans/Tag, geplante Scans bis 100 Seiten, wöchentliches Monitoring; Business: 200 Scans/Tag, bis 500 Seiten/Scan, tägliches Monitoring, Dokument-Scans, 5 Sites, REST-API",
        "workflow": "PDF- & CSV-Berichte, geplantes Monitoring; Multi-Client-Freigabe-Status auf der Preisseite nicht angegeben",
        "privacy": "EU-TEE-Attestierung auf der Preisseite nicht dokumentiert",
        "highlight": "0",
    },
    {
        "name": "Manuelle Erstsichtung (Kanzlei / Rechtsabteilung)",
        "price": "Nach Aufwand / Stundensatz (keine laufende Vorfilterung)",
        "scope": "Rechtsverbindliche Einzelfallprüfung inkl. Zertifikats- und nationaler UWG-Prüfung",
        "workflow": "Unverzichtbar für finale Rechtsfreigabe — ideal kombiniert mit vorgeschalteter ClaimCheck-EU-Prüfliste",
        "privacy": "Anwaltliche Verschwiegenheit",
        "highlight": "0",
    },
]

COMPETITOR_ROWS_EN: list[dict[str, str]] = [
    {
        "name": "ClaimCheck EU (this tool)",
        "price": "€0 instant check · €29/mo Shop · €79/mo Agency (excl. VAT)",
        "scope": "500 (Shop) or 2,500 (Agency) text/URL checks per month; sentence-by-sentence scoring without keyword blind spots",
        "workflow": "Multi-client folders & batch scanner (Agency), approval status log, CSV/Markdown/Print checklist",
        "privacy": "EU-TEE processing (reax-1.5), zero-retention for scanned copy",
        "highlight": "1",
    },
    {
        "name": "GreenClaims Scanner (greenclaims-scanner.com)",
        "price": "Pro €29/mo · Business €79/mo excl. VAT (pricing observed Nov 2026)",
        "scope": "Pro: up to 50 scans/day, scheduled scans up to 100 pages, weekly monitoring; Business: 200 scans/day, up to 500 pages/scan, daily monitoring, document scans, 5 sites, REST API",
        "workflow": "PDF & CSV reports, scheduled site monitoring; multi-client sign-off status queue not stated on pricing page",
        "privacy": "No EU-TEE attestation published on pricing page",
        "highlight": "0",
    },
    {
        "name": "Manual Legal First-Pass Review (Counsel)",
        "price": "Hourly legal fees (no continuous preflight screening)",
        "scope": "Binding legal advice including certificate audits and local UCPD transposition review",
        "workflow": "Essential for final legal sign-off — fastest when paired with a ClaimCheck EU preflight checklist",
        "privacy": "Attorney-client confidentiality",
        "highlight": "0",
    },
]

HOME_FAQS_DE: list[dict[str, str]] = [
    {
        "q": "Ist der ClaimCheck EU Report eine Rechtsberatung?",
        "a": "Nein. ClaimCheck EU ist ein technisches Vorprüf- und Workflow-Werkzeug für Online-Shops, Marketing und Agenturen. Es markiert potenziell kritische Umweltaussagen mit kalibrierten Risiko-Wahrscheinlichkeiten und EmpCo-Kriterien, damit Rechtsabteilung oder Kanzlei gezielt prüfen können. Die finale Freigabe liegt immer bei einem Menschen.",
    },
    {
        "q": "Was ist der Unterschied zwischen EU-EmpCo (2024/825) und der Green-Claims-Richtlinie?",
        "a": "Die EmpCo-Richtlinie (RL (EU) 2024/825 zur Stärkung der Verbraucher für den ökologischen Wandel) ist geltendes EU-Recht und seit 27. September 2026 anzuwenden — sie ergänzt die schwarze Liste der UGP-Richtlinie (u. a. Per-se-Verbot kompensationsbasierter Klimaneutralitäts-Claims, pauschaler Umweltaussagen ohne Nachweis und nicht zertifizierter Eigen-Siegel). Der separate Green-Claims-Richtlinienvorschlag (COM(2023) 166) ist ein eigenständiges Gesetzgebungsverfahren und wird hier sauber getrennt.",
    },
    {
        "q": "Werden meine Produkttexte oder Shop-Seiten gespeichert?",
        "a": "Nein. Im kostenlosen Sofort-Check sowie bei bezahlten Prüfungen gilt Zero-Retention: Eingereichte Produkttexte und abgerufene URL-Inhalte werden ausschließlich im Arbeitsspeicher für die EU-TEE-Auswertung mit reax-1.5 verarbeitet und nicht in Datenbanken, Anwendungs-Logs oder für KI-Training gespeichert.",
    },
    {
        "q": "Übersieht der Scanner versteckte Umwelt-Claims ohne typische Schlagwörter?",
        "a": "Nein. ClaimCheck EU prüft jeden Satz (bis 12 Sätze kostenlos, bis 30 Sätze im Abo) direkt mit dem EU-TEE-Entscheidungsmodell reax-1.5 — nicht nur Sätze mit bestimmten Schlüsselwörtern. Wenn ein Text länger ist, zeigt der Bericht transparent an, wie viele von allen Sätzen geprüft wurden.",
    },
    {
        "q": "Wie kündige ich den Shop- oder Agentur-Plan?",
        "a": "Beide Pläne (29 €/Monat netto Shop, 79 €/Monat netto Agentur) laufen ohne Mindestlaufzeit. Im Workspace genügt ein Klick auf „Abo verwalten / kündigen“ (Stripe-Kundenportal) oder eine kurze E-Mail an info@decisionmodels.io — die Kündigung greift zum Ende des laufenden Monats.",
    },
]

HOME_FAQS_EN: list[dict[str, str]] = [
    {
        "q": "Is ClaimCheck EU legal advice or a compliance certificate?",
        "a": "No. ClaimCheck EU is a preflight and review-workflow tool for e-commerce operations and agencies. It flags risky environmental claims with calibrated probabilities, Directive (EU) 2024/825 references, and missing evidence types so legal counsel can review faster. Final sign-off always stays with a human reviewer.",
    },
    {
        "q": "How does Directive (EU) 2024/825 (EmpCo) differ from the Green Claims proposal?",
        "a": "Directive (EU) 2024/825 (Empowering Consumers for the Green Transition, EmpCo) is adopted EU law applying since 27 September 2026. It amends the Unfair Commercial Practices Directive (UCPD) to blacklist offset-based neutrality claims, unsubstantiated generic environmental claims, and uncertified sustainability labels. The separate Green Claims Directive proposal (COM(2023) 166) is a distinct legislative track and is never conflated here.",
    },
    {
        "q": "Do you store or train on my product copy or shop URLs?",
        "a": "No. Submitted copy and fetched page text are processed in memory under zero-retention using Decision Models' reax-1.5 EU-TEE endpoint. Copy is never written to application logs, saved in the database, or used for model training.",
    },
    {
        "q": "How does the €29 Shop or €79 Agency subscription work, and how do I cancel?",
        "a": "Both plans bill monthly via Stripe Checkout (excl. VAT, with automatic EU VAT / Reverse Charge via VAT ID). Cancel anytime in one click via the Stripe Customer Portal inside your Workspace or by emailing info@decisionmodels.io.",
    },
]

SEO_PAGES: dict[str, dict[str, Any]] = {
    "/de/greenwashing-check-webseite": {
        "lang": "de",
        "default_tab": "url",
        "default_example": "de_high_risk",
        "title": "Greenwashing-Check für Webseiten & Shops | ClaimCheck EU",
        "description": "Shop-URLs & Produktseiten kostenlos gegen die seit Sept. 2026 geltende EU-EmpCo-Richtlinie (2024/825) prüfen. Sofort-Report, EU-TEE & CSV-Prüfliste.",
        "h1": "Kostenloser Greenwashing-Check für Webseiten & Online-Shops",
        "eyebrow": "EU-EmpCo-Vorprüfung · Direkt ohne Anmeldung",
        "lead": (
            "Shop-URL eingeben oder Produkttext einfügen: ClaimCheck EU prüft Ihre Webseite in Sekunden "
            "auf abmahngefährdete Umweltaussagen nach der seit 27. September 2026 geltenden EU-EmpCo-Richtlinie (EU) 2024/825 — "
            "mit Ampel, Fundstelle, Beleg-Checkliste und CSV-/Druck-Export."
        ),
        "sections": [
            {
                "h2": "Warum Online-Shops ihre Produktseiten seit September 2026 systematisch vorprüfen müssen",
                "body": (
                    "Seit dem 27. September 2026 gilt die EU-EmpCo-Richtlinie (RL (EU) 2024/825) verbindlich im gesamten EU-Verbrauchergeschäft. "
                    "Sie verschärft die schwarze Liste der UGP-Richtlinie erheblich: Pauschale Begriffe wie „nachhaltig“, „grün“ oder "
                    "„umweltfreundlich“, Produkt-Claims wie „klimaneutral durch Kompensation“ sowie eigene Öko-Badges ohne unabhängige "
                    "Zertifizierung sind regelmäßig unzulässig. In Online-Shops mit Hunderten Produktseiten, Kategorie-Bannern "
                    "und Checkout-Hinweisen („klimaneutraler Versand“) schlummern oft Dutzende Alt-Formulierungen."
                ),
            },
            {
                "h2": "Was der Webseiten-Check auf jeder Shop-URL Satz für Satz prüft",
                "bullets": [
                    "Allgemeine Umweltaussagen (Anhang I Nr. 4a): „umweltfreundlich“, „öko“, „grün“, „nachhaltig“ ohne direkte Konkretisierung oder anerkanntes Typ-I-Umweltzeichen.",
                    "Kompensations-Claims (Anhang I Nr. 4c): „klimaneutral“, „CO2-neutral“, „klimapositiv“ auf Basis von Ausgleichsprojekten (Per-se-Verbot).",
                    "Nachhaltigkeitssiegel (Anhang I Nr. 2a): Selbst gestaltete Badges oder Haus-Siegel ohne drittzertifiziertes System (Per-se-Verbot).",
                    "Teil- vs. Gesamtprodukt (Anhang I Nr. 4b): Wenn sich die Umweltangabe nur auf die Verpackung bezieht, aber wie eine Aussage zum Gesamtprodukt klingt.",
                    "Zukunftsversprechen (Art. 6 Abs. 2 lit. d UGP-RL): „Bis 2030 klimaneutral“ ohne verlinkten, öffentlichen und drittgeprüften Umsetzungsplan.",
                ],
            },
            {
                "h2": "Workflow für Online-Shops & E-Commerce-Agenturen",
                "body": (
                    "Starten Sie oben sofort mit 3 kostenlosen Produkttext-Prüfungen und 1 kostenlosen URL-Scan (ohne Anmeldung). "
                    "Exportieren Sie den Claim-für-Claim-Report direkt als CSV, Markdown oder Druck-/PDF-Ansicht für Redaktion und Rechtsfreigabe. "
                    "Im Agentur-Plan (79 €/Mo netto) verwalten Sie mehrere Kunden-Shops in getrennten Workspaces und prüfen Produktlisten "
                    "im Serien-Batch — verarbeitet in der EU-TEE (reax-1.5) mit Zero-Retention."
                ),
            },
        ],
        "faqs": [
            {
                "q": "Kann ich jede öffentliche Produkt- oder Kategorie-URL scannen?",
                "a": "Ja. Geben Sie einfach die öffentliche https://-Adresse einer Produktseite, Startseite oder Landingpage ein. ClaimCheck EU liest die sichtbaren Produkt- und Werbetexte sicher aus (ohne Login-Bereiche zu umgehen) und prüft jeden Satz gegen EU-EmpCo 2024/825.",
            },
            {
                "q": "Wie unterscheidet sich der Check von einer anwaltlichen Prüfung?",
                "a": "ClaimCheck EU ersetzt keine Rechtsberatung, sondern spart Redaktion und Kanzlei stundenlange manuelle Sichtung: Kritische Fundstellen werden mit Risiko-Wahrscheinlichkeit und EmpCo-Kriterium vorsortiert, damit die Rechtsfreigabe fokussiert erfolgen kann.",
            },
            {
                "q": "Was kostet die laufende Prüfung für meinen Shop oder meine Agentur?",
                "a": "3 Text-Checks und 1 URL-Scan pro 24h sind ohne Anmeldung kostenlos. Für laufende Prüfungen kostet der Shop-Plan 29 €/Monat netto (500 Prüfungen) und der Agentur-Plan 79 €/Monat netto (Multi-Client-Workspaces, 2.500 Prüfungen, Serien-Batch & CSV-Prüfprotokoll).",
            },
        ],
    },
    "/de/empco-richtlinie-pruefen": {
        "lang": "de",
        "default_tab": "text",
        "default_example": "de_high_risk",
        "title": "EU-EmpCo-Richtlinie (2024/825) prüfen | ClaimCheck EU",
        "description": "Welche Umweltaussagen seit Sept. 2026 nach EU-EmpCo (2024/825) riskant sind. Klare Trennung zur Green-Claims-Vorlage + kostenloser Text-Scanner.",
        "h1": "EU-EmpCo-Richtlinie (EU) 2024/825 prüfen: Welche Umweltaussagen jetzt abmahngefährdet sind",
        "eyebrow": "Praxis-Leitfaden & Sofort-Check · RL (EU) 2024/825",
        "lead": (
            "Die EU-Richtlinie 2024/825 (EmpCo) gilt seit dem 27. September 2026 für Produkttexte, Verpackungen "
            "und Online-Werbung in der gesamten EU. Prüfen Sie Ihre Texte direkt hier gegen die zentralen EmpCo-Tatbestände — "
            "sauber getrennt vom separaten Green-Claims-Richtlinienvorschlag."
        ),
        "sections": [
            {
                "h2": "Wichtige Abgrenzung: EmpCo (RL (EU) 2024/825) vs. Green-Claims-Vorschlag",
                "body": (
                    "In vielen Artikeln werden zwei Rechtsakte vermischt. EmpCo — die Richtlinie (EU) 2024/825 "
                    "„zur Stärkung der Verbraucher für den ökologischen Wandel“ — ist geltendes EU-Recht und seit "
                    "27. September 2026 verbindlich anzuwenden. Sie ergänzt die Per-se-Verbote in Anhang I der "
                    "UGP-Richtlinie. Der separate Entwurf einer „Green Claims Directive“ (COM(2023) 166) ist dagegen "
                    "ein eigenständiges Gesetzgebungsverfahren. ClaimCheck EU prüft Ihre Texte gezielt anhand der "
                    "geltenden EmpCo-Kriterien der RL (EU) 2024/825."
                ),
            },
            {
                "h2": "Die 5 häufigsten EmpCo-Risiken in Produkttexten & Online-Werbung",
                "bullets": [
                    "Anhang I Nr. 4c — Kompensations-Neutralität (Per-se-Verbot): Aussagen, ein Produkt habe wegen Treibhausgas-Kompensation eine neutrale, verringerte oder positive Umweltauswirkung (z. B. „klimaneutraler Artikel“).",
                    "Anhang I Nr. 4a — Allgemeine Umweltaussagen: Unspezifische Begriffe („umweltfreundlich“, „grün“, „ökologisch“, „nachhaltig“) ohne nachweisbare anerkannte hervorragende Umweltleistung oder präzise Konkretisierung im selben Medium.",
                    "Anhang I Nr. 2a — Nachhaltigkeitssiegel (Per-se-Verbot): Verwendung eines Nachhaltigkeitssiegels, das nicht auf einem Zertifizierungssystem beruht oder nicht von staatlichen Stellen festgesetzt wurde.",
                    "Anhang I Nr. 4b & 10a — Geltungsbereich & Selbstverständlichkeiten: Umweltclaim für das gesamte Produkt, obwohl nur die Verpackung betroffen ist, oder Werbung mit gesetzlichen Pflichten.",
                    "Art. 6 Abs. 2 lit. d UGP-RL — Zukunfts-Claims: Versprechen künftiger Umweltleistung („net-zero 2030“) ohne öffentlichen, realistischen Umsetzungsplan und regelmäßige unabhängige Drittprüfung.",
                ],
            },
            {
                "h2": "Sauberer Vorprüf-Prozess statt pauschaler KI-Freigabe",
                "body": (
                    "Kein KI-Tool kann im Alleingang prüfen, ob Lieferantenzertifikate echt sind oder nationale "
                    "Rechtsprechung im Einzelfall abdeckt. Deshalb liefert ClaimCheck EU bewusst keinen pauschalen "
                    "„100 %-rechtssicher“-Stempel, sondern eine dokumentierte Vorprüf-Liste mit kalibrierten "
                    "Wahrscheinlichkeiten (reax-1.5 EU-TEE), konkretem EmpCo-Bezug und klaren Prüfschritten für die "
                    "finale menschliche bzw. anwaltliche Freigabe."
                ),
            },
        ],
        "faqs": [
            {
                "q": "Seit wann gilt die EU-EmpCo-Richtlinie 2024/825?",
                "a": "Laut Europäischer Kommission ist die Richtlinie (EU) 2024/825 seit dem 27. September 2026 in den Mitgliedstaaten anzuwenden. Betroffen sind auch bereits bestehende Produktseiten und Verpackungstexte im laufenden Verkauf.",
            },
            {
                "q": "Darf man gar nicht mehr mit Nachhaltigkeit werben?",
                "a": "Doch — konkrete, belegbare und eindeutig eingegrenzte Aussagen bleiben möglich (z. B. „Versandkarton aus 85 % Altpapier, FSC-Mix-zertifiziert“). Risiko entsteht vor allem bei pauschalen Schlagwörtern, unzertifizierten Eigen-Siegeln und kompensationsbasierter „Klimaneutralität“.",
            },
            {
                "q": "Für wen lohnt sich der Shop- oder Agentur-Plan?",
                "a": "Sobald Sie mehr als einzelne Texte prüfen — etwa ganze Produktkategorien, Kampagnen oder mehrere Kundenmandate — spart die strukturierte Vorprüfung (29 €/Mo Shop bzw. 79 €/Mo Agentur netto) erhebliche Abstimmungszeit vor der Rechtsfreigabe.",
            },
        ],
    },
    "/eu-green-claims-checker": {
        "lang": "en",
        "default_tab": "text",
        "default_example": "en_high_risk",
        "title": "Free EU Green Claims & EmpCo (2024/825) Checker | ClaimCheck EU",
        "description": "Preflight product copy & shop URLs against EU Directive 2024/825 (EmpCo) in seconds. Sentence-level EU-TEE scoring, CSV/Markdown export, no signup.",
        "h1": "Can your shop still say “climate neutral” or “eco-friendly” in the EU?",
        "eyebrow": "EU Directive 2024/825 (EmpCo) · Instant Free Preflight",
        "lead": (
            "EU Directive (EU) 2024/825 has applied since 27 September 2026. Paste product copy or a shop URL "
            "for a sentence-by-sentence greenwashing preflight powered by reax-1.5 (EU-TEE, zero-retention) — "
            "returning calibrated probabilities, Directive anchors, and an exportable review checklist."
        ),
        "sections": [
            {
                "h2": "Built for adopted EU Directive (EU) 2024/825 — distinct from the Green Claims proposal",
                "body": (
                    "Directive (EU) 2024/825 (Empowering Consumers for the Green Transition, 'EmpCo') has applied since "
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
                    "Sentence-by-sentence traffic light (High Risk / Evidence Missing / Low Risk) with calibrated probabilities from reax-1.5 (EU-TEE) — no keyword blind spots.",
                    "Exact source highlight in your copy so editors and counsel jump directly to risky phrasing.",
                    "Specific Directive (EU) 2024/825 anchor (Annex I No. 2a, 4a, 4b, 4c, 10a, or Art. 6(2)(d) UCPD), clearly distinguishing per-se bans from claims needing evidence.",
                    "Actionable revision checklist per finding (certification scheme, component scope, public implementation plan) ready for legal review.",
                    "One-click CSV, Markdown, and print/PDF handover checklist for e-commerce operations and counsel.",
                ],
            },
            {
                "h2": "Transparent monthly pricing — start in seconds",
                "body": (
                    "Start above with 3 free product-copy checks and 1 shop URL scan (24h) — no account required. "
                    "Upgrade in one click via Stripe Checkout to the Shop Plan (€29/month excl. VAT, up to 500 checks/month) "
                    "or Agency Plan (€79/month excl. VAT, multi-client workspaces, 2,500 checks/month, batch scanner & approval status logs). "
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
        "title": "„Klimaneutral“-Werbung & Öko-Siegel prüfen | ClaimCheck EU",
        "description": "Prüfen Sie „klimaneutral“, „CO2-neutral“, Kompensations-Claims & eigene Siegel kostenlos gegen EU-EmpCo Anhang I Nr. 4c & 2a. Sofort-Report.",
        "h1": "„Klimaneutral“-Werbung & Nachhaltigkeitssiegel vor Veröffentlichung prüfen",
        "eyebrow": "Spezial-Check · Anhang I Nr. 4c (Kompensation) & Nr. 2a (Siegel)",
        "lead": (
            "Werbung mit „klimaneutral“, „CO2-neutral“ oder eigenen Öko-Badges gehört seit dem 27. September 2026 "
            "zu den größten Abmahnfallen im EU-E-Commerce. Prüfen Sie Ihre Produkt- und Versandtexte sofort auf "
            "unzulässige Kompensations-Claims und nicht zertifizierte Siegel."
        ),
        "sections": [
            {
                "h2": "Warum „klimaneutral durch Kompensation“ ein Per-se-Verbot ist",
                "body": (
                    "Anhang I Nr. 4c der Richtlinie (EU) 2024/825 verbietet ausdrücklich die Behauptung, ein Produkt habe "
                    "aufgrund der Kompensation von Treibhausgasemissionen eine neutrale, verringerte oder positive "
                    "Auswirkung auf die Umwelt. Das betrifft typische Shop-Formulierungen wie „100 % klimaneutraler Sneaker "
                    "dank Waldschutz-Ausgleich“ oder „CO2-neutrales Produkt durch Klimazertifikate“ — ein Kompensations-Beleg "
                    "heilt diesen Claim für Produkte nicht."
                ),
            },
            {
                "h2": "Selbst gestaltete Nachhaltigkeits-Badges: Per-se-Verbot für Eigen-Siegel (Anhang I Nr. 2a)",
                "body": (
                    "Viele Online-Shops nutzen eigene Icons wie „EcoChoice“, „Green Standard“ oder „100 % nachhaltig geprüft“. "
                    "Nach Anhang I Nr. 2a ist die Anbringung eines Nachhaltigkeitssiegels unzulässig, wenn es weder von staatlichen "
                    "Stellen festgesetzt wurde noch auf einem transparenten Zertifizierungssystem mit unabhängiger Drittprüfung basiert."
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
                "q": "Erkennt ClaimCheck EU auch implizite oder englische Formulierungen?",
                "a": "Ja. Der Scanner prüft jeden Satz (DE und EN) direkt mit reax-1.5 im EU-TEE-Modus — nicht nur eine starre Schlagwortliste.",
            },
        ],
    },
}
