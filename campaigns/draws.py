"""Who can be drawn, and for which week.

The draw page and its live participant count both build their pool here, so the
number an operator sees is the pool that gets drawn.
"""

import random
from datetime import datetime, time, timedelta

from django.db.models import Q

from .models import Campaign, RaffleWinner

SATURDAY = 5


def last_completed_week(now, tz):
    """The last full Saturday-to-Friday week, as local dates."""
    today = now.astimezone(tz).date()
    this_saturday = today - timedelta(days=(today.weekday() - SATURDAY) % 7)
    return this_saturday - timedelta(days=7), this_saturday - timedelta(days=1)


def person_key(submission):
    """Identify the person behind an entry by cédula, however it was typed."""
    cedula = str((submission.extra_data or {}).get("cedula") or "")
    normalized = "".join(ch for ch in cedula if ch.isalnum()).upper()
    return normalized or f"entry:{submission.id}"


def person_groups(entries):
    """For each entry, the lowest entry ID belonging to the same person."""
    keys = [person_key(entry) for entry in entries]
    lowest = {}
    for key, entry in zip(keys, entries):
        lowest[key] = min(entry.id, lowest.get(key, entry.id))
    return [lowest[key] for key in keys]


def _midnight(day, tz):
    return datetime.combine(day, time.min, tzinfo=tz)


def filter_pool(campaign, *, state="", county="", date_from=None, date_to=None,
                search="", store_id=None, include_already_participated=False):
    """Valid entries matching the draw filters. Dates are whole local days."""
    pool = campaign.submissions.filter(is_valid=True)
    if state:
        pool = pool.filter(state=state)
    if county:
        pool = pool.filter(county__icontains=county)
    if date_from:
        pool = pool.filter(submitted_at__gte=_midnight(date_from, campaign.tzinfo))
    if date_to:
        pool = pool.filter(
            submitted_at__lt=_midnight(date_to + timedelta(days=1), campaign.tzinfo))
    if search:
        pool = pool.filter(
            Q(first_name__icontains=search)
            | Q(last_name__icontains=search)
            | Q(email__icontains=search)
            | Q(phone__icontains=search)
        )
    if store_id:
        pool = pool.filter(store_id=store_id)
    if not include_already_participated:
        pool = pool.filter(participated_at__isnull=True)
    return pool


def _earlier_winner_keys(campaign, date_from, date_to):
    """People the win limit rules out of a draw over these dates."""
    wins = RaffleWinner.objects.filter(raffle__campaign=campaign)
    if campaign.win_limit == Campaign.WinLimit.WEEK:
        # Overlapping date ranges; a missing date is an open end.
        if date_to:
            wins = wins.filter(Q(raffle__segment_date_from__isnull=True)
                               | Q(raffle__segment_date_from__lte=date_to))
        if date_from:
            wins = wins.filter(Q(raffle__segment_date_to__isnull=True)
                               | Q(raffle__segment_date_to__gte=date_from))
    return {person_key(win.submission) for win in wins.select_related("submission")}


def eligible_entries(campaign, qs, date_from, date_to):
    """Entries that may be drawn, by ID, once the win limit is applied."""
    entries = list(qs.order_by("id"))
    if campaign.win_limit == Campaign.WinLimit.NONE:
        return entries
    won = _earlier_winner_keys(campaign, date_from, date_to)
    return [entry for entry in entries if person_key(entry) not in won]


def pick_winners(pool_ids, groups, quantities, seed):
    """Shuffle the pool and hand out prizes in order, one per person.

    ``groups[i]`` identifies the person behind ``pool_ids[i]``; passing the pool
    itself makes every entry its own person. ``quantities`` is a list of
    (prize_id, quantity). Returns (prize_id, submission_id, position) tuples.

    Published draws are re-verified by replaying this function, so any change
    to its results needs a new ``algorithm_version``.
    """
    person_of = dict(zip(pool_ids, groups))
    order = list(pool_ids)
    random.Random(seed).shuffle(order)

    winners, won = [], set()
    remaining = iter(order)
    for prize_id, quantity in quantities:
        for position in range(1, quantity + 1):
            entry = next((e for e in remaining if person_of[e] not in won), None)
            if entry is None:
                return winners
            won.add(person_of[entry])
            winners.append((prize_id, entry, position))
    return winners
