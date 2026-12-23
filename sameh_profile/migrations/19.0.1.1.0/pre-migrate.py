def migrate(cr, version):
    """The tiles with the apps are gone: an animated order explains the system. Only the steps stay."""
    cr.execute("DELETE FROM sameh_profile_offer WHERE kind = 'part'")
