/** @odoo-module **/

// Two events for Google Analytics: whatsapp_click and generate_lead.
// Nothing is sent unless a Google key is set in the website settings, and
// unless the visitor accepted optional cookies when the cookies bar is on.

const LEAD_KEY = "ss_lead_form";

function consentGiven() {
    if (!document.getElementById("website_cookies_bar")) {
        return true;
    }
    const cookie = document.cookie.split("; ").find((c) => c.startsWith("website_cookies_bar="));
    try {
        return JSON.parse(decodeURIComponent(cookie.split("=").slice(1).join("="))).optional === true;
    } catch {
        return false;
    }
}

function track(name, params) {
    if (typeof window.gtag === "function" && consentGiven()) {
        window.gtag("event", name, params);
    }
}

function pageService() {
    const fromPage = document.querySelector("[data-ss-service]")?.dataset.ssService;
    return fromPage || new URLSearchParams(window.location.search).get("service") || "";
}

document.addEventListener("click", (ev) => {
    const link = ev.target.closest("a[href]");
    if (!link) {
        return;
    }
    if (/^https:\/\/(wa\.me|api\.whatsapp\.com)\//.test(link.href)) {
        track("whatsapp_click", { service: pageService(), page_path: window.location.pathname });
    } else if (link.matches(".s_website_form_send")) {
        try {
            sessionStorage.setItem(
                LEAD_KEY,
                JSON.stringify({ service: pageService(), page_path: window.location.pathname })
            );
        } catch {
            // Private mode without storage: only the event is lost.
        }
    }
});

// The thank-you page is shown only after Odoo saved the lead.
if (/\/contactus-thank-you\/?$/.test(window.location.pathname)) {
    try {
        const lead = sessionStorage.getItem(LEAD_KEY);
        if (lead) {
            sessionStorage.removeItem(LEAD_KEY);
            track("generate_lead", JSON.parse(lead));
        }
    } catch {
        // Same as above.
    }
}
