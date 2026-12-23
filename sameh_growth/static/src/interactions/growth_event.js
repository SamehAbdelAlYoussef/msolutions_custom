// Counts contact clicks on our own server, without cookies and without any
// personal data, so the dashboard has figures even when Google is not used.

import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";

export class GrowthEvent extends Interaction {
    static selector = "#wrapwrap";
    dynamicContent = {
        "a[href]": { "t-on-click": this.onLinkClick },
        ".s_website_form form": { "t-on-input": this.onFormInput },
    };

    setup() {
        this.formStarted = false;
    }

    send(action) {
        const data = new FormData();
        data.append("action", action);
        data.append("page", window.location.pathname);
        navigator.sendBeacon?.("/growth/event", data);
    }

    onLinkClick(ev) {
        const href = ev.currentTarget.href;
        if (/^https:\/\/(wa\.me|api\.whatsapp\.com)\//.test(href)) {
            this.send("whatsapp");
        } else if (href.startsWith("tel:")) {
            this.send("phone");
        } else if (href.startsWith("mailto:")) {
            this.send("email");
        }
    }

    onFormInput(ev) {
        // Odoo fires input events itself while it fills default values.
        if (!this.formStarted && ev.isTrusted) {
            this.formStarted = true;
            this.send("form_start");
        }
    }
}

registry.category("public.interactions").add("sameh_growth.growth_event", GrowthEvent);
