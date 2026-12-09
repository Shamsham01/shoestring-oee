import getpass
import os

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.roles import Role


class Command(BaseCommand):
    help = (
        "Create or update a user and assign roles. The password is read from the "
        "environment variable named by --password-env, or prompted for. It is never "
        "accepted on the command line."
    )

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--role", action="append", choices=[r.value for r in Role],
                            required=True, help="Role to assign (repeatable).")
        parser.add_argument("--password-env", default=None,
                            help="Name of an environment variable holding the password.")

    def handle(self, *args, username, role, password_env, **options):
        if password_env:
            password = os.environ.get(password_env)
            if not password:
                raise CommandError(f"Environment variable {password_env} is empty or unset")
        else:
            password = getpass.getpass("Password: ")
            if password != getpass.getpass("Password (again): "):
                raise CommandError("Passwords do not match")

        User = get_user_model()
        user = User.objects.filter(username=username).first()
        created = user is None
        if created:
            user = User(username=username)
        try:
            validate_password(password, user)
        except ValidationError as error:
            raise CommandError("; ".join(error.messages)) from error
        with transaction.atomic():
            user.set_password(password)
            user.is_active = True
            user.save()
            user.groups.set(Group.objects.filter(name__in=role))
        verb = "Created" if created else "Updated"
        self.stdout.write(self.style.SUCCESS(f"{verb} user {username} with roles {sorted(role)}"))
