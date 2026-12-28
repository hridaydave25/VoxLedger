const $ = (id) => document.getElementById(id);
const billing = "/invoices/draft";
const examples = {
  en: "Make an invoice for Sharma for 3 meter cotton at 150",
  hi: "शर्मा को ३ meter कॉटन १५० rate से बिल बनाओ",
  gu: "શર્મા ને ૩ meter કોટન ૧૫૦ ના rate બિલ બનાવો",
  hinglish: "Sharma को 3 meter cotton 150 बिल बनाओ",
};
const state = {customers: [], products: [], rows: [], draft: null, questions: []};
const money = new Intl.NumberFormat("en-IN", {style: "currency", currency: "INR"});
let busy = false;
let toastTimer;

function node(tag, content, className) {
  const element = document.createElement(tag);
  if (content !== undefined) element.textContent = content;
  if (className) element.className = className;
  return element;
}

function notice(message, error = false) {
  clearTimeout(toastTimer);
  const status = $("status");
  status.textContent = message;
  status.classList.toggle("error", error);
  status.hidden = false;
  if (!error) toastTimer = setTimeout(() => { status.hidden = true; }, 4200);
}

async function api(path, method = "GET", payload) {
  const response = await fetch("/api/v1" + path, {
    method,
    ...(payload === undefined ? {} : {
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload),
    }),
  });
  const data = await response.json();
  if (!response.ok) {
    const detail = Array.isArray(data.detail)
      ? data.detail.map(({loc, msg}) => loc.slice(1).join(" · ") + " — " + msg).join("\n")
      : data.detail;
    throw new Error(detail || "Request failed. Please retry.");
  }
  return data;
}

async function run(operation) {
  if (busy) return;
  busy = true;
  const pages = Array.from(document.querySelectorAll("main > section"));
  const active = document.activeElement;
  pages.forEach((page) => { page.inert = true; });
  $("status").hidden = true;
  try {
    await operation();
  } catch (error) {
    notice(error.message, true);
  } finally {
    busy = false;
    pages.forEach((page) => { page.inert = false; });
    updateSummary();
    if (active?.isConnected && active.closest("section:not([hidden])") && !active.disabled) {
      active.focus({preventScroll: true});
    }
  }
}

function openPage(page) {
  for (const button of document.querySelectorAll("[data-page]")) {
    const selected = button.dataset.page === page;
    $(button.dataset.page).hidden = !selected;
    if (selected) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
}

function setOptions(select, records, idKey, placeholder, value) {
  select.replaceChildren(new Option(placeholder, ""));
  for (const record of records) select.add(new Option(record.name, record[idKey]));
  select.value = value || "";
}

function line(data = {}) {
  return {
    product_id: data.product_id || "",
    quantity: data.quantity ?? "",
    unit_price: data.unit_price ?? "",
    catalogueRate: data.catalogueRate ?? data.price_source === "catalogue",
    sourceName: data.sourceName,
    checks: data.checks || [],
  };
}

function labelled(text, input) {
  const label = node("label", text);
  label.append(input);
  return label;
}

function numeric(value, isRate) {
  const input = node("input");
  input.inputMode = "decimal";
  input.value = value;
  input.pattern = isRate ? "[0-9]{1,10}(?:\\.[0-9]{1,2})?" : "[0-9]{1,12}(?:\\.[0-9]{1,4})?";
  input.title = isRate ? "Enter digits with up to two decimal places" : "Enter digits with up to four decimal places";
  return input;
}

function renderCheck(row, check, input) {
  const rate = check.field.endsWith(".unit_price");
  const field = rate ? "unit_price" : "quantity";
  const box = node("div", undefined, "notice warning number-review");
  const title = rate ? "Verify unit rate" : "Verify quantity";
  box.append(node("strong", title));
  const readings = [
    check.original && "Spoken or written as “" + check.original + "”",
    check.interpreted !== null && check.interpreted !== undefined && "Read as " + check.interpreted,
    check.catalogue_rate && "Catalogue rate " + money.format(check.catalogue_rate),
    check.reviewed_suggestion && "Reviewed reading " + check.reviewed_suggestion,
  ].filter(Boolean);
  if (readings.length) box.append(node("span", readings.join(" · ")));
  const actions = node("div", undefined, "actions");
  for (const choice of new Set([...(check.choices || []), check.reviewed_suggestion])) {
    if (!choice || choice === "other") continue;
    const button = node("button", "Use " + choice, "secondary");
    button.type = "button";
    button.onclick = () => {
      input.value = choice;
      row[field] = choice;
      $("clarified").checked = false;
      input.closest("fieldset").querySelector(".verified-note")?.remove();
      if (rate) row.catalogueRate = false;
      updateSummary();
      input.focus();
    };
    actions.append(button);
  }
  box.append(actions);
  if (check.original && check.original.length <= 50 && check.original.trim().split(/\s+/).length <= 4) {
    const reason = node("select");
    reason.add(new Option("This invoice only", "invoice_only"));
    reason.add(new Option("Suggest number spelling", "spelling"));
    const feedback = node("button", "Send number feedback", "secondary");
    feedback.type = "button";
    feedback.onclick = () => run(async () => {
      if (!row[field] || !input.reportValidity()) throw new Error("Enter the corrected number in digits first.");
      const result = await api("/ai/number-feedback", "POST", {
        phrase: check.original, digits: row[field], reason: reason.value,
      });
      const notices = {
        invoice_only: "Feedback recorded for this invoice. Save the draft to apply the amount.",
        submitted_for_review: "Spelling suggestion submitted for review. Save the draft to apply the amount.",
        requires_rule_review: "This number spelling requires a rule review. Save the draft to apply the amount.",
      };
      notice(notices[result.status]);
    });
    box.append(labelled("Correction scope", reason), feedback);
  } else {
    box.append(node("span", "Enter the verified value in digits."));
  }
  return box;
}

function renderRows() {
  const container = $("items");
  container.replaceChildren();
  state.rows.forEach((row, index) => {
    const card = node("fieldset", undefined, "line-card");
    card.append(node("legend", "Item " + (index + 1)));
    const fields = node("div", undefined, "line-fields");
    const product = node("select");
    setOptions(product, state.products, "product_id", "Choose product", row.product_id);
    product.required = true;
    const quantity = numeric(row.quantity, false);
    const rate = numeric(row.unit_price, true);
    quantity.required = true;
    rate.required = true;
    const unitHelp = node("p", undefined, "muted");
    const describeProduct = () => {
      const record = state.products.find((item) => item.product_id === row.product_id);
      unitHelp.textContent = record
        ? "Unit: " + record.unit + " · GST: " + (record.gst_rate ?? "unavailable") + " · Catalogue rate: "
          + (record.default_price === null ? "unavailable" : money.format(record.default_price))
        : row.sourceName ? "Extracted product: " + row.sourceName : "";
    };
    product.onchange = () => {
      const previous = state.products.find((item) => item.product_id === row.product_id);
      row.product_id = product.value;
      row.sourceName = undefined;
      const next = state.products.find((item) => item.product_id === row.product_id);
      if (previous && previous.unit !== next?.unit) row.quantity = "";
      row.unit_price = next?.default_price ?? "";
      row.catalogueRate = row.unit_price !== "";

      const rateCheck = row.checks.find((check) => check.field.endsWith(".unit_price"));
      if (rateCheck) {
        const itemNumber = Number(rateCheck.field.split(".")[1]) + 1;
        row.checks = row.checks.filter((check) => check !== rateCheck);
        const questions = state.questions.filter((question) =>
          !(question.startsWith("Item " + itemNumber + " ") && question.includes("Which rate should I use?")) &&
          !question.startsWith("Confirm unit_price for item " + itemNumber + "(") &&
          !question.startsWith("Confirm unit_price for item " + itemNumber + " ")
        );
        if (questions.length !== state.questions.length) renderQuestions(questions);
      }

      row.checks = [];
      $("clarified").checked = false;
      renderRows();
      container.children[index].querySelector("select").focus();
      updateSummary();
    };
    function edited(field) {
      row.checks = row.checks.filter((entry) => !entry.field.endsWith("." + field));
      card.querySelector(".verified-note")?.remove();
      $("clarified").checked = false;
      updateSummary();
    }
    quantity.oninput = () => {
      row.quantity = quantity.value.trim();
      edited("quantity");
    };
    rate.oninput = () => {
      row.unit_price = rate.value.trim();
      row.catalogueRate = false;
      edited("unit_price");
    };
    fields.append(labelled("Product", product), labelled("Quantity", quantity), labelled("Unit rate (₹)", rate));
    card.append(fields, unitHelp);
    describeProduct();
    const verified = row.checks.filter((check) => check.status === "verified");
    if (verified.length) {
      card.append(node("p", "Verified in note: " + verified.map((check) =>
        (check.field.endsWith(".quantity") ? "quantity " : "rate ") + check.parsed).join(" · "), "muted verified-note"));
    }
    for (const check of row.checks.filter((entry) => entry.status !== "verified")) {
      card.append(renderCheck(row, check, check.field.endsWith(".unit_price") ? rate : quantity));
    }
    const remove = node("button", "Remove item", "text-button danger");
    remove.type = "button";
    remove.hidden = closed();
    remove.onclick = () => { state.rows.splice(index, 1); renderRows(); updateSummary(); };
    card.append(remove);
    container.append(card);
  });
}

function closed() {
  return ["CONFIRMED", "CANCELLED"].includes(state.draft?.state);
}

function payload() {
  return {
    customer_id: $("customer").value || null,
    supply_type: $("supply").value || null,
    items: state.rows.map(({product_id, quantity, unit_price, catalogueRate}) => ({
      product_id, quantity: quantity || null,
      ...(catalogueRate ? {} : {unit_price: unit_price || null}),
    })),
  };
}

function snapshot(draft) {
  return JSON.stringify({
    customer_id: draft.customer_id,
    supply_type: draft.supply_type,
    items: draft.items.map(({product_id, quantity, unit_price, price_source}) => ({
      product_id, quantity,
      ...(price_source === "catalogue" ? {} : {unit_price}),
    })),
  });
}

function renderQuestions(questions) {
  state.questions = questions;
  $("questions").replaceChildren(...questions.map((question) => node("li", question)));
  $("clarification").hidden = !questions.length;
  $("clarified").checked = false;
}

function updateSummary() {
  const draft = state.draft;
  const dirty = draft && snapshot(draft) !== JSON.stringify(payload());
  const complete = state.rows.every((row) => row.product_id && Number(row.quantity) > 0 &&
    row.unit_price !== "" && Number(row.unit_price) >= 0);
  const reviewed = complete && (!state.questions.length || $("clarified").checked);
  const statuses = {INCOMPLETE: "Incomplete", PENDING_CONFIRMATION: "Ready to confirm", CONFIRMED: "Confirmed", CANCELLED: "Cancelled"};
  $("draft-status").textContent = dirty ? "Unsaved changes" : statuses[draft?.state] || "New bill";
  $("save-draft").disabled = busy || !reviewed || Boolean(draft && !dirty);
  $("confirm-draft").disabled = busy || dirty || !reviewed || draft?.state !== "PENDING_CONFIRMATION";
  $("confirm-draft").hidden = closed();
  $("cancel-draft").hidden = !draft || closed();
  $("reload").hidden = !draft;
  $("editor").disabled = closed();
  $("editor").hidden = draft?.state === "CANCELLED";
  $("note-panel").hidden = Boolean(draft);
  $("new-bill").hidden = !closed();
  $("delivery").hidden = draft?.state !== "CONFIRMED";
  $("download-pdf").disabled = !draft?.invoice_id;
  if (!draft) $("summary-note").textContent = "Save a draft to calculate GST and totals.";
  else if (dirty) $("summary-note").textContent = "Save your changes to update the totals.";
  else if (draft.invoice_number) $("summary-note").textContent = draft.invoice_number;
  else if (draft.state === "CANCELLED") $("summary-note").textContent = "This draft was cancelled.";
  else if (!draft.totals) {
    const missing = draft.missing_fields.map((field) => {
      const match = /^items\.(\d+)\.(\w+)$/.exec(field);
      if (match) return "item " + (Number(match[1]) + 1) + " " + ({unit_price: "rate", gst_rate: "GST"}[match[2]] || match[2]);
      return {customer_id: "customer", supply_type: "supply type", items: "line items"}[field] || field;
    });
    $("summary-note").textContent = "Complete: " + missing.join(", ") + ".";
  } else $("summary-note").textContent = "Review the totals before confirming.";
  $("totals").hidden = !draft?.totals || Boolean(dirty) || draft?.state === "CANCELLED";
  $("totals").replaceChildren();
  if (!$("totals").hidden) {
    for (const [key, label] of Object.entries({
      subtotal: "Subtotal", cgst: "CGST", sgst: "SGST", igst: "IGST", grand_total: "Grand total",
    })) {
      const className = key === "grand_total" ? "total" : undefined;
      $("totals").append(node("dt", label, className), node("dd", money.format(draft.totals[key]), className));
    }
  }
  if (draft?.state === "CONFIRMED") renderWhatsAppPreview();
}

function renderWhatsAppPreview() {
  const draft = state.draft;
  const customer = state.customers.find((record) => record.customer_id === draft.customer_id);
  const name = customer?.name || draft.customer_id;
  const number = draft.invoice_number;
  const total = money.format(draft.totals.grand_total);
  const messages = {
    en: "Hello " + name + ", your invoice " + number + " totals " + total + ".",
    hi: "नमस्ते " + name + ", आपके बिल " + number + " की कुल राशि " + total + " है।",
    gu: "નમસ્તે " + name + ", તમારા બિલ " + number + " ની કુલ રકમ " + total + " છે.",
    hinglish: "Namaste " + name + ", aapke bill " + number + " ka total " + total + " hai.",
  };
  $("preview").textContent = messages[$("share-language").value];
}

function renderCatalogue() {
  setOptions($("customer"), state.customers, "customer_id", "Choose customer", $("customer").value);
  const fill = (id, records, description) => {
    $(id).replaceChildren(...records.map((record) => {
      const entry = node("li");
      entry.append(node("strong", record.name), node("span", description(record), "muted"));
      return entry;
    }));
  };
  fill("customer-list", state.customers, (customer) => customer.aliases.join(", ") || customer.customer_id);
  fill("product-list", state.products, (product) => [
    product.default_price === null ? "Rate unavailable" : money.format(product.default_price) + " / " + product.unit,
    product.gst_rate === null ? "GST unavailable" : product.gst_rate + "% GST",
  ].join(" · "));
  renderRows();
}

function loadDraft(draft) {
  state.draft = draft;
  $("customer").value = draft.customer_id || "";
  $("supply").value = draft.supply_type || "";
  state.rows = draft.items.map((item, index) => line({
    ...item, checks: [],
  }));
  renderQuestions([]);
  sessionStorage.setItem("voxledger.draft", draft.draft_id);
  renderRows();
  if (draft.state === "CONFIRMED") $("share-language").value = $("language").value;
}

function message() {
  return {text: $("message").value.trim(), active_draft: Boolean(state.draft && !closed())};
}

async function extract(selected = false) {
  const result = await api("/ai/extract" + (selected ? "?selected_intent=CREATE_INVOICE" : ""), "POST", message());
  $("select-invoice").hidden = !result.choices?.some(({intent}) => intent === "CREATE_INVOICE");
  if (!result.resolved_items) {
    $("intent-result").hidden = false;
    $("intent-result").textContent = result.message || result.clarification_questions?.join(" ") || "Please specify the invoice request.";
    return;
  }
  $("intent-result").hidden = true;
  $("customer").value = result.customer_id || "";
  const checks = new Map();
  for (const check of result.number_checks || []) checks.set(check.field, check);
  for (const field of result.confirmation_required || []) {
    if (!checks.has(field)) checks.set(field, {field, status: "needs_digits"});
  }
  state.rows = result.resolved_items.map((item, index) => line({
    ...item,
    sourceName: item.product_name,
    catalogueRate: result.defaults_used?.includes("items." + index + ".unit_price") || false,
    checks: [...checks.values()].filter(({field}) => field.startsWith("items." + index + ".")),
  }));
  renderQuestions(result.clarification_questions || []);
  renderRows();
  notice(result.source === "local" ? "Bill extracted locally. Review the items below." : "Bill extracted. Review the items below.");
}

function reset() {
  state.draft = null;
  $("share").reset();
  $("pdf-error").hidden = true;
  state.rows = [];
  sessionStorage.removeItem("voxledger.draft");
  $("draft-form").reset();
  $("note-form").reset();
  $("intent-result").hidden = true;
  $("select-invoice").hidden = true;
  renderQuestions([]);
  updateLanguage();
  renderRows();
  updateSummary();
  $("message").focus();
}

function updateLanguage() {
  const language = $("language").value;
  $("message").placeholder = examples[language];
  $("message").lang = language === "hinglish" ? "hi-Latn" : language;
}

for (const button of document.querySelectorAll("[data-page]")) {
  button.onclick = () => openPage(button.dataset.page);
}
$("language").onchange = updateLanguage;
$("example").onclick = () => { $("message").value = examples[$("language").value]; $("message").focus(); };
$("classify").onclick = () => {
  if (!$("note-form").reportValidity()) return;
  run(async () => {
    const result = await api("/ai/classify", "POST", message());
    $("select-invoice").hidden = !result.choices?.some(({intent}) => intent === "CREATE_INVOICE");
    $("intent-result").textContent = [
      result.intent && result.intent !== "UNKNOWN" ? result.intent.replaceAll("_", " ").toLowerCase() : "",
      result.message,
    ].filter(Boolean).join(" · ");
    $("intent-result").hidden = false;
  });
};
$("note-form").onsubmit = (event) => { event.preventDefault(); run(extract); };
$("select-invoice").onclick = () => run(() => extract(true));
$("clarified").onchange = updateSummary;
$("customer").onchange = updateSummary;
$("supply").onchange = updateSummary;
$("add-item").onclick = () => {
  state.rows.push(line());
  renderRows();
  $("items").lastElementChild.querySelector("select").focus();
  updateSummary();
};
$("draft-form").onsubmit = (event) => {
  event.preventDefault();
  run(async () => {
    const draft = state.draft;
    if (closed() || (state.questions.length && !$("clarified").checked)) return;
    const path = draft ? billing + "/" + draft.draft_id : billing;
    const saved = await api(path, draft ? "PATCH" : "POST", {
      ...payload(),
      ...(draft ? {expected_revision: draft.revision} : {}),
    });
    loadDraft(saved);
    notice("Draft saved.");
  });
};
$("reload").onclick = () => run(async () => {
  const draft = await api(billing + "/" + state.draft.draft_id);
  state.rows = [];
  renderQuestions([]);
  loadDraft(draft);
  notice("Saved draft loaded.");
});
for (const action of ["confirm", "cancel"]) {
  $(action + "-draft").onclick = () => run(async () => {
    const draft = state.draft;
    if (action === "confirm" && (snapshot(draft) !== JSON.stringify(payload()) ||
        (state.questions.length && !$("clarified").checked))) return;
    const updated = await api(billing + "/" + draft.draft_id + "/" + action, "POST", {
      expected_revision: draft.revision,
    });
    loadDraft(updated);
    notice(action === "confirm" ? "Invoice confirmed." : "Draft cancelled.");
  });
}
for (const option of $("language").options) $("share-language").add(option.cloneNode(true));
$("share-language").onchange = renderWhatsAppPreview;
$("download-pdf").onclick = () => run(async () => {
  const draft = state.draft;
  if (draft?.state !== "CONFIRMED" || !draft.invoice_id) return;
  const status = $("pdf-error");
  status.hidden = true;

  try {
    const response = await fetch("/api/v1/invoices/" + encodeURIComponent(draft.invoice_id) + "/pdf");
    if (!response.ok) {
      const error = await response.json().catch(() => null);
      const reason = typeof error?.detail === "string" ? error.detail : "Server returned HTTP " + response.status + ".";
      throw new Error(reason);
    }
    const pdf = await response.blob();
    if (pdf.type !== "application/pdf" || !pdf.size) throw new Error("The server returned an invalid PDF.");
    const url = URL.createObjectURL(pdf);
    const link = node("a");
    link.href = url;
    link.download = (draft.invoice_number || draft.invoice_id) + ".pdf";
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  } catch (error) {
    status.textContent = "Invoice PDF unavailable. " + (error instanceof TypeError
      ? "Check your connection and try again."
      : error.message);
    status.hidden = false;
  }
});
$("share").onsubmit = (event) => {
  event.preventDefault();
  if (state.draft?.state !== "CONFIRMED") return;
  const phone = $("phone").value.slice(1);
  const text = encodeURIComponent($("preview").textContent);
  window.open("https://wa.me/" + phone + "?text=" + text, "_blank", "noopener,noreferrer");
};
$("new-bill").onclick = reset;

for (const [formId, endpoint, idKey] of [
  ["customer-form", "customers", "customer_id"],
  ["product-form", "products", "product_id"],
]) {
  $(formId).onsubmit = (event) => {
    event.preventDefault();
    run(async () => {
      const data = Object.fromEntries(new FormData(event.target));
      const id = Array.from(crypto.getRandomValues(new Uint8Array(12)), (byte) => byte.toString(16).padStart(2, "0")).join("");
      const name = data.name.trim();
      if (!name) throw new Error("Enter a name.");
      const record = await api("/" + endpoint, "POST", {
        ...data, name, [idKey]: id,
        aliases: data.aliases.split(",").map((value) => value.trim()).filter(Boolean),
      });
      state[endpoint].push(record);
      renderCatalogue();
      event.target.reset();
      notice(endpoint === "customers" ? "Customer added." : "Product added.");
    });
  };
}

updateLanguage();
run(async () => {
  [state.customers, state.products] = await Promise.all([api("/customers"), api("/products")]);
  renderCatalogue();
  const stored = sessionStorage.getItem("voxledger.draft");
  if (stored) {
    try {
      loadDraft(await api(billing + "/" + stored));
    } catch (error) {
      if (error.message !== "Draft not found") throw error;
      sessionStorage.removeItem("voxledger.draft");
      notice("The saved draft is no longer available.", true);
    }
  }
});
