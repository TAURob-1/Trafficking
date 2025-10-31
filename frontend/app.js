async function postJSON(url, body) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body)
  });

  if (!res.ok) {
    let errorMessage = `Request failed: ${res.status}`;
    try {
      const errorData = await res.json();
      if (errorData.detail) {
        errorMessage = errorData.detail;
        if (errorData.errors && Array.isArray(errorData.errors)) {
          errorMessage += "\n" + errorData.errors.join("\n");
        }
      }
    } catch {
      const text = await res.text();
      errorMessage = text || errorMessage;
    }
    throw new Error(errorMessage);
  }

  return res.json();
}

function setLoading(buttonId, isLoading) {
  const button = $(buttonId);
  if (!button) return;

  if (isLoading) {
    button.disabled = true;
    button.dataset.originalText = button.textContent;
    button.textContent = "Loading...";
  } else {
    button.disabled = false;
    button.textContent = button.dataset.originalText || button.textContent;
  }
}

const $ = (id) => document.getElementById(id);

const channelLabels = {
  GoogleAdsSearch: "Google Ads (Search)",
  GoogleAdsYouTube: "Google Ads (YouTube)",
  Meta: "Meta Ads",
  CM360: "CM360",
  DV360: "DV360",
  TTD: "The Trade Desk",
  "Linear TV": "Linear TV"
};

const channelInputs = Array.from(document.querySelectorAll('input[name="channel-select"]'));
const objectiveInput = $("objective");
const promptInput = $("prompt");
const trafficSpecEl = $("trafficSpec");
const blueprintSelect = $("blueprintSelect");
const blueprintBody = $("blueprintBody");
const summaryEl = $("summary");
const keyNotesEl = $("keyNotes");
const instructionsInput = $("instructions");
const strategyEl = $("strategy");

const defaultPrompt =
  "Create Expedia UK Awareness 1 Nov-30 Nov. Budget GBP 350k across DV360, CM360, Meta, Google Ads Search/YouTube, TTD. Mirror the prior Expedia UK awareness plan.";

promptInput.value = defaultPrompt;

let currentResolved = null;
let currentBlueprint = null;
let lastKeyChecks = [];
let lastExports = null;
let approvalNote = null;

function getSelectedChannels() {
  return channelInputs.filter((input) => input.checked).map((input) => input.value);
}

function normaliseObjective(value = "") {
  return value.toLowerCase().startsWith("direct") ? "DirectResponse" : "Awareness";
}

function formatCurrency(value, currency = "GBP") {
  if (!value) return "£0";
  const number = typeof value === "number" ? value : Number(value);
  try {
    return new Intl.NumberFormat("en-GB", {
      style: "currency",
      currency,
      maximumFractionDigits: 0
    }).format(number);
  } catch {
    return `${currency} ${number.toLocaleString("en-GB")}`;
  }
}

function formatPercent(fraction) {
  if (typeof fraction !== "number") return "-";
  return `${Math.round(fraction * 1000) / 10}%`;
}

function channelName(code) {
  return channelLabels[code] || code;
}

function populateForm(resolved) {
  const { campaign } = resolved;
  if (!campaign) return;
  objectiveInput.value = normaliseObjective(campaign.objective);
  $("market").value = campaign.market || "";
  $("budget").value = campaign.budget ? String(campaign.budget) : "";
  if (campaign.dates) {
    $("startDate").value = campaign.dates.start || "";
    $("endDate").value = campaign.dates.end || "";
  }
}

function renderTrafficSpec(resolved) {
  const { summary, campaign, channels, assumptions, extras, questions } = resolved;
  const parts = [];
  if (summary) {
    parts.push(`<p>${summary}</p>`);
  }

  if (campaign) {
    const metaPieces = [
      `<strong>Client:</strong> ${campaign.client || "-"}`,
      campaign.market ? `<strong>Market:</strong> ${campaign.market}` : "",
      campaign.objective ? `<strong>Objective:</strong> ${campaign.objective}` : "",
      campaign.budget
        ? `<strong>Budget:</strong> ${formatCurrency(campaign.budget, campaign.currency || "GBP")}`
        : ""
    ].filter(Boolean);
    parts.push(`<p>${metaPieces.join(" · ")}</p>`);
  }

  if (channels?.length) {
    const channelItems = channels
      .map(
        (channel) =>
          `<li><strong>${channelName(channel.channel)}:</strong> ${formatPercent(
            channel.budget_split
          )} of spend — ${channel.focus || "Focus TBD"}</li>`
      )
      .join("");
    parts.push(`<h4>Channel Plan</h4><ul>${channelItems}</ul>`);
    const notesList = channels
      .filter((c) => c && c.notes)
      .map((c) => `<li><strong>${channelName(c.channel)}:</strong> ${c.notes}</li>`) 
      .join("");
    if (notesList) {
      parts.push(`<h4>Channel Notes</h4><ul>${notesList}</ul>`);
    }
  }

  if (assumptions?.length) {
    parts.push(
      `<h4>Assumptions</h4><ul>${assumptions.map((item) => `<li>${item}</li>`).join("")}</ul>`
    );
  }

  if (questions?.length) {
    parts.push(
      `<h4>Clarifications</h4><ul>${questions
        .map((q) => `<li>${q.label}${q.required ? " (required)" : ""}</li>`)
        .join("")}</ul>`
    );
  }

  if (extras?.length) {
    parts.push(`<h4>Additional Notes</h4><ul>${extras.map((item) => `<li>${item}</li>`).join("")}</ul>`);
  }

  trafficSpecEl.innerHTML = parts.join("") || "No specification generated yet.";
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/\"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function renderStrategy() {
  if (!strategyEl) return;
  const raw = (instructionsInput?.value || "").trim();
  if (!raw) {
    strategyEl.textContent = "No instructions added.";
    return;
  }
  const items = raw.split(/\r?\n/).filter(Boolean).map((line) => `<li>${escapeHtml(line)}</li>`).join("");
  strategyEl.innerHTML = `<ul class="note-list">${items}</ul>`;
}

function renderSummary(summary) {
  if (!summary || !summary.channel_breakdown) {
    summaryEl.textContent = "Generate a blueprint to view the cross-channel summary.";
    return;
  }

  const breakdown = summary.channel_breakdown
    .map(
      (item) =>
        `<div class="summary-item"><span>${channelName(item.channel)}</span><span>${formatCurrency(
          item.budget
        )} (${Math.round((Number(item.share_pct) || 0) * 10) / 10}%)</span></div>`
    )
    .join("");

  const creatives = summary.creative_highlights?.length
    ? `<h4>Creative Highlights</h4><ul class="note-list">${summary.creative_highlights
        .map((c) => `<li>${c}</li>`)
        .join("")}</ul>`
    : "";

  const notes = summary.notes?.length
    ? `<h4>Notes</h4><ul class="note-list">${summary.notes.map((n) => `<li>${n}</li>`).join("")}</ul>`
    : "";

  summaryEl.innerHTML = `
    <div class="spec-block">
      <h4>Total Budget</h4>
      <p>${formatCurrency(summary.total_budget)}</p>
    </div>
    <div class="spec-block">
      <h4>Channel & CATP</h4>
      <div class="summary-grid">${breakdown}</div>
    </div>
    ${creatives}
    ${notes}
  `;
}

function populateBlueprintSelect(blueprint) {
  const channels = blueprint.channels || [];
  blueprintSelect.innerHTML = "";
  if (!channels.length) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = "No channels available.";
    blueprintSelect.appendChild(option);
    blueprintBody.textContent = "No blueprint generated.";
    return;
  }

  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = "Select a channel to review details.";
  placeholder.disabled = true;
  blueprintSelect.appendChild(placeholder);

  channels.forEach((channel) => {
    const option = document.createElement("option");
    option.value = channel.channel;
    option.textContent = channelName(channel.channel);
    blueprintSelect.appendChild(option);
  });

  blueprintSelect.value = channels[0].channel;
  renderBlueprintChannel(channels[0].channel);
}

function renderBlueprintChannel(channelCode) {
  if (!currentBlueprint) {
    blueprintBody.textContent = "Generate a blueprint to review details.";
    return;
  }
  const channel = currentBlueprint.channels?.find((item) => item.channel === channelCode);
  if (!channel) {
    blueprintBody.textContent = "Select a channel to view details.";
    return;
  }
  blueprintBody.textContent = JSON.stringify(channel, null, 2);
}

function renderNotes() {
  if (!lastKeyChecks.length && !lastExports && !approvalNote) {
    keyNotesEl.textContent = "Run key checks to populate notes.";
    return;
  }

  const sections = [];
  if (lastKeyChecks.length) {
    sections.push(
      `<div class="spec-block"><h4>Checks</h4><ul class="note-list">${lastKeyChecks
        .map(
          (check) =>
            `<li><strong>${check.name} (${check.status.toUpperCase()}):</strong> ${check.message}</li>`
        )
        .join("")}</ul></div>`
    );
  }

  if (approvalNote) {
    sections.push(`<div class="spec-block"><h4>Approval</h4><p>${approvalNote}</p></div>`);
  }

  if (lastExports && Object.keys(lastExports).length) {
    const exportItems = Object.entries(lastExports)
      .map(
        ([label, href]) =>
          `<li><a class="btn" href="${href}" download>${label}</a></li>`
      )
      .join("");
    sections.push(
      `<div class="spec-block"><h4>Export Files</h4><ul class="note-list">${exportItems}</ul></div>`
    );
  }

  keyNotesEl.innerHTML = sections.join("");
}

async function handleResolve() {
  const prompt = promptInput.value.trim();
  const channels = getSelectedChannels();
  if (!prompt) {
    trafficSpecEl.textContent = "Please add a planner prompt before resolving.";
    return;
  }
  if (!channels.length) {
    trafficSpecEl.textContent = "Select at least one channel to continue.";
    return;
  }

  const payload = {
    client_key: $("client").value,
    objective: objectiveInput.value,
    prompt,
    channels
  };

  // Optional trafficking instructions
  try {
    payload.instructions = (document.getElementById("instructions")?.value || "").trim();
  } catch {}

  setLoading("resolve", true);
  trafficSpecEl.textContent = "Resolving brief with AI...";

  try {
    const resolved = await postJSON("/resolve", payload);
    currentResolved = resolved;
    currentBlueprint = null;
    lastKeyChecks = [];
    lastExports = null;
    approvalNote = null;
    populateForm(resolved);
    renderTrafficSpec(resolved);
    renderStrategy();
    blueprintSelect.innerHTML = `<option value="">Generate a blueprint to review channel configurations.</option>`;
    blueprintBody.textContent = "No blueprint generated.";
    summaryEl.textContent = "Generate a blueprint to view the cross-channel summary.";
    renderNotes();
  } catch (error) {
    trafficSpecEl.innerHTML = `<p style="color: red;">Unable to resolve the brief: ${error.message}</p>`;
    console.error("Resolve error:", error);
  } finally {
    setLoading("resolve", false);
  }
}

async function handleBlueprint() {
  if (!currentResolved) {
    blueprintBody.textContent = "Resolve the brief before generating the blueprint.";
    return;
  }

  setLoading("toBlueprint", true);
  blueprintBody.textContent = "Generating blueprint...";
  summaryEl.textContent = "Generating blueprint...";

  try {
    const blueprint = await postJSON("/tblueprint", currentResolved);
    currentBlueprint = blueprint;
    renderSummary(blueprint.summary);
    populateBlueprintSelect(blueprint);
  } catch (error) {
    blueprintBody.innerHTML = `<p style="color: red;">Unable to generate blueprint: ${error.message}</p>`;
    console.error("Blueprint error:", error);
  } finally {
    setLoading("toBlueprint", false);
  }
}

async function handleKeyChecks() {
  if (!currentBlueprint) {
    keyNotesEl.textContent = "Generate the blueprint before running key checks.";
    return;
  }

  setLoading("check", true);
  keyNotesEl.textContent = "Running key checks...";

  try {
    const result = await postJSON("/key_checks", currentBlueprint);
    lastKeyChecks = result.checks || [];
    renderNotes();
  } catch (error) {
    keyNotesEl.innerHTML = `<p style="color: red;">Unable to run key checks: ${error.message}</p>`;
    console.error("Key checks error:", error);
  } finally {
    setLoading("check", false);
  }
}

function handleApprove() {
  if (!currentBlueprint) {
    keyNotesEl.textContent = "Generate the blueprint before approving.";
    return;
  }
  approvalNote = `Approved for trafficking at ${new Date().toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit"
  })}.`;
  renderNotes();
}

async function handleExport() {
  if (!currentBlueprint) {
    keyNotesEl.textContent = "Generate the blueprint before exporting.";
    return;
  }

  setLoading("export", true);

  try {
    const { files } = await postJSON("/export", currentBlueprint);
    lastExports = files || {};
    renderNotes();
  } catch (error) {
    keyNotesEl.innerHTML = `<p style="color: red;">Unable to export: ${error.message}</p>`;
    console.error("Export error:", error);
  } finally {
    setLoading("export", false);
  }
}

blueprintSelect.addEventListener("change", (event) => {
  if (!event.target.value) return;
  renderBlueprintChannel(event.target.value);
});

$("resolve").addEventListener("click", handleResolve);
$("toBlueprint").addEventListener("click", handleBlueprint);
$("check").addEventListener("click", handleKeyChecks);
$("approve").addEventListener("click", handleApprove);
$("export").addEventListener("click", handleExport);
