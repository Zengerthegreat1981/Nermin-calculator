// Ask before removing, and stop a second tap while the first one is still saving.
document.addEventListener("submit", (event) => {
  const form = event.target;
  if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) {
    event.preventDefault();
    return;
  }
  if (form.method === "post") {
    const button = event.submitter;
    if (button) setTimeout(() => (button.disabled = true), 0);
  }
});
// Coming back with the phone's back button: enable buttons again.
window.addEventListener("pageshow", () =>
  document.querySelectorAll("button:disabled").forEach((b) => (b.disabled = false))
);
