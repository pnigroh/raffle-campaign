# Sandwichera de Osito Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Bimbo sandwich-maker campaign in two wordings, plus a dashboard draw that picks 800 weekly winners with a per-person win limit.

**Architecture:** Three new campaign settings (time zone, win limit, wording). Pool filtering and person matching move into a new `campaigns/draws.py`, used by the draw page and its live count. The page is a new in-repo theme, created with a provisioning command modelled on `provision_principe`.

**Tech Stack:** Django, plain HTML/CSS/JS theme templates, SQLite locally and Postgres in production, Docker container `raffle-web` on port 8500.

**Spec:** `docs/superpowers/specs/2026-12-23-sandwichera-osito-design.md`

## Global Constraints

- No package code field, list or validation.
- 800 winners a week; week = Saturday 0:00 to Friday 23:59 in the campaign's time zone.
- New campaigns: `America/Costa_Rica`, win limit once per promo (temporary).
- Existing campaigns keep UTC and no win limit; raffles already recorded must verify exactly as before.
- Local only: domain `localhost`, placeholder dates, footer text `Promoción válida del XX de XXXXXXX al XX de XXXXXXX.`
- Never add `integrity=` to CDN tags. No new Python dependencies.
- Tests: `docker exec raffle-web python manage.py test campaigns --parallel 4` (about 9 s; baseline 338 tests, 2 skipped). Below, `TEST <label>` means `docker exec raffle-web python manage.py test campaigns.tests.<label>`.
- Theme tests use a private `THEMES_ROOT` (copy `_IsolatedRootsMixin` from `test_principe_campaign.py`).
- Work on `feat/sandwichera-osito`. Every commit is followed by `git push`, and its message ends with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`.

## Review Focus

1. The operator double-clicks "draw" or resubmits: one raffle, not two sets of 800. (Task 3)
2. Same cédula typed `1-2345-6789`, `1 2345 6789` or `123456789`: one person. (Task 2)
3. A public entrant types a spreadsheet formula as their name: the winner file shows it as text. (Task 4)
4. A photo the phone browser cannot shrink, or submitting while it is still shrinking: the photo still arrives. (Task 6)
5. The operator presses "Última semana" on a Friday, before the week has ended: it picks the previous full week. (Task 2)

---

### Task 1: Campaign settings

**Files:**
- Modify: `campaigns/models.py` (Campaign, Raffle), `campaigns/admin.py` (CampaignAdmin fieldsets, RaffleAdmin readonly fields)
- Create: `campaigns/migrations/0024_campaign_draw_settings.py` (via `makemigrations -n campaign_draw_settings`)
- Test: `campaigns/tests/test_draws.py`

**Interfaces:**
- Produces on `Campaign`: `time_zone: CharField(max_length=64, default="UTC")`, rejected in validation unless `ZoneInfo` accepts it; `win_limit: CharField(max_length=10, default="none")` with `Campaign.WinLimit` TextChoices `NONE="none"`, `WEEK="week"`, `PROMO="promo"`; `wording: CharField(max_length=6, default="vos")` with `Campaign.Wording` TextChoices `VOS="vos"`, `TU="tu"`; property `tzinfo -> ZoneInfo`.
- Produces on `Raffle`: `person_groups: JSONField(default=list, blank=True)`, aligned with `participant_pool_snapshot`; each item is the lowest entry ID in that pool belonging to the same person. It stores no cédulas.

- [ ] **Step 1: Write failing tests**

```python
class CampaignDrawSettingsTests(TestCase):
    def test_defaults_preserve_existing_behaviour(self):
        c = _campaign()
        self.assertEqual((c.time_zone, c.win_limit, c.wording), ("UTC", "none", "vos"))

    def test_unknown_time_zone_is_rejected(self):
        c = _campaign(); c.time_zone = "Mars/Base"
        with self.assertRaises(ValidationError) as cm:
            c.full_clean()
        self.assertIn("time_zone", cm.exception.message_dict)
```

Reuse `_campaign` and `_submission` from `test_raffle_audit.py`.

- [ ] **Step 2:** `TEST test_draws` fails: no attribute `time_zone`.
- [ ] **Step 3:** Add the fields. In admin, put `time_zone` in Schedule, and `win_limit` and `wording` in Submission rules; `person_groups` is read-only on Raffle. Make the migration and run `docker exec raffle-web python manage.py migrate`.
- [ ] **Step 4:** `TEST test_draws` passes, and `makemigrations --check --dry-run` reports no changes.
- [ ] **Step 5:** Commit `feat(draw): campaign time zone, win limit and wording settings`.

### Task 2: Week and person rules

**Files:**
- Create: `campaigns/draws.py`
- Test: `campaigns/tests/test_draws.py`

**Interfaces:**
- Consumes: Task 1 fields.
- Produces:
  - `last_completed_week(now: datetime, tz: ZoneInfo) -> tuple[date, date]` (Saturday, Friday)
  - `person_key(submission) -> str`: `extra_data["cedula"]`, uppercased, keeping letters and digits only; `f"entry:{submission.id}"` when that is empty
  - `filter_pool(campaign, *, state="", county="", date_from=None, date_to=None, search="", store_id=None, include_already_participated=False) -> QuerySet`: valid entries, holding every filter now duplicated in `raffle_view` and `ajax_filter_count`; dates are local days in `campaign.tzinfo`, start inclusive and next midnight exclusive
  - `eligible_entries(campaign, qs, date_from, date_to) -> list[Submission]`: ordered by id, without people who already won under the campaign's limit
  - `person_groups(entries: list[Submission]) -> list[int]`

For the `week` limit, an earlier raffle counts when its `segment_date_from`–`segment_date_to` range overlaps this draw's. A missing date is an open end.

- [ ] **Step 1: Write failing tests**

```python
CR = ZoneInfo("America/Costa_Rica")

class WeekTests(SimpleTestCase):
    def test_saturday_picks_the_week_that_just_ended(self):
        self.assertEqual(last_completed_week(datetime(2027, 1, 9, 0, 0, tzinfo=CR), CR),
                         (date(2027, 1, 2), date(2027, 1, 8)))

    def test_friday_night_picks_the_previous_full_week(self):
        self.assertEqual(last_completed_week(datetime(2027, 1, 8, 23, 59, tzinfo=CR), CR),
                         (date(2026, 12, 26), date(2027, 1, 1)))

    def test_uses_local_day_not_utc(self):  # Saturday in UTC, still Friday in Costa Rica
        self.assertEqual(last_completed_week(datetime(2027, 1, 9, 3, 0, tzinfo=ZoneInfo("UTC")), CR),
                         (date(2026, 12, 26), date(2027, 1, 1)))
```

`PoolBoundaryTests`: in a CR campaign, set `submitted_at` with `.update()` to 2027-01-01 23:59:59, 01-02 00:00, 01-08 23:59:59 and 01-09 00:00 local. `filter_pool(date_from=2027-01-02, date_to=2027-01-08)` returns exactly the middle two. The same call on a UTC campaign uses UTC midnights.

`PersonTests`: the three spellings in Review Focus 2 share a key; `"ab 12"` and `"AB-12"` share a key; blank, missing or `"--"` cédulas on two entries give different keys; `person_groups` for entries [a1, b1, a2] returns `[a1.id, b1.id, a1.id]`.

`EligibleEntriesTests`: a person who won in week 1 and enters again in week 2 is absent under `promo`, and present under `week` and `none`. Under `week`, they are absent from a second draw of week 1.

- [ ] **Step 2:** `TEST test_draws` fails on import of `campaigns.draws`.
- [ ] **Step 3:** Implement the five functions.
- [ ] **Step 4:** `TEST test_draws` passes.
- [ ] **Step 5:** Commit `feat(draw): local-time weeks and one-person matching`.

### Task 3: Draw, audit and dashboard button

**Files:**
- Modify: `campaigns/utils.py` (`conduct_raffle`, `verify_raffle_audit`), `campaigns/views.py` (`raffle_view`, `ajax_filter_count`, `raffle_audit_json`), `campaigns/templates/campaigns/raffle.html`
- Test: `campaigns/tests/test_draws.py`

**Interfaces:**
- Consumes: all of `campaigns/draws.py`.
- Produces: `conduct_raffle` keeps its signature. `pick_winners(pool_ids: list[int], groups: list[int], quantities: list[tuple[int, int]], seed: str) -> list[tuple[int, int, int]]` in `draws.py` returns `(prize_id, submission_id, position)`; the draw and the verifier both call it.

Rules:
- `win_limit == "none"`: algorithm version `1.0`, its code path and results unchanged, `person_groups == []`.
- Otherwise version `1.1`: entries come from `eligible_entries`; shuffle the ids with `random.Random(seed)`, then walk them once, giving out prizes in the order passed and skipping any entry whose group has already won in this draw.
- The verifier replays 1.1 from the raffle's stored snapshot and `person_groups` only, never from current cédulas. It still returns `unverifiable` if pool entries were deleted.
- `conduct_raffle` runs in `transaction.atomic()`, locks the campaign row with `select_for_update()`, and reads the pool after taking the lock. Winners are saved with `bulk_create`.
- With `consume_pool`, all snapshot entries are marked as participated, as today.
- An empty eligible pool creates no raffle and shows the existing "No participants" error. After a draw with fewer winners than requested, warn: `Se pidieron {requested} ganadores, pero solo había {n} personas elegibles.`
- `ajax_filter_count` returns `{"count": entries, "people": distinct people}`, both after the win limit.
- The audit JSON gains `person_groups`.

- [ ] **Step 1: Write failing tests**

```python
def test_one_person_with_many_entries_wins_once(self):
    # promo limit; 50 entries for cédula 1-1, one each for four others; draw 5
    raffle = conduct_raffle(self.campaign, [(self.prize, 5)], self.campaign.submissions.all())
    keys = [person_key(w.submission) for w in raffle.winners.select_related("submission")]
    self.assertEqual((len(keys), len(set(keys))), (5, 5))
    self.assertEqual(raffle.algorithm_version, "1.1")
    self.assertEqual(verify_raffle_audit(raffle), {"status": "ok"})
```

Further tests, each asserting what its name says:
- `test_more_entries_still_improve_the_odds`: over 300 fixed seeds of `pick_winners`, drawing 1 from a person with 9 entries and a person with 1, the first wins more than 240.
- `test_person_cannot_win_two_different_prizes`
- `test_audit_survives_a_later_cedula_edit`
- `test_no_limit_campaign_still_uses_version_1_0`, with winners for a fixed seed equal to a list captured from the current code before editing
- `test_shortfall_awards_everyone_and_warns`
- `test_posting_the_same_draw_twice_creates_one_raffle`
- `test_live_count_matches_drawn_pool`, comparing `count` with `raffle.total_participants`
- `test_page_offers_last_week_dates`: the page has `data-week-from` and `data-week-to` equal to `last_completed_week`
- `test_800_winners_from_20000_entries`: `bulk_create` 20,000 entries; 800 winners, audit ok, draw plus audit under 15 s (gunicorn's timeout is 30 s)

- [ ] **Step 2:** `TEST test_draws` fails on the new tests only.
- [ ] **Step 3:** Implement the rules. In `raffle.html`, add a `type="button"` "Última semana" above the dates showing the range. It fills both dates, sets each prize input to its `max`, then calls `fetchCount()` and `updateTotalWinners()`. Show `people` beside the entry count, and disable the draw button once the form is submitted.
- [ ] **Step 4:** The full suite passes, including the untouched `test_raffle_audit.py`.
- [ ] **Step 5:** Commit `feat(draw): weekly draw with a per-person win limit`.

### Task 4: Winner list

**Files:**
- Modify: `campaigns/utils.py` (`export_winners_csv`)
- Test: `campaigns/tests/test_draws.py`

**Interfaces:**
- Produces: the ten existing columns in the same order, then `Cédula`, `Lugar de compra` (`extra_data["purchase_place"]`), `Entry ID`.

- [ ] **Step 1: Write failing tests:**
  - `test_winner_list_has_claim_columns`: the header's last three names and their values.
  - `test_winner_list_time_is_local`: an entry at 2027-01-09 05:59 UTC shows `2027-01-08 23:59:00` for a CR campaign.
  - `test_formula_in_a_name_is_neutralised`: `=HYPERLINK("x")` is written as `'=HYPERLINK("x")`; the same for a leading `@`, tab, or `+`/`-`, except that phones like `+506 8888-8888` are unchanged.
  - `test_file_opens_with_accents_in_excel`: the content starts with the UTF-8 BOM.
- [ ] **Step 2:** They fail.
- [ ] **Step 3:** Implement. Leave `export_submissions_csv` alone.
- [ ] **Step 4:** The full suite passes.
- [ ] **Step 5:** Commit `feat(draw): winner list carries what prize handover needs`.

### Task 5: Campaigns, pages and routes

**Files:**
- Create: `campaigns/management/commands/provision_sandwichera.py`
- Create: `campaigns/themes/sandwichera-osito/` with `submission_form.html`, `submission_success.html`, `page.html`, and `partials/` copied from `principe`
- Modify: `campaigns/views.py`, `campaigns/urls.py`
- Test: `campaigns/tests/test_sandwichera_campaign.py`

**Interfaces:**
- Consumes: Task 1 fields.
- Produces:
  - Slugs `sandwichera-osito-vos` and `sandwichera-osito-tu`; names `Sandwichera de Osito (participá)` and `Sandwichera de Osito (participa)`; colours primary `#ed1c24`, sidebar `#0b5cab`.
  - `provision_sandwichera [--domain localhost] [--force-theme] [--reset-dates]`, with the same slug lookup, domain move and duplicate-slug refusal as `provision_principe`. A re-run also leaves `win_limit`, `time_zone` and prize quantity as the operator set them.
  - Placeholder window: 2026-12-19 00:00 to 2027-03-31 23:59 Costa Rica time. `allow_multiple_submissions=True`, `validate_submission_code=False`. Prize `Sandwichera de Osito` ×800.
  - `build_schema(wording: str) -> dict`: Príncipe's eight keys and types, with labels Nombre, Apellidos, Cédula, Teléfono, Correo electrónico, Lugar donde compraste el producto, `Subí aquí una foto de tu factura de compra` (`Sube…` for `tu`), and Príncipe's consent text. All required.
  - Route, last among the `submit/` ones: `submit/<slug:campaign_slug>/<slug:page>/`, name `theme_page`, view `theme_page(request, campaign_slug, page)`. It allows only `THEME_PAGES = {"mis-huellitas": "Mis Huellitas", "ganadores": "Ganadores", "contacto": "Contacto"}` and otherwise 404s. It renders `page.html` with `page_slug` and `page_title`, whether or not the promo is open.

Copy that depends on wording (`vos` / `tu`): Participá/Participa, Registrá/Registra, Buscá/Busca, Guardá/Guarda. Thank-you page: `¡Gracias por participar!` and `Guardá el empaque de tu Pan Bimbo: lo vas a necesitar para reclamar tu premio si salís ganador.` / `Guarda el empaque de tu Pan Bimbo: lo vas a necesitar para reclamar tu premio si sales ganador.` Closed notice: Príncipe's text.

- [ ] **Step 1: Write failing tests:**
  - `test_creates_both_campaigns` with every value above.
  - `test_rerun_changes_no_operator_settings` and `test_rerun_creates_no_duplicates`.
  - `test_schemas_are_valid`.
  - `test_form_has_no_code_field`: neither `submission_code_input` nor a `name` containing `codigo`.
  - `test_wordings_do_not_mix`: the `tu` form, thank-you page and menu pages contain none of `Participá`, `Registrá`, `Buscá`, `Guardá`, `Subí`, `salís`, compared case-insensitively; the `vos` form contains `Participá`.
  - `test_menu_links_open_their_pages`: three links on the form; each returns 200 with its title, `Próximamente` and a link to the form, also when the promo is closed.
  - `test_menu_page_404s_for_other_themes_and_unknown_pages`.
  - `test_success_route_still_works`.
  - `test_valid_entry_is_saved` with `cedula` and `purchase_place` in `extra_data`; `test_each_missing_field_is_rejected`; `test_unreadable_photo_is_rejected_with_a_message`.
- [ ] **Step 2:** They fail.
- [ ] **Step 3:** Implement with semantic, unstyled templates. Styling comes in Task 6.
- [ ] **Step 4:** The full suite passes. Then run `docker exec raffle-web python manage.py provision_sandwichera`; both `http://localhost:8500/submit/<slug>/` addresses return 200.
- [ ] **Step 5:** Commit `feat(sandwichera): both campaigns, form and menu pages`.

### Task 6: Artwork, styling and photo shrinking

**Files:**
- Create: `campaigns/themes/sandwichera-osito/assets/` with `fonts/Dosis.ttf`, `css/theme.css`, and in `img/`: `osito.webp`, `hero_bg.webp`, `pattern.webp`, `logo_bimbo.svg`, `paw.svg`, `headline.svg`, `sticker_vos.svg`, `sticker_tu.svg`
- Modify: the three theme templates
- Test: `campaigns/tests/test_sandwichera_campaign.py`

**Interfaces:**
- Consumes: Task 5 templates and routes.

Art comes from the `.ai` pages (`pdftocairo -svg`, `pdfimages`); the bear is the 1254×1254 image with its mask, so the PSD is not needed. `headline.svg` is "SANDWICHERA DE OSITO!" with its white outline; the line above it is live text. In `sticker_tu.svg`, "REGISTRAY" becomes "REGISTRA Y". Keep `COD. BIM1234567` as drawn. Total image weight under 900 KB.

Layout, from the 1080×1920 comp:
- **From 900 px wide:** hero with the bear on the left third; menu and Bimbo logo on top; headline, then the outlined panel with sticker, "BUSCÁ Y REGISTRÁ / el código de tu Pan Bimbo*" and the pink button across its lower edge; `*Aplican restricciones` bottom right; white rule under the hero. Below, the white form card at about 70% width (max 760 px) on the pattern, then consent, submit button, repeated headline and footer bar.
- **Narrower:** logo, then the three menu links in one row (wrapping, never hidden behind a button), headline, bear, panel, form. No sideways scrolling at 320 px.
- The hero button is a link to `#registro`. Text inputs are at least 16 px so iPhones do not zoom. Focus is visible, and reduced motion is respected.

Photo shrinking, inline in the form template: on choosing a file, decode it with `createImageBitmap(file, {imageOrientation: "from-image"})`, scale the long edge to at most 1600 px, and export JPEG at quality 0.82. Replace the input's file only if the result is smaller. On any failure, or after 8 s, keep the original. If the form is submitted while this is running, wait for it to finish and then send once.

- [ ] **Step 1: Write failing tests:** `test_every_referenced_asset_exists` (each `/theme-assets/sandwichera-osito/…` URL in all three templates and `theme.css` maps to a file) and `test_image_weight_under_900_kb`.
- [ ] **Step 2:** They fail.
- [ ] **Step 3:** Export the art, write the CSS and script, and reload with `provision_sandwichera --force-theme`.
- [ ] **Step 4:** The full suite passes.
- [ ] **Step 5: Check in a real browser.** From a Node script in the scratchpad, drive headless Chromium over CDP; it has a hard 60 s limit and captures pages concurrently in separate tabs. At 320, 390, 900 and 1440 px for both wordings, plus the thank-you and one menu page: no sideways scrolling, no failed requests, no console errors. View the screenshots against the comp JPGs.
- [ ] **Step 6: Check photos in the browser:** a 4000×3000 JPEG with rotation metadata arrives upright with a long edge of 1600; submitting straight after choosing it creates one entry with the photo; with `createImageBitmap` forced to fail, the original arrives. Delete the entries and files these checks created.
- [ ] **Step 7:** Commit `feat(sandwichera): Osito artwork and in-browser photo shrinking`.

### Task 7: Full weekly rehearsal

**Files:**
- Create: `docs/deployment/sandwichera-launch.md`

- [ ] **Step 1:** Against a temporary copy of the local database, never the working one, load 5,000 entries across two weeks with repeated people. Through the dashboard pages, draw both weeks and download both lists. Expected: 800 winners each, no cédula in both lists, no entry from outside its week, both audits `ok`.
- [ ] **Step 2:** Write the launch note: what is still needed (the spec's "Needed before launch" list), how to change the win limit, the Saturday routine for the operator, and the disk check. Refer to `principe-launch.md` for the server steps.
- [ ] **Step 3:** Full suite passes. Commit `docs(sandwichera): launch checklist and weekly routine`.
