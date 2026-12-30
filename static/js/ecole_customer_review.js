(() => {
  "use strict";

  const form = document.getElementById("customer-review");
  if (!form) return;

  const result = document.getElementById("review-result");
  const token = document.getElementById("review-csrf");
  const buttons = Array.from(form.querySelectorAll("button[data-decision]"));

  const endpoint = new URL(form.dataset.endpoint, window.location.origin);

  if (endpoint.origin !== window.location.origin || !token.value) return;

  let busy = false;

  form.addEventListener("submit", event => event.preventDefault());

  buttons.forEach(button => {
    button.disabled = false;

    button.addEventListener("click", async () => {
      if (busy) return;

      const decision = button.dataset.decision;
      if (!["APPROVED", "REJECTED"].includes(decision)) return;

      if (!window.confirm("Confirmer cette decision administrative ?")) return;

      busy = true;
      buttons.forEach(item => { item.disabled = true; });
      result.textContent = "Validation en cours...";

      try {
        const response = await fetch(endpoint.href, {
          method: "POST",
          credentials: "same-origin",
          redirect: "error",
          cache: "no-store",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": token.value
          },
          body: JSON.stringify({decision})
        });

        if (!response.ok) throw new Error("REVIEW_FAILED");

        const receipt = await response.json();

        if (
          receipt.status !== decision ||
          receipt.send_authorized !== false ||
          receipt.crm_write_authorized !== false
        ) {
          throw new Error("INVALID_RECEIPT");
        }

        result.textContent = "Decision enregistree.";
        window.location.reload();

      } catch {
        result.textContent =
          "Resultat non confirme. Actualisez la page avant toute nouvelle tentative.";
      }
    });
  });
})();
