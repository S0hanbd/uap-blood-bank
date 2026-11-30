from django import template

register = template.Library()

BLOOD_GROUP_SPOKEN = {
    'A+': 'A positive',
    'A-': 'A negative',
    'B+': 'B positive',
    'B-': 'B negative',
    'AB+': 'AB positive',
    'AB-': 'AB negative',
    'O+': 'O positive',
    'O-': 'O negative',
}


@register.filter
def spoken(value):
    if not isinstance(value, str):
        return value
    return BLOOD_GROUP_SPOKEN.get(value, value)