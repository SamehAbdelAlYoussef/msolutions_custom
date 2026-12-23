def post_init_hook(env):
    # Odoo's own daily job deletes visitors without a contact. Its default is 60 days.
    params = env["ir.config_parameter"].sudo()
    if not params.get_param("website.visitor.live.days"):
        params.set_param("website.visitor.live.days", 180)
    # Which CRM stage means what in the follow-up. Editable on the stage.
    for xmlid, value in (("crm.stage_lead1", "interested"), ("crm.stage_lead2", "contacted"), ("crm.stage_lead3", "quoted")):
        stage = env.ref(xmlid, raise_if_not_found=False)
        if stage and not stage.sv_stage:
            stage.sv_stage = value
    # The services come from the content of the website, so they have no fixed id.
    for xmlid, slug in (("template_support", "odoo-support"), ("template_upgrade", "odoo-migration")):
        service = env["sameh.service"].search([("slug", "=", slug)], limit=1)
        template = env.ref("sameh_visitors." + xmlid, raise_if_not_found=False)
        if template:
            template.write({"service_id": service.id, "active": bool(service)})
