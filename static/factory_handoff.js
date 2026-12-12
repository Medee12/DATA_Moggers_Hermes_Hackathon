// Ask who receives the summary before allowing the existing send form to submit.
(() => {
  const dialog = document.getElementById("factory-send-dialog");
  if (!dialog) return;

  const form = document.getElementById("factory-send-form");
  const recipient = document.getElementById("factory-recipient");
  const send = document.getElementById("factory-confirm-send");
  const preview = document.getElementById("factory-send-preview");

  document.getElementById("factory-open-dialog").addEventListener("click", () => {
    form.reset();
    send.disabled = true;
    preview.textContent = "Choose a recipient to continue.";
    dialog.showModal();
  });
  document.getElementById("factory-cancel-send").addEventListener("click", () => dialog.close());

  recipient.addEventListener("change", () => {
    send.disabled = !recipient.value;
    preview.textContent = recipient.value
      ? `Send this summary to ${recipient.selectedOptions[0].textContent}?`
      : "Choose a recipient to continue.";
  });

  // The server also prevents duplicate sends; this keeps the button clear while loading.
  form.addEventListener("submit", () => {
    send.disabled = true;
  });
})();
