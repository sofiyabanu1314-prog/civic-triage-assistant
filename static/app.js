"use strict";

const SCENARIOS = {
  flood: {
    location_or_area: "Velachery, Chennai", issue_type: "flooding", urgency_level: "critical",
    user_situation: "family",
    additional_details: "Rising water entering ground floor, children at home, power sparking near meter.",
  },
  power: {
    location_or_area: "Adyar, Chennai", issue_type: "power_outage", urgency_level: "medium",
    user_situation: "student", additional_details: "No power for 5 hours, laptop battery low, exams tomorrow.",
  },
  medical: {
    location_or_area: "Anna Nagar, Chennai", issue_type: "medical_safety", urgency_level: "critical",
    user_situation: "elderly", additional_details: "Elderly father has chest pain and fainted.",
  },
  road: {
    location_or_area: "OMR near Sholinganallur, Chennai", issue_type: "road_traffic", urgency_level: "low",
    user_situation: "commuter", additional_details: "Heavy traffic jam after minor accident ahead.",
  },
};

const form = document.getElementById("triage-form");
const statusEl = document.getElementById("status");
const output = document.getElementById("output");
const submitBtn = document.getElementById("submit-btn");

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

function listBlock(title, items, cls) {
  const box = el("div", undefined, cls);
  box.appendChild(el("h3", title));
  const ul = el("ul");
  items.forEach((i) => ul.appendChild(el("li", i)));
  box.appendChild(ul);
  return box;
}

function render(data) {
  output.replaceChildren();
  const head = el("p");
  head.appendChild(el("span", data.priority_level, "badge " + data.priority_level));
  head.appendChild(el("span", "  Score " + data.priority_score + "/100", "meta"));
  output.appendChild(head);
  output.appendChild(el("p", data.summary));
  if (data.call_emergency_now) {
    output.appendChild(el("div", "Call 112 now for life-threatening danger.", "call"));
  }
  const grid = el("div", undefined, "res-grid");
  grid.appendChild(listBlock("What to do now", data.immediate_actions, "do"));
  grid.appendChild(listBlock("What to avoid", data.avoid, "dont"));
  grid.appendChild(listBlock("Next steps", data.next_steps, "next"));
  grid.appendChild(listBlock("Why this priority", data.context_factors, "why"));
  output.appendChild(grid);
  output.appendChild(listBlock("Emergency contacts", data.emergency_contacts.map((c) => c.name + ": " + c.number), "contacts"));
  output.appendChild(el("p", "Source: " + (data.source === "gemini" ? "AI-enriched" : "rule-based engine") + ". " + data.disclaimer, "meta"));
  output.hidden = false;
}

function showError(msg) {
  output.hidden = true;
  statusEl.replaceChildren(el("div", msg, "error"));
}

document.querySelectorAll("[data-scenario]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const s = SCENARIOS[btn.dataset.scenario];
    Object.keys(s).forEach((k) => { form.elements[k].value = s[k]; });
    form.elements.location_or_area.focus();
  });
});

form.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const payload = Object.fromEntries(new FormData(form).entries());
  if (!payload.location_or_area || payload.location_or_area.trim().length < 2) {
    showError("Please enter a location or area (at least 2 characters).");
    form.elements.location_or_area.focus();
    return;
  }
  submitBtn.disabled = true;
  statusEl.textContent = "Analysing situation...";
  try {
    const res = await fetch("/api/triage", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) {
      const detail = Array.isArray(data.details) ? data.details.map((d) => d.field + ": " + d.message).join("; ") : "";
      showError((data.error || "Request failed") + (detail ? " (" + detail + ")" : ""));
      return;
    }
    statusEl.textContent = "Triage complete: " + data.priority_level + " priority.";
    render(data);
    document.getElementById("results").focus();
  } catch (err) {
    showError("Network error. If this is an emergency, call 112 now.");
  } finally {
    submitBtn.disabled = false;
  }
});
