# First participant

The first participant's [raw export](raw/A01-P001_cards.csv) contains four completed rounds and 36 rated cards. All four saved profiles specify Amsterdam, three days, small museums, 4 km and €100 per day. The [round log](sessions.csv) assigns the record number `A01-P001`.

The observed order was LLM, verbalised sampling, repeated sampling, then embedding distance. This is order 1 in [PILOT.md](../../PILOT.md), so the participant counts as tester 1 in the four-round study. Their repeated-sampling round followed earlier attempts that hit Groq rate limits; check that the saved session used the study settings (10 runs, concurrency 1). Across the 36 cards, 24 distinct places appeared and 10 appeared in more than one deck. The round log also records the reported fatigue and repeated places.

This run took place on 5 Dec 2026, before commit `e39ba07` (7 Dec) moved the Google Places check ahead of dealing and added LLM activity matching. Its decks were dealt from a 40-place pool; every later tester's pool held 32 places. Report this difference alongside the results.
