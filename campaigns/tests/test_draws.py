"""Weekly draw rules: local-time weeks, one-person matching, win limits.

Spec: docs/superpowers/specs/2026-12-23-sandwichera-osito-design.md
"""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase

from campaigns.draws import (
    eligible_entries, filter_pool, last_completed_week, person_groups, person_key,
)
from campaigns.models import Prize, Raffle, RaffleWinner, Submission
from campaigns.tests.test_raffle_audit import _campaign, _submission

CR = ZoneInfo("America/Costa_Rica")
UTC = ZoneInfo("UTC")
WEEK_1 = (date(2027, 1, 2), date(2027, 1, 8))
WEEK_2 = (date(2027, 1, 9), date(2027, 1, 15))


def _entry(campaign, cedula="", at=None, **kwargs):
    """An entry for ``cedula``, optionally sent at an exact moment."""
    sub = _submission(campaign, extra_data={"cedula": cedula}, **kwargs)
    if at:
        Submission.objects.filter(pk=sub.pk).update(submitted_at=at)
        sub.refresh_from_db()
    return sub


def _set(campaign, **values):
    for name, value in values.items():
        setattr(campaign, name, value)
    campaign.save()
    return campaign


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


class WeekTests(SimpleTestCase):
    def test_saturday_picks_the_week_that_just_ended(self):
        self.assertEqual(
            last_completed_week(datetime(2027, 1, 9, 0, 0, tzinfo=CR), CR), WEEK_1)

    def test_friday_night_picks_the_previous_full_week(self):
        self.assertEqual(
            last_completed_week(datetime(2027, 1, 8, 23, 59, tzinfo=CR), CR),
            (date(2026, 12, 26), date(2027, 1, 1)))

    def test_uses_local_day_not_utc(self):
        # Already Saturday in UTC, still Friday evening in Costa Rica.
        self.assertEqual(
            last_completed_week(datetime(2027, 1, 9, 3, 0, tzinfo=UTC), CR),
            (date(2026, 12, 26), date(2027, 1, 1)))


class PoolBoundaryTests(TestCase):
    def _pool_around(self, tz):
        campaign = _set(_campaign(), time_zone=tz.key)
        entries = [_entry(campaign, at=at) for at in (
            datetime(2027, 1, 1, 23, 59, 59, tzinfo=tz),
            datetime(2027, 1, 2, 0, 0, tzinfo=tz),
            datetime(2027, 1, 8, 23, 59, 59, tzinfo=tz),
            datetime(2027, 1, 9, 0, 0, tzinfo=tz),
        )]
        pool = filter_pool(campaign, date_from=WEEK_1[0], date_to=WEEK_1[1])
        return entries, set(pool)

    def test_week_runs_midnight_to_midnight_local_time(self):
        entries, pool = self._pool_around(CR)
        self.assertEqual(pool, set(entries[1:3]))

    def test_utc_campaigns_keep_utc_midnights(self):
        entries, pool = self._pool_around(UTC)
        self.assertEqual(pool, set(entries[1:3]))


class PersonTests(TestCase):
    def setUp(self):
        self.campaign = _campaign()

    def test_cedula_spelling_does_not_matter(self):
        keys = {person_key(_entry(self.campaign, c))
                for c in ("1-2345-6789", "1 2345 6789", "123456789")}
        self.assertEqual(len(keys), 1)
        self.assertEqual(person_key(_entry(self.campaign, "ab 12")),
                         person_key(_entry(self.campaign, "AB-12")))

    def test_entries_without_a_cedula_are_separate_people(self):
        subs = [_entry(self.campaign, c) for c in ("", "", "--")]
        subs.append(_submission(self.campaign))  # no extra_data at all
        self.assertEqual(len({person_key(s) for s in subs}), 4)

    def test_groups_point_at_the_persons_lowest_entry(self):
        a1, b1, a2 = (_entry(self.campaign, c) for c in ("1-1", "2-2", "11"))
        self.assertEqual(person_groups([a1, b1, a2]), [a1.id, b1.id, a1.id])


class EligibleEntriesTests(TestCase):
    def setUp(self):
        self.campaign = _set(_campaign(), time_zone="America/Costa_Rica")
        prize = Prize.objects.create(campaign=self.campaign, name="Sandwichera", quantity=5)
        self.winner = _entry(self.campaign, "1-1", at=datetime(2027, 1, 3, 12, tzinfo=CR))
        self.raffle = Raffle.objects.create(
            campaign=self.campaign,
            segment_date_from=WEEK_1[0], segment_date_to=WEEK_1[1])
        RaffleWinner.objects.create(raffle=self.raffle, submission=self.winner, prize=prize)
        self.again = _entry(self.campaign, "11", at=datetime(2027, 1, 10, 12, tzinfo=CR))
        self.other = _entry(self.campaign, "2-2", at=datetime(2027, 1, 10, 13, tzinfo=CR))

    def _eligible(self, limit, week):
        _set(self.campaign, win_limit=limit)
        return eligible_entries(self.campaign, self.campaign.submissions.all(), *week)

    def test_promo_limit_removes_earlier_winners(self):
        self.assertEqual(self._eligible("promo", WEEK_2), [self.other])

    def test_weekly_limit_lets_them_win_in_a_later_week(self):
        self.assertEqual(self._eligible("week", WEEK_2),
                         [self.winner, self.again, self.other])

    def test_weekly_limit_blocks_a_second_draw_of_the_same_week(self):
        self.assertEqual(self._eligible("week", WEEK_1), [self.other])

    def test_weekly_limit_treats_missing_dates_as_open_ended(self):
        self.assertEqual(self._eligible("week", (None, None)), [self.other])

    def test_no_limit_keeps_everyone(self):
        self.assertEqual(self._eligible("none", WEEK_1),
                         [self.winner, self.again, self.other])
