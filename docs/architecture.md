# Govorun architecture

The Vue frontend sends requests to FastAPI through `/api`. In a normal installation, FastAPI serves the built frontend from `frontend/dist`. A separate Vite server is only needed during development. Govorun is designed for one person using their own computer: the server binds to the loopback interface, and middleware checks the `Host` and `Origin` headers. The API is not intended to be exposed as a multi-user network service.

`govorun/storage.py` stores articles, reading positions, settings, and pronunciation dictionaries in SQLite. Write-ahead logging (WAL) allows reads to continue during writes. When saving an edit, the client sends the article revision so that a stale edit cannot overwrite a newer one. The database is stored outside the source tree, so updating the application does not require moving the library.

Manual cleanup stores the pre-cleanup text and a digest of the result in one SQLite row per article, in the same transaction as the edit. The digest distinguishes later text edits from reading progress or title changes. The UI requests a diff only when the reader opens the changes view.
`govorun/segmentation.py` splits text into sentences and matches words to pronunciation corrections. `govorun/tts.py` prepares a separate string for synthesis, leaving the original article unchanged. The installer verifies the model checksum. At runtime, the server loads the model from disk on the first synthesis request that needs it. It returns audio to the browser as WAV and skips empty segments without generating audio.
