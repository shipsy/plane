# Django imports
from django.core.management import BaseCommand, CommandError

# Module imports
from plane.app.rate_limit import (
    RATE_OFF,
    clear_user_rate_override,
    get_user_rate_override,
    set_user_rate_override,
)
from plane.db.models import User


class Command(BaseCommand):
    help = (
        "Set, show or clear one user's web API rate limit. "
        "Examples: user_throttle set a@b.com 20/minute --writes --hours 24 | "
        "user_throttle set a@b.com 300/minute | user_throttle set bot@b.com off | "
        "user_throttle show a@b.com | user_throttle clear a@b.com"
    )

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["set", "show", "clear"])
        parser.add_argument("user", type=str, help="user email or id")
        parser.add_argument(
            "rate",
            nargs="?",
            help='for set: "<n>/<second|minute|hour|day>", or "off" to exempt the user from the default rate',
        )
        parser.add_argument(
            "--writes",
            action="store_true",
            help="the limit counts only writes (POST, PUT, PATCH, DELETE); without it, every request",
        )
        parser.add_argument(
            "--hours",
            type=float,
            default=None,
            help="for set: drop the limit after this many hours (default: keep until cleared)",
        )

    def get_user(self, identifier):
        user = User.objects.filter(email__iexact=identifier).first()
        if user is None:
            try:
                user = User.objects.filter(pk=identifier).first()
            except Exception:
                user = None
        if user is None:
            raise CommandError(f"No user with email or id {identifier}")
        return user

    def validate_rate(self, rate):
        if rate == RATE_OFF:
            return
        try:
            num, period = rate.split("/")
            if int(num) < 1 or period[0] not in "smhd":
                raise ValueError
        except (ValueError, IndexError):
            raise CommandError(
                f'Invalid rate "{rate}": use e.g. 20/minute, 2/second, 500/hour, or off'
            )

    def handle(self, *args, **options):
        action = options["action"]
        user = self.get_user(options["user"])
        rate = options["rate"]
        kind = "writes" if options["writes"] else "all"
        label = "writes" if kind == "writes" else "all requests"

        if action == "set":
            if not rate:
                raise CommandError("set needs a rate, e.g. 20/minute")
            self.validate_rate(rate)
            hours = options["hours"]
            if hours is not None and hours <= 0:
                raise CommandError("--hours must be positive")
            set_user_rate_override(
                user.pk, rate, int(hours * 3600) if hours else None, kind
            )
            until = f" for {hours:g} hours" if hours else " until cleared"
            self.stdout.write(
                self.style.SUCCESS(f"{user.email}: {label} {rate}{until}")
            )
        elif action == "show":
            for each, name in (("all", "all requests"), ("writes", "writes")):
                current = get_user_rate_override(user.pk, each)
                self.stdout.write(
                    f"{user.email}: {name}: {current or 'no override (default rate applies)'}"
                )
        else:
            clear_user_rate_override(user.pk, kind)
            self.stdout.write(
                self.style.SUCCESS(f"{user.email}: {label} override cleared")
            )
