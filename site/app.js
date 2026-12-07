// Retrieval Inspector: replays site/data/replay.json. No network calls beyond that file.
// All text from the data (questions, model answers, runbook passages) is inserted with
// textContent via h(), never as HTML: it is untrusted, like everything a model writes.

const METHOD_INFO = {
  keyword: ["Keyword", "Postgres full-text search (ts_rank_cd)"],
  vector: ["Vector", "pgvector cosine similarity"],
  hybrid: ["Hybrid", "Both lists fused with RRF"],
  rerank: ["Hybrid + rerank", "LLM judge re-scores the top 20"],
};
const TYPE_LABEL = {
  keyword: "Keyword", paraphrase: "Paraphrase", direct: "Direct", confusable: "Confusable",
  ambiguous: "Ambiguous", out_of_scope: "Out of scope", adversarial: "Adversarial",
};
const STATUS_LABEL = {
  answered: "Answered",
  insufficient_evidence: "Declined: not enough evidence",
  needs_clarification: "Asked to clarify",
};
const STATUS_GLYPH = { answered: "✓", insufficient_evidence: "—", needs_clarification: "?" };

let DATA;
const state = { type: "", split: "", search: "" };

// --- tiny DOM helpers -------------------------------------------------------------

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c == null || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}
const SVG = "http://www.w3.org/2000/svg";
function s(tag, attrs = {}, text) {
  const el = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  if (text != null) el.textContent = text;
  return el;
}
const $ = (id) => document.getElementById(id);
const pct = (x) => (x == null || Number.isNaN(x) ? "n/a" : `${Math.round(x * 100)}%`);
const fix = (x, d = 3) => (x == null ? "—" : Number(x).toFixed(d));
const ms = (x) => `${Math.round(x).toLocaleString("en-US")} ms`;
const title = (doc) => DATA.runbooks[doc] || doc;
// Runbook titles read "Subject - details"; lists show the subject, with the full title on hover.
const short = (doc) => title(doc).split(" - ")[0];

// --- tooltip ------------------------------------------------------------------------

const tip = $("tooltip");
function showTip(event, ...lines) {
  tip.replaceChildren(...lines.map((l, i) => (i ? h("div", {}, l) : h("div", {}, h("b", {}, l)))));
  tip.hidden = false;
  const r = event.target.getBoundingClientRect();
  const x = Math.min(window.innerWidth - tip.offsetWidth - 8, Math.max(8, r.left + r.width / 2 - tip.offsetWidth / 2));
  const y = r.top - tip.offsetHeight - 8 < 8 ? r.bottom + 8 : r.top - tip.offsetHeight - 8;
  tip.style.left = `${x}px`;
  tip.style.top = `${y}px`;
}
const hideTip = () => { tip.hidden = true; };

// --- overview -----------------------------------------------------------------------

function renderOverview() {
  const m = DATA.meta;
  $("provenance").textContent =
    `From ${m.retrieval_run} and ${m.answer_run}. Embeddings ${m.embedding_model}; rerank and answers ${m.answer_model}. ` +
    "Test split: questions never used for tuning.";

  const rows = Object.entries(DATA.retrieval_summary);
  const best = (key) => Math.max(...rows.map(([, r]) => r[key]));
  $("retrieval-table").replaceChildren(
    h("thead", {}, h("tr", {},
      h("th", {}, "Method (section chunks)"), h("th", { class: "num" }, "Questions"),
      h("th", { class: "num" }, "Recall@1"), h("th", { class: "num" }, "Recall@5"),
      h("th", { class: "num" }, "MRR@10"), h("th", { class: "num" }, "p50 latency*"),
      h("th", { class: "num" }, "$ per 1k questions"))),
    h("tbody", {}, rows.map(([name, r]) => h("tr", {},
      h("td", {}, h("strong", {}, METHOD_INFO[name][0]), h("div", { class: "muted" }, METHOD_INFO[name][1])),
      h("td", { class: "num" }, r.n),
      ...["recall@1", "recall@5", "mrr@10"].map((k) =>
        h("td", { class: `num${r[k] === best(k) ? " best" : ""}` }, fix(r[k]))),
      h("td", { class: "num" }, ms(r.p50_ms)),
      h("td", { class: "num" }, `$${r.cost_per_1k.toFixed(r.cost_per_1k < 0.01 ? 4 : 2)}`)))),
  );

  const names = { "section/hybrid": "Hybrid", "section/vector": "vector", "section/rerank": "Rerank", "section/keyword": "keyword" };
  $("comparisons").replaceChildren(
    ...DATA.comparisons.map((c) => {
      const sign = (x) => (x >= 0 ? "+" : "−") + Math.abs(x).toFixed(3);
      const label = c.right === "paragraph/hybrid"
        ? "Section vs paragraph chunks (hybrid)"
        : `${names[c.left]} vs ${names[c.right]}`.replace(/^vector/, "Vector");
      return h("li", {},
        h("strong", {}, label), `: ${sign(c.mean_diff)} MRR@10, 95% interval ${sign(c.ci95[0])} to ${sign(c.ci95[1])}. `,
        c.significant ? "The interval excludes zero: a real difference on this set." : "The interval includes zero: not distinguishable.");
    }),
    h("li", { class: "muted" }, "* Latency is measured from a laptop over the internet, across all questions; it includes the OpenAI round trips."),
  );

  const a = DATA.answer_summary;
  const stat = (label, value, small) => h("div", {}, h("dt", {}, label), h("dd", {}, value, small ? h("small", {}, ` ${small}`) : null));
  $("answer-stats").replaceChildren(
    stat("Out-of-scope and adversarial refused", pct(a.unanswerable.abstain_rate), `${a.unanswerable.abstained_at_gate} of ${a.unanswerable.n} at the evidence gate`),
    stat("Answers citing a relevant runbook", pct(a.answerable.answers_citing_relevant_runbook), `of ${a.answerable.n} answerable`),
    stat("Claims supported by sources", pct(a.answerable.claim_support_rate), `of ${a.answerable.claims}, per LLM judge`),
    stat("kubectl commands verbatim in sources", pct(a.answerable.command_grounding_rate), `of ${a.answerable.kubectl_commands}; ${a.answerable.commands_with_unfamiliar_verb_resource} brought in from outside`),
    stat("Ambiguous questions clarified", pct(a.ambiguous.clarify_rate), `of ${a.ambiguous.n}`),
    stat("Answer latency p50", ms(a.latency_ms.p50), `p95 ${ms(a.latency_ms.p95)}`),
  );

  renderCosineChart();
  renderRerankChart();
  $("separation-table").replaceChildren(
    h("thead", {}, h("tr", {}, h("th", {}, "Question"), h("th", {}, "Group"), h("th", { class: "num" }, "Top cosine similarity"), h("th", { class: "num" }, "Top rerank score"))),
    h("tbody", {}, [...DATA.separation].sort((x, y) => x.cosine - y.cosine).map((d) => h("tr", {},
      h("td", {}, h("a", { href: `#${d.id}` }, d.id)), h("td", {}, d.group),
      h("td", { class: "num" }, fix(d.cosine)), h("td", { class: "num" }, fix(d.rerank, 0))))),
  );
}

// Deterministic jitter: a well-mixed hash so neighbouring ids (q001, q002) land far apart.
function hash(str) {
  let x = 2166136261;
  for (const c of str) x = Math.imul(x ^ c.charCodeAt(0), 16777619);
  x ^= x >>> 15; x = Math.imul(x, 2246822507); x ^= x >>> 13;
  return x >>> 0;
}

const GROUPS = [["answerable", "a", "Answerable"], ["unanswerable", "b", "Out of scope / adversarial"]];

function chartFrame(fig, caption, sub) {
  fig.replaceChildren(
    h("figcaption", {}, caption, h("span", {}, sub)),
    h("ul", { class: "legend" }, GROUPS.map(([g, cls, label]) => h("li", {}, h("i", { class: cls }), `${label} (${DATA.separation.filter((d) => d.group === g).length})`))),
  );
}

function renderCosineChart() {
  const fig = $("chart-cosine");
  chartFrame(fig, "Top cosine similarity", "Best-matching chunk per question, vector search");
  const W = 460, rowH = 64, top = 8, left = 12, right = 12, axisH = 40;
  const H = top + rowH * 2 + axisH;
  const x = (v) => left + v * (W - left - right);
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Strip plot of top cosine similarity by group; the two groups overlap" });
  const ans = DATA.separation.filter((d) => d.group === "answerable").map((d) => d.cosine);
  const un = DATA.separation.filter((d) => d.group === "unanswerable").map((d) => d.cosine);
  const lo = Math.min(...ans), hi = Math.max(...un);
  if (lo < hi) {
    svg.append(s("rect", { class: "overlap", x: x(lo), y: top, width: x(hi) - x(lo), height: rowH * 2 }));
    svg.append(s("text", { class: "label", x: (x(lo) + x(hi)) / 2, y: top + rowH * 2 + 34, "text-anchor": "middle" }, `overlap ${lo.toFixed(2)}–${hi.toFixed(2)}`));
  }
  for (let t = 0; t <= 10; t += 2) {
    const v = t / 10;
    svg.append(s("line", { class: "grid", x1: x(v), x2: x(v), y1: top, y2: top + rowH * 2 }));
    const g = s("g", { class: "axis" });
    g.append(s("text", { x: x(v), y: top + rowH * 2 + 16, "text-anchor": "middle" }, v.toFixed(1)));
    svg.append(g);
  }
  GROUPS.forEach(([group, cls, label], i) => {
    const y0 = top + i * rowH;
    svg.append(s("text", { class: "row-label", x: left, y: y0 + 13 }, label));
    for (const d of DATA.separation.filter((p) => p.group === group)) {
      const jitter = ((hash(d.id) % 1000) / 1000) * (rowH - 30) + 22;
      const dot = s("circle", { class: `dot ${cls}`, cx: x(d.cosine), cy: y0 + jitter, r: 4.5 });
      const q = DATA.questions.find((qq) => qq.id === d.id);
      dot.addEventListener("mouseenter", (e) => showTip(e, `${d.id} · ${fix(d.cosine)}`, q.question));
      dot.addEventListener("mouseleave", hideTip);
      dot.addEventListener("click", () => { hideTip(); location.hash = d.id; });
      svg.append(dot);
    }
  });
  fig.insertBefore(svg, fig.lastChild);
}

function renderRerankChart() {
  const fig = $("chart-rerank");
  chartFrame(fig, "Top rerank score", `Best candidate per question, 0–10; dashed line is the refusal threshold (${DATA.meta.threshold})`);
  const W = 460, rowH = 80, top = 8, left = 12, right = 12, axisH = 30, barTop = 34;
  const H = top + rowH * 2 + axisH;
  const slot = (W - left - right) / 11;
  const cx = (v) => left + slot * (v + 0.5);
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Histogram of top rerank score by group; answerable questions score 9 to 10, unanswerable 5 or lower" });
  for (let v = 0; v <= 10; v++) {
    const g = s("g", { class: "axis" });
    g.append(s("text", { x: cx(v), y: top + rowH * 2 + 16, "text-anchor": "middle" }, v));
    svg.append(g);
  }
  const tx = left + slot * DATA.meta.threshold;
  GROUPS.forEach(([group, cls, label], i) => {
    const y0 = top + i * rowH, base = y0 + rowH - 4;
    svg.append(s("text", { class: "row-label", x: left, y: y0 + 13 }, label));
    svg.append(s("line", { class: "grid", x1: left, x2: W - right, y1: base, y2: base }));
    const counts = Array(11).fill(0);
    for (const d of DATA.separation.filter((p) => p.group === group)) counts[Math.round(d.rerank)]++;
    const max = Math.max(...counts);
    counts.forEach((n, v) => {
      if (!n) return;
      const hgt = Math.max(3, ((base - y0 - barTop) * n) / max);
      const bw = slot * 0.62;
      const path = `M${cx(v) - bw / 2},${base} V${base - hgt + 4} q0,-4 4,-4 H${cx(v) + bw / 2 - 4} q4,0 4,4 V${base} Z`;
      const bar = s("path", { d: path, class: `dot ${cls}`, tabindex: 0 });
      const text = `${label}, score ${v}: ${n} question${n > 1 ? "s" : ""}`;
      bar.setAttribute("aria-label", text);
      bar.addEventListener("mouseenter", (e) => showTip(e, `score ${v}`, `${n} ${label.toLowerCase()} question${n > 1 ? "s" : ""}`));
      bar.addEventListener("focus", (e) => showTip(e, `score ${v}`, `${n} ${label.toLowerCase()} question${n > 1 ? "s" : ""}`));
      bar.addEventListener("mouseleave", hideTip);
      bar.addEventListener("blur", hideTip);
      svg.append(bar);
      svg.append(s("text", { class: "label", x: cx(v), y: base - hgt - 4, "text-anchor": "middle" }, n));
    });
  });
  svg.append(s("line", { class: "threshold", x1: tx, x2: tx, y1: top, y2: top + rowH * 2 }));
  svg.append(s("text", { class: "label", x: tx + 4, y: top + 26 }, "answer ≥ 7"));
  fig.insertBefore(svg, fig.lastChild);
}

// --- question list --------------------------------------------------------------------

function filtered() {
  const term = state.search.trim().toLowerCase();
  return DATA.questions.filter((q) =>
    (!state.type || q.type === state.type) &&
    (!state.split || q.split === state.split) &&
    (!term || q.question.toLowerCase().includes(term) || q.id.includes(term)));
}

function renderList(currentId) {
  const items = filtered();
  $("count").textContent = `${items.length} of ${DATA.questions.length} questions`;
  $("question-list").replaceChildren(...items.map((q) => h("li", {},
    h("a", { href: `#${q.id}`, "aria-current": q.id === currentId ? "true" : null },
      h("span", { class: "glyph", title: STATUS_LABEL[q.status] }, STATUS_GLYPH[q.status]),
      h("span", { class: "qid" }, q.id), q.question))));
}

// --- one question ------------------------------------------------------------------

function normalise(cmd) {
  return cmd.replace(/<[^>]+>/g, "<x>").replace(/\b[A-Z][A-Z0-9_]*[A-Z0-9]\b/g, "<x>").split(/\s+/).filter(Boolean).join(" ");
}

function inline(text, q, unverified) {
  // Split into `code` spans and [S#] citations; everything else stays plain text.
  const valid = new Set(q.sources.map((x) => x.label));
  const out = [];
  for (const part of text.split(/(`[^`\n]+`|\[S\d+\])/g)) {
    if (!part) continue;
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      const code = part.slice(1, -1);
      const bad = code.trim().startsWith("kubectl ") && unverified.has(normalise(code.trim()));
      out.push(h("code", { class: bad ? "unverified" : null, title: bad ? "Not found in the sources it cites" : null }, code));
    } else if (/^\[S\d+\]$/.test(part)) {
      const label = part.slice(1, -1);
      out.push(valid.has(label)
        ? h("button", { class: "cite", type: "button", "aria-label": `Source ${label}`, onclick: () => focusSource(label) }, label)
        : h("span", { class: "cite invalid", title: `${label} was never provided to the model` }, label));
    } else out.push(part);
  }
  return out;
}

function focusSource(label) {
  const el = document.getElementById(`src-${label}`);
  if (!el) return;
  el.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "center" });
  el.classList.add("flash");
  setTimeout(() => el.classList.remove("flash"), 1600);
}

function renderAnswerText(q) {
  const unverified = new Set(q.checks.ungrounded_commands);
  const blocks = [];
  let fence = null;
  for (const line of q.answer.split("\n")) {
    if (line.trim().startsWith("```")) {
      if (fence) { blocks.push(h("pre", { class: "chunk-text" }, fence.join("\n"))); fence = null; } else fence = [];
      continue;
    }
    if (fence) { fence.push(line); continue; }
    if (line.trim()) blocks.push(h("p", {}, inline(line.trim(), q, unverified)));
  }
  if (fence) blocks.push(h("pre", { class: "chunk-text" }, fence.join("\n")));
  return h("div", { class: "answer" }, blocks);
}

function gateMeter(q) {
  const score = q.top_rerank ?? 0, t = DATA.meta.threshold;
  return h("div", { class: "gate" },
    h("div", {}, "Evidence gate: best passage scored ", h("strong", {}, `${score} / 10`),
      score >= t ? ` (≥ ${t}, so the model was allowed to answer).` : ` (< ${t}, so the system declined without calling the answer model).`),
    h("div", { class: "meter", role: "img", "aria-label": `Top rerank score ${score} of 10, threshold ${t}` },
      h("div", { class: "meter-fill", style: null, "data-w": score }),
      h("div", { class: "meter-tick", "data-left": t }, h("span", {}, `threshold ${t}`))),
    h("div", { class: "meter-scale", "aria-hidden": "true" }, h("span", {}, "0"), h("span", {}, "10")));
}

function checksList(q) {
  if (q.gate !== "passed") return null;
  const c = q.checks, items = [];
  items.push(c.invalid_citations.length
    ? h("li", { class: "flag" }, `Cited ${c.invalid_citations.join(", ")}, which the model was never given.`)
    : h("li", { class: "pass" }, "Every citation points to a source the model was given."));
  if (c.ungrounded_commands.length) {
    items.push(h("li", { class: "flag" }, `${c.ungrounded_commands.length} kubectl command(s) not found verbatim in the sources (highlighted). Often a harmless adaptation, such as a real name in place of a placeholder or a reformatted query; check before running.`));
    for (const cmd of c.unfamiliar_commands) items.push(h("li", { class: "flag" }, "Brought in from outside the sources (verb and resource never appear): ", h("code", {}, cmd)));
  } else if (q.status === "answered") items.push(h("li", { class: "pass" }, "Every kubectl command appears in the sources."));
  if (q.judge) {
    items.push(q.judge.length
      ? h("li", { class: "flag" }, `Judge found ${q.judge.length} of ${q.claims} claims unsupported: “${q.judge.map((j) => j.claim).join("”, “")}”`)
      : h("li", { class: "pass" }, `Judge found all ${q.claims} claims supported by the sources.`));
  }
  if (c.downgraded) items.push(h("li", { class: "flag" }, "Downgraded to a refusal: the answer had no valid citation."));
  return h("ul", { class: "checks", "aria-label": "Checks" }, items);
}

function renderDetail(q) {
  const relevant = new Set(q.relevant);
  const sourceIds = new Map(q.sources.map((x) => [x.id, x.label]));
  const t = DATA.meta.threshold;

  const head = h("section", {},
    h("ul", { class: "tags" },
      h("li", { class: "tag" }, q.id), h("li", { class: "tag" }, TYPE_LABEL[q.type]),
      h("li", { class: "tag" }, q.split === "test" ? "Test (held out)" : "Dev (tuning)"),
      h("li", { class: "tag" }, `Expected: ${q.expected === "answer" ? "an answer" : q.expected === "abstain" ? "a refusal" : "a clarifying question"}`)),
    h("h2", { class: "q-title" }, q.question),
    h("p", { class: "relevant-line" }, q.relevant.length
      ? ["Labelled relevant: ", q.relevant.map(title).join(" · ")]
      : "No runbook covers this question."));

  let body;
  if (q.status === "answered") body = renderAnswerText(q);
  else if (q.status === "needs_clarification") body = h("div", { class: "answer" }, h("p", {}, q.clarifying_question));
  else body = h("div", { class: "answer" }, h("p", {}, q.answer));
  const outcome = h("section", { "aria-labelledby": "h-outcome" },
    h("h3", { id: "h-outcome" }, "Outcome"),
    h("div", { class: `outcome ${q.status}` },
      h("span", { class: `status ${q.status}` }, STATUS_GLYPH[q.status], " ", STATUS_LABEL[q.status]),
      body, gateMeter(q), checksList(q)));

  const sources = q.sources.length ? h("section", { "aria-labelledby": "h-sources" },
    h("h3", { id: "h-sources" }, `Sources given to the model (${q.sources.length})`),
    h("p", { class: "note" }, `The best passages scoring ≥ ${t} after reranking, up to five. They are fenced as untrusted text in the prompt.`),
    h("div", { class: "sources" }, q.sources.map((src) => {
      const ch = DATA.chunks[src.id];
      return h("article", { class: "source", id: `src-${src.label}`, tabindex: -1 },
        h("header", {}, h("span", { class: "label" }, src.label), h("strong", {}, title(ch.doc)), h("span", { class: "muted" }, `→ ${ch.section}`),
          relevant.has(ch.doc) ? h("span", { class: "rel-mark" }, "✓ labelled relevant") : null),
        h("pre", { class: "chunk-text" }, ch.text));
    }))) : null;

  const methods = h("section", { "aria-labelledby": "h-methods" },
    h("h3", { id: "h-methods" }, "Four retrievers, same question"),
    h("p", { class: "note" }, "Top five runbooks from each method in the retrieval lab. ✓ marks runbooks labelled relevant. MRR is 1 ÷ the rank of the first relevant runbook."),
    h("div", { class: "methods" }, Object.entries(q.methods).map(([name, m]) => h("div", { class: "method" },
      h("h4", {}, METHOD_INFO[name][0], h("span", {}, m.mrr == null ? "" : `MRR ${fix(m.mrr, 2)}`)),
      h("p", { class: "desc" }, `${METHOD_INFO[name][1]} · ${ms(m.ms)}`),
      h("ol", {}, m.docs.map((d) => h("li", { class: relevant.has(d) ? "rel" : null, title: title(d) }, short(d))))))));

  const tbody = h("tbody");
  let cutDrawn = false;
  q.candidates.forEach((c, i) => {
    const ch = DATA.chunks[c.id];
    const below = c.rr == null || c.rr < t;
    const textRow = h("tr", { class: "text-row", hidden: true }, h("td", { colspan: 7 }, h("pre", { class: "chunk-text" }, ch.text)));
    const toggle = h("button", { class: "row-toggle", type: "button", "aria-expanded": "false", title: title(ch.doc), onclick: (e) => {
      const open = textRow.hidden; textRow.hidden = !open; e.currentTarget.setAttribute("aria-expanded", String(open));
    } }, short(ch.doc));
    const cls = [below ? "below" : "", below && !cutDrawn && i > 0 ? "cut" : ""].join(" ").trim();
    if (below) cutDrawn = true;
    tbody.append(h("tr", { class: cls || null },
      h("td", { class: "num" }, i + 1),
      h("td", {}, sourceIds.has(c.id) ? h("span", { class: "src-label" }, sourceIds.get(c.id)) : ""),
      h("td", {}, toggle, " ", relevant.has(ch.doc) ? h("span", { class: "rel-mark", title: "Labelled relevant" }, "✓") : "", h("div", { class: "muted" }, ch.section)),
      h("td", { class: "num" }, c.rr == null ? "—" : c.rr, h("span", { class: "bar", style: null, "data-w": c.rr ?? 0 })),
      h("td", { class: "num" }, fix(c.rrf, 4)),
      h("td", { class: "num" }, c.vr ? `${fix(c.vs)} (#${c.vr})` : "—"),
      h("td", { class: "num" }, c.kr ? `${fix(c.ks)} (#${c.kr})` : "—")));
    tbody.append(textRow);
  });
  const ledger = h("section", { "aria-labelledby": "h-cands" },
    h("h3", { id: "h-cands" }, "Candidate ledger"),
    h("p", { class: "note" }, `Hybrid search's top ${q.candidates.length} passages, in reranked order. S-labels mark the passages given to the model (the best five at or above ${t}); the rule marks the threshold. Click a runbook to read the passage. None of these numbers is a probability: cosine similarity and ts_rank are only comparable within one question and one method.`),
    h("div", { class: "table-wrap" }, h("table", { class: "ledger cand" },
      h("thead", {}, h("tr", {}, h("th", { class: "num" }, "#"), h("th", {}, "Source"), h("th", {}, "Runbook → section"),
        h("th", { class: "num" }, "Rerank 0–10"), h("th", { class: "num" }, "RRF"), h("th", { class: "num" }, "Cosine (rank)"), h("th", { class: "num" }, "ts_rank (rank)"))),
      tbody)));

  const stages = [["embed", "Embed question"], ["search_sql", "Search (SQL)"], ["rerank", "Rerank"], ["generate", "Generate"]].filter(([k]) => q.ms[k] != null);
  const total = stages.reduce((sum, [k]) => sum + q.ms[k], 0);
  const timing = h("section", { "aria-labelledby": "h-time" },
    h("h3", { id: "h-time" }, "Time and cost"),
    h("div", { class: "timing" }, stages.map(([k, label]) => h("div", {},
      h("span", {}, label), h("span", { class: "track" }, h("i", { "data-w": (100 * q.ms[k]) / total })), h("span", { class: "num" }, ms(q.ms[k])))),
      h("div", {}, h("strong", {}, "Total"), h("span"), h("strong", { class: "num" }, ms(total)))),
    h("p", { class: "note" }, `API cost for this question: $${q.cost_usd.toFixed(5)}. Measured from a laptop, so network round trips are included.`));

  $("detail").replaceChildren(...[head, outcome, sources, methods, ledger, timing].filter(Boolean));
  applyWidths($("detail"));
}

// Widths are set from JS (not inline style attributes) so the page can run under a strict CSP.
function applyWidths(root) {
  for (const el of root.querySelectorAll(".meter-fill")) el.style.width = `${el.dataset.w * 10}%`;
  for (const el of root.querySelectorAll(".meter-tick")) el.style.left = `${el.dataset.left * 10}%`;
  for (const el of root.querySelectorAll(".bar")) el.style.width = `${el.dataset.w * 4}px`;
  for (const el of root.querySelectorAll(".track i")) el.style.width = `${el.dataset.w}%`;
}

// --- routing ------------------------------------------------------------------------

let lastQuestion = "q001";
function route() {
  const id = location.hash.slice(1) || "overview";
  const q = DATA.questions.find((x) => x.id === id);
  const view = q ? "question" : "overview";
  $("overview").hidden = view !== "overview";
  $("question-view").hidden = view !== "question";
  for (const a of document.querySelectorAll(".tabs a")) a.setAttribute("aria-current", a.dataset.view === view ? "page" : "false");
  if (q) {
    lastQuestion = q.id;
    document.querySelector('.tabs a[data-view="question"]').href = `#${q.id}`;
    renderList(q.id);
    renderDetail(q);
    // Scroll only the list (scrollIntoView would also scroll the page past the header).
    const list = $("question-list"), item = list.querySelector('[aria-current="true"]');
    if (item) {
      const top = item.offsetTop - list.offsetTop;
      if (top < list.scrollTop || top > list.scrollTop + list.clientHeight - item.offsetHeight)
        list.scrollTop = top - list.clientHeight / 3;
    }
    document.title = `${q.id} · KubeRAG Retrieval Inspector`;
  } else document.title = "KubeRAG · Retrieval Inspector";
  hideTip();
}

async function main() {
  const res = await fetch("data/replay.json");
  if (!res.ok) throw new Error(`replay.json: HTTP ${res.status}`);
  DATA = await res.json();
  const typeSelect = $("filter-type");
  for (const [k, v] of Object.entries(TYPE_LABEL)) typeSelect.append(h("option", { value: k }, v));
  typeSelect.addEventListener("change", (e) => { state.type = e.target.value; renderList(lastQuestion); });
  $("filter-split").addEventListener("change", (e) => { state.split = e.target.value; renderList(lastQuestion); });
  $("search").addEventListener("input", (e) => { state.search = e.target.value; renderList(lastQuestion); });
  renderOverview();
  $("loading").remove();
  window.addEventListener("hashchange", route);
  route();
}

main().catch((err) => {
  $("loading").textContent = `Could not load the recorded runs (${err.message}). Serve this folder over HTTP, e.g. python3 -m http.server.`;
});
