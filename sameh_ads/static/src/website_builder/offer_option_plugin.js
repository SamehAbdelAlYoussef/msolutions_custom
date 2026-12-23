import { BuilderAction } from "@html_builder/core/builder_action";
import { BaseOptionComponent } from "@html_builder/core/utils";
import { Plugin } from "@html_editor/plugin";
import { registry } from "@web/core/registry";

export class OfferOption extends BaseOptionComponent {
    static template = "sameh_ads.OfferOption";
    static selector = ".s_sd_offer";
}

/** Keeps the chosen offer in data-offer. Without it the page decides. */
export class SdOfferAction extends BuilderAction {
    static id = "sdOffer";
    apply({ editingElement, value }) {
        editingElement.dataset.offer = JSON.parse(value).id;
    }
    clean({ editingElement }) {
        delete editingElement.dataset.offer;
    }
    getValue({ editingElement }) {
        const id = parseInt(editingElement.dataset.offer);
        return id ? JSON.stringify({ id }) : undefined;
    }
}

class OfferOptionPlugin extends Plugin {
    static id = "sdOfferOption";
    resources = {
        builder_options: [OfferOption],
        builder_actions: { SdOfferAction },
    };
}

registry.category("website-plugins").add(OfferOptionPlugin.id, OfferOptionPlugin);
