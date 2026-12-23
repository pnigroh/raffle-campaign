"""Weekly draw rules: local-time weeks, one-person matching, win limits.

Spec: docs/superpowers/specs/2026-12-23-sandwichera-osito-design.md
"""

from django.core.exceptions import ValidationError
from django.test import TestCase

from campaigns.tests.test_raffle_audit import _campaign


class CampaignDrawSettingsTests(TestCase):
    def test_defaults_preserve_existing_behaviour(self):
        c = _campaign()
        self.assertEqual((c.time_zone, c.win_limit, c.wording), ("UTC", "none", "vos"))

    def test_unknown_time_zone_is_rejected(self):
        for bad in ("Mars/Base", "../etc/passwd", ""):
            c = _campaign(slug=f"tz-{len(bad)}")
            c.time_zone = bad
            with self.assertRaises(ValidationError) as cm:
                c.full_clean()
            self.assertIn("time_zone", cm.exception.message_dict)
