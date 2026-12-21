# Reusable Cross-Model Academic Prompt Templates

Copy or adapt these templates in Claude, GPT, Gemini, DeepSeek, Qwen, Kimi, or any MCP/CLI agent.

## 1. Screening CNKI / Duxiu Exported Abstracts

```text
Use zotero_screen_cnki_export (or `zotero-bridge screen <path> --only-missing`) on <EXPORT_PATH>.
Research question: "<YOUR_RESEARCH_QUESTION>"

Tasks:
1. Report total raw records, deduplicated count, items already in Zotero, and net new candidates.
2. Exclude weak/off-topic items and state exclusion rules.
3. Group remaining high-relevance candidates by sub-theme.
4. Output a prioritized Top 20 shortlist to download into Zotero (title, authors, year, journal tier, 1-sentence reason).

Constraint: Base all judgments strictly on titles/abstracts; label this as abstract-level screening only.
```

## 2. Reviewer-Grade Single-Paper Deep Reading

```text
Inspect `<ITEM_KEY_OR_CITEKEY>` using zotero_get_item_details and read relevant pages via zotero_read_fulltext.
Act as a rigorous peer reviewer and output:
1. Research question & operationalization of key constructs (with page numbers);
2. Corpus/sample design, annotation/measurement validity, and statistical/analytical methods (flag limitations);
3. Core findings and whether counterexamples or confounders were handled;
4. Synthesis with my existing Zotero highlights/comments on this item.

Constraints: Clearly separate (a) author's text, (b) OCR-derived text if any, and (c) your critique. Do not extrapolate beyond inspected pages.
```

## 3. Cross-Paper Comparison Matrix

```text
Within Zotero collection "<COLLECTION_NAME>", use zotero_search_items, zotero_search_fulltext, and zotero_get_item_details to gather papers addressing "<TOPIC>".
Build a structured comparison table:
| Author (Year) | Citekey | Reading Scope | Core Claim / Definition | Data & Method | Key Evidence (Page) | Points of Disagreement |

Constraints: Only cite items verified in the library. Mark items whose full text has not been read as "metadata/abstract only".
```

## 4. Draft Citation & Claim Audit

```text
Audit the following manuscript paragraph sentence by sentence.
For each claim and citation, use zotero_search_in_item / zotero_read_fulltext to verify against the original PDF/CAJ pages.
Tag each claim as:
- [Supported] (quote + exact page number)
- [Overstated / Logical Leap] (explain gap)
- [Misattributed / Inaccurate] (quote original text)
- [Unverified / Not in Library] (待核实)
```
