def migrate(cr, version):
    """The greetings speak as "we". Only the words of the first version are replaced, texts of the owner stay."""
    for field, old, new in (
        ("text", "or Sameh can look at it", "or we look at it with you"),
        ("text", "أو يفحصها سامح معك", "أو نفحصها معك"), ("text", "أو يفحصه سامح معك", "أو نفحصه معك"),
        ("lead_label", "Talk to Sameh", "Contact us"), ("lead_label", "تحدث مع سامح", "تواصل معنا"),
        ("lead_label", "Ask Sameh to do it", "Ask us to do it"), ("lead_label", "اطلب من سامح تنفيذه", "اطلب منا تنفيذه"),
    ):
        cr.execute(f"UPDATE sameh_ai_greeting SET {field} = replace({field}::text, %s, %s)::jsonb WHERE {field}::text LIKE %s",
                   (old, new, "%" + old + "%"))
