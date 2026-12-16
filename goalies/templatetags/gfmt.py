from django import template

register = template.Library()


@register.filter
def signed(v, digits=2):
    if v is None or v == "":
        return "—"
    v = float(v)
    return f"{'+' if v >= 0 else '−'}{abs(v):.{int(digits)}f}"


@register.filter
def pct(v, digits=0):
    if v is None:
        return "—"
    return f"{100 * float(v):.{int(digits)}f}%"


@register.filter
def svpct(v):
    if v is None:
        return "—"
    return f"{float(v):.3f}".lstrip("0")


@register.filter
def season(s):
    return f"{s}-{str(int(s) + 1)[2:]}"


@register.filter
def money(v):
    return "—" if v is None else f"${float(v):.2f}M"


@register.filter
def tone(v):
    if v is None:
        return ""
    return "pos" if float(v) > 0 else "neg" if float(v) < 0 else ""


@register.filter
def height(inches):
    """73 -> 6′1″"""
    try:
        i = int(inches)
    except (TypeError, ValueError):
        return ""
    return f"{i // 12}′{i % 12}″"
