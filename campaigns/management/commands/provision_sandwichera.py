"""Idempotently provision the two Bimbo "Sandwichera de Osito" campaigns.

They share the ``sandwichera-osito`` theme and differ only in wording: one
speaks to people as *vos* (participá), the other as *tú* (participa).

Dates and domain are placeholders until the client confirms them. On a re-run
the command refreshes names, colours, theme and form fields, and leaves alone
what an operator may have changed: dates (unless --reset-dates), time zone, win
limit, active flag, prize quantity and domain (unless --domain).

    python manage.py provision_sandwichera
    python manage.py provision_sandwichera --domain example.com --force-theme
"""

from datetime import datetime
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from campaigns.management.commands.provision_principe import CONSENT_TEXT
from campaigns.models import Campaign, Domain, Prize, Theme
from campaigns.themes_setup import copy_repo_theme_to_themes_root


DOMAIN = "localhost"
THEME_SLUG = "sandwichera-osito"
THEME_NAME = "Bimbo — Sandwichera de Osito"
THEME_DESCRIPTION = (
    "Página de la promo Sandwichera de Osito: portada con Osito, formulario y "
    "páginas de Mis Huellitas, Ganadores y Contacto."
)

CAMPAIGNS = (
    {"slug": "sandwichera-osito-vos", "wording": Campaign.Wording.VOS,
     "name": "Sandwichera de Osito (participá)"},
    {"slug": "sandwichera-osito-tu", "wording": Campaign.Wording.TU,
     "name": "Sandwichera de Osito (participa)"},
)
DISPLAY_TITLE = "Sandwichera de Osito"

PRIMARY = "#ed1c24"
SIDEBAR = "#0b5cab"

# Placeholders: the comp still reads "XX de XXXXXXX".
TIME_ZONE = "America/Costa_Rica"
START = datetime(2026, 12, 19, 0, 0, tzinfo=ZoneInfo(TIME_ZONE))
END = datetime(2027, 3, 31, 23, 59, tzinfo=ZoneInfo(TIME_ZONE))

PRIZE_NAME = "Sandwichera de Osito"
PRIZE_QUANTITY = 800  # per weekly draw


def build_schema(wording):
    upload = "Sube" if wording == Campaign.Wording.TU else "Subí"

    def builtin(key, label):
        return {"kind": "builtin", "key": key, "required": True, "label": label,
                "placeholder": ""}

    def custom(key, type_, label, **extra):
        return {"kind": "custom", "key": key, "type": type_, "required": True,
                "label": label, **extra}

    return {
        "version": 1,
        "fields": [
            builtin("first_name", "Nombre"),
            builtin("last_name", "Apellidos"),
            custom("cedula", "text", "Cédula", max_length=30),
            builtin("phone", "Teléfono"),
            builtin("email", "Correo electrónico"),
            custom("purchase_place", "text", "Lugar donde compraste el producto",
                   max_length=200),
            builtin("image_1", f"{upload} aquí una foto de tu factura de compra"),
            custom("consent", "checkbox", CONSENT_TEXT),
        ],
    }


class Command(BaseCommand):
    help = "Provision the two Bimbo 'Sandwichera de Osito' campaigns."

    def add_arguments(self, parser):
        parser.add_argument(
            "--domain",
            help="Move both campaigns to this hostname. Without it, existing "
                 f"campaigns stay where they are and new ones start on {DOMAIN}.",
        )
        parser.add_argument(
            "--force-theme", action="store_true",
            help="Re-copy the theme into THEMES_ROOT even if it is already there.",
        )
        parser.add_argument(
            "--reset-dates", action="store_true",
            help="Also move existing campaigns back to the dates in this file.",
        )

    @transaction.atomic
    def handle(self, *args, **opts):
        theme, _ = Theme.objects.update_or_create(
            slug=THEME_SLUG,
            defaults={"name": THEME_NAME, "description": THEME_DESCRIPTION},
        )
        copy_repo_theme_to_themes_root(THEME_SLUG, force=opts["force_theme"])
        for spec in CAMPAIGNS:
            self._campaign(spec, opts["domain"], theme, opts["reset_dates"])

    def _campaign(self, spec, hostname, theme, reset_dates):
        # By slug alone, so a domain change moves the campaign holding the
        # entries instead of starting a second one. See provision_principe.
        existing = list(Campaign.objects.filter(slug=spec["slug"]))
        if len(existing) > 1:
            raise CommandError(
                f"{len(existing)} campaigns already carry the slug {spec['slug']}. "
                "Merge them by hand before re-running: this command cannot tell "
                "which one holds the real entries."
            )
        created = not existing
        campaign = existing[0] if existing else Campaign(
            slug=spec["slug"],
            is_active=True,
            validate_submission_code=False,
            allow_multiple_submissions=True,
            time_zone=TIME_ZONE,
            win_limit=Campaign.WinLimit.PROMO,  # temporary, pending the client
        )
        if created or reset_dates:
            campaign.start_date, campaign.end_date = START, END
        if created or hostname:
            campaign.domain, _ = Domain.objects.get_or_create(hostname=hostname or DOMAIN)
        campaign.theme = theme
        campaign.name = campaign.description = spec["name"]
        campaign.wording = spec["wording"]
        campaign.display_title = DISPLAY_TITLE
        campaign.primary_color = PRIMARY
        campaign.sidebar_color = SIDEBAR
        campaign.form_schema = build_schema(spec["wording"])
        campaign.save()

        Prize.objects.get_or_create(
            campaign=campaign, name=PRIZE_NAME, defaults={"quantity": PRIZE_QUANTITY})
        self.stdout.write(self.style.SUCCESS(
            f"{'created' if created else 'updated'} {campaign.slug} on {campaign.domain.hostname}"))
