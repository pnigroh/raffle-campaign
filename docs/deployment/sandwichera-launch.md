# Launching Bimbo "Sandwichera de Osito"

Two campaigns, one theme: `sandwichera-osito-vos` (participá) and
`sandwichera-osito-tu` (participa). As of 2026-12-23 they exist only locally, at
`http://localhost:8500/submit/<slug>/`.

## Needed from the client first

- [ ] Countries, promo dates and web address for each campaign.
- [ ] The real win limit. It must match the published terms.
- [ ] Terms of use and privacy policy, to link from the consent text.
- [ ] Content for Mis Huellitas, Ganadores and Contacto.
- [ ] Hero wording. It asks people to register a code, but the form has no code
      field and codes are not checked.

## Where each answer goes

| What | Where |
|---|---|
| Dates that open and close the form | `START`, `END` in `provision_sandwichera.py`, then run it with `--reset-dates` |
| Dates in the footer | the `footer` line in all three theme templates |
| Time zone | Admin → Campaign → Schedule. Panama is `America/Panama`; the rest of Central America matches Costa Rica |
| Win limit | Admin → Campaign → Submission rules |
| Menu page content | `campaigns/themes/sandwichera-osito/page.html`, one branch per `page_slug` |
| Hero wording | `submission_form.html` |

After any theme change: `python manage.py provision_sandwichera --force-theme`,
and raise the `?v=` number on the stylesheet link if the CSS changed.

Without `--domain`, the command leaves each campaign on its current web address.
`--domain X` moves **both** campaigns to X. For two web addresses, set each one
in the admin (Campaign → Domain) and do not use `--domain` again.

## Server steps

Follow `principe-launch.md` for DNS, `.env.prod`, nginx, the certificate and
the deploy, using `provision_sandwichera` in place of `provision_principe`.
Run `migrate`: this release adds migration 0024. Keep `client_max_body_size 20m`,
because a photo the phone cannot shrink is sent at full size.

**Check disk space first** (`df -h`). Photos should now be about 0.3 MB each
instead of 2.4 MB, so 5,000 entries a week is roughly 1.5 GB a week. The nightly
backups are kept on that same disk, three copies at a time, so allow for four
times the photo total.

## Every Saturday

1. Dashboard → campaign → **Realizar Sorteo**.
2. Press **Última semana**. Check that the dates shown are last Saturday to
   yesterday, and that the prize says 800.
3. Look at the number of different people. Fewer than 800 means fewer winners;
   the page says so after the draw.
4. Mark any suspicious entries as invalid on the campaign page first. A draw
   cannot be undone.
5. **Realizar Sorteo Ahora**, then download the winner list. It has the cédula
   to check at handover. Winners must also show their package.

The draw matches people by the cédula they typed. Nobody checks that it is real,
so check it against an ID when handing over the prize.
