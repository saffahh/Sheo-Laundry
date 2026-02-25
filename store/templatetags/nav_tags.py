from django import template
from django.urls import reverse

register = template.Library()

@register.simple_tag(takes_context=True)
def active(context, url_name):
    request = context.get('request')
    if request is None:
        return ''
    try:
        if request.path == reverse(url_name):
            return 'active'
    except Exception:
        pass
    return ''
