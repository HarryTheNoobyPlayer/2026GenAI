# Supervised pilot data

Organize exports by prompt batch and collection run. Each run has a `raw/` folder for the original app exports and a `sessions.csv` round log that maps participant record numbers to the app's session IDs. See [PILOT.md](../PILOT.md) for collection and analysis instructions.

| Folder | What belongs there |
| --- | --- |
| `initial-testing/` | Setup checks and dry runs. Exclude these from participant comparisons. |
| `museums-original/` | Any scored sessions using the short Amsterdam museums prompt. |
| `museums-4km/` | The museum-only participant batch with a 4 km limit and €100 daily budget. |
| `culture-4km/` | The broader follow-up covering museums, galleries and arts centres. |

Create the other folders as data arrives. When downloading a fresh export, keep its original contents and use a distinct filename if there is already an export. An app export can contain sessions from several batches. Use each session ID once when joining exports to the round log. Compare algorithms within each prompt batch.
