import { registry } from "@web/core/registry";
import { browser } from "@web/core/browser/browser";
import { ConnectionLostError, rpc } from "@web/core/network/rpc";
import { Interaction } from "@web/public/interaction";

const GREETED_KEY = "sameh_ai_greeted"; // this visit
const CLOSED_KEY = "sameh_ai_dismissed"; // time when the visitor closed a greeting
const CLOSED_FOR = 10 * 60 * 1000;
const MUTED_KEY = "sameh_ai_muted";
const GREETING_DELAY = 700; // the page has been shown for a while when this script arrives
const TYPING_TIME = 900; // the three dots before the first words
const WORD_TIME = 45;
const SOUND = "/mail/static/src/audio/new-message"; // the message sound of Odoo Discuss

/** Storage can be blocked in the browser of the visitor. */
function remember(storage, key, value) {
    try {
        if (value === undefined) {
            return browser[storage].getItem(key);
        }
        browser[storage].setItem(key, value);
    } catch {
        // Without storage the greeting may come again on the next page.
    }
    return null;
}

/** Only pages of this website may be linked, whatever the server sends. */
function isOwnPath(url) {
    return typeof url === "string" && /^\/(?![/\\])/.test(url);
}

function el(tag, className, text = "") {
    const node = document.createElement(tag);
    node.className = className;
    node.textContent = text;
    node.dir = "auto"; // the answer may be in another language than the page
    return node;
}

export class SamehAssistant extends Interaction {
    static selector = ".sa-root";
    dynamicContent = {
        // The editor stops interactions: the class comes back and all is hidden.
        _root: {
            "t-att-class": () => ({ "d-none": this.off }),
            "t-on-keydown": this.onKeydown,
        },
        ".sa-launcher": {
            "t-on-click": this.open,
            "t-att-aria-expanded": () => String(this.isOpen),
            "t-att-class": () => ({ "d-none": this.isOpen, "sa-away": this.away }),
        },
        ".sa-typing": { "t-att-class": () => ({ "d-none": !this.typing }) },
        ".sa-invite-text, .sa-hello": { "t-att-class": () => ({ "d-none": this.typing }) },
        ".sa-invite": { "t-att-class": () => ({ "d-none": !this.invited || this.isOpen }) },
        ".sa-invite-open": { "t-on-click": this.open },
        ".sa-invite-close": { "t-on-click": this.close },
        ".sa-panel": { "t-att-class": () => ({ "d-none": !this.isOpen, "sa-compact": this.compact, "sa-form-open": this.leadOpen }) },
        ".sa-mute": { "t-on-click": this.toggleMute, "t-att-aria-pressed": () => String(!this.muted) },
        ".sa-start-lead": { "t-on-click": this.onStartLead },
        ".sa-close": { "t-on-click": this.close },
        ".sa-starters": { "t-att-class": () => ({ "d-none": this.started || this.typing }) },
        ".sa-starter": { "t-on-click.withTarget": this.onStarter },
        ".sa-wait": { "t-att-class": () => ({ "d-none": !this.asking }) },
        ".sa-ask": { "t-on-submit.prevent": this.onAsk },
        ".sa-send": { "t-att-disabled": () => (this.busy ? "disabled" : undefined) },
        ".sa-question": { "t-on-keydown": this.onQuestionKeydown },
        ".sa-show-lead": {
            "t-on-click": this.toggleLead,
            "t-att-aria-expanded": () => String(this.leadOpen),
        },
        ".sa-lead": { "t-att-class": () => ({ "d-none": !this.leadOpen }), "t-on-submit.prevent.withTarget": this.onLeadSend },
        ".sa-call-me": { "t-att-class": () => ({ "d-none": !this.wantsLead || this.leadOpen || this.asking }) },
        ".sa-back": { "t-on-click": this.toggleLead },
        ".sa-feedback": {
            "t-att-class": () => ({ "d-none": !this.feedback }),
            "t-out": () => this.feedback,
        },
    };

    setup() {
        this.off = false;
        this.isOpen = false;
        this.invited = false;
        this.away = false;
        this.compact = false;
        this.typing = false;
        this.muted = remember("localStorage", MUTED_KEY) === "1";
        this.soundDue = false;
        this.started = false;
        this.busy = false;
        this.asking = false;
        this.leadOpen = false;
        this.wantsLead = false; // the answer suggests a call: a button, never the form by itself
        this.lastQuestion = "";
        this.feedback = "";
        this.token = null;
        this.service = "";
    }

    get isSmall() {
        return !window.matchMedia("(min-width: 992px) and (min-height: 600px)").matches;
    }

    /** On a small screen the button never lies over a button of the first screen. */
    onScroll() {
        const box = this.el.querySelector(".sa-launcher").getBoundingClientRect();
        this.away = this.isSmall && window.scrollY < window.innerHeight && [box.left, (box.left + box.right) / 2, box.right].some((x) =>
            [box.top, (box.top + box.bottom) / 2, box.bottom].some((y) =>
                document.elementsFromPoint(x, y).some((node) => !this.el.contains(node) && node.closest("a, button"))));
    }

    start() {
        this.away = this.isSmall; // nothing can be measured before it is shown
        const check = this.throttled(this.onScroll);
        this.addListener(window, "scroll", check, { passive: true });
        this.addListener(window, "resize", check, { passive: true });
        // Runs once after the first display and again when pictures or fonts move the page.
        const observer = new ResizeObserver(() => check());
        observer.observe(document.querySelector("#wrap") || document.body);
        observer.observe(this.el.querySelector(".sa-launcher"));
        this.registerCleanup(() => observer.disconnect());
        if (
            this.el.dataset.quiet ||
            !this.el.querySelector(".sa-hello") ||
            window.self !== window.top || // the preview inside the Odoo backend
            Date.now() - (Number(remember("sessionStorage", CLOSED_KEY)) || 0) < CLOSED_FOR
        ) {
            return;
        }
        this.waitForTimeout(() => this.greet(), GREETING_DELAY);
        this.addListener(window, "scroll", () => this.greet(), { passive: true });
    }

    // ------------------------------------------------------------------
    // Greeting. The panel opens by itself once per visit, the small line on
    // every page. Closed by the visitor, it stays away for ten minutes. It never takes the focus.
    // ------------------------------------------------------------------

    greet() {
        const field = document.activeElement?.closest?.("input, textarea, select, [contenteditable=true]");
        // On a phone the line waits for a first scroll: it would lie over the buttons of the first screen.
        const isPhone = !window.matchMedia("(min-width: 768px)").matches;
        if (isPhone && window.scrollY < window.innerHeight * 0.4) {
            return;
        }
        // Over the portrait of the home page only the small line opens, never the panel.
        const portrait = document.querySelector(".sh-hero .sh-face");
        const again = remember("sessionStorage", GREETED_KEY);
        const small = again || this.isSmall || (portrait && window.scrollY < window.innerHeight * 0.6);
        if (this.greeted || this.isOpen || field || document.querySelector(".modal.show, .offcanvas.show")) {
            return;
        }
        this.greeted = true;
        remember("sessionStorage", GREETED_KEY, "1");
        if (small) {
            this.invited = true;
        } else {
            this.isOpen = this.compact = true;
        }
        this.typing = true;
        this.updateContent();
        this.waitForTimeout(() => {
            this.typing = false;
            this.updateContent();
            this.write(this.el.querySelector(small ? ".sa-invite-text" : ".sa-hello"));
            if (!again) {
                this.playSound();
            }
        }, TYPING_TIME);
    }

    /** Shows a text word by word. The whole text is there from the start for screen readers and the layout. */
    write(node) {
        if (!node || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
            return;
        }
        const text = node.textContent;
        const shown = document.createElement("span");
        const rest = document.createElement("span");
        rest.className = "sa-unwritten";
        node.replaceChildren(shown, rest);
        const words = text.match(/\s*\S+/g) || [];
        const pace = Math.min(WORD_TIME, 2500 / (words.length || 1)); // a long answer does not keep anyone waiting
        let count = 0;
        const next = () => {
            count++;
            shown.textContent = words.slice(0, count).join("");
            rest.textContent = words.slice(count).join("");
            if (count < words.length) {
                this.waitForTimeout(next, pace);
            } else {
                node.textContent = text;
            }
        };
        next();
    }

    /** Browsers refuse sound before the first click or key: then it comes with that click or key. */
    playSound() {
        if (this.muted || !this.el.dataset.sound) {
            return;
        }
        if (!navigator.userActivation?.hasBeenActive) {
            if (!this.soundDue) {
                this.soundDue = true;
                const play = () => {
                    if (this.soundDue && navigator.userActivation?.hasBeenActive) {
                        this.soundDue = false;
                        this.playSound();
                    }
                };
                ["pointerup", "keyup"].forEach((name) => this.addListener(document, name, play));
            }
            return;
        }
        this.soundDue = false;
        const audio = new Audio();
        audio.src = SOUND + (audio.canPlayType("audio/ogg; codecs=vorbis") ? ".ogg" : ".mp3");
        audio.volume = 0.7;
        Promise.resolve(audio.play()).catch(() => {});
    }

    toggleMute() {
        this.muted = !this.muted;
        remember("localStorage", MUTED_KEY, this.muted ? "1" : "0");
        this.playSound(); // heard at once when it is switched on
    }

    text(name) {
        return this.el.querySelector(`.sa-text-${name}`).textContent;
    }

    // ------------------------------------------------------------------
    // Server
    // ------------------------------------------------------------------

    async call(route, params) {
        // A short break of the connection or a restart of the server is not shown as an error.
        for (const pause of route === "lead" ? [0] : [1500, 3000, 5000, 0]) {
            try {
                return await rpc(`/sameh_ai/${route}`, { lang: this.el.dataset.lang, ...params }, { silent: true });
            } catch (error) {
                if (!pause || !(error instanceof ConnectionLostError)) {
                    break;
                }
                await new Promise((resolve) => setTimeout(resolve, pause));
            }
        }
        return { error: "network" };
    }

    /** Nothing is loaded and no session is made before the visitor opens the panel. */
    async connect() {
        if (this.token) {
            return true;
        }
        const result = await this.waitFor(this.call("start", {}));
        if (result.error) {
            this.off = result.error === "off";
            this.feedback = this.text("error");
            return false;
        }
        this.token = result.token;
        if (!this.started) {
            result.messages.forEach((message) => this.addMessage(message));
        }
        return true;
    }

    async send(route, params) {
        if (!(await this.connect())) {
            return { error: "network" };
        }
        const result = await this.waitFor(this.call(route, { token: this.token, ...params }));
        if (result.error === "session") {
            this.token = null;
        }
        return result;
    }

    // ------------------------------------------------------------------
    // Panel
    // ------------------------------------------------------------------

    async open() {
        this.isOpen = true;
        this.greeted = true;
        this.compact = false;
        this.invited = false;
        this.updateContent();
        this.el.querySelector(".sa-question").focus();
        await this.connect();
    }

    close() {
        const hadFocus = this.el.contains(document.activeElement);
        // Only a greeting that is sent away keeps quiet, not a chat that the visitor opened.
        if (this.invited || this.compact) {
            remember("sessionStorage", CLOSED_KEY, String(Date.now()));
        }
        this.isOpen = this.invited = false;
        this.updateContent();
        if (hadFocus) {
            this.el.querySelector(".sa-launcher").focus();
        }
    }

    onKeydown(ev) {
        if (!this.isOpen) {
            return;
        }
        if (ev.key === "Escape") {
            this.close();
        } else if (ev.key === "Tab" && window.matchMedia("(max-width: 575.98px)").matches) {
            // Full screen on a phone: the page behind cannot be seen, so focus stays here.
            const items = [...this.el.querySelectorAll(".sa-panel :is(a, button, input, textarea):not([disabled], [tabindex='-1'])")]
                .filter((item) => item.offsetParent);
            const edge = ev.shiftKey ? items[0] : items.at(-1);
            if (document.activeElement === edge) {
                ev.preventDefault();
                (ev.shiftKey ? items.at(-1) : items[0]).focus();
            }
        }
    }

    // ------------------------------------------------------------------
    // Conversation. Everything is written with textContent: the server never sends HTML.
    // ------------------------------------------------------------------

    makeCards(cards = []) {
        return cards
            .filter((card) => isOwnPath(card.url))
            .map((card) => {
                const cardEl = el("a", "sa-card");
                cardEl.removeAttribute("dir");
                cardEl.href = card.url;
                const kind = ["service", "offer", "industry"].includes(card.kind) ? card.kind : "page";
                cardEl.append(
                    el("span", "sa-card-kind", this.text(kind)),
                    el("span", "sa-card-title", card.title)
                );
                if (kind === "service") {
                    cardEl.classList.add("sa-card-service");
                    cardEl.append(el("span", "sa-card-button", this.text("see")));
                }
                return cardEl;
            });
    }

    addMessage({ role, text, cards = [], whatsapp = false }) {
        const isUser = role === "user";
        const messageEl = el("div", `sa-message sa-message-${isUser ? "user" : "assistant"}`);
        messageEl.removeAttribute("dir");
        messageEl.append(el("span", "visually-hidden", this.text(isUser ? "you" : "assistant") + " "), el("div", "sa-words", text), ...this.makeCards(cards.slice(0, 1)));
        if (typeof whatsapp === "string" && whatsapp.startsWith("https://wa.me/")) {
            const linkEl = el("a", "sa-card", this.text("whatsapp"));
            linkEl.href = whatsapp;
            linkEl.target = "_blank";
            linkEl.rel = "noopener";
            messageEl.append(linkEl);
        }
        this.el.querySelector(".sa-log").append(messageEl);
        this.started = true;
        messageEl.scrollIntoView({ block: "nearest" });
        return messageEl;
    }

    onQuestionKeydown(ev) {
        if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) {
            ev.preventDefault();
            this.el.querySelector(".sa-ask").requestSubmit();
        }
    }

    async onStarter(ev, starterEl) {
        await this.ask(starterEl.dataset.question || starterEl.textContent.trim());
    }

    async onAsk() {
        await this.ask(this.el.querySelector(".sa-question").value.trim());
    }

    async ask(question) {
        if (!question || this.busy) {
            return;
        }
        const inputEl = this.el.querySelector(".sa-question");
        this.busy = this.asking = true;
        this.compact = false;
        this.feedback = "";
        // Older messages come first when the conversation continues on a new page.
        const connected = await this.connect();
        if (connected) {
            inputEl.value = "";
            this.addMessage({ role: "user", text: question });
            this.updateContent();
            this.el.querySelector(".sa-wait").scrollIntoView({ block: "nearest" });
            const result = await this.send("ask", { question, page: this.el.dataset.page });
            if (result.text && !result.error) {
                this.write(this.addMessage({ role: "assistant", ...result }).querySelector(".sa-words"));
                this.playSound();
                this.service = result.cards.find((card) => card.slug)?.slug || this.service;
                this.wantsLead = Boolean(result.lead);
                this.lastQuestion = question;
            } else {
                inputEl.value = question;
                this.feedback = result.text || this.text("error");
            }
        }
        this.busy = this.asking = false;
        this.updateContent();
        inputEl.focus({ preventScroll: true });
    }

    // ------------------------------------------------------------------
    // Contact form: the reason and a WhatsApp number or an email. Opened only by the visitor
    // ------------------------------------------------------------------

    toggleLead() {
        this.leadOpen = !this.leadOpen;
        this.compact = false;
        this.feedback = "";
        this.updateContent();
        const needEl = this.el.querySelector("#sa-need");
        needEl.value = needEl.value || this.lastQuestion;
        this.el.querySelector(!this.leadOpen ? ".sa-question" : needEl.value ? "#sa-phone" : "#sa-need").focus();
    }

    onStartLead() {
        if (!this.leadOpen) {
            this.toggleLead();
        }
    }

    async onLeadSend(ev, formEl) {
        if (this.busy) {
            return;
        }
        this.feedback = "";
        const { phone, email } = formEl.elements;
        if (!phone.value.trim() && !email.value.trim()) {
            this.feedback = this.text("required");
            phone.focus();
            return;
        }
        this.busy = true;
        this.updateContent();
        const result = await this.send("lead", {
            ...Object.fromEntries(new FormData(formEl)),
            consent: formEl.elements.consent.checked,
            service: this.service,
            page: window.location.pathname,
        });
        this.busy = false;
        if (result.ok || result.error === "limit") {
            // Back to the conversation, with the result as the last line of it.
            formEl.reset();
            this.leadOpen = this.wantsLead = false;
            this.updateContent();
            this.addMessage({ role: "assistant", text: result.text });
        } else {
            this.feedback = result.text || this.text("error");
        }
        this.updateContent();
    }
}

// loader.js starts it.
registry.category("sameh_ai").add("assistant", SamehAssistant);
