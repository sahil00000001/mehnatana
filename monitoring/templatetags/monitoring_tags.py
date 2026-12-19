import logging

from django import template

from monitoring import overview

register = template.Library()
log = logging.getLogger(__name__)


@register.inclusion_tag("monitoring/_overview.html", takes_context=True)
def system_overview(context):
    """The System overview cards. Any problem hides them: Home must always open."""
    request = context.get("request")
    try:
        data = overview.build(getattr(request, "company", None))
    except Exception:  # noqa: BLE001 - the overview is a convenience
        log.exception("System overview not shown")
        data = None
    return {"overview": data}
