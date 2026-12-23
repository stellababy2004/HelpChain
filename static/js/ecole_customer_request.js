(function () {
    "use strict";

    const form = document.getElementById("customer-form");
    const button = document.getElementById("submit");
    const result = document.getElementById("result");
    const csrf = document.querySelector('meta[name="csrf-token"]');
    const lang = document.documentElement.lang;
    const live = form && form.dataset.mode === "live-v1";

    if (!form || !button || !result || !csrf) return;

    const messages = {
        bg: {
            loading: "Подготвяме предложението...",
            offer: "Ориентировъчна годишна лицензия: 1200 EUR.",
            clarify: "Необходимо е допълнително уточнение.",
            nurture: "Подходящо за бъдещо обсъждане.",
            safe: "Тестов резултат. Няма запис или изпращане.",
            error: "Заявката не е обработена. Опитайте отново.",
            limit: "Твърде много заявки. Опитайте по-късно."
        },
        fr: {
            loading: "Préparation de votre proposition...",
            offer: "Licence annuelle indicative : 1 200 EUR.",
            clarify: "Des précisions complémentaires sont nécessaires.",
            nurture: "À envisager ultérieurement.",
            safe: "Résultat de test. Aucun enregistrement ni envoi.",
            error: "La demande a échoué. Veuillez réessayer.",
            limit: "Trop de demandes. Réessayez plus tard."
        },
        en: {
            loading: "Preparing your proposal...",
            offer: "Indicative annual licence: EUR 1,200.",
            clarify: "Additional clarification is required.",
            nurture: "Suitable for future discussion.",
            safe: "Test result. Nothing stored or sent.",
            error: "Request failed. Please try again.",
            limit: "Too many requests. Please try later."
        }
    };

    const t = messages[lang];
    if (!t) return;

    const value = id => document.getElementById(id).value;

    button.disabled = false;

    form.addEventListener("submit", async function (event) {
        event.preventDefault();

        if (button.disabled || !form.reportValidity()) return;

        button.disabled = true;
        result.textContent = t.loading;

        try {
            const payload = {
                email: value("email"),
                organization: value("organization"),
                language: lang,
                contact_requested:
                    document.getElementById("contact_requested").checked,
                qualification: {
                    role: value("role"),
                    classes: value("classes"),
                    start: value("start"),
                    budget: value("budget"),
                    organisation_type: value("organisation_type")
                }
            };

            const response = await fetch("/api/ecole/customer-request", {
                method: "POST",
                credentials: "same-origin",
                redirect: "error",
                cache: "no-store",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": csrf.content,
                    "X-HC-Customer-Mode": live ? "live-v1" : "preview"
                },
                body: JSON.stringify(payload)
            });

            if (response.status === 429) {
                result.textContent = t.limit;
                return;
            }

            if (!response.ok) throw new Error("REQUEST_FAILED");

            const data = await response.json();

            if (
                data.preview_only !== !live ||
                data.persisted !== live ||
                (live && !/^[a-f0-9]{32}$/.test(data.request_id || "")) ||
                data.send_authorized !== false ||
                data.crm_write_authorized !== false ||
                data.human_review_required !== true
            ) {
                throw new Error("UNEXPECTED_RESPONSE");
            }

            let message;

            if (
                data.qualification.category === "PILOT_PRIORITY" &&
                data.offer.status === "DRAFT_REVIEW" &&
                data.offer.indicative_annual_eur === 1200
            ) {
                message = t.offer;
            } else if (
                data.qualification.category === "NEEDS_CLARIFICATION"
            ) {
                message = t.clarify;
            } else if (
                data.qualification.category === "NURTURE"
            ) {
                message = t.nurture;
            } else {
                throw new Error("UNEXPECTED_QUALIFICATION");
            }

            const received = {
                bg: "Заявката е запазена за преглед. Няма автоматично изпращане.",
                fr: "Demande enregistrée pour examen. Aucun envoi automatique.",
                en: "Request stored for review. No automatic sending."
            };

            result.textContent = message + "\n\n" +
                (live ? received[lang] : t.safe);

        } catch (_) {
            result.textContent = t.error;
        } finally {
            button.disabled = false;
        }
    });
}());
