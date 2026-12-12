from django import template

from apps.core.shell_nav import (
    display_name,
    django_admin_breadcrumbs,
    filter_admin_nav,
    initials,
    item_href,
    item_is_current,
    primary_role_label,
    section_label_for_app,
    visible_primary_areas,
)

register = template.Library()


@register.inclusion_tag("admin/partials/shoestring_icon.html")
def shoestring_icon(name):
    return {"name": name}


@register.simple_tag
def shoestring_display_name(user):
    return display_name(user)


@register.simple_tag
def shoestring_initials(user):
    return initials(display_name(user))


@register.simple_tag
def shoestring_primary_role(user):
    return primary_role_label(user)


@register.simple_tag
def shoestring_primary_areas(user):
    return visible_primary_areas(user)


@register.simple_tag
def shoestring_admin_nav(user, query=""):
    return filter_admin_nav(user, query)


@register.simple_tag
def shoestring_nav_href(item):
    return item_href(item)


@register.simple_tag
def shoestring_nav_current(item, request):
    return item_is_current(item, request.path)


@register.filter
def shoestring_nav_is_current(item, request):
    return item_is_current(item, request.path)


@register.simple_tag
def shoestring_app_section(app_label):
    return section_label_for_app(app_label)


@register.inclusion_tag("admin/partials/shoestring_breadcrumbs.html")
def shoestring_breadcrumbs(app_label, page_title, detail=None):
    return {"crumbs": django_admin_breadcrumbs(app_label, page_title, detail=detail)}
