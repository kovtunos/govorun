# Govorun

Govorun reads Russian articles and drafts aloud on Linux. Paste text into your library, choose a voice, and click a sentence to start reading. Govorun remembers where you stopped and lets you correct pronunciation without changing the original text. Your library stays on your computer, and speech synthesis runs locally. You need an internet connection for the initial setup, but not for reading.

## Installation

You need Linux with glibc, `uv`, Node.js 22.12 or later, and npm. To start Govorun automatically when you log in, you also need a systemd user session. `uv` installs Python 3.12. From the repository root, run:

```bash
bash scripts/install.sh
```

The installer installs the dependencies pinned in the lockfiles, downloads the model, verifies its SHA-256 checksum, builds the frontend, and starts the `govorun.service` user service. Open <http://localhost:8234>. The server listens only on `127.0.0.1`. To update, get the latest source and rerun the installer from the same directory.

To run without systemd, prepare the application and start the server manually:

```bash
bash scripts/install.sh --no-service
.venv/bin/python -m uvicorn govorun.app:app --host 127.0.0.1 --port 8234
```

## Reading and pronunciation

The reader follows your system theme by default. At the bottom of the library sidebar, choose the monitor (system), sun (light), or moon (dark). Your browser remembers the choice, and switching themes does not interrupt playback.

- Create an article and paste in your text. Edits are saved automatically. Click a sentence to start playback there, or press Escape to stop.
- To correct the stress in one occurrence of a word, right-click it in reading mode. To use the same correction across articles, add it to the shared dictionary.
- Open **Словари произношения** (Pronunciation dictionaries) to set how text is spoken. For example, `т. д.` can be read as `так далее`. A stress correction for a single occurrence takes priority over a shared replacement, which in turn takes priority over a shared stress rule.
- You can export shared stress rules and replacements as JSON and import them on another computer. Dictionary exports do not include articles or reading positions.

### Cleaning up an article

In the editor, click **Очистить текст** (Clean text) to remove footnotes, source listings and website markup. Cleanup runs locally and only when requested. It keeps link labels in running text, leaves ambiguous numbers alone, and does not correct spelling. Recognizable Roman centuries are pronounced in Russian without changing the numerals in the editor.

When a cleanup revision exists, open the arrow next to **Очистить текст**. Choose **Посмотреть, что удалено** to see each removal in context, or **Вернуть текст до очистки** to restore the previous text. Govorun keeps one pre-cleanup revision per article, including after a restart. Cleaning an already clean article does not replace it. If restoring would discard later text edits, Govorun asks first.

## Data and backups

By default, the SQLite database and speech model are stored in `$XDG_DATA_HOME/govorun`, or in `~/.local/share/govorun` if `XDG_DATA_HOME` is unset. Set `GOVORUN_DATA_DIR` to change the data directory, or `GOVORUN_MODEL` to specify a different model file. For a systemd installation, set the service environment variables with `systemctl --user edit govorun.service`.

To back up your library, stop the application, copy the entire data directory, then restart the application. If you use the service, run `systemctl --user stop govorun.service` before copying and `systemctl --user start govorun.service` afterwards. Do not copy just the database file while Govorun is running: recent changes may still be in SQLite’s write-ahead log (WAL).

## Development

FastAPI serves the local API and the built Vue frontend. During development, Vite proxies `/api` requests to the local backend. See the [architecture overview](docs/architecture.md) for details.

After setting up the application, install the development dependencies, run the tests, and build the frontend:

```bash
uv sync --frozen --extra dev
.venv/bin/python -m pytest
npm --prefix frontend run build
```

For frontend development with hot reload, start the backend manually and run `npm --prefix frontend run dev` in a second terminal.

## License

Govorun’s code, documentation, and [logo](logo.svg) are covered by the [MIT License](LICENSE). The Silero model weights have a separate license.

### Speech model

The installer downloads `v5_6_ru` separately from `models.silero.ai`. The weights are not included in this repository. The [Silero Models license](https://github.com/snakers4/silero-models/blob/master/LICENSE) is CC BY-NC-SA 4.0, which restricts commercial use. The MIT exception for the base CIS models does not apply to `v5_6_ru`. The model license does not apply to Govorun’s source code.
