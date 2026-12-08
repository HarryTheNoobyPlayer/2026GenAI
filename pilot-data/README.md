# Supervised pilot data

File exports directly under the collection run code, such as `A02/`. Each collection run has a `raw/` folder for original app exports and a `sessions.csv` round log that maps participant record numbers to the app’s session IDs. See [PILOT.md](../PILOT.md) for the fixed prompt, two-round protocol and round log format.

Keep setup checks and dry runs under `initial-testing/`. The existing [A01 collection run](A01/README.md) contains one participant who completed the earlier four-round protocol. Keep those sessions for descriptive reporting and exclude them from the two-round comparisons.

Give each fresh export a distinct filename and preserve its original contents. An app export can contain sessions from several collection runs. Filter to the session IDs in the corresponding round log and use each session ID once when joining exports.
