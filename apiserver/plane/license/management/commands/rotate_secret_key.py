# Django imports
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

# Third party imports
from cryptography.fernet import InvalidToken

# Module imports
from plane.license.models import InstanceConfiguration
from plane.license.utils.encryption import reencrypt_data


class Command(BaseCommand):
    help = (
        "Re-encrypt the encrypted instance settings with the current "
        "SECRET_KEY, after SECRET_KEY has been rotated and the old key put "
        "in SECRET_KEY_FALLBACKS. All rows or none: if any value cannot be "
        "decrypted with a known key, nothing is changed."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="check that every value decrypts, change nothing",
        )

    def handle(self, *args, **options):
        if not settings.SECRET_KEY_FALLBACKS:
            self.stdout.write(
                self.style.WARNING(
                    "SECRET_KEY_FALLBACKS is empty: values encrypted with an "
                    "old key cannot be read. Set it to the old key first."
                )
            )

        rows = (
            InstanceConfiguration.objects.filter(is_encrypted=True)
            .exclude(value__isnull=True)
            .exclude(value="")
        )

        updated = []
        failed = []
        for row in rows:
            try:
                row.value = reencrypt_data(row.value)
                updated.append(row)
            except InvalidToken:
                failed.append(row.key)

        if failed:
            raise CommandError(
                "No known key decrypts: "
                + ", ".join(failed)
                + ". Nothing was changed. Put the key they were encrypted "
                "with in SECRET_KEY_FALLBACKS and run again."
            )

        if options["dry_run"]:
            self.stdout.write(
                self.style.SUCCESS(
                    f"Dry run: all {len(updated)} encrypted settings decrypt."
                )
            )
            return

        with transaction.atomic():
            InstanceConfiguration.objects.bulk_update(updated, ["value"])

        self.stdout.write(
            self.style.SUCCESS(
                f"Re-encrypted {len(updated)} settings with the current SECRET_KEY."
            )
        )
