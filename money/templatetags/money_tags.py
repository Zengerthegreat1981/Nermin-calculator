from django import template

register = template.Library()


@register.filter
def money(value):
    """400000 -> '400,000'; piastres only when there are any. Western digits, like the bank."""
    if value is None or value == "":
        return ""
    text = f"{value:,.2f}"
    text = text[:-3] if text.endswith(".00") else text
    # Left-to-right isolate: the minus sign stays on the correct side inside Arabic text.
    return "\u2066" + text + "\u2069"


@register.filter
def absolute(value):
    return abs(value)
