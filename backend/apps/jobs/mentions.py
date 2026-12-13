"""@mentions in location chat, stored as a structured M2M, notified in-app."""

from __future__ import annotations

import re

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Q

from apps.accounts.roles import Role

MENTION = re.compile(r"(?<![\w@])@([\w.+-]+)")
PRODUCTION_ROLES = [Role.OPERATOR.value, Role.SUPERVISOR.value, Role.ADMINISTRATOR.value]
SUGGESTIONS = 8


def mentionable_users():
    """Active users who can open location chat (production roles or superusers)."""

    return (get_user_model().objects.filter(is_active=True)
            .filter(Q(is_superuser=True) | Q(groups__name__in=PRODUCTION_ROLES)).distinct())


def suggest(query: str, *, exclude=None) -> list:
    rows = mentionable_users()
    if exclude is not None:
        rows = rows.exclude(pk=exclude.pk)
    query = (query or "").strip().lstrip("@")[:64]
    if query:
        rows = rows.filter(Q(username__istartswith=query) | Q(first_name__istartswith=query)
                           | Q(last_name__istartswith=query))
    return [user_ref(user) for user in rows.order_by("username")[:SUGGESTIONS]]


def user_ref(user) -> dict:
    return {"id": user.pk, "username": user.get_username(),
            "display_name": user.get_full_name() or user.get_username()}


def parse(body: str) -> list:
    names = {name.rstrip(".") for name in MENTION.findall(body or "")}
    names.discard("")
    if not names:
        return []
    lowered = {name.lower() for name in names}
    return [user for user in mentionable_users()
            if user.get_username().lower() in lowered]


def apply_mentions(message, station) -> int:
    """Store who the message mentions and notify each of them once. Returns new alerts."""

    from apps.notifications.models import Notification

    users = parse(message.body)
    message.mentions.set(users)
    author = message.author
    who = author.get_full_name() or author.get_username()
    excerpt = message.body if len(message.body) <= 140 else message.body[:139] + "…"
    created = 0
    for user in users:
        if user.pk == author.pk:
            continue
        try:
            with transaction.atomic():
                _row, made = Notification.objects.get_or_create(
                    recipient=user, dedupe_key="mention:" + str(message.pk),
                    defaults={"kind": Notification.Kind.CHAT_MENTION,
                              "title": who + " mentioned you at " + station.name,
                              "body": excerpt,
                              "link": "/chat/" + str(station.pk) + "?message=" + str(message.pk),
                              "workstation": station, "subject_id": message.pk})
        except IntegrityError:
            made = False
        created += int(made)
    return created
