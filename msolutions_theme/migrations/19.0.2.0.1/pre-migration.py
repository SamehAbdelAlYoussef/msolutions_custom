def migrate(cr, version):
    """Drop the saved Arabic homepage: a term that only changed its price would
    otherwise keep the old translation. The upgrade loads it again from ar.po.
    """
    cr.execute(
        """
        UPDATE ir_ui_view
           SET arch_db = arch_db - 'ar_001'
         WHERE key = 'msolutions_theme.ms_homepage'
        """
    )
