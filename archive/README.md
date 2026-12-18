# Archive

This folder holds work that is no longer part of the project. It is kept for the record but isn't used by the app, the study or the report.

## `simulation/`: constraint-ladder simulation (incomplete)

An offline simulation of how the number of constraints a traveller states changes the novelty of the deck each algorithm deals. It ran the real pipeline on real OpenStreetMap pools with the study model and Gemini embeddings, and scored decks with rule-based simulated testers. Its write-up is `simulation/results/Constraints_and_Novelty_Simulation_Report.pdf`, dated 4 Dec 2026.

**Why it is archived:**

- **It is not complete.** Repeated sampling was never fully run, so it covers only three of the four algorithms.
- **Its design is out of date.** It was written for an earlier between-subjects design with 20 testers writing their own requests. The final study is within-subjects, with 5 testers on one fixed scenario ([PILOT.md](../PILOT.md)), so the simulation's power analysis and constraint-count findings no longer apply.
- **Nobody maintains it.** Niek, the team member in charge of the simulation, has left the team, so no one remains to finish or update it.

The simulation isn't used as evidence in the report. Its simulated testers only translate deck properties into ratings under stated assumptions; they are not evidence about real people.

**Running it:** the code was written to run from `backend/` as `python -m simulation.<module>` and imports the app's pipeline. To run it again, move the folder back to `backend/simulation/` and follow [simulation/README.md](simulation/README.md).
