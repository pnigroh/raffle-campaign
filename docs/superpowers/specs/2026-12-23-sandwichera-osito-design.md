# Bimbo "Sandwichera de Osito": campaign and weekly 800-winner draw

Date: 2026-12-23. Status: approved and built.

**Change after approval (2026-12-23):** the client dropped the factura photo.
The form has no upload, so the photo parts below no longer apply.

## Intent

Bimbo is running a promo for Osito sandwich makers. People register on a web
form and keep the physical package, which they present to claim a prize. Every
week 800 winners are drawn at random from that week's entries.

## Goals

- A public page matching the supplied comp, in its two wordings.
- A weekly draw that a non-technical operator runs from the dashboard, with the
  existing audit record.
- A winner list that is enough to contact winners and hand out prizes.

## Non-goals

- **No package code**: no code field, no code list, no validation. Decided by
  the client; the physical package is the proof.
- No public accounts, and no real content yet for Mis Huellitas, Ganadores or
  Contacto.
- No automatic draw, and no substitutes.
- No production deploy. That needs the dates, countries and domains below.

## Approaches considered

1. **Extend the dashboard draw (chosen).** More work now; no technical person
   needed each week; reusable. The client raised no objection when it was
   recommended, and confirms it by approving this document.
2. **Weekly script, as for Príncipe.** Less to build, but needs a technical
   person every Saturday, and a mistake affects 800 winners.
3. **Automatic Saturday draw.** Nobody reviews the entries first. Can be added
   on top of 1 later.

## Decided by the client

- Entries are not checked. Winners show their package to claim.
- 800 winners a week, from entries sent Saturday 0:00 to Friday 23:59.
- Mis Huellitas, Ganadores and Contacto are visible now; the client supplies
  their content later.
- The limit on wins per person will be defined later; use a temporary one.

## Design

### Page

- New theme `sandwichera-osito`, responsive, using the supplied Dosis font and
  art exported from the `.ai`/`.psd`. The comp is one tall layout, so the phone
  layout is ours: Osito, headline and button stacked above the form.
- Fields as in the comp: Nombre, Apellidos, Cédula, Teléfono, Correo
  electrónico, Lugar donde compraste el producto, receipt photo, consent. All
  required.
- Additions the comp lacks: a submit button ("Participar"), a consent
  checkbox, error messages, a closed notice and a thank-you page. The thank-you
  page tells people to keep their package, because they need it to claim.
- The hero button scrolls to the form.
- The three menu links are shown as in the comp, on phones too. Each opens its
  own page in the campaign's style with its title, "Próximamente" and a link
  back to the form. Real content replaces that text later without changing the
  menu or the addresses. The pages work whether or not the promo is open.
- Typos fixed: "Correo eléctronico", "REGISTRAY".
- Hero text about registering a code is kept as drawn, pending the open
  question below.
- Photos are shrunk in the browser before upload (long edge 1600 px, JPEG). If
  the browser cannot shrink one, the original is sent.

### Campaigns

- Two campaigns share the theme: one says *participá*, the other *participa*.
  A campaign setting selects the wording.
- An idempotent `provision_sandwichera` command creates both, following
  `provision_principe`. Local only for now, with placeholder dates and the
  footer still showing XX.
- Prize: "Sandwichera de Osito", quantity 800, meaning per weekly draw.

### Weekly draw

- New campaign settings:
  - **Time zone.** Existing campaigns keep UTC, so their behaviour does not
    change. The new ones use America/Costa_Rica until countries are confirmed.
  - **Win limit**: no limit, once per week, or once per promo. Existing
    campaigns keep no limit. The new ones use **once per promo (temporary)**.
- Draw date filters, and the live count beside them, use the campaign's time
  zone.
- A "Última semana" button fills in the last completed Saturday to Friday and
  the prize quantity. The operator checks the pool and presses draw.
- People are matched by cédula, ignoring case, spaces and punctuation. Every
  entry stays in the shuffle, so more entries still improve the odds. Once a
  person wins, their other entries are skipped. With "once per promo", earlier
  winners are removed from the pool first; the week of a win is the draw's date
  range.
- This is recorded as a new algorithm version, with the matching used at draw
  time saved on the raffle so the audit still reproduces it later. Old raffles
  verify exactly as before.
- If fewer than 800 people qualify, everyone eligible wins and the operator
  sees the shortfall.
- The winner export gains cédula, purchase place and entry ID. Other custom
  fields are not added.

### Testing

- Week boundaries: Friday 23:59 is in and Saturday 0:00 is out, local time.
- Each win limit; same cédula typed differently; fewer than 800 people.
- Audit passes for new raffles and for ones made by the old algorithm.
- An 800-winner draw from 20,000 entries finishes within the web timeout.
- The three menu pages load for these campaigns and return 404 for campaigns
  whose theme does not have them.
- Page checked at phone and desktop widths against the comp, in both wordings,
  including a real photo upload.

## Calls made for the client to check

- Two wordings mean two countries, each a separate campaign with its own
  800 winners a week.
- The receipt photo stays required, because the comp has it.
- Losing entries do not roll over to the next week.

## Needed before launch (does not block the build)

- Countries, promo dates and web addresses.
- Content for Mis Huellitas, Ganadores and Contacto. If Mis Huellitas needs
  people to log in or collect something, that is a separate project.
- The real win limit, matching the published terms.
- Terms of use and privacy policy to link from the consent text.
- What the hero should say, since it asks for a code the form does not take.
- Production disk space, checked against expected entries.
