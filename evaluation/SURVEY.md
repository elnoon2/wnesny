# Small real-user survey

Synthetic results can't tell us whether people find the recommendations sensible. This short survey is a first step
towards real feedback.

## What you need

`evaluation/results/survey_scenarios.csv`. It has 15 anonymous examples, written by
`python -m evaluation.run_evaluation`. Each row shows:

- a passenger's interests, conversation preference and preferred time
- the ride the engine recommended first: its route, departure time, the driver's interests, the match score and the
  explanation

The examples are synthetic, so no real person's data appears.

## How to run it

1. Find **5–10 volunteers** (students, colleagues or friends) who don't work on Wnesny.
2. Give each volunteer the CSV, or a printout, and a short introduction: "Imagine you are this passenger. The app
   recommends this ride first."
3. For each example, ask the two questions below. Write the answers in the two empty columns, one copy of the file
   per volunteer.
4. Don't explain how the score is calculated before they answer.
5. Afterwards, compute the average of each question and read any comments. Look for recommendations or explanations
   that people found confusing.

## Questions (answer 1 to 5)

1. **Is this recommendation sensible for this passenger?**
   1 = not at all, 3 = somewhat, 5 = very sensible.
2. **Is the explanation helpful for understanding why this ride was recommended?**
   1 = not helpful, 3 = somewhat, 5 = very helpful.

Optional free-text question: *Is anything in the explanation unclear or surprising?*

## Things to keep in mind

- The match score is a recommendation score about shared interests, route and preferences. **It is not a safety or
  trust rating.** Say this to volunteers if they ask.
- Keep the answers anonymous. Don't record volunteers' names next to their ratings.
- With so few volunteers, treat the results as qualitative feedback, not as statistics.
