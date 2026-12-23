"""Tests for the Bimbo "Sandwichera de Osito" campaigns: provisioning + theme.

Spec: docs/superpowers/specs/2026-12-23-sandwichera-osito-design.md
"""

import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, SimpleTestCase, TestCase
from django.utils import timezone

from campaigns.management.commands.provision_sandwichera import build_schema
from campaigns.models import Campaign, Domain, Prize, Submission, Theme
from campaigns.schema_validator import validate_form_schema
from campaigns.tests.test_principe_campaign import (
    TEST_HOST, _IsolatedRootsMixin, _open_the_window, _png_bytes,
)

VOS, TU = "sandwichera-osito-vos", "sandwichera-osito-tu"
CR = ZoneInfo("America/Costa_Rica")
PAGES = {"mis-huellitas": "Mis Huellitas", "ganadores": "Ganadores", "contacto": "Contacto"}
VOS_ONLY = ("participá", "registrá", "buscá", "guardá", "subí", "salís",
            "completá", "revisá", "podés", "tenés", "esperá")


def _provision(**options):
    call_command("provision_sandwichera", domain=TEST_HOST, verbosity=0, **options)


class SchemaTests(SimpleTestCase):
    def test_schemas_are_valid(self):
        for wording in ("vos", "tu"):
            self.assertEqual(validate_form_schema(build_schema(wording)), [])

    def test_fields_match_the_artwork(self):
        labels = ["Nombre", "Apellidos", "Cédula", "Teléfono", "Correo electrónico",
                  "Lugar donde compraste el producto"]
        photo = {"vos": "Subí aquí una foto de tu factura de compra",
                 "tu": "Sube aquí una foto de tu factura de compra"}
        for wording in photo:
            fields = build_schema(wording)["fields"]
            self.assertEqual([f["label"] for f in fields[:7]], labels + [photo[wording]])
            self.assertEqual(
                [f["key"] for f in fields],
                ["first_name", "last_name", "cedula", "phone", "email",
                 "purchase_place", "image_1", "consent"])
            self.assertTrue(all(f["required"] for f in fields))


class ProvisionTests(_IsolatedRootsMixin, TestCase):
    def test_creates_both_campaigns(self):
        _provision()
        for slug, wording, name in ((VOS, "vos", "Sandwichera de Osito (participá)"),
                                    (TU, "tu", "Sandwichera de Osito (participa)")):
            c = Campaign.objects.get(slug=slug)
            self.assertEqual(
                (c.name, c.domain.hostname, c.wording, c.win_limit, c.time_zone,
                 c.primary_color, c.sidebar_color, c.theme.slug),
                (name, TEST_HOST, wording, "promo", "America/Costa_Rica",
                 "#ed1c24", "#0b5cab", "sandwichera-osito"))
            self.assertEqual(
                (c.is_active, c.allow_multiple_submissions, c.validate_submission_code),
                (True, True, False))
            self.assertEqual(c.start_date, datetime(2026, 12, 19, 0, 0, tzinfo=CR))
            self.assertEqual(c.end_date, datetime(2027, 3, 31, 23, 59, tzinfo=CR))
            self.assertEqual(c.form_schema, build_schema(wording))
            prize = c.prizes.get()
            self.assertEqual((prize.name, prize.quantity), ("Sandwichera de Osito", 800))
        self.assertTrue((Theme.objects.get(slug="sandwichera-osito").directory
                         / "submission_form.html").is_file())

    def test_rerun_creates_no_duplicates(self):
        _provision()
        _provision()
        self.assertEqual(Campaign.objects.filter(slug__in=[VOS, TU]).count(), 2)
        self.assertEqual(Prize.objects.filter(name="Sandwichera de Osito").count(), 2)

    def test_rerun_changes_no_operator_settings(self):
        _provision()
        end = datetime(2027, 6, 1, tzinfo=CR)
        Campaign.objects.filter(slug=VOS).update(
            win_limit="week", time_zone="America/Panama", end_date=end, is_active=False)
        Prize.objects.filter(campaign__slug=VOS).update(quantity=500)
        _provision()
        c = Campaign.objects.get(slug=VOS)
        self.assertEqual((c.win_limit, c.time_zone, c.end_date, c.is_active),
                         ("week", "America/Panama", end, False))
        self.assertEqual(c.prizes.get().quantity, 500)

    def test_reset_dates_restores_the_window(self):
        _provision()
        Campaign.objects.filter(slug=VOS).update(end_date=datetime(2027, 6, 1, tzinfo=CR))
        _provision(reset_dates=True)
        self.assertEqual(Campaign.objects.get(slug=VOS).end_date,
                         datetime(2027, 3, 31, 23, 59, tzinfo=CR))

    def test_moving_domains_moves_the_campaigns(self):
        _provision()
        before = set(Campaign.objects.filter(slug__in=[VOS, TU]).values_list("id", flat=True))
        call_command("provision_sandwichera", domain="osito.test", verbosity=0)
        after = Campaign.objects.filter(domain__hostname="osito.test")
        self.assertEqual(set(after.values_list("id", flat=True)), before)

    def test_rerun_without_a_domain_leaves_each_campaign_where_it_is(self):
        _provision()
        other = Domain.objects.create(hostname="osito-tu.test")
        Campaign.objects.filter(slug=TU).update(domain=other)
        call_command("provision_sandwichera", force_theme=True, verbosity=0)
        self.assertEqual(Campaign.objects.get(slug=VOS).domain.hostname, TEST_HOST)
        self.assertEqual(Campaign.objects.get(slug=TU).domain.hostname, "osito-tu.test")

    def test_new_campaigns_start_on_localhost(self):
        call_command("provision_sandwichera", verbosity=0)
        self.assertEqual(Campaign.objects.get(slug=VOS).domain.hostname, "localhost")

    def test_refuses_to_guess_when_a_slug_is_duplicated(self):
        _provision()
        c = Campaign.objects.get(slug=TU)
        Campaign.objects.create(
            domain=Domain.objects.create(hostname="other.test"), slug=TU, name="Copy",
            start_date=c.start_date, end_date=c.end_date)
        with self.assertRaises(CommandError):
            _provision()


class _SiteTestCase(_IsolatedRootsMixin, TestCase):
    def setUp(self):
        _provision()
        self.vos, self.tu = (
            _open_the_window(Campaign.objects.get(slug=s)) for s in (VOS, TU))
        self.client = Client(HTTP_HOST=TEST_HOST)

    def _html(self, slug, path=""):
        response = self.client.get(f"/submit/{slug}/{path}")
        self.assertEqual(response.status_code, 200)
        return response.content.decode()


class PageTests(_SiteTestCase, TestCase):
    def test_form_has_no_code_field(self):
        for slug in (VOS, TU):
            html = self._html(slug)
            self.assertNotIn("submission_code_input", html)
            self.assertNotRegex(html, r'name="[^"]*codigo')

    def test_wordings_do_not_mix(self):
        paths = ["", "success/"] + [f"{p}/" for p in PAGES]
        for path in paths:
            html = self._html(TU, path).lower()
            for word in VOS_ONLY:
                self.assertNotIn(word, html, f"{word} on {path or 'form'}")
        self.assertIn("Participá", self._html(VOS))
        self.assertIn("Guardá el empaque", self._html(VOS, "success/"))
        self.assertIn("Guarda el empaque", self._html(TU, "success/"))

    def test_hero_button_leads_to_the_form(self):
        html = self._html(VOS)
        self.assertIn('href="#registro"', html)
        self.assertIn('id="registro"', html)

    def test_footer_keeps_the_placeholder_dates(self):
        self.assertIn("Promoción válida del XX de XXXXXXX al XX de XXXXXXX.",
                      self._html(VOS))

    def test_menu_links_open_their_pages(self):
        Campaign.objects.filter(slug=TU).update(  # closed: the pages stay up
            end_date=timezone.now() - timedelta(hours=1))
        for slug in (VOS, TU):
            form = self._html(slug)
            for page, title in PAGES.items():
                self.assertIn(f'href="/submit/{slug}/{page}/"', form)
                html = self._html(slug, f"{page}/")
                self.assertIn(f"<h1>{title}</h1>", html)
                self.assertIn("Próximamente", html)
                self.assertIn(f'href="/submit/{slug}/"', html)

    def test_menu_page_404s_for_other_themes_and_unknown_pages(self):
        call_command("provision_principe", domain=TEST_HOST, verbosity=0)
        for url in ("/submit/principe-ruedas-cr/ganadores/", f"/submit/{VOS}/premios/"):
            self.assertEqual(self.client.get(url).status_code, 404, url)

    def test_closed_promo_shows_the_notice_and_takes_nothing(self):
        Campaign.objects.filter(slug=VOS).update(
            end_date=timezone.now() - timedelta(hours=1))
        html = self._html(VOS)
        self.assertIn("no está recibiendo participaciones", html)
        self.assertNotIn('id="entryForm"', html)


class EntryTests(_SiteTestCase, TestCase):
    def _payload(self):
        return {
            "first_name": "Ana", "last_name": "Rodríguez", "cedula": "1-2345-6789",
            "phone": "88887777", "email": "ana@example.com",
            "purchase_place": "Automercado", "consent": "on",
            "image_1": SimpleUploadedFile("f.png", _png_bytes(), "image/png"),
        }

    def test_valid_entry_is_saved(self):
        for slug in (VOS, TU):
            response = self.client.post(f"/submit/{slug}/", self._payload())
            self.assertRedirects(response, f"/submit/{slug}/success/",
                                 fetch_redirect_response=False)
            entry = Submission.objects.get(campaign__slug=slug)
            self.assertEqual(entry.extra_data["cedula"], "1-2345-6789")
            self.assertEqual(entry.extra_data["purchase_place"], "Automercado")
            self.assertTrue(entry.image_1)

    def test_one_person_can_enter_again(self):
        for _ in range(2):
            self.client.post(f"/submit/{VOS}/", self._payload())
        self.assertEqual(Submission.objects.count(), 2)

    def test_each_missing_field_is_rejected(self):
        for field in self._payload():
            data = self._payload()
            del data[field]
            response = self.client.post(f"/submit/{VOS}/", data)
            self.assertEqual(response.status_code, 200, field)
            self.assertRegex(response.content.decode(),
                             rf'data-err-for="{field}">\s*[^<\s]')
        self.assertEqual(Submission.objects.count(), 0)

    def test_unreadable_photo_is_rejected_with_a_message(self):
        data = self._payload()
        data["image_1"] = SimpleUploadedFile("f.heic", b"not an image", "image/heic")
        html = self.client.post(f"/submit/{VOS}/", data).content.decode()
        self.assertEqual(Submission.objects.count(), 0)
        self.assertRegex(html, r'data-err-for="image_1">\s*[^<\s]')


class AssetTests(_SiteTestCase, TestCase):
    def _assets(self):
        return Theme.objects.get(slug="sandwichera-osito").directory / "assets"

    def test_every_referenced_asset_exists(self):
        css = self._assets() / "css" / "theme.css"
        used = {(css.parent / ref).resolve() for ref in
                re.findall(r'url\("([^"#:]+)"\)', css.read_text(encoding="utf-8"))}
        self.assertTrue(used)
        for slug in (VOS, TU):
            for path in ("", "success/", "ganadores/"):
                refs = re.findall(r'/theme-assets/sandwichera-osito/([^"?]+)',
                                  self._html(slug, path))
                self.assertIn("css/theme.css", refs)
                used |= {self._assets().resolve() / ref for ref in refs}
        self.assertEqual([str(p) for p in used if not p.is_file()], [])

    def test_image_weight_under_900_kb(self):
        images = list((self._assets() / "img").iterdir())
        self.assertGreaterEqual(len(images), 8)
        self.assertLess(sum(p.stat().st_size for p in images), 900_000)
