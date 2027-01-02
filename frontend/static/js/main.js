/**
 * main.js - Client-side interactivity for the Secure Email Automation & Decision Tracker.
 *
 * Features included in Step 2:
 * - Dynamic "+ Add Project Item" and "Remove" checklist row builder on /compose
 * - Lightweight client-side validation (CSV extension/size, email format, non-empty items)
 * - Helper to keep semantic status badge colors in sync with dropdown selections (used in Step 4)
 */

document.addEventListener("DOMContentLoaded", () => {
  initChecklistBuilder();
  initComposeValidation();
  initStatusDropdownColors();
  initCopyDraftButton();
});

/**
 * Dynamic Checklist Item Builder on /compose
 */
function initChecklistBuilder() {
  const container = document.getElementById("checklist-items-container");
  const addBtn = document.getElementById("add-item-btn");
  if (!container || !addBtn) return;

  function updateRemoveButtons() {
    const rows = container.querySelectorAll(".checklist-row");
    rows.forEach((row) => {
      const removeBtn = row.querySelector(".remove-item-btn");
      if (removeBtn) {
        removeBtn.disabled = rows.length <= 1;
        removeBtn.style.opacity = rows.length <= 1 ? "0.45" : "1";
      }
    });
  }

  addBtn.addEventListener("click", () => {
    const row = document.createElement("div");
    row.className = "checklist-row";

    const input = document.createElement("input");
    input.type = "text";
    input.name = "items[]";
    input.className = "form-control checklist-input";
    input.placeholder = "e.g., Test report";
    input.required = true;

    const removeBtn = document.createElement("button");
    removeBtn.type = "button";
    removeBtn.className = "btn btn-danger btn-sm remove-item-btn";
    removeBtn.title = "Remove item";
    removeBtn.textContent = "Remove";

    row.appendChild(input);
    row.appendChild(removeBtn);
    container.appendChild(row);
    input.focus();
    updateRemoveButtons();
  });

  container.addEventListener("click", (event) => {
    const target = event.target;
    if (target.classList.contains("remove-item-btn")) {
      const rows = container.querySelectorAll(".checklist-row");
      if (rows.length > 1) {
        target.closest(".checklist-row").remove();
        updateRemoveButtons();
      }
    }
  });

  updateRemoveButtons();
}

/**
 * Client-side validation for /compose (mirrors server-side checks for instant UX feedback).
 * Server-side validation in Python always remains the authoritative security check.
 */
function initComposeValidation() {
  const form = document.getElementById("compose-form");
  const errorBox = document.getElementById("compose-client-error");
  if (!form || !errorBox) return;

  const emailPattern = /^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/;
  const maxCsvBytes = 2 * 1024 * 1024; // 2 MB

  function showError(msg) {
    errorBox.textContent = msg;
    errorBox.style.display = "block";
    errorBox.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  function clearError() {
    errorBox.textContent = "";
    errorBox.style.display = "none";
  }

  form.addEventListener("submit", (event) => {
    clearError();

    const recipient = (document.getElementById("recipient")?.value || "").trim();
    const csvInput = document.getElementById("csv_file");
    const csvFile = csvInput && csvInput.files && csvInput.files.length > 0 ? csvInput.files[0] : null;
    const subject = (document.getElementById("subject")?.value || "").trim();
    const message = (document.getElementById("message")?.value || "").trim();
    const itemInputs = Array.from(document.querySelectorAll(".checklist-input"));
    const nonEmptyItems = itemInputs.map((el) => el.value.trim()).filter(Boolean);

    if (csvFile) {
      if (!csvFile.name.toLowerCase().endsWith(".csv")) {
        event.preventDefault();
        showError("Only .csv files are allowed for recipient batch upload.");
        return;
      }
      if (csvFile.size > maxCsvBytes) {
        event.preventDefault();
        showError("The selected CSV file exceeds the 2 MB maximum upload limit.");
        return;
      }
    } else {
      if (!recipient) {
        event.preventDefault();
        showError("Please enter a recipient email address or upload a .csv file.");
        return;
      }
      if (!emailPattern.test(recipient)) {
        event.preventDefault();
        showError(`Please enter a valid email address (received: ${recipient}).`);
        return;
      }
    }

    if (!subject) {
      event.preventDefault();
      showError("Please enter an email subject.");
      return;
    }

    if (!message) {
      event.preventDefault();
      showError("Please enter a message body.");
      return;
    }

    if (nonEmptyItems.length === 0) {
      event.preventDefault();
      showError("Please add at least one project checklist item.");
      return;
    }
  });
}

/**
 * Sync status select dropdown colors dynamically (used on email_detail.html in Step 4).
 */
function initStatusDropdownColors() {
  const selects = document.querySelectorAll("select[data-status-select]");
  if (!selects.length) return;

  function applyColor(selectEl) {
    selectEl.classList.remove("badge-approved", "badge-pending", "badge-change-requested");
    if (selectEl.value === "Approved") {
      selectEl.classList.add("badge-approved");
    } else if (selectEl.value === "Change Requested") {
      selectEl.classList.add("badge-change-requested");
    } else {
      selectEl.classList.add("badge-pending");
    }
  }

  selects.forEach((selectEl) => {
    applyColor(selectEl);
    selectEl.addEventListener("change", () => applyColor(selectEl));
  });
}

/**
 * Copy generated follow-up draft text to clipboard on email_detail.html.
 */
function initCopyDraftButton() {
  const copyBtn = document.getElementById("copy-draft-btn");
  const textarea = document.getElementById("latest-followup-draft");
  const feedback = document.getElementById("copy-draft-feedback");
  if (!copyBtn || !textarea) return;

  copyBtn.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(textarea.value);
    } catch (_err) {
      // Fallback for older browsers / non-HTTPS contexts
      textarea.select();
      document.execCommand("copy");
    }
    if (feedback) {
      feedback.style.display = "block";
      setTimeout(() => {
        feedback.style.display = "none";
      }, 2500);
    }
  });
}
