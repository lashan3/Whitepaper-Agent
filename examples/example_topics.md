# Example topics

Each row below is a complete starting prompt — paste any of them as your first
message in the wizard, or use them directly with `whitepaper create`.

The agent works best when you bring **3+ sharp thesis points** rather than a
vague topic. Each thesis is one defensible argument the document will defend
end-to-end.

---

## Strategic positioning

```bash
whitepaper create \
  --topic "Generative AI in legal services" \
  --objective "Build the business case for AI investment at mid-size law firms" \
  --audience "Managing partners at UK law firms (50–500 employees)" \
  --thesis "AI contract review reduces review time by 70%" \
  --thesis "AI lets juniors operate at senior speed" \
  --thesis "Early adopters are winning clients with faster turnaround" \
  --pages 10 \
  --output legal_ai.docx
```

```bash
whitepaper create \
  --topic "AI risk management in European banking" \
  --objective "Convince CROs to invest in AI governance now, not after the AI Act bites" \
  --audience "Chief Risk Officers at Tier-1 European banks" \
  --thesis "AI Act enforcement creates a 24-month compliance window — early movers avoid fire-drill investments" \
  --thesis "Model governance maturity is becoming a competitive moat in retail credit" \
  --thesis "The cost of AI explainability tooling is dropping faster than regulatory requirements are tightening" \
  --pages 12 \
  --output ai_risk_banking.docx
```

---

## Operations / supply chain

```bash
whitepaper create \
  --topic "Digital twins in pharma manufacturing" \
  --objective "Make the case for plant-wide digital twin deployment in 2025" \
  --audience "Heads of Operations at top-20 global pharma" \
  --thesis "Digital twins cut deviation rates by 30% within 12 months in early-adopter case studies" \
  --thesis "FDA's Process Capability Modeling stance opens a regulatory window for proactive deployment" \
  --thesis "Twin-enabled supply chain visibility is the under-discussed second-order win" \
  --pages 10 \
  --output pharma_digital_twins.docx
```

---

## Sustainability / ESG

```bash
whitepaper create \
  --topic "Decarbonisation pathways for European specialty chemicals" \
  --objective "Set a 2030 decarbonisation playbook for specialty chemicals CEOs" \
  --audience "CEOs and Heads of Sustainability at European specialty chemicals firms (€500M-€5B revenue)" \
  --thesis "Bio-based feedstocks are the only path to compliance with the 2030 EU Green Deal targets" \
  --thesis "Capex for carbon capture is converging with bio-based feedstock investment cost by 2027" \
  --thesis "Customer pull from CSRD-reporting downstream buyers is the binding constraint, not policy" \
  --pages 14 \
  --output specialty_chem_decarb.docx
```

---

## Capital markets / M&A

```bash
whitepaper create \
  --topic "Private equity in UK fintech" \
  --objective "Equip PE general partners to evaluate UK fintech opportunities post-2024 correction" \
  --audience "Partners at PE firms running £500M+ growth funds" \
  --thesis "Valuations in UK B2B fintech have rebased to public-comp multiples for the first time since 2019" \
  --thesis "FCA's open banking maturation creates clear vertical-bank rollup theses" \
  --thesis "Distribution-led plays now beat tech-led plays — incumbent partnerships are the new moat" \
  --pages 12 \
  --output uk_fintech_pe.docx
```

---

## Tips for sharper output

**A thesis is an argument, not a topic.**
- ❌ "AI in healthcare" → topic
- ✅ "Hospitals that adopt diagnostic AI cut readmissions by 20%+ within 12 months" → thesis

**Be specific about the audience.**
- ❌ "Business professionals"
- ✅ "CFOs at mid-size manufacturing companies in the DACH region"

**Pick a tight page target.**
- 8 pages forces synthesis — better for executive readers.
- 12-15 pages allows deeper analytical chapters and more visual placeholders.

**Use `--company-focus` if you want a specific product woven in.**
The brain will assign `company_focus: true` to natural-fit sections (typically
Implications & Recommendations) and the writer will reference your product in
context — never as marketing copy.
