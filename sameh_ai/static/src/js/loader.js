import { registry } from "@web/core/registry";
import { loadBundle } from "@web/core/assets";
import { Interaction } from "@web/public/interaction";

/** Fetches the assistant when the page is loaded and the browser has nothing else to do. */
export class SamehAssistantLoader extends Interaction {
    static selector = ".sa-root";

    async willStart() {
        // Not awaited: no other interaction waits for the assistant.
        this.load();
    }

    async load() {
        if (document.readyState !== "complete") {
            // One slow picture or embedded page must not keep the assistant away.
            await this.waitFor(new Promise((resolve) => {
                window.addEventListener("load", resolve, { once: true });
                setTimeout(resolve, 5000);
            }));
        }
        await this.waitFor(new Promise((resolve) => (window.requestIdleCallback || ((idle) => setTimeout(idle, 1000)))(resolve, { timeout: 4000 })));
        await this.waitFor(loadBundle("sameh_ai.assets_assistant"));
        const service = this.services["public.interactions"];
        const SamehAssistant = registry.category("sameh_ai").get("assistant");
        if (!service.Interactions.includes(SamehAssistant)) {
            service.Interactions = [...service.Interactions, SamehAssistant];
        }
        service.startInteractions(this.el);
    }
}

registry.category("public.interactions").add("sameh_ai.loader", SamehAssistantLoader);
