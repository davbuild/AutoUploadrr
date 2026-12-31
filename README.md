# AutoUploadrr

[Español](README.es.md) · **English**

[![Release](https://img.shields.io/badge/dynamic/toml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fdavbuild%2FAutoUploadrr%2Fmain%2Fbackend%2Fpyproject.toml&query=%24.project.version&prefix=v&label=release&color=007ec6&style=for-the-badge)](https://github.com/davbuild/AutoUploadrr/releases)
[![Docker](https://img.shields.io/badge/Docker-multi--arch-orange?style=for-the-badge)](https://github.com/davbuild/AutoUploadrr/pkgs/container/autouploadrr)
[![Downloads](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fgithub.com%2Fipitio%2Fbackage%2Fraw%2Findex%2Fdavbuild%2FAutoUploadrr%2Fautouploadrr.json&query=%24.downloads&label=downloads&color=97971a&style=for-the-badge)](https://github.com/davbuild/AutoUploadrr/pkgs/container/autouploadrr)
[![Ko-fi](https://img.shields.io/badge/Ko--fi-Buy%20me%20a%20coffee-FF5E5B?style=for-the-badge&logo=ko-fi&logoColor=white)](https://ko-fi.com/davbuild/?amount=1)

A web panel that prepares releases and publishes them to UNIT3D trackers from files you already have:
TMDb metadata, screenshots, MediaInfo, `.torrent`, upload and seeding in qBittorrent. All in one container.

## Getting started

You need Docker with Compose. The container has everything (API, panel, `ffmpeg`, MediaInfo); qBittorrent, Radarr and Sonarr are optional and you provide them.
There are two compose files: `docker-compose.yml` **builds the image** from this code (described below), and
[`docker-compose.example.yml`](docker-compose.example.yml) uses an **already published image**, with no `build` and no `.env` (see [the NAS example](#on-a-nas-next-to-radarr-sonarr-and-qbittorrent-synology-example)).

```bash
cp .env.example .env      # set the first administrator's email and password, and MEDIA_DIR
docker compose up -d
```

Open `http://localhost:8000` (or the `AUR_PORT` from `.env`) and sign in with the user from `.env`; **change the password** under *Account*. That user is only created while there
are no users. `.env` already points `AUR_IMAGE` at the published image, so this downloads it. To build it from this code instead:
`docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build`.

### What to adjust the first time

`docker-compose.yml` is ready to use: one service, an `aur-data` volume for the data and your media folder mounted at `/media`. What you usually need to change is in `.env`:

| Variable | What to set |
|---|---|
| `AUR_BOOTSTRAP_ADMIN_EMAIL` / `_PASSWORD` | The first administrator |
| `MEDIA_DIR` / `AUR_MEDIA_PATH` | The folder on your machine with the videos (default `./media`) and the path it is mounted at (`/media`). **It must be the same path qBittorrent sees**, so that it can seed; on a NAS, [see the example](#on-a-nas-next-to-radarr-sonarr-and-qbittorrent-synology-example) |
| `AUR_UPLOAD_PATH` | Files uploaded from the browser are saved in its `uploads` subfolder (default `AUR_MEDIA_PATH`) |
| `AUR_DATA` / `AUR_UID` / `AUR_GID` | The app's data: the `aur-data` volume or a folder of yours (`./config/autouploadrr`), and the user and group that run the app (default 10001) |
| `AUR_PORT` / `AUR_BIND` | Panel port, and `127.0.0.1` if you only open it from that machine or behind a proxy |

Then connect everything else in the panel under *Settings*. Recommended order:

1. **TMDb** (API key): metadata, posters and searches.
2. **Image hosts** (imgbox and Pixhost, which need no key, are already there) for the screenshots (the first one that works is used; see [Known limits](#known-limits)).
3. **qBittorrent**: address, user and password. It must see the files at the same path as the app.
4. **Trackers** (UNIT3D): a new installation already has the trackers of [`preset`](backend/app/preset) with their address, templates and the AutoUploadrr signature (change or remove it under *Settings → General*, global signatures); type your API key and announce URL in each (with **Edit**), or add others. Each needs an address and API key; the **Test** button checks the key without uploading anything. Tick the default ones.
5. Optional: **Radarr/Sonarr** (see [below](#notify-radarr-and-sonarr)) and **Telegram**.

You can also upload or paste your Uploadrr `config.py` (it is read as data, never executed) and almost everything is filled in.

### On a NAS next to Radarr, Sonarr and qBittorrent (Synology example)

Usually each application mounts the NAS folders **at the same path inside and outside the container** (`/volume1/media:/volume1/media`) and keeps its configuration
in `./config/<app>`. AutoUploadrr fits the same way: qBittorrent seeds the files the app prepares and Radarr/Sonarr import them without path translation. In `.env`:

```bash
MEDIA_DIR=/volume1/media
AUR_MEDIA_PATH=/volume1/media       # the same path qBittorrent, Radarr and Sonarr see
AUR_UPLOAD_PATH=/volume1/media                  # optional; uploads go to its uploads subfolder
AUR_DATA=./config/autouploadrr                   # database and secret key, next to your other apps' configuration
AUR_UID=1000                                     # the user and group that can write to those folders (like PUID/PGID)
AUR_GID=1000
```

If you would rather not build anything, [`docker-compose.example.yml`](docker-compose.example.yml) is a ready-made compose file for a **published image** (no `build`, no `.env`),
written in this style: copy it as `docker-compose.yml` next to your other containers, or paste its service into your servarr stack's compose (and enable its `servarr` network).
Change the lines marked with `<-`: the user, the first administrator's email and password, and the paths.

Before starting, create the data folder and give it an owner: `mkdir -p config/autouploadrr && chown 1000:1000 config/autouploadrr` (with `sudo` if needed). In the panel, set qBittorrent
(`http://qbittorrent:8080`, or the NAS IP if it uses `network_mode: host`) and the Radarr and Sonarr library folders (`/volume1/media/Movies` and `/Series`) with
the same paths they already use. New files are created by the app's user with the default mask (`755`): if Radarr or qBittorrent run as another user with `UMASK=002`,
give them group permission (`chmod g+ws` or a Synology ACL on the media folder) so they can write there.

### HTTPS and reverse proxy

The panel speaks plain HTTP. If you open it outside your network, put your own HTTPS proxy in front (Caddy, Traefik, nginx…), publish the panel locally only (`AUR_BIND=127.0.0.1`)
and set the proxy's address in `AUR_TRUSTED_PROXIES` (see [Security](#security)). The panel does not include a proxy.

## Life of a job

In *New job* you can paste several paths, one per line (up to 50): one job is created per line with the same
options, and the ones that fail stay in the list so you can fix them.

`Queue → Preparation → Review → Upload → Completed`

In **Review** you see and correct, before anything reaches a tracker: the TMDb entry, the type and
resolution, the screenshots, the BBCode description (editable, with a rendered view) and exactly which
fields each tracker will receive, with warnings for anything that would make the upload fail. If the TMDb entry is wrong (or none
was found), search by title with posters and pick the right one, or paste its ID or URL. A release with no TMDb entry always
stops at review, even if you turned review off. A `dry-run` job prepares everything but uploads nothing.

**Description templates:** in *Settings → General* (for all) and on each tracker's page you can write a BBCode template with placeholders such as `{title}`, `{year}`, `{overview}`,
`{poster}`, `{trailer}`, `{screenshots}`, `{resolution}`, `{tmdb_url}` or `{imdb_url}` (the full list is shown in Settings). It is what gets generated when you do not write the description yourself:
the tracker's template wins, then the general one and, with neither, the default format; whatever you type by hand in review overrides them all. Only known placeholders are replaced
(a misspelled one is rejected on save) and empty ones leave no gaps. The tracker's signature is always added at the end.

The **BBCode editor** (in the templates and in each job's description) has buttons for bold, italic, underline, strikethrough, centre, link, image, YouTube video, quote, spoiler and list
(also `Ctrl+B`, `Ctrl+I` and `Ctrl+U`), one button per placeholder that inserts it at the cursor, and a preview that fills the placeholders with sample data. `{trailer}` becomes
`[center][youtube]ID[/youtube][/center]`, the YouTube video of TMDb's trailer (if the trailer is not on YouTube, it stays a link).

The description can be the same for every tracker or different for some (the checkbox to use a different description
only for…); each tracker's signature is always added at the end. Each tracker can have its own rules under *Settings → Edit*
(minimum screenshots, minimum description, maximum name length, IMDb required, **banned groups**, **scene-style** names and a **required name format** as a regular expression), and review warns about the ones a release breaks.
Each tracker's **name format** can use dots (`Paper.Birds.2010.1080p.WEB-DL.DDP2.0.H.264`, the default) or spaces (`Paper Birds 2010 1080p WEB-DL DDP2.0 H.264`):
it only changes what that tracker receives (the release name in the panel and the file name are untouched), dots that are part of a value (`2.0`, `5.1`, `H.264`) are kept, and the name rules are checked against the changed name.

**Name from a template:** in *Settings → General → Name template* (for all) or on each tracker's page you write the name in your own order (`{title} {year} {resolution} {audio}…`), with one template for Encode/WEB/HDTV, another for disc and Remux and another for games. **Fill in the recommended order** uses the one from the NOBS guide. A tracker's template overrides the general one, and it can be unticked so that tracker gets the default name. Screenshot and description rules are set per tracker, and review warns about whatever breaks them (audio with no language, screenshot links pointing at the viewer page, files with forbidden characters…).

The type the tracker receives (Full Disc, Remux, Encode, WEB-DL, WEBRip or HDTV) is deduced from the name (`REMUX`, `x264`, `COMPLETE`…),
from a disc folder (`BDMV`, `VIDEO_TS`) and, if still unclear, from MediaInfo (the `x264`/`x265` library or the bitrate). It is a
guess: in review you can change the **Type on the tracker** and the **Source** (the one in the name) separately.

Series are recognised as an episode (`S01E05`), several episodes in one file (`S01E01E02`, `S01E01-E03`), a season pack
(`S01`), several seasons (`S01-S03`) or a complete series. A folder named only after the series that holds episodes of a
single season is treated as a pack. The tracker receives a pack as episode 0; MediaInfo and screenshots come from the first episode
(not the largest file), and sample and extras folders are ignored. Review shows which kind of content was detected.

In *New job*, the **Already on the trackers?** section searches for the movie or series on TMDb (or takes an ID/URL) and asks the ticked trackers whether they already have a release, with
its quality, size, seeders and link, **before preparing anything**. For series you can give the season. A tracker that does not answer is marked as not checked
rather than assumed free. It is read-only and complements the duplicate check done when preparing and uploading.

**Incomplete packs:** when a folder of episodes is prepared, it is checked for missing ones. You are warned about gaps in the numbering (`3, 6–7`), about a pack that starts
late and, if TMDb knows the series, it is compared with the episodes **already aired** in that season (unaired ones do not count as missing; a pack that goes further than what
has aired is also reported). Seasons are judged separately and multi-episode files count. The warning appears in review and in the log, and a pack with warnings
**always stops at review** even if the job did not ask for it; on approval you are asked whether to upload it anyway.

**Game variants:** a name may carry (Beta), (Proto 1), (Alpha), (Pre-Release), (Sample), (Demo), (Auto Demo), (Kiosk), (Taikenban), (Debug), (Switch Online), (Virtual Console), (Alt) or (Rev 1). In *Settings → General* you choose which ones are not uploaded to trackers (all by default: none of these is uploaded without your confirmation): the game is still prepared and still goes to RomM, but the job is marked *Discarded* and **Upload anyway** uploads it. In a bulk upload (each movie or game separately) every file is judged by its own name.

**Movie or game packs:** a folder with several movies (or several games) can be uploaded in two ways, chosen when the job is created: as a **complete pack**, a single torrent with every title (also what the automatic option does), or **each movie or game separately**, one job and one torrent per title, as if you had put each on its own line. A pack has its own title and description, with no TMDb or IGDB entry: in review you type the title (the release name comes from it) and a text about what it is and contains; the generated description adds the list of titles, a tree of every file in the pack (folders and sizes, up to 400 lines) and the screenshots. Screenshots are spread across the titles (one from each while there are enough titles; for games, IGDB images of the recognised ones) and can be regenerated in review. **Radarr and RomM are respected per title**: with *move to the library*, each movie goes to its Radarr folder and each game to its platform folder in RomM, and the pack torrent is then built from links to them (on the same volume, without using extra space; on another, it is copied and you are told). A movie or game that cannot be placed stays where it is and review says so.

If an upload succeeds on some trackers and fails on others, the job ends as completed with the failures visible, and
**Retry the failed ones** repeats only those: the ones that worked are not uploaded again.

**Upload to another tracker later:** on a completed job, the **Upload to another tracker** block lists the configured trackers it is not on yet. Tick the ones you want and, with review before uploading (the default),
the job goes back to *awaiting review* so you can change the name or description for each new tracker before approving; without it, the upload starts as soon as you click. The same release is reused (nothing is
prepared again), trackers that already have it are not repeated and the job keeps everyone's result. The files must still be in their folder; the API is `POST /api/jobs/{id}/trackers`.

## Browser notifications

Under *Account → Browser notifications* you can turn on desktop notifications for when a job reaches review, completes or fails. They work **while the panel is open**
in some tab you are not looking at (checked every 15 s); with the panel closed nothing arrives, which is what Telegram notifications are for. Clicking a notification opens the
job. Browsers only allow them over HTTPS or on `localhost`, and the preference is per browser. The tab title always shows how many jobs are awaiting
review, e.g. "(2) AutoUploadrr".

## Telegram notifications

Under *Settings → Notifications (Telegram)*: create a bot with **@BotFather** (`/newbot`), send it `/start`, paste the token
and press **Detect chat** to fill in the chat ID. **Send a test message** checks everything without saving. You can choose
whether it notifies when a job awaits review, completes or fails, and add the panel's address to include a link.
**From the chat itself** (on by default; turned off in the same section): the review notification has buttons to approve (with confirmation),
cancel, change type, source and resolution or the TMDb match; a failed job can be retried with a button.
`/trabajos` shows what is running and waiting, `/pendientes` only what is waiting for you. The bot only obeys the configured chat, and only if it is a
number: use a private chat with the bot (in a group any member could approve uploads) and leave the panel address empty if you do not want messages to open the browser.
Description, screenshots and duplicates are still reviewed in the panel.

A Telegram failure never affects a job (it is noted in the job's log). The token is stored encrypted and never shown.

The panel lists jobs 20 at a time and has a search box (by release name, title, source or `#number`) that
combines with the status filter.

## Data and backups

| What | Where | Notes |
|---|---|---|
| Database, encrypted keys, `.torrent` | Docker volume `aur-data` (`/data`) | **Back up the whole of `/data`**, including `.secret_key`. Without that key the stored API keys cannot be decrypted. The database is SQLite: keep it on a **local disk** (never on an NFS or SMB network folder, where SQLite locking fails). |
| Your files | `MEDIA_DIR` (default `./media`), mounted at `AUR_MEDIA_PATH` (default `/media`) | Files uploaded from the browser go to `<AUR_MEDIA_PATH>/uploads` (or `<AUR_UPLOAD_PATH>/uploads`). |

### Watched folder

Under *Settings → Watched folder* you pick a folder inside the media (for example `media/inbox`, which in Docker is `/media/inbox`):
every video file or folder with videos that appears there becomes a job with the trackers you choose. It is checked every 30
seconds, waits until it has not changed for a minute, ignores hidden files, partial files and symbolic links, and does not repeat what it has seen
(**Forget what has been seen** picks it up again). **It always asks for review**: the watched folder never uploads anything by itself.

### Smaller screenshots

Screenshots are saved as PNG with maximum compression (the optimise option in *Settings → General*): the same frame, lossless, in a
smaller file, which uploads faster and fits better within host limits. The `optimize_images` option of your `config.py` is imported into this setting.

### HDR and custom screenshots

HDR videos (HDR10, Dolby Vision, HLG) look washed out if saved as they are, so screenshots are **converted to SDR** with tone mapping
(Hable curve, BT.709); you can turn this off in *Settings → General*. If your `ffmpeg` cannot do it, the frame is taken unconverted and the log
says so. In review, **At these moments** captures exact frames (`90`, `1:30`, `1:02:03`; 1 to 12, comma separated) instead
of spreading them across the video. Dolby Vision profile 5 (no HDR10 base layer) does not convert well with this method.

### Disk space

Under *Settings → Queue and space* you can set a **minimum free space** (GB): browser uploads that would leave the disk with
less than that are refused, and the panel warns when it is below. 0 turns it off.

### History cleanup

Under *Settings → Maintenance* you can automatically delete (hourly) **finished** jobs older than N days,
together with their log and their temporary screenshots and `.torrent`. It is off by default (0). It never touches active jobs or jobs
awaiting review, and does not delete videos: qBittorrent may be seeding them.

### Testing a tracker

Under *Settings → Trackers*, the **Test** button makes read-only queries to the tracker: it checks that it answers, that the API key is valid
and whether the category, type and resolution ids mean what we expect (comparing them with the names the tracker itself gives to
torrents it already has). An id with no sample torrent stays unconfirmed; one that does not match is flagged so you can fix it under
*Edit → Ids*. Nothing is uploaded.

### Database backups

Under *Settings → Backups* you can enable a daily copy of the database (jobs, users, settings) in `/data/backups`,
choose how many are kept (7 by default), create one now, and download or delete the existing ones. They use SQLite's online backup,
so they are valid even while jobs are running. **The backup does not include `.secret_key`** (one file holding both the data and its key would make the encryption
pointless): keep it separately, because without it the stored API keys cannot be decrypted. **Restoring:** the **Restore** button next to each copy. It first checks it (not damaged, from this application, has users and its settings can be
decrypted with the current secret key), stages it, and the swap happens **when the server restarts** (never with the database open): the panel offers to restart now
(warning if jobs are running; it stops the server and Docker starts it again thanks to `restart: unless-stopped`) or you can restart the container yourself. The replaced database
is kept as `pre-restore-*` in the same list (those are not deleted automatically), so you can undo by restoring it. If something fails at start-up, the current database
is left alone and the panel tells you. The daily copy lives on the same volume as the data: download one now and then to keep it elsewhere.

### Encrypted backups and secret key rotation

**Encrypted backups:** under *Settings → Maintenance and diagnostics → Backups* you can tick **Encrypt the backups with a password**. New copies are saved as `.db.enc`
(key derived with scrypt, contents sealed with AES; a wrong password or a damaged copy is detected) and the unencrypted version is never left next to it. The password
is **deliberately different from the application's secret key**: it is the one you type and keep elsewhere, and without it the copy cannot be opened or recovered. To restore an encrypted one
the stored password is used, or you are asked for another.

**Rotating the secret key:** **Change the secret key…** generates a new key and re-encrypts in one go (a single transaction: all or nothing) the tracker, TMDb, qBittorrent and
Telegram keys and the two-factor secrets. All sessions except yours are closed. It asks for your password. If the change was cut halfway (process killed between re-encrypting and swapping
the file), the next start finishes or undoes it by itself. **Backups made before rotating can only be restored with the old key**, which is not kept (that is the point of rotating);
a key defined in `AUR_SECRET_KEY` cannot be changed from the panel.

### Automatic retries

If a tracker stops answering for a moment (no connection, 429/503, timeout, 5xx), the duplicate check and the upload are retried
up to 2 times (adjustable under **Retries with the trackers** in Settings), waiting 15 s, 30 s… An upload is **never repeated blindly**:
it is only retried immediately if the tracker certainly did not process it (no connection, 429, 503); after a timeout or a 500/502/504 it first
checks whether the release is already on the tracker (and then counts it as uploaded) and, if that cannot be checked, it is left as failed.
A normal rejection (422, wrong key…) is not retried. Each wait is recorded in the job's log.

### API with a token (autobrr, scripts, Prometheus)

Under *Account → API tokens* you create a token (shown once; the database only keeps its hash) and use it instead of signing in:

```bash
curl -X POST http://panel:8000/api/jobs -H "Authorization: Bearer aur_…" -H "Content-Type: application/json"   -d '{"source":"/media/My.Movie.2020.1080p.WEB-DL.mkv","trackers":["TRACKER"],"review":true}'
```

A token acts as its owner but **can only create and query jobs** (`POST/GET /api/jobs` and `GET /api/jobs/{id}`; plus `GET /api/metrics` if the owner is an administrator): it cannot
approve uploads, read settings or create more tokens. It is revoked from the same screen and disappears if the user is deleted; changing the password
does **not** revoke it. It accepts `Authorization: Bearer`, `X-Api-Key` or, for programs that can only send a user and password, *Basic* with the token as the password.

There is no incoming webhook: Sonarr and Radarr do not create jobs in AutoUploadrr. It is AutoUploadrr that notifies them (see [Notify Radarr and Sonarr](#notify-radarr-and-sonarr)).

### API documentation (Swagger)

*Account → API tokens →* API documentation (Swagger) opens `/api/docs`: every route grouped, with its parameters and responses, and **Try it out** to test them with your session
(the page adds the `X-AUR-CSRF` header that changing requests require). `/api/openapi.json` is the OpenAPI schema, in case you want to generate a client. Both
require a signed-in session (a visitor is sent to the login screen; an API token will not do), because they list every route. Swagger UI ships inside the panel
(the build copies it to `docs-assets`), so it works offline and under the panel's security policy; if you run the backend without building the panel, the page lacks its files.
To call the API from outside, the **Authorize** button accepts an `aur_…` token (remember it only creates and queries jobs).

### Import from qBittorrent

Under *Settings → Import from qBittorrent* you choose a qBittorrent **category**: it is checked every minute and, for each torrent that finishes there, a
job pointing at its files is created, which **always waits for your review**. It suits the "download with qBittorrent, set the category, review and upload" flow.
The same torrent is not imported twice (**Forget what was imported** offers it again), torrents seeded by this app (tagged with the tracker's
name) are ignored, and the category cannot be the one this app seeds its uploads in. The path qBittorrent reports must exist inside the
media folders; if it sees it differently, use the **Path mapping** under *Settings → Automation*. Nothing needs changing in qBittorrent, only the credentials you already set.

### Statistics

On the Dashboard, the collapsible **Statistics** section (7, 30 or 90 days) charts completed and failed jobs per day, how many tracker uploads were
accepted or rejected, the average time of a completed job, the result **per tracker** and the **most frequent errors** (grouped even when numbers,
addresses or file names differ). Dry runs do not count as uploads, days are UTC and each person only sees their own jobs (an administrator sees all).

### Keyboard shortcuts in review

With a job open in review: **Ctrl + Enter** (or Cmd + Enter) approves and uploads, like the button (with the same prompt if warnings remain); **J** and **K** move
to the next or previous job awaiting review (the top shows your position, such as 2 of 5, with arrows); **?** shows help and **Esc** closes it. The letters only
act when you are not typing in a field, and never with Ctrl/Cmd/Alt, so browser shortcuts are not overridden.

### Self-dismissing notices

Results you do not need to keep (settings saved, tracker saved, the result of a bulk action, a change under *Users*) appear as notices
in the corner that close by themselves (errors and long ones stay longer). The same message is not stacked. While the Dashboard, a job or Settings load, you see
grey placeholder bars instead of a loading text.

### Uploading files from the browser

In *New job* you can **drag videos** (or choose them) onto the dotted area: they are streamed to the server with a progress bar, saved in
the `uploads` subfolder (nothing is overwritten: if the name exists `-1`, `-2`… is added) and their path is added to the job list. Videos only (`.mkv`, `.mp4`, `.m2ts`…),
never more than the configured maximum (`AUR_MAX_UPLOAD_GB`, 50 by default, 0 = no limit) nor more than the disk allows while keeping the minimum of *Queue and space*. An interrupted transfer leaves
nothing behind, and `.part` files older than a day are removed at start-up. Uploaded files are yours: deleting the job does not delete them.

### Bulk actions

On the Dashboard, each row's checkbox (and the header one, which ticks the whole page) selects jobs and a bar appears to **retry, cancel, change priority
or delete** them all at once. Each job follows the rules of that action (only finished ones are deleted, only failed or cancelled ones retried, each person only
touches their own): those that cannot are counted with their reason and stay selected, and the rest go ahead. At most 100 at a time. Changing page or filter
clears the selection.

### Queue controls

- **Pause the queue** (button on the Dashboard, administrators only): no new jobs start; running ones finish and nothing is cancelled. It is
  remembered across restarts.
- **Priority** (High / Normal / Low) on each job's page: high-priority jobs start first; with equal priority, in order of arrival.
- **Uploads at once** (*Settings → Queue and space*): a separate limit, on top of `AUR_WORKERS`. 0 = no limit. A job waiting for its turn
  stays queued and notes it in its log. Applied without restarting.

### Diagnostics

Under *Settings → Maintenance and diagnostics*, **Run the diagnostics** checks TMDb, the image hosts, qBittorrent, Telegram, each tracker
(key, connection and ids), ffmpeg (and whether it can convert HDR), MediaInfo and the folders with their free space, all at once. Each line comes out as ok, warning,
failed or skipped, with what to fix. It is read-only: no test images are uploaded (hosts are only checked for reachability, not the key), no messages are sent and
nothing is added to qBittorrent, and its messages never repeat keys or the text of a network error. It uses what is saved.

### Notify Radarr and Sonarr

Under *Settings → Automation → Radarr and Sonarr* you set each one's address, API key and quality profile (**Test and load profiles** checks the connection). With
that, the add to Radarr/Sonarr button on a job's page (once prepared, with a TMDb entry) and, if you enable it, the automatic notification when the upload starts
(that is, once the title has been reviewed) do this: add the movie to Radarr or the series to Sonarr **pointing at your files' folder**, **unmonitored and without
searching**, and tell them to rescan that folder so they register what is already there. No file is moved or renamed (they may be seeding) and, if the
title was already in their library, it is left alone. For series, Sonarr uses the TVDB id, obtained from TMDb. Radarr and Sonarr must see those folders **at the same path** as AutoUploadrr;
otherwise the *path mapping* rules under *Settings → Automation* are applied in reverse. Dry runs do not notify by themselves. Tested with real Radarr and Sonarr in the test environment (not with your installations).

#### Letting Radarr and Sonarr rename the file

Each program has an option to let Radarr/Sonarr rename the files before uploading. With it, **before preparing the release**, AutoUploadrr:
1. looks up the title on TMDb from the file name (as it already did when preparing);
2. registers it in Radarr (movie) or Sonarr (series) **unmonitored and without searching**, pointing at the file's folder, and waits for them to recognise the file;
3. asks them to **rename it with their format** and waits for them to finish;
4. **prepares the release with the renamed file**: the new name feeds the metadata, MediaInfo and screenshots come from the file under its new name, and the `.torrent` is built with it.

If there is no TMDb match at that moment (or you correct it in review), the check is repeated just before uploading with the chosen entry; if you correct it, the wrong title
that had been registered is **removed from Radarr/Sonarr** (files are never deleted). If something fails (the program does not answer, does not recognise the file, takes too long, has
movie/episode renaming turned off, or already had that title in **another folder**, in which case it would rename those files and not these), **nothing is uploaded** and the job fails with the
reason; retry from the panel and, if the program had already renamed the file, the retry finds it. Dry runs are not renamed, because this changes real names. Keep in mind:
- **Radarr and Sonarr ship with movie/episode renaming turned off** (*Settings → Media Management*). You must turn it on; otherwise AutoUploadrr warns you instead of doing nothing.
- The name follows **their format** (*Settings → Media Management → Naming*). Radarr's series format, `{Movie Title} ({Release Year}) {Quality Full}`, **does not include the group**
  (`-GROUP`) or the codec; if you want them in the release name, add `{Release Group}` and similar to their format. Radarr decides the quality (`Bluray-1080p`…) by looking at the video.
- **Move to the library** (a separate option, with a library folder: `/media/movies`, `/media/tv`…): instead of renaming in place, the program **imports (moves) the file** into its library, with its folder and name; the release is prepared and seeded from there. Single files only (a folder or pack is renamed in place) and, if the library already has a file for that title/episode, it fails without overwriting. Tested with real Radarr and Sonarr.
- They rename **files, not the folder** containing them (it keeps its name). With a single file the `.torrent` is of that file and carries the right name.
- For a single series episode, it stays in the same folder; in a pack, Sonarr may sort episodes into season folders.
- With this option on, the automatic notification is no longer needed: the renaming does the registration.
- Tested with simulated servers **and with a real Radarr 6** (test environment: registration, renaming and recovery after an interruption). **Real Sonarr: not tested.**

### Searching movies and series and seeing where they are

*Search* (in the menu) searches TMDb and, with **Where to watch?**, shows the platforms that have the title in the chosen country (remembered; by default your
browser's): subscription, free, free with ads, rent and buy. It needs the TMDb key from Settings. Platform data comes from JustWatch,
through TMDb. TMDb gives **a link to its own where-to-watch page** (the main link of each title) but not each platform's own address:
for Netflix, Prime Video, Apple TV, YouTube, Google Play, Filmin and Max a link that **searches for the title** there is added, which may stop working if
the platform changes its addresses; the rest appear without their own link. Opening the page shows TMDb's **trending this week**, and each title has **Recommendations** (what TMDb relates to it, or similar titles if there are none), each with its own **Where to watch?**. The **Only the ones already on platforms** checkbox (on by default, remembered) removes from search, trending and recommendations the titles no platform has in that country, and each card shows which ones do; rent and buy also count. If TMDb fails when querying a title, it is kept in the list rather than dropped. To do this the server queries the platforms of each result (up to about 24 per list) and caches the answers for a few hours. Information only.

### Push notifications (with the panel closed)

*Account →* push notifications turns on browser notifications on that device, even with the panel closed: they reach the job's owner and the
administrators when a job reaches review, completes or fails. The server generates its own VAPID key the first time (stored encrypted, so
secret key rotation covers it), the notification travels encrypted through your browser's service (Google, Mozilla, Microsoft or Apple) and carries only the job's title.
It needs **HTTPS or localhost** (from another machine, serve it over HTTPS) and the server must be able to reach the Internet. Only those services' addresses are
accepted, and they must resolve to public IPs: the server never calls an address typed by hand. Each user can have up to 20 devices; those the service
reports as dead are forgotten. With the service worker and manifest, the browser also offers to install the panel as an app.

**Not tested with a real browser and push service**: encryption and signing are covered by tests (the notification is decrypted as a browser would), but the
embedded test browser allows neither notifications nor registering the service worker, so end-to-end activation remains to be seen in your browser.

### Language and accessibility

The **ES/EN** selector in the top bar changes the panel's language and is remembered in the browser; the first time it follows the browser's language. The whole panel is
translated, including review warnings and the server's fixed errors. What the server writes with free data (for example the text of an external service's error) and activity log entries that are not common messages stay in Spanish. To translate a new text, wrap it in `t("…")` and add its version to `frontend/src/locales/en.ts` (server messages with numbers or names go in `locales/patterns.ts`); a test
reports any missing one.

For keyboard and screen reader users there is a skip-to-content link, focus moves to the content on page change and the tab title
says which page you are on. axe-core was run on every screen in light and dark themes with no failures; it has not been tried with a screen reader.

### Metrics and server log

`GET /api/metrics` returns metrics in Prometheus text format: jobs by status, results per tracker (not counting
dry runs), queue (waiting, paused), active stages, free and total disk, open sessions and HTTP requests by method and status
class. Only an administrator can read it, and as an API token an administrator's one works:

```yaml
scrape_configs:
  - job_name: autouploadrr
    metrics_path: /api/metrics
    authorization: { credentials: "aur_…" }   # token created under Account → API tokens
    static_configs: [{ targets: ["autouploadrr:8000"] }]
```

*Settings → Maintenance → Server log* shows the last 2000 messages the server recorded (level filter, search,
auto refresh and download as text). They are kept in memory only and cleared on restart. Before being stored, keys in URLs
(`key=`, `api_key=`, `token=`…), `Bearer` values, `/announce/…` passkeys, the Telegram bot token, the session cookie and API
tokens are masked. API tokens **cannot** read the log, only the metrics.

### Leftovers from jobs

Under *Settings → Maintenance*, the leftovers search lists media folders (`job-N-…`) and temporary folders that no longer belong
to any job, with their size. You choose what to delete (temporary ones are ticked; media ones are not) and you are asked to
confirm. Only folders with a job name inside the media and temporary folders are touched: never your own folders or symbolic
links. A file may be seeding in qBittorrent even if its job no longer exists: check the list first.

## Two-factor authentication and audit

**Two-factor (TOTP):** under *Account* each user can require, besides the password, a 6-digit code from an authenticator
app (Aegis, Google Authenticator, 1Password, Authy…). The account is added by **scanning a QR code** (or typing the key by hand; the QR is drawn on the server itself, with no external services) and confirmed with a
code; then **8 single-use recovery codes** appear, shown only once. A wrong code counts like a wrong
password (5 failures = 15 minutes wait), a code is not accepted twice and turning it off asks for password and code. The key is stored encrypted.
If someone loses both phone and codes, an administrator can remove their two-factor under *Users*. API tokens are a separate credential and do not use it.

**Audit log** (administrators only): records sign-ins (successful, failed and lockouts), password changes, users added and removed, settings changes
(which fields, never their values) and tracker changes, tokens, job creation, approval, cancellation, retry and deletion, and which trackers received each upload.
Each entry has user, IP address (the real one if you set `AUR_TRUSTED_PROXIES`) and detail, survives the user's deletion and is kept for 365 days.

## Security

- Serve the panel behind HTTPS if you open it outside your network. Do not expose it in the clear.
- **Rate limits:** one address cannot exceed 1200 API requests per minute (`AUR_RATE_LIMIT_PER_MINUTE`, 0 = no limit; the health check and the
  live log do not count), and the most sensitive or costly routes have their own, counted per person: changing password and turning off two-factor (10 per hour, so a stolen session cannot guess
  passwords or codes), rotating the key (5 per hour), diagnostics (6 per minute), file uploads, backups, TMDb searches, etc. Past the limit the answer is 429 with the wait
  time (`Retry-After`). Behind a trusted proxy each visitor's real address is counted. The login lockout (5 failures = 15 minutes) is separate.
- Passwords use bcrypt, and tracker, host and qBittorrent keys are stored encrypted and never returned by the API.
- After 5 failed attempts for one email (or 20 from one address) login waits 15 minutes. Behind a reverse proxy
  all requests seem to come from one address: set the proxy's in `AUR_TRUSTED_PROXIES` (for example
  `["172.18.0.0/16"]`) and the limit will count each visitor's real address (`X-Forwarded-For` header, only
  trusted if the request comes from a proxy on that list). Without it, the limit is shared by all visitors.
- The panel session uses an **`HttpOnly` cookie** (`SameSite=Strict`, and `Secure` over HTTPS, also behind a trusted proxy that says so): no script,
  not even one injected into the page, can read it, unlike the earlier `localStorage` token (after upgrading you must sign in once again). As the browser sends it automatically,
  every changing request authenticated by cookie must also carry the `X-AUR-CSRF` header and, if it has `Origin`, be same-site (CSRF protection). Scripts using
  `Authorization: Bearer` or an API token do not use the cookie and are unaffected. The `token` returned by login is still there for them.
- Every response carries security headers: **Content-Security-Policy** (own resources only; https images; no inline scripts), `X-Frame-Options: DENY`, `nosniff`,
  `Referrer-Policy`, `Permissions-Policy` and, over HTTPS, `Strict-Transport-Security`.
- Each sign-in is a **session** you can see and close: *Account → Open sessions* lists device, IP address, when it signed in and last activity, marks the current one and lets you
  close one or all the others; an administrator can close all of another user's under *Users*. Closing a session takes effect immediately (the token only works while
  its session exists), and expired ones are cleaned up. After upgrading from an earlier version you must sign in once again.
- Changing a password closes all other sessions of that account; resetting it (administrator) or deleting the user does too.
- Local paths are only accepted inside `AUR_MEDIA_ROOTS`.

## Configuration (`.env`)

| Variable | Purpose |
|---|---|
| `AUR_BOOTSTRAP_ADMIN_EMAIL` / `_PASSWORD` | First administrator; only used if there are no users yet |
| `AUR_SECRET_KEY` | Fixed key for tokens and encryption (otherwise generated in `/data`). Changing it invalidates what is stored |
| `AUR_TRUSTED_PROXIES` | Addresses or ranges of your reverse proxies, as a JSON list, so the login attempt limit uses the visitor's real IP |
| `AUR_PORT` / `AUR_BIND` | Panel port (default 8000) and address it is published on (default `0.0.0.0`; `127.0.0.1` to keep it on this machine) |
| `AUR_IMAGE` | Image to run (default `ghcr.io/davbuild/autouploadrr:latest`; pin a version) |
| `AUR_MAX_UPLOAD_GB` | Maximum size of a video uploaded from the browser (default 50; 0 = no limit) |
| `AUR_RATE_LIMIT_PER_MINUTE` | API requests per minute from one address (default 1200; 0 = no limit) |
| `AUR_WORKERS` | Simultaneous jobs |
| `AUR_SEED_DEFAULTS` | `false` so a new installation starts empty, without the preset trackers, templates and hosts (default `true`) |
| `MEDIA_DIR` | Host folder mounted at `/media` |

Every preset id and setting (trackers, UNIT3D and game ids, templates, language codes, signature and general settings) lives in the [`backend/app/preset`](backend/app/preset) folder: [`general.toml`](backend/app/preset/general.toml) and one subfolder with its `presets.toml` per tracker (adding one only takes creating its folder). It applies to new installations and to trackers added afterwards; what is already saved in the panel does not change.

## Updating

```bash
git pull
docker compose pull && docker compose up -d      # building from this code instead: see docker-compose.build.yml
```

This **restarts the container**: do it when no jobs are running. Unfinished
jobs resume by themselves. The data lives in the `aur-data` volume
and in `MEDIA_DIR`, so it survives. To remove everything: `docker compose down` (keeps the data) or `docker compose down -v` (**also deletes the database and the secret key**).

## Versions

Each build knows its version: the panel footer shows the version and commit, and `GET /api/version` (signed in) returns it. The changes in each version are in
[`CHANGELOG.md`](CHANGELOG.md).

## Known limits

- **UNIT3D** trackers only and **qBittorrent** only. Category, type and resolution ids are UNIT3D's defaults;
  if a site numbers them differently, fix them on the tracker's page (*Settings → Edit → Ids*).
- To seed, qBittorrent must see the files at the **same path** as the app (`/media/…`).
- A UNIT3D tracker **rewrites the `.torrent`** it receives (marks it private and sets its `source`), which changes its hash: only its copy is recognised by its announce. So, after a
  successful upload AutoUploadrr fetches the tracker's copy (its download link, only if it is on the same address as the tracker) and seeds and offers **that one**; if it cannot, it warns in the log and
  uses the generated one, which may not be recognised (in that case get the `.torrent` from the tracker's website and check in qBittorrent).
- The **imgbox** image host has no official API: uploads follow the same steps as its website (home page → token → submit), with no key. If imgbox changes those steps the upload fails with a clear message and the next host on the list is used. **It has not been tested against the real service** (when I tried it answered "queue full"); only against a simulated server.
- Each job's log and the panel's and API's errors are written in Spanish (including form validation and the browser's connection
  errors). Messages returned by external services (a tracker, TMDb, Telegram, qBittorrent) are
  shown as they are.

## Test environment

To try AutoUploadrr with Radarr, Sonarr, qBittorrent and a fake tracker without touching your installation or any real tracker, there is a separate Docker Compose file:

```bash
docker compose -f docker-compose.test.yml up -d --build      # the `setup` service connects everything
docker compose -f docker-compose.test.yml logs setup         # what it connected and what is missing
```

Panel at `http://localhost:8010`. Everything is explained in [`test-env/README.md`](test-env/README.md) (in Spanish): ports, logins, what to try and how to clean up.

## License

Copyright © 2026 [davbuild](https://github.com/davbuild), original author.

[GPL-3.0 or later](LICENSE). You may use, modify and redistribute it; versions you distribute must come with their source and under the same
license. Under the additional terms in [`NOTICE`](NOTICE) (section 7 of the GPL), every copy or modified version must keep the original
author's name, in the source and at the foot of the panel, and state that it has been modified.

## Development

```bash
cd backend  && uv sync --group dev && uv run ruff check . && uv run mypy app && uv run pytest -n auto   # API, pipeline and adapters
cd frontend && npm install && npm run typecheck && npm test && npm run build  # panel (Vite + React)
```

The end-to-end tests (`frontend/e2e`, Playwright) drive the panel in Chromium against a throwaway instance; how to run them is in `frontend/e2e/README.md`.
