import csv
import io
import json
import re
import secrets
from django.db import transaction
from django.http import HttpResponse
from .draws import eligible_entries, person_groups, pick_winners
from .models import Campaign, SubmissionCode, Submission, Raffle, RaffleWinner


def import_codes_from_csv(campaign, file, skip_duplicates=True):
    """Import submission codes from a CSV file."""
    decoded = file.read().decode('utf-8-sig')
    reader = csv.DictReader(io.StringIO(decoded))

    created = 0
    skipped = 0
    errors = []

    fieldnames = reader.fieldnames or []
    code_field = None
    for fn in fieldnames:
        if fn.strip().lower() == 'code':
            code_field = fn
            break
    if not code_field and fieldnames:
        code_field = fieldnames[0]

    for i, row in enumerate(reader, start=2):
        code = row.get(code_field, '').strip() if code_field else ''
        if not code:
            vals = list(row.values())
            code = vals[0].strip() if vals else ''
        if not code:
            errors.append(f"Row {i}: empty code")
            continue

        if skip_duplicates:
            obj, was_created = SubmissionCode.objects.get_or_create(
                campaign=campaign, code=code
            )
            if was_created:
                created += 1
            else:
                skipped += 1
        else:
            try:
                SubmissionCode.objects.create(campaign=campaign, code=code)
                created += 1
            except Exception as e:
                errors.append(f"Row {i}: {str(e)}")
                skipped += 1

    return created, skipped, errors


class EmptyPool(Exception):
    """Nobody is eligible, so there is nothing to draw."""


@transaction.atomic
def conduct_raffle(campaign, prizes_with_quantities, submission_qs,
                   conducted_by=None, segment_data=None,
                   seed=None, consume_pool=True,
                   excluded_already_participated=False):
    """
    Conduct a raffle.

    prizes_with_quantities: list of (Prize, quantity) tuples
    submission_qs: QuerySet of eligible Submission objects
    seed: hex string for the RNG. If None, generates 32-char hex via secrets.token_hex(16).
    consume_pool: if True, marks every pool member as already-participated after the draw.
    excluded_already_participated: stored on the Raffle to record what filter was applied
        upstream (the filter itself is applied by the view, not here).

    If the campaign has a win limit, people are matched by cédula: each wins at
    most once here, and earlier winners are left out of the pool.

    Returns: Raffle object with winners attached. Raises EmptyPool if nobody is
    eligible.
    """
    segment_data = segment_data or {}

    if seed is None:
        seed = secrets.token_hex(16)

    # Hold the campaign while reading the pool, so two draws submitted at once
    # cannot both pick from the same entries.
    campaign = Campaign.objects.select_for_update().get(pk=campaign.pk)
    limited = campaign.win_limit != Campaign.WinLimit.NONE

    # In ID order, so the snapshot is the same whatever the QuerySet's ordering.
    pool = eligible_entries(campaign, submission_qs,
                            segment_data.get('date_from'), segment_data.get('date_to'))
    if not pool:
        raise EmptyPool
    snapshot = [s.id for s in pool]
    groups = person_groups(pool) if limited else []

    raffle = Raffle.objects.create(
        campaign=campaign,
        conducted_by=conducted_by,
        notes=segment_data.get('notes', ''),
        segment_state=segment_data.get('state', ''),
        segment_county=segment_data.get('county', ''),
        segment_date_from=segment_data.get('date_from'),
        segment_date_to=segment_data.get('date_to'),
        total_participants=len(pool),
        seed=seed,
        algorithm='python.random.shuffle',
        algorithm_version='1.1' if limited else '1.0',
        participant_pool_snapshot=snapshot,
        person_groups=groups,
        prize_quantities=[
            {'prize_id': p.id, 'prize_name': p.name, 'quantity': q}
            for p, q in prizes_with_quantities
        ],
        consumed_pool=consume_pool,
        excluded_already_participated=excluded_already_participated,
        filter_search=segment_data.get('search', ''),
        filter_store_id=segment_data.get('store_id'),
    )

    RaffleWinner.objects.bulk_create(
        RaffleWinner(raffle=raffle, prize_id=prize_id, submission_id=entry_id,
                     position=position)
        for prize_id, entry_id, position in pick_winners(
            snapshot, groups or snapshot,
            [(p.id, q) for p, q in prizes_with_quantities], seed)
    )

    if consume_pool:
        Submission.objects.filter(id__in=snapshot).update(
            participated_at=raffle.conducted_at,
        )

    return raffle


# "+506 8888-8888" is safe: the space keeps it from parsing as arithmetic.
# "+506-8888-8888" is not: a spreadsheet would show -17270.
_PHONE_LIKE = re.compile(r"\+\d+( \d[\d-]*)*")


def _plain_text(value):
    """Stop a spreadsheet from running public input as a formula."""
    text = str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")) and not _PHONE_LIKE.fullmatch(text):
        return "'" + text
    return text


def export_winners_csv(raffle):
    """Generate a CSV HttpResponse of raffle winners."""
    # The BOM is what makes Excel read the accents correctly.
    response = HttpResponse('\ufeff', content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="winners_raffle_{raffle.id}.csv"'

    writer = csv.writer(response)
    writer.writerow([
        'Prize', 'Position', 'First Name', 'Last Name', 'Email',
        'Phone', 'State', 'County', 'Submission Code', 'Submitted At',
        'Cédula', 'Lugar de compra', 'Entry ID',
    ])

    tz = raffle.campaign.tzinfo
    for winner in raffle.winners.select_related('submission__submission_code', 'prize').order_by('prize__order', 'position'):
        sub = winner.submission
        code = sub.submission_code.code if sub.submission_code else ''
        extra = sub.extra_data or {}
        writer.writerow([_plain_text(value) for value in (
            winner.prize.name,
            winner.position,
            sub.first_name,
            sub.last_name,
            sub.email,
            sub.phone,
            sub.state,
            sub.county,
            code,
            sub.submitted_at.astimezone(tz).strftime('%Y-%m-%d %H:%M:%S'),
            extra.get('cedula', ''),
            extra.get('purchase_place', ''),
            sub.id,
        )])

    return response


def export_submissions_csv(campaign, submission_qs=None):
    """Export all submissions for a campaign as CSV."""
    if submission_qs is None:
        submission_qs = campaign.submissions.all()

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="submissions_{campaign.slug}.csv"'

    writer = csv.writer(response)
    writer.writerow([
        'First Name', 'Last Name', 'Email', 'Phone',
        'State', 'County', 'Submission Code', 'Submitted At',
        'Extra Data'
    ])

    for sub in submission_qs.select_related('submission_code'):
        code = sub.submission_code.code if sub.submission_code else ''
        writer.writerow([
            sub.first_name, sub.last_name, sub.email, sub.phone,
            sub.state, sub.county, code,
            sub.submitted_at.strftime('%Y-%m-%d %H:%M:%S'),
            json.dumps(sub.extra_data or {}, ensure_ascii=False),
        ])

    return response


def verify_raffle_audit(raffle):
    """Re-run the recorded raffle inputs and assert the winners reproduce.

    Supports algorithm 'python.random.shuffle' v1.0 and v1.1 (one win per person). Other algorithm
    + version pairs return {'status': 'unverifiable'}.

    Returns a dict:
      {'status': 'ok'} if winners reproduce exactly.
      {'status': 'mismatch', 'diff': {...}} if winners differ.
      {'status': 'unverifiable', 'diff': {'reason': '...'}} if the raffle predates
        audit logging or some pool members no longer exist in the database.

    Does NOT mutate any data.
    """
    if not raffle.seed or not raffle.participant_pool_snapshot:
        return {'status': 'unverifiable',
                'diff': {'reason': 'Raffle was conducted before audit logging was added.'}}

    if (raffle.algorithm != 'python.random.shuffle'
            or raffle.algorithm_version not in ('1.0', '1.1')):
        return {'status': 'unverifiable',
                'diff': {'reason': f"Algorithm {raffle.algorithm} v{raffle.algorithm_version} "
                                   "is not supported by this verifier."}}

    snapshot_ids = list(raffle.participant_pool_snapshot)
    if raffle.algorithm_version == '1.0':
        snapshot_ids.sort()  # 1.0 always shuffled in ID order, however it was stored
    existing_ids = set(
        Submission.objects.filter(id__in=snapshot_ids).values_list('id', flat=True))
    if len(existing_ids) != len(snapshot_ids):
        missing = [sid for sid in snapshot_ids if sid not in existing_ids]
        return {'status': 'unverifiable',
                'diff': {'reason': f'{len(missing)} pool submissions are missing from the database.',
                         'missing_ids': missing}}

    # Replays what was recorded at draw time; current cédulas play no part.
    expected_winners = [
        {'prize_id': prize_id, 'submission_id': entry_id, 'position': position}
        for prize_id, entry_id, position in pick_winners(
            snapshot_ids, raffle.person_groups or snapshot_ids,
            [(e['prize_id'], e['quantity']) for e in raffle.prize_quantities],
            raffle.seed)
    ]

    actual_winners = [
        {'prize_id': w.prize_id, 'submission_id': w.submission_id, 'position': w.position}
        for w in raffle.winners.order_by('prize__order', 'position')
    ]
    expected_sorted = sorted(expected_winners, key=lambda w: (w['prize_id'], w['position']))
    actual_sorted = sorted(actual_winners, key=lambda w: (w['prize_id'], w['position']))

    if expected_sorted == actual_sorted:
        return {'status': 'ok'}
    return {'status': 'mismatch',
            'diff': {'expected': expected_sorted, 'actual': actual_sorted}}
