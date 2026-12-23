import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";
import { ReCaptcha } from "@google_recaptcha/js/recaptcha";

/**
 * The form works without this file. It shows only the articles of the chosen
 * problem, checks the files before a long upload, stops double sending and asks
 * for a reCAPTCHA token when Odoo has the keys.
 */
export class SupportForm extends Interaction {
    static selector = "form.sp-form";
    dynamicContent = {
        "input[name='category']": { "t-on-change": this.showArticles },
        "input[name='attachment']": { "t-on-change": this.checkFiles },
        _root: { "t-on-submit": this.onSubmit },
        _window: { "t-on-pageshow": this.ready },
    };

    setup() {
        this.recaptcha = new ReCaptcha();
        this.sending = false;
    }

    async willStart() {
        this.captchaReady = await this.waitFor(Promise.resolve(this.recaptcha.loadLibs())); // plain false without a key
    }

    start() {
        this.el.classList.add("sp-live");
        this.showArticles();
        if (this.el.querySelector("input[name='attachment']").files.length) {
            this.checkFiles(); // chosen before this script was ready
        }
        this.el.querySelector(".sp-error")?.scrollIntoView({ block: "center" });
    }

    /** Coming back with the browser's back button: the form can be sent again. */
    ready() {
        this.sending = false;
        this.el.querySelector("button[type='submit']").classList.remove("disabled");
    }

    showArticles() {
        const chosen = this.el.querySelector("input[name='category']:checked")?.value;
        for (const box of this.el.querySelectorAll(".sp-articles")) {
            box.classList.toggle("is-on", box.dataset.category === chosen);
        }
    }

    checkFiles() {
        const input = this.el.querySelector("input[name='attachment']");
        const text = this.el.querySelector(".sp-file-text > span");
        this.noFiles ??= text.textContent;
        text.textContent = [...input.files].map((file) => file.name).join("، ") || this.noFiles;
        const { files: maxFiles, each, total } = input.dataset;
        const files = [...input.files];
        const mb = 1024 * 1024;
        const allowed = input.accept.split(",");
        const bad =
            files.length > maxFiles ||
            files.some((f) => f.size > each * mb || !allowed.includes("." + f.name.split(".").pop().toLowerCase())) ||
            files.reduce((sum, f) => sum + f.size, 0) > total * mb;
        input.setCustomValidity(bad ? this.el.querySelector("#sp-files-help").textContent.trim() : "");
        input.reportValidity();
    }

    async onSubmit(ev) {
        if (this.sending) {
            ev.preventDefault();
            return;
        }
        this.sending = true;
        this.el.querySelector("button[type='submit']").classList.add("disabled");
        if (this.captchaReady) {
            ev.preventDefault();
            const { token } = await this.waitFor(Promise.resolve(this.recaptcha.getToken("sameh_support")));
            this.el.querySelector("input[name='recaptcha_token_response']").value = token || "";
            this.el.submit();
        }
    }
}

/** A service card chooses the matching problem in the form without a new page load. */
export class SupportOffers extends Interaction {
    static selector = ".sp-offers";
    dynamicContent = {
        "a[href*='problem=']": { "t-on-click": this.choose },
    };

    choose(ev) {
        const key = new URL(ev.currentTarget.href).searchParams.get("problem");
        const input = document.querySelector(`.sp-form input[data-key="${CSS.escape(key)}"]`);
        if (!input || ev.ctrlKey || ev.metaKey || ev.shiftKey) {
            return;
        }
        ev.preventDefault();
        input.checked = true;
        input.dispatchEvent(new Event("change", { bubbles: true }));
        const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        document.getElementById("ticket").scrollIntoView({ behavior: calm ? "auto" : "smooth" });
        input.focus({ preventScroll: true });
    }
}

registry.category("public.interactions").add("sameh_support.support_offers", SupportOffers);
registry.category("public.interactions").add("sameh_support.support_form", SupportForm);
