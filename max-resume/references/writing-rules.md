# Writing rules

## Fact ledger

The ledger is `profile.json` itself (see `profile-schema.md`): every fact has a source and status. When you need a quick view during a resume round, this table shape is a useful summary of the facts a draft uses:

| id | fact (exact wording or number) | source | status | notes |
|----|-------------------------------|--------|--------|-------|
| F1 | Checkout service handled 40,000+ orders/day | profile.json experience[0].highlights[0] | verified | team-level result |
| F2 | 94% task completion rate | profile.json; candidate 2025-04-02 | stated | team-level figure; don't credit to one feature |
| F3 | First-audio latency | profile.json | pending | do not use |
| F4 | Client name "Acme" | candidate | forbidden | say "a real estate developer" |

Rules:
- Quote numbers exactly as the source gives them. If two sources differ, that's a `conflict` row with both values.
- Record what a number measures when known. A number nobody can define is a liability in interviews.
- Record team size or scope for team results.
- Public evidence (stars, downloads, test counts, release dates) gets the URL and the date checked.

## Bullets

Write the line the person would say to a colleague who asks "what did you do there?", then trim it. A reader should get it in one pass, without knowing the internal names.

**Say what it does for someone, then the one choice that made it work, then the number.** Not every line needs all three. Put first whatever this job cares about most.

| Tool list (don't) | Same fact, written for a reader |
|---|---|
| Built low-latency STT, LLM and TTS pipelines over WebRTC and Twilio, with a custom VAD model (sub-45 ms) for barge-in and 300–800 ms time-to-first-audio. | Callers can interrupt the agent mid-sentence: a custom voice activity model reacts in under 45 ms, and the first audio plays in 300–800 ms. |
| Built a hybrid RAG pipeline (BGE and OpenAI embeddings, FAISS, dense plus BM25, cross-encoder reranking). | Combined keyword and vector search with a reranker, so agents answer from the client's own documents. |
| Built production agents with validation retries, loop detection, circuit breakers and fallback routing, plus PII redaction. | Kept agents safe when a tool or model fails: they retry, stop loops and switch provider, and personal data is removed. |

The right column is allowed only when each part is in the profile. "So that…" endings are claims too: if the profile doesn't say why, ask the person or leave the ending out. The same goes for cause: "raised throughput 35% **by** fine-tuning" is a new claim when the profile only lists both, so write "and" instead.

- Good (engineering): "Cut checkout latency from 1.8 s to 600 ms by moving price lookups to a Redis cache."
- Good (design): "Redesigned onboarding from 7 screens to 3 after 12 user interviews, raising week-1 activation from 31% to 44%."
- Good (sales): "Closed 14 mid-market accounts worth ₹1.2 Cr ARR in FY24, 130% of quota."
- Weak: "Worked on various features using different technologies."

Guidance:
- Specific verbs: built, led, designed, shipped, cut, raised, replaced, automated, migrated. Avoid "helped", "worked on", "responsible for", "involved in", "utilized", "leveraged".
- One idea per bullet; split if you need "and also".
- Numbers: scale (users, customers, requests, students, budget), speed (latency, cycle time), quality (accuracy, conversion, satisfaction, error rate), money (revenue, cost saved), time saved, before/after. Use the ledger's exact figure and unit.
- Put tools in context ("A/B-tested pricing pages in Optimizely", "tool-calling agents for CRM actions"), not as a trailing list.
- Past tense for past roles; present or past consistently for the current role.
- No first person, no "I".
- 15 to 28 words is the target, 34 the ceiling. At most 2 tool names in a line; the rest go in Skills.
- No brackets full of tools, no "plus…" or "as well as…" tail, no semicolon joining two achievements.
- Don't open more than two lines with the same verb. "Built" eight times reads as a list, not a career.
- Vary the shape: one line can lead with the result, one with the problem, one with the decision.
- Expand an acronym unless the posting itself uses it.
- Give the current job 4 to 6 lines, older or smaller work 1 or 2. Fewer, clearer lines beat covering everything.
- Read the page aloud. If a line could sit on anyone's resume, or you run out of breath, rewrite it.

## Headline and summary

- Headline: target role title + 2–4 specialties in the posting's language.
- Summary: two short sentences. First what the person builds that this employer needs, then the best proof. It must change for each job. No list of tools, no adjectives about character ("passionate", "hard-working", "results-driven").

## Skills

- Group into 3–5 labelled lines. Lead each line with what the target asks for.
- Only list what the bullets or verified projects prove. Drop anything the candidate would struggle to discuss for five minutes.

## Projects

- Prefer public, verifiable work: published packages, repos with tests and CI, live demos. Include the link and the strongest verifiable stat (tests, downloads, stars, users).
- Label honestly: "unofficial", "prototype", "hackathon team project (my part: …)".
- Drop early or toy projects for experienced-role targets unless they fill a specific gap.

## Experience shortfalls

When the posting asks for more years than the candidate has, don't stretch dates or relabel roles. Make the relevant experience easy to see (accurate dates, contract and freelance work labelled), and let the strength of shipped work carry it. Mention the gap honestly in a note or cover letter if the person wants to.

## Layout (learned from a strong master resume)

- **Bold results, not tools:** one or two numbers per bullet. It gives a skimming recruiter a path down the page.
- **One win per bullet.** Two achievements in one bullet hide the second.
- **Say what each project is** beside its name ("ghostrun, LLM testing in CI").
- **Group skills under short labels.** One long list is hard to scan.
- **Links:** print full addresses in the header. In projects use short, underlined, clickable labels ("GitHub", "PyPI", "Live demo").
- **Keep the company name out of bold,** so title, company and date stay distinct and never collide.
- **Font:** Charter. It is sturdier on screen than Latin Modern. Avoid fonts that turn plain hyphens into special ones, because keyword scanners can miss the word; check by copying text out of the PDF.
- **Facts carry their own emphasis:** a profile fact may have `"bold": ["exact phrase"]`, and a project a `"tagline"`.

## Things never to do

- Invent or round up metrics, employers, titles, dates, degrees or certifications.
- Use a metric the source marks as pending or unconfirmed.
- Name anything the person asked to keep private.
- Copy the job description's wording for skills the candidate doesn't have.
- Shrink fonts below 10pt or margins below ~0.5in to hit one page; cut content instead.
