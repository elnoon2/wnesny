---
name: wnesny-design
description: Visual and UX rules for the Wnesny web app. Use whenever building or restyling any page, template, CSS, front-end JavaScript or interface copy in this project.
---

# Wnesny design rules

## The product
Wnesny helps ordinary people in Egypt share a ride with a compatible
companion (scheduled rides and instant "Ride now"). Users are students,
employees and commuters, mostly on phones, often in a hurry, and they are
about to get into a car with a stranger. The design must feel friendly,
calm and trustworthy, never corporate and never a generic startup page.
The recurring idea of the brand is the route: a line that connects two
people and two places. Use it deliberately in one or two memorable places
(for example the ride card and the live tracking screen), not everywhere.

## Process
1. Before writing UI code, write a short design plan: a palette of 4 to 6
   named hex values, the type families and their roles, the layout
   concept, and the principles. Then review the plan against this file and
   revise anything that reads like a default.
2. Build with the tokens from that plan. Define them once as CSS variables
   in a single theme file and override Bootstrap's variables from there.
   Keep Bootstrap's grid, utilities and JavaScript components, but never
   ship Bootstrap's default look (default blue, identical cards).
3. After building, check the result at phone width (about 375px) and at
   desktop width, critique it, and remove one decorative thing.

## Avoid these tells of generated design
- Cream background with a serif display and a terracotta accent; a near
  black background with one acid-green accent; newspaper-style hairline
  layouts.
- Content chopped into identical rounded cards with the same soft shadow;
  gradient washes as decoration; one border-radius on everything.
- Small ALL-CAPS tracked eyebrow labels above headings; meta strings joined
  with middle dots; labels like "WORD — fragment"; an arrow added to
  buttons and links; one word of a headline in a different colour.
- Numbered markers unless the content really is a sequence.
- Emoji used as icons. Use one consistent SVG icon set instead.
- Fade-and-slide entrances on every section and hover effects on every
  card. Motion is allowed when it answers an action (opening, confirming,
  a driver marker moving) or for one deliberate page-load moment.

## Typography and layout
- One or two families, clearly distinct, chosen on purpose (not the usual
  defaults), with a defined scale and intentional weights.
- Body line length under about 75 characters. Left-aligned text.
- Structure carries information: borders, dividers and badges exist
  because they mean something (a status, a group), not as decoration.
- Spend boldness in one place. The rest stays quiet and disciplined.

## Writing the interface text
- Plain words, sentence case, active voice, names users understand.
- Buttons say exactly what happens ("Send request", not "Submit"), and the
  same action keeps the same name everywhere ("Request sent").
- Errors say what went wrong and how to fix it, without apologising.
- Empty screens invite the next action.
- Safety wording: the match score is a recommendation score and is never
  described as safety or trust.

## Quality floor
- Phone-first and responsive, large touch targets, visible keyboard focus,
  enough colour contrast, prefers-reduced-motion respected, labels on all
  form fields.
- Style the Leaflet maps to match the theme (custom markers, no default
  blue pins).
- Never insert user data with innerHTML; keep the existing security rules.