# Launching Bimbo "Sandwichera de Osito"

Two campaigns, one theme: `sandwichera-osito-vos` (participá) and
`sandwichera-osito-tu` (participa). Live since 2026-12-23 as a client demo at
`https://bimbotepremia.com/submit/<slug>/`.

## Needed from the client first

- [x] Web address: `bimbotepremia.com`, for both versions.
- [ ] Countries and promo dates for each campaign.
- [ ] Which version the home page opens (now `-vos`).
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
| Home page version | the `location = /` line in nginx `sites-available/bimbotepremia` |
| Win limit | Admin → Campaign → Submission rules |
| Menu page content | `campaigns/themes/sandwichera-osito/page.html`, one branch per `page_slug` |
| Hero wording | `submission_form.html` |

After any theme change: `python manage.py provision_sandwichera --force-theme`,
and raise the `?v=` number on the stylesheet link if the CSS changed.

Without `--domain`, the command leaves each campaign on its current web address.
`--domain X` moves **both** campaigns to X. For two web addresses, set each one
in the admin (Campaign → Domain) and do not use `--domain` again.

## Server steps

Already done: DNS, certificate, `.env.prod`, nginx, migration 0024. The old demo
links on `futbolerosnb.com` redirect here.

Before opening to the public, delete the demo entries so they cannot win.

The form takes no photos, so entries add almost nothing to the disk.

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
