# Recording the README's film and pictures

Temporary (#577): this folder and its workflow stand in the history only.

1. Restore both on a branch, and name that branch in the workflow's `push` trigger:
   `git checkout <this commit> -- .github/workflows/tmp-windows-check.yml scripts/tmp_windows`
2. Push. Every job uploads what it recorded as an artifact, which GitHub deletes after two days: the folder `film` or
   `styles` with pictures of the screen, `times.json` (when each was there) and `events.json` (when the hotkey was
   pressed).
3. Pick a take whose words were right all the way, and make the files, on Linux with Pillow and the apt package `webp`:
   `python scripts/tmp_windows/pictures.py docs/images <film> -1.9 14.2 11.0 <styles> <number of a picture>`.
   The three times are in seconds after the hotkey was pressed first: where the film begins and ends, and its still.
4. For other words see `voice.py`. The app listens every 2.5 s and shows what it understood so far, on the runner at
   about 3.0, 5.9 and 8.8 s, so no sentence may be cut off there.
5. Remove both again before the pull request.
