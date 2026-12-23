"""Weekly draw rules: local-time weeks, one-person matching, win limits.

Spec: docs/superpowers/specs/2026-12-23-sandwichera-osito-design.md
"""

import csv
import io
import json
import time
from datetime import date, datetime
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from campaigns.draws import (
    eligible_entries, filter_pool, last_completed_week, person_groups, person_key,
    pick_winners,
)
from campaigns.utils import conduct_raffle, export_winners_csv, verify_raffle_audit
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


class PickWinnersTests(SimpleTestCase):
    def test_more_entries_still_improve_the_odds(self):
        ids = list(range(1, 11))
        groups = [1] * 9 + [10]  # one person with 9 entries, another with 1
        wins = sum(
            pick_winners(ids, groups, [(7, 1)], f"seed-{n}")[0][1] != 10
            for n in range(300))
        self.assertGreater(wins, 240)

    def test_person_cannot_win_two_different_prizes(self):
        winners = pick_winners([1, 2, 3, 4], [1, 1, 1, 4], [(7, 1), (8, 1)], "s")
        self.assertEqual([(prize, pos) for prize, _, pos in winners], [(7, 1), (8, 1)])
        self.assertEqual({1 if sub < 4 else 4 for _, sub, _ in winners}, {1, 4})


class LimitedDrawTests(TestCase):
    def setUp(self):
        self.campaign = _set(_campaign(), win_limit="promo")
        self.prize = Prize.objects.create(
            campaign=self.campaign, name="Sandwichera", quantity=800)

    def _draw(self, quantity, **kwargs):
        return conduct_raffle(self.campaign, [(self.prize, quantity)],
                              self.campaign.submissions.all(), **kwargs)

    def test_one_person_with_many_entries_wins_once(self):
        for _ in range(50):
            _entry(self.campaign, "1-1")
        for n in range(2, 6):
            _entry(self.campaign, f"{n}-{n}")
        raffle = self._draw(5)
        keys = [person_key(w.submission)
                for w in raffle.winners.select_related("submission")]
        self.assertEqual((len(keys), len(set(keys))), (5, 5))
        self.assertEqual(raffle.algorithm_version, "1.1")
        self.assertEqual(verify_raffle_audit(raffle), {"status": "ok"})

    def test_audit_survives_a_later_cedula_edit(self):
        entries = [_entry(self.campaign, c) for c in ("1", "1", "1", "2", "3")]
        raffle = self._draw(3)
        for n, entry in enumerate(entries):
            entry.extra_data = {"cedula": f"edited-{n}"}
            entry.save()
        self.assertEqual(verify_raffle_audit(raffle), {"status": "ok"})

    def test_audit_catches_a_swapped_winner(self):
        for n in range(20):
            _entry(self.campaign, f"{n}-{n}")
        raffle = self._draw(3)
        won = set(raffle.winners.values_list("submission_id", flat=True))
        outsider = self.campaign.submissions.exclude(id__in=won).first()
        raffle.winners.filter(position=1).update(submission=outsider)
        self.assertEqual(verify_raffle_audit(raffle)["status"], "mismatch")

    def test_no_limit_campaign_still_uses_version_1_0(self):
        _set(self.campaign, win_limit="none")
        ids = [_entry(self.campaign, "1-1").id for _ in range(30)]
        raffle = self._draw(5, seed="ab" * 16)
        self.assertEqual((raffle.algorithm_version, raffle.person_groups), ("1.0", []))
        # Positions recorded from the 1.0 algorithm before 1.1 was added.
        self.assertEqual(
            list(raffle.winners.order_by("position").values_list("submission_id", flat=True)),
            [ids[n - 1] for n in (13, 11, 25, 14, 8)])

    def test_800_winners_from_20000_entries(self):
        Submission.objects.bulk_create([
            Submission(campaign=self.campaign, first_name="N", last_name=str(n),
                       email=f"{n}@x.test", extra_data={"cedula": str(n % 9000)})
            for n in range(20000)], batch_size=1000)
        started = time.monotonic()
        raffle = self._draw(800)
        result = verify_raffle_audit(raffle)
        elapsed = time.monotonic() - started
        self.assertEqual(raffle.winners.count(), 800)
        self.assertEqual(result, {"status": "ok"})
        self.assertLess(elapsed, 15)  # gunicorn gives up at 30 s


class DrawPageTests(TestCase):
    def setUp(self):
        self.boss = get_user_model().objects.create_superuser("boss", password="pw")
        self.client.force_login(self.boss)
        self.campaign = _set(_campaign(), win_limit="promo",
                             time_zone="America/Costa_Rica")
        self.prize = Prize.objects.create(
            campaign=self.campaign, name="Sandwichera", quantity=800)
        for cedula in ("1-1", "11", "2-2"):
            _entry(self.campaign, cedula, at=datetime(2027, 1, 8, 23, 0, tzinfo=CR))
        _entry(self.campaign, "3-3", at=datetime(2027, 1, 9, 0, 0, tzinfo=CR))

    def _post(self, quantity=800):
        return self.client.post(reverse("raffle", args=[self.campaign.id]), {
            "date_from": "2027-01-02", "date_to": "2027-01-08", "consume_pool": "on",
            f"prize_qty_{self.prize.id}": quantity,
        }, follow=True)

    def _count(self, **params):
        return self.client.get(
            reverse("ajax_filter_count", args=[self.campaign.id]),
            {"date_from": "2027-01-02", "date_to": "2027-01-08", **params}).json()

    def _messages(self, response):
        return [str(m) for m in response.context["messages"]]

    def test_shortfall_awards_everyone_and_warns(self):
        response = self._post(800)
        self.assertEqual(self.campaign.raffles.get().winners.count(), 2)
        self.assertIn(
            "Se pidieron 800 ganadores, pero solo había 2 personas elegibles.",
            self._messages(response))

    def test_no_warning_when_every_prize_is_awarded(self):
        self.assertFalse([m for m in self._messages(self._post(2)) if "Se pidieron" in m])

    def test_posting_the_same_draw_twice_creates_one_raffle(self):
        self._post(1)
        response = self._post(1)
        self.assertEqual(self.campaign.raffles.count(), 1)
        self.assertIn("No participants match the selected filters.",
                      self._messages(response))

    def test_no_raffle_when_everyone_left_already_won(self):
        self._post(2)
        Submission.objects.update(participated_at=None)
        self._post(2)
        self.assertEqual(self.campaign.raffles.count(), 1)

    def test_live_count_matches_drawn_pool(self):
        self.assertEqual(self._count(), {"count": 3, "people": 2})
        self._post(1)
        self.assertEqual(self.campaign.raffles.get().total_participants, 3)

    def test_live_count_leaves_out_earlier_winners(self):
        self._post(2)
        self.assertEqual(self._count(include_already_participated="on"),
                         {"count": 0, "people": 0})

    def test_live_count_ignores_a_half_typed_date(self):
        self.assertEqual(self._count(date_from="2027-13-45")["count"], 3)

    def test_page_offers_last_week_dates(self):
        start, end = last_completed_week(timezone.now(), CR)
        page = self.client.get(reverse("raffle", args=[self.campaign.id]))
        self.assertContains(page, f'data-week-from="{start.isoformat()}"')
        self.assertContains(page, f'data-week-to="{end.isoformat()}"')

    def test_audit_download_lets_others_reproduce_the_draw(self):
        self._post(2)
        raffle = self.campaign.raffles.get()
        data = json.loads(self.client.get(
            reverse("raffle_audit_json", args=[raffle.id])).content)
        self.assertEqual(data["person_groups"], raffle.person_groups)
        self.assertEqual(len(data["person_groups"]), 3)


class WinnerListTests(TestCase):
    def setUp(self):
        # No win limit: each test may export several draws for one person.
        self.campaign = _set(_campaign(), time_zone="America/Costa_Rica")
        self.prize = Prize.objects.create(
            campaign=self.campaign, name="Sandwichera", quantity=800)

    def _export(self, **fields):
        extra = {"cedula": "1-2345", "purchase_place": "Pulpería Ñandú"}
        extra.update(fields.pop("extra_data", {}))
        entry = _submission(self.campaign, extra_data=extra, **fields)
        Submission.objects.filter(pk=entry.pk).update(
            submitted_at=datetime(2027, 1, 9, 5, 59, tzinfo=UTC))
        raffle = conduct_raffle(self.campaign, [(self.prize, 1)],
                                self.campaign.submissions.filter(pk=entry.pk))
        self.raw = export_winners_csv(raffle).content
        header, row = csv.reader(io.StringIO(self.raw.decode("utf-8-sig")))
        return entry, header, dict(zip(header, row))

    def test_winner_list_has_claim_columns(self):
        entry, header, row = self._export()
        self.assertEqual(header, [
            "Prize", "Position", "First Name", "Last Name", "Email", "Phone",
            "State", "County", "Submission Code", "Submitted At",
            "Cédula", "Lugar de compra", "Entry ID"])
        self.assertEqual([row[c] for c in header[-3:]],
                         ["1-2345", "Pulpería Ñandú", str(entry.id)])

    def test_winner_list_time_is_local(self):
        self.assertEqual(self._export()[2]["Submitted At"], "2027-01-08 23:59:00")

    def test_formula_in_a_name_is_neutralised(self):
        for text in ('=HYPERLINK("x")', "@SUM(1)", "\t=1", "+cmd|x", "-1+1|x", " =1+1"):
            row = self._export(first_name=text, last_name="L", email="a@x.test")[2]
            self.assertEqual(row["First Name"], "'" + text)

    def test_formula_in_a_custom_field_is_neutralised(self):
        row = self._export(extra_data={"cedula": "=1+1"})[2]
        self.assertEqual(row["Cédula"], "'=1+1")

    def test_phone_numbers_are_left_alone(self):
        for phone in ("+506 8888-8888", "+50688888888"):
            self.assertEqual(self._export(phone=phone, extra_data={"cedula": phone})[2]["Phone"], phone)

    def test_dashed_phone_is_not_read_as_a_subtraction(self):
        for phone in ("+506-8888-8888", "-1-1"):
            self.assertEqual(self._export(phone=phone)[2]["Phone"], "'" + phone)

    def test_file_opens_with_accents_in_excel(self):
        self._export()
        self.assertTrue(self.raw.startswith(b"\xef\xbb\xbf"))


class LargePoolTests(TestCase):
    """The dashboard has to stay usable with thousands of entries a week."""

    def setUp(self):
        self.client.force_login(
            get_user_model().objects.create_superuser("boss", password="pw"))
        self.campaign = _set(_campaign(), win_limit="promo",
                             time_zone="America/Costa_Rica")
        self.prize = Prize.objects.create(
            campaign=self.campaign, name="Sandwichera", quantity=800)

    def _fill(self, count):
        Submission.objects.bulk_create([
            Submission(campaign=self.campaign, first_name="Ana", last_name=f"N{n}",
                       email=f"{n}@x.test", state="SJ" if n % 2 else "HE",
                       extra_data={"cedula": f"c{n}"})
            for n in range(count)])

    def test_live_count_does_not_query_per_entry(self):
        url = reverse("ajax_filter_count", args=[self.campaign.id])
        self._fill(2)
        with CaptureQueriesContext(connection) as few:
            self.client.get(url)
        self._fill(50)
        with CaptureQueriesContext(connection) as many:
            self.assertEqual(self.client.get(url).json()["count"], 52)
        self.assertEqual(len(few), len(many))

    def test_audit_page_copes_with_a_large_pool(self):
        self._fill(1000)
        raffle = conduct_raffle(self.campaign, [(self.prize, 5)],
                                self.campaign.submissions.all())
        started = time.monotonic()
        page = self.client.get(reverse("raffle_audit", args=[raffle.id]))
        self.assertLess(time.monotonic() - started, 2)
        first = raffle.participant_pool_snapshot[0]
        self.assertContains(page, f"<li>#{first} — Ana N0</li>", html=True)

    def test_audit_page_still_lists_deleted_entries_by_number(self):
        self._fill(3)
        raffle = conduct_raffle(self.campaign, [(self.prize, 1)],
                                self.campaign.submissions.all())
        gone = self.campaign.submissions.exclude(wins__isnull=False).first()
        gone_id = gone.id
        gone.delete()
        page = self.client.get(reverse("raffle_audit", args=[raffle.id]))
        self.assertContains(page, f"<li>#{gone_id}</li>", html=True)

    def test_campaign_page_shows_100_entries_at_a_time(self):
        self._fill(250)
        url = reverse("campaign_detail", args=[self.campaign.id])
        for number, rows in ((1, 100), (2, 100), (3, 50)):
            page = self.client.get(url, {"page": number})
            self.assertContains(page, "/validity/", rows)
        self.assertContains(self.client.get(url), ">250</span>")  # full total stays

    def test_paging_keeps_the_filters(self):
        self._fill(250)
        page = self.client.get(reverse("campaign_detail", args=[self.campaign.id]),
                               {"state": "SJ", "search": "Ana"})
        self.assertContains(page, "?state=SJ&amp;search=Ana&amp;page=2")

    def test_dashboard_times_match_the_draw_week(self):
        entry = _entry(self.campaign, "z", at=datetime(2027, 1, 9, 5, 0, tzinfo=UTC))
        raffle = conduct_raffle(self.campaign, [(self.prize, 1)],
                                self.campaign.submissions.filter(pk=entry.pk))
        for name, pk in (("campaign_detail", self.campaign.id), ("raffle_results", raffle.id)):
            self.assertContains(self.client.get(reverse(name, args=[pk])), "08/01/2027 23:00")


class OldRaffleTests(TestCase):
    def test_a_1_0_raffle_stored_out_of_order_still_verifies(self):
        campaign = _campaign()
        prize = Prize.objects.create(campaign=campaign, name="P", quantity=5)
        for n in range(30):
            _entry(campaign, str(n))
        raffle = conduct_raffle(campaign, [(prize, 5)], campaign.submissions.all())
        raffle.participant_pool_snapshot = raffle.participant_pool_snapshot[::-1]
        raffle.save()
        self.assertEqual(verify_raffle_audit(raffle), {"status": "ok"})
