# Visu.AI Atelier

Self-hosted web studio for AI image generation via [reAPI](https://reapi.ai). It keeps reference images and results per project on a NAS share, sends up to 16 references to the model in a fixed order and stores every result at the exact target size.

The concept (German) is in [docs/concept.md](docs/concept.md).

![Generate page](docs/screenshots/generate.webp)

## Contents

- [Pages](#pages): [Generate](#generate), [Library and Large view](#library-and-large-view), [Projects](#projects), [Inbox](#inbox), [Gallery and files](#gallery-and-files), [Jobs and costs](#jobs-and-costs), [Trash](#trash), [Settings](#settings), [Sign-in](#sign-in)
- [On the phone](#on-the-phone)
- [How it works](#how-it-works)
- [Folders](#folders)
- [Installation](#installation)
- [First test](#first-test)
- [Check the reAPI connection](#check-the-reapi-connection)
- [Models](#models)
- [Versioning](#versioning)
- [Development](#development)

## Pages

The top bar holds the project chip, the pages, the credit balance, the language chip (English, Deutsch, Türkçe), Settings and Sign out. The balance is cached for 60 seconds.

### Generate

The screenshot at the top shows this page.

- Model row: provider · model · channel, the settings of the model, and `i` for its limits. See [Models](#models).
- The prompt grows up to 12 lines. ✕ in the prompt is Clear prompt and references.
- The number on each reference is the order in which the model receives it. In the prompt, refer to them as image 1, image 2, …:

  > Put the red bag from image 2 into the scene from image 1. Keep the lighting of image 1.

- Drag a reference to reorder; on a touch screen, hold it first. A click on its number makes it image 1. ✕ removes it.
- Aspect ratios: 16:9, 9:16, 4:3, 3:4, 1:1, 21:9. Sizes: XGA (1024×768) to 4K UHD (3840×2160).
- The price comes from reAPI's free `estimate_cost`. "Price unknown" means reAPI could not price the job.
- Generate or Ctrl/⌘+Enter sends exactly one job, also on a double click.
- A reference that was moved or deleted shows "missing", and Generate stays blocked until it is removed.
- From 1100 px window width, the line between the card and the Library can be dragged. A double click restores the default width; ← and → move the line by 2 %, with Shift by 10 %.

Prompt, references, chip values and the Library folder are kept per project in this browser, the width of the card for all projects.

Each result leaves three files in the project:

- `Inbox/<job>_<n>.png`: PNG at the exact target size, e.g. 1920×1080.
- `_original/<job>_<n>.<ext>`: the file as reAPI delivered it, e.g. 1920×1088.
- `_meta/<job>_<n>.json`: model, prompt, settings, references, task ID and credits.

### Library and Large view

The Library has two tabs. References lists the images of the folders ticked under Library on Generate on the [Settings](#settings) page, in that order. With none ticked it lists every folder that the gallery shows, except `Inbox/`: `References/` first, then `Images/`, then the other folders by name. Recent shows the 60 newest of these folders and `Inbox/`. Images directly in the project folder are not listed. Filter and Folder narrow the list.

- Sort (References only): Newest first (default), Oldest first, Name A–Z, Name Z–A. Images from `References/` stand before those from `Images/`.
- Per page: 25, 50 (default) or 100, with pages below the tiles. Sort and Per page are kept; Per page also applies to the gallery.
- A chosen reference stays in the row when its tile is on another page.
- Tiles show the name without its extension; the extension stands next to the folder. After an upload the Library shows page 1.

- A click on an image adds it to the reference row; a second click removes it.
- Upload, the `+` tile (Choose files) and files dragged from the file manager onto the card or the Library go into `References/` and join the row.
- PNG, JPEG and WebP only, checked by content. If one file is not an image or the upload is larger than `UPLOAD_MAX_MB` in total, nothing is stored and a message names the reason.
- Existing files are never overwritten: a taken name gets `-2`, `-3`, ….

The Large view opens from every image tile: ⤢ (Show large) on a Library image, a click on a tile in the gallery, the inbox, the trash and on a job page. ← and → step through the images, Esc closes it.

![Large view](docs/screenshots/lightbox.webp)

The actions depend on the page:

- Gallery, Library, job page: Use as reference; Repeat with these settings and Open job for a generated image; Download and Delete at the top right. Delete moves the image into the project's trash and offers Undo. Inbox images under Recent cannot be deleted there.
- Rename (pencil next to the name): for images in the folders of the gallery, not in the Inbox or the Trash. The extension stays.
- Inbox: the same actions without Delete, plus the Keep form and Discard in the details. After Keep or Discard the next image opens.
- Trash: no Use as reference, no Repeat with these settings and no Delete.

### Projects

![Projects page](docs/screenshots/projects.webp)

- Every folder directly in `BASE_DIR` is a project. The numbers on a card are cached for 60 seconds.
- A click on a card opens the project's Generate page. The project chip in the top bar switches projects and stays on the same kind of page.
- New project asks for the Project name: up to 64 characters, valid on Windows and SMB, not starting with `_ . @ #`. With Create folder template (on by default), the project also gets the folders of the Folder template on the Settings page.
- Every project gets `Inbox/`, `References/`, `Images/`, `_original/` and `_meta/`. Selecting an existing folder adds the missing ones.
- Folders starting with `_ . @ #` are never projects; this also hides Synology's `@eaDir` and `#recycle`. Folders with names that are not valid on Windows are listed under "Folders that cannot be used".

### Inbox

![Inbox page](docs/screenshots/inbox.webp)

- Keep opens a form. ID is the asset ID from the screenplay (`F1`, `F1-K1`, `R2-A`; letters, digits, `-` and `_`). Folder defaults to `Images`; a click into the field lists all folders, and a new path is created. File name is suggested as `<ID>_v<n>.png` with the next free number. The last ID used is filled in.
- Save moves the image into the folder and renames its JSON in `_meta/` to match. A name that exists in the folder is refused; nothing is overwritten.
- Discard (trash icon, or tick several images and Discard) moves images into the project's trash and offers Undo. `_original/` and the JSON stay.

### Gallery and files

The gallery manages the image files of a project, also from outside the home network where the NAS share is not reachable.

![Gallery page](docs/screenshots/gallery.webp)

- The folder tree also links to Inbox and Trash.
- The gallery shows every image below the open folder, in one foldable section per folder. `Inbox` and hidden folders are left out.
- Filter by name; Sort: Newest first (default), Oldest first, Name A–Z, Name Z–A (`F2` before `F10`); View: Large or Small; Per page: 25, 50 or 100, counted across the sections. Sort, View and Per page are kept.
- Each tile has a checkbox, Rename, Download and Delete. With a mouse they appear on hover.
- Upload (button, or drop files anywhere on the page) puts images into the open folder, with the rules of the [Library upload](#library-and-large-view).
- New folder creates one folder in the open folder. Folder names follow the rules for project names.
- Ticked images (Select all works per section, on the shown page) open the selection bar: Move to, Use as reference, Delete.
- Move to: choose a project and a folder, then Move. A name that exists in the target folder in any letter case is skipped and listed. Dragging tiles onto a folder in the tree moves them too; a drop on the same folder or on Inbox is refused.
- Rename keeps the extension.
- Delete asks first. The images go into the project's trash, and the notice offers Undo.
- After Rename, Delete, Move and Undo the gallery shows the same filter and page, also when an action is refused.
- Tiles show the name and, at the end of the line, the extension.

A generated image takes its JSON from `_meta/` along. Moved into another project, the JSON is copied there (`moved_from`) and the old one notes the target (`moved_to`). Costs, job history and `_original/` stay with the project where the image was made. If the JSON or the database cannot follow, the move is undone.

The app does not delete or rename folders; use SMB for that.

### Jobs and costs

![Jobs page](docs/screenshots/jobs.webp)

- Jobs lists the latest 200 jobs of the project, running ones first, each with a status chip. While a job runs, the list reloads every 3 seconds.
- A job page shows the status (updated every 2 seconds), the prompt with Copy, the settings, the references and the results with Download. Repeat with these settings opens Generate filled from the job (`?from=<job id>`); references that are no longer in the project are left out with a note.
- If some images of a job fail, for example blocked by a content filter, the job keeps the others and says how many failed and why.
- Outcome unknown means the answer from reAPI was lost while sending. The app never sends a job again: check the task list at reAPI first.
- Check again, on a failed or unknown job with a reAPI task, asks reAPI once more and fetches finished images. It sends nothing.
- After a restart, jobs with a reAPI task are polled again. Jobs without one are marked failed or unknown and never sent again.

![Costs page](docs/screenshots/costs.webp)

Costs shows the credits reAPI charged for the project's jobs: Today (UTC), Last 30 days, All time, and a table per month, model and channel. 1 credit = $0.001. A line below gives the number of jobs with unknown cost and their estimated credits.

### Trash

![Trash page](docs/screenshots/trash.webp)

- Each project has its own trash.
- Restore puts an image back. A missing folder is created again, and a name taken meanwhile gets `-2`. A discarded inbox result returns to the inbox.
- Delete for good (trash icon on the tile, confirmed) removes the image at once.
- After `TRASH_DAYS` days (default 30), the housekeeping removes deleted images. It runs at start and every hour.
- On the NAS the trash is the hidden folder `_trash` in the project, one folder per day, with the folder path kept: `_trash/2026-12-18/Images/F1.png`. A generated image's JSON goes into `_trash/<day>/_meta/`, and the image disappears from its job page; restored, it counts as saved again.

### Settings

![Settings page](docs/screenshots/settings.webp)

- reAPI: New key empty keeps the current key. Test connection shows the credit balance. Remove key is refused while a job runs. Both addresses must use `https://` and must not point to a private or local address.
- Account: Sign out everywhere ends all sessions. Change password ends the sessions on other devices.
- Folder template: one path per line, for example `References/Characters` or `Assets/Props`, not in `Inbox/`. A leading `References/` or `Images/` stands for `FOLDER_REFERENCES` and `FOLDER_IMAGES`. New projects get these folders.
- Library on Generate: lists the folders of all projects. The ticked folders appear in the Library, in the order of the list, in every project; a project without one of them skips it. A folder moves by dragging or with ↑ and ↓. None ticked: all folders.
- Test public link: see [First test](#first-test).
- Server: the values from `.env`, read-only. Changes apply after a restart.
- Recent public access: the last 50 requests to `/webtemp`.

### Sign-in

![Sign-in page](docs/screenshots/sign-in.webp)

- Without a session only `/login`, `/setup`, `/healthz`, `/favicon.ico`, `/static/*` and `/webtemp/*` answer.
- A session lasts 30 days from its last use.
- After 10 failed attempts from one IP within 15 minutes, that IP is refused until the oldest of these failures is 15 minutes old. Wrong setup codes and wrong current passwords on the Settings page count too.
- Each failure writes one log line, for example for CrowdSec: `login failed ip=203.0.113.9 user="admin"`. The password form writes `password change failed ip=… user="…"`.

The first user and a forgotten password: see [Installation](#first-user-and-forgotten-password).

## On the phone

A tab bar at the bottom holds Projects, Generate, Inbox, Gallery and More (Jobs, Costs, Trash, Settings, language, Sign out).

<table>
  <tr>
    <td><img src="docs/screenshots/phone-generate.webp" alt="Generate page on a phone" width="260"></td>
    <td><img src="docs/screenshots/phone-gallery.webp" alt="Gallery page on a phone" width="260"></td>
    <td><img src="docs/screenshots/phone-lightbox.webp" alt="Large view on a phone" width="260"></td>
  </tr>
  <tr>
    <td>Generate: the Library follows below the job card.</td>
    <td>Gallery: the Folders chip replaces the tree; the tile tools are always visible.</td>
    <td>Large view: the details follow below the image.</td>
  </tr>
</table>

## How it works

reAPI accepts reference images only as public HTTPS URLs. For each job the Atelier copies the chosen references into `BASE_DIR/_webtemp/<token>/` and hands reAPI links like `https://atelier.example.com/webtemp/<token>/ref-01.png`.

- The token has 256 bits of randomness and is new for every job.
- The files are named `ref-01.png`, `ref-02.jpg`, …, so no project or file names leave the NAS.
- A reference that a model does not take in its format or size is handed over as a PNG that fits.
- `/webtemp` serves only these PNG, JPEG and WebP files, by GET or HEAD. There is no directory listing; other paths answer 404.
- The copies are deleted when the job has finished (`WEBTEMP_DELETE_ON_COMPLETE=true`). The links stop working after `WEBTEMP_TTL_MINUTES` (default 60) in any case. A background task deletes expired folders every minute and at start.
- Every request to `/webtemp` is logged: time, IP, the first 8 characters of the token, file, status and client.

Everything else needs the app's own login ([Sign-in](#sign-in)). Authelia in front of the app is still recommended.

## Folders

```
<BASE_DIR>/                  NAS share
  .visuai-atelier            marker file (BASE_DIR_MARKER)
  _webtemp/                  temporary public copies for reAPI
  <Project>/
    Inbox/                   new results, not yet named
    References/              reference images and sheets
    Images/                  named, saved results
    _original/               results as reAPI delivered them
    _meta/                   one JSON file per generated image
    _trash/                  deleted images, one folder per day
<DATA_DIR>/                  local disk
  atelier.db                 SQLite: users, sessions, jobs, settings, trash, access log
  thumbs/                    thumbnail cache
```

The folder names inside a project are set in `.env` (`FOLDER_*`). `atelier.db` holds the reAPI key in plain text: protect backups of `DATA_DIR` like a password.

## Installation

### Getting the code

On the server (Debian or Ubuntu). `main` holds the current version.

1. Install git if it is missing:

   ```bash
   sudo apt-get install -y git
   ```

2. Clone the repository, for example into `/opt/visuai-atelier`:

   ```bash
   git clone https://github.com/fardem/visuai-atelier.git /opt/visuai-atelier
   ```

   ```bash
   cd /opt/visuai-atelier
   ```

All following commands run in this folder. Relative paths in `.env` count from here, too.

### Running with Docker

1. Copy the example configuration and the example compose file:

   ```bash
   cp .env.example .env
   ```

   ```bash
   cp docker-compose.example.yml docker-compose.yml
   ```

   Git ignores both copies, so `git pull` never changes them. Fill in `.env`:

   | Variable | Default | Meaning |
   |---|---|---|
   | `HOST_BASE_DIR` | required, e.g. `../projects` | Folder of the NAS share with the projects |
   | `HOST_DATA_DIR` | required, e.g. `./data` | Folder on the local disk for database and thumbnails. Not on the NAS: SQLite locking over SMB/NFS is unreliable |
   | `PUID`, `PGID` | `1000` | User and group that own new files on the share. `stat -c 'PUID=%u PGID=%g' <folder>` shows them for a folder SMB users already work in |
   | `PUBLIC_BASE_URL` | required | Public HTTPS address of the app, as reAPI and the browser reach it |
   | `FORWARDED_ALLOW_IPS` | `10.0.0.0/8,172.16.0.0/12,192.168.0.0/16` | Proxies that may set `X-Forwarded-For` (see [Reverse proxy](#reverse-proxy-npmplus-and-authelia)) |
   | `UMASK` | empty: `022` | Permission mask for new files and folders. `002` lets the group write too (files 664, folders 775), as Samba does |
   | `UPLOAD_MAX_MB` | `200` | Largest upload per request, all files together |
   | `WEBTEMP_TTL_MINUTES` | `60` | Minutes until a public reference link expires (1 to 1440) |
   | `TRASH_DAYS` | `30` | Days until deleted images are removed for good |
   | `ACCESS_LOG_DAYS`, `THUMB_CACHE_DAYS` | `30` | Days to keep the access log and unused thumbnails |
   | `THUMBNAIL_WORKERS` | `2` | Thumbnails rendered at the same time |
   | `BASE_DIR_MARKER` | `.visuai-atelier` | Marker file on the share (step 3). Empty: no check |
   | `DEFAULT_LANGUAGE` | `en` | `en`, `de` or `tr`; the language chosen in the app wins |

   `HOST_BASE_DIR` and `HOST_DATA_DIR` may be relative or absolute. A relative path counts from the folder with `docker-compose.yml` and starts with `./` or `../`; a bare name such as `data` becomes a Docker volume instead of a folder.

   `BASE_DIR` and `DATA_DIR` stay at `/atelier/base` and `/atelier/data`: the mount points inside the container. `.env.example` describes the other settings (folder names, hand-over). The port (`3060`) and the NPMplus network are set in `docker-compose.yml`.

2. Define a helper that reads a value from `.env` (only for the next two steps):

   ```bash
   env_value() { sed -n "s/^$1=[[:space:]]*//p" .env | tail -n 1; }
   ```

   Create the data folder and give it to the app user (as root, leave out `sudo`):

   ```bash
   mkdir -p "$(env_value HOST_DATA_DIR)"
   ```

   ```bash
   sudo chown "$(env_value PUID):$(env_value PGID)" "$(env_value HOST_DATA_DIR)"
   ```

3. Mark the NAS share once, so the app can tell it from an empty mount point:

   ```bash
   touch "$(env_value HOST_BASE_DIR)/.visuai-atelier"
   ```

   Without this file the app does not start. If the share is not mounted, for example right after a reboot, the container restarts until it is, instead of writing projects to the local disk. `docker compose logs atelier` names the reason.

4. Build and start:

   ```bash
   docker compose up -d --build
   ```

5. Check:

   ```bash
   curl -fsS http://127.0.0.1:3060/healthz
   ```

   The answer is `{"status":"ok","version":"0.12.3"}` with the running version.

### First user and forgotten password

1. At the first start there is no user, and the log shows a setup code:

   ```bash
   docker compose logs atelier
   ```

   ```text
   No user yet. Open /setup and enter the code XXXX-XXXX
   ```

2. Open `/setup` and enter the setup code, a username and a password of at least 10 characters. The code is new at every start until the first user exists.
3. A forgotten password is set anew on the command line; this also ends all sessions of the user:

   ```bash
   docker compose exec -it atelier python -m visuai_atelier.users reset-password <name>
   ```

### reAPI key

Open Settings → reAPI and enter the key from <https://reapi.ai/settings/apikeys>. Without a key the app runs, but generating, prices and the balance are off. Base and MCP address only change if reAPI moves them.

`REAPI_API_KEY`, `REAPI_BASE_URL` and `REAPI_MCP_URL` from an older `.env` fill only entries the app does not have yet. Delete them from `.env` afterwards; the reAPI card lists any that remain.

### Security: who can reach the app

- `"3060:3060"` (default in `docker-compose.yml`): the whole LAN reaches the login page at `http://<server-ip>:3060`. Enough for a first test.
- `"127.0.0.1:3060:3060"`: only the server itself. Use this once NPMplus works; NPMplus reaches the app over its Docker network and does not need the port.
- Devices in the `FORWARDED_ALLOW_IPS` ranges are trusted to send `X-Forwarded-For`. A device in these ranges can therefore fake its IP and avoid the login throttle.

### Reverse proxy (NPMplus) and Authelia

NPMplus reaches the app over its Docker network. In `docker-compose.yml`, remove `# ` in front of the two `networks:` lines in the service and in front of the `networks:` block at the end:

```yaml
    networks:
      - npm_external-net

networks:
  npm_external-net:
    # created by NPMplus, so compose only joins it
    external: true
```

The network must exist (`docker network ls`). If NPMplus uses another one, put its name in both places. Then restart with `docker compose up -d`; the port keeps working.

Create a proxy host for the subdomain in NPMplus, with HTTPS and Authelia in front:

| Field | Value |
|---|---|
| Scheme | `http` |
| Forward Hostname / IP | `visuai-atelier` |
| Forward Port | `3060` |

If an upload ends with "413 Request Entity Too Large" from NPMplus, add this to the proxy host's custom configuration, with a value of at least `UPLOAD_MAX_MB`:

```nginx
client_max_body_size 200m;
```

Authelia needs one exception: reAPI fetches the references from `/webtemp/` without a login. The rule for `/webtemp/` must come before the general rule:

```yaml
access_control:
  rules:
    - domain: 'atelier.example.com'
      resources:
        - '^/webtemp/.*$'
      policy: bypass
    - domain: 'atelier.example.com'
      policy: two_factor
```

NPMplus sends the client IP in `X-Forwarded-For`. The app accepts that header from the private ranges, which covers NPMplus on the shared Docker network. To narrow it, set `FORWARDED_ALLOW_IPS` to the subnet that `docker network inspect npm_external-net` shows.

### Install as an app

In Edge or Chrome, open the Atelier and choose "Install app". It then has its own window and a desktop icon. This also works behind Authelia.

### Updating

Read [CHANGELOG.md](CHANGELOG.md) first: each version says whether `.env` or `docker-compose.yml` need changes, and lists update steps where one is needed.

```bash
git pull
```

```bash
docker compose up -d --build
```

`curl -fsS http://127.0.0.1:3060/healthz` shows the running version.

### Upgrading from 0.8

At the first start the database is migrated from version 3 to 5. Migrations only go forward: going back to 0.8.0 needs the copies from step 1.

1. Stop the app. Note the commit that `git rev-parse` prints: 0.8.0 has no tag. Copy the data folder (`HOST_DATA_DIR`, here `./data`; as root, leave out `sudo`) and `.env`: step 4 removes the reAPI key from `.env`, and 0.8.0 reads the key only from there.

   ```bash
   docker compose stop
   ```

   ```bash
   git rev-parse --short HEAD
   ```

   ```bash
   sudo cp -a data data-0.8.0
   ```

   ```bash
   cp .env .env-0.8.0
   ```

2. Update and start:

   ```bash
   git pull
   ```

   ```bash
   docker compose up -d --build
   ```

3. Create the first user with the setup code from the log: see [First user and forgotten password](#first-user-and-forgotten-password). Authelia stays in front; the app's own sign-in follows. The Authelia rule for `/webtemp/` stays as it is.
4. At the start in step 2 the app takes `REAPI_API_KEY`, `REAPI_BASE_URL` and `REAPI_MCP_URL` over from `.env` ([reAPI key](#reapi-key)). Open Settings → reAPI and click Test connection; it shows the credit balance. Delete the three lines from `.env`, then restart:

   ```bash
   docker compose up -d
   ```

   The reAPI card then lists no values from `.env`.

5. Check the version, then run the [First test](#first-test):

   ```bash
   curl -fsS http://127.0.0.1:3060/healthz
   ```

   The answer contains `"version":"0.12.3"`.

6. Close the installed app (Edge, Chrome) once and open it again.

`.env` and `docker-compose.yml` need no other change. The comment "The app has no login of its own" in an old `docker-compose.yml` is outdated and has no effect. The Alibaba and Kuaishou models need no setting; they appear in the model chip.

Back to 0.8.0 (`<commit>` is the commit from step 1; as root, leave out `sudo`):

```bash
docker compose stop
```

```bash
git checkout <commit>
```

```bash
sudo rm -rf data && sudo cp -a data-0.8.0 data
```

```bash
cp .env-0.8.0 .env
```

```bash
docker compose up -d --build
```

`data` must be deleted, not copied over: a leftover `atelier.db-wal` or `atelier.db-shm` from 0.12.3 would be applied to the 0.8.0 database and damage it. Jobs since the upgrade are then missing from the database; their images stay on the share.

## First test

1. Open the Atelier, create a project and put an image into its `References` folder.
2. Open Settings, choose the image under Test public link and click Create test link.
3. Open the link in a private browser window: it must load without login.
4. Open the Atelier itself in a private window: it must show a login (Authelia's, if it is in front, then the app's own).
5. Check whether CrowdSec AppSec blocks the request. Recent public access on the Settings page shows every request with its status.

## Check the reAPI connection

Test connection under Settings → reAPI shows the credit balance and costs nothing.

On the command line, the same check reads the key and addresses from the database:

```bash
docker compose exec atelier python -m visuai_atelier.reapi.mcp
```

It prints the credit balance and the price of one GPT Image 2.6 Sunburst image at 1920×1088. Neither costs anything.

## Models

The model chip opens three columns: Provider, Model and Channel. Choosing a provider selects its first model; the channel column appears only for a model with more than one channel. Default: OpenAI · GPT Image 2.6 Sunburst · standard, 16:9 Full HD, 1 image. Without a draft, Generate opens with the settings of the last job sent.

| Provider | Model | Channels | Settings (default) | References | Prompt characters | Images per job |
|---|---|---|---|---|---|---|
| OpenAI | GPT Image 2.6 Sunburst, Flare | standard, adobe, official | Quality (max), Complexity (high) | 16 | 32,000 | 10 |
| OpenAI | GPT Image 2.5 Sunburst, Flare | standard, adobe, official | Quality (max) | 16 | 32,000 | 10 |
| OpenAI | GPT Image 2 | standard, adobe, official, beta | Quality (high), on adobe and official only | 16 | 32,000 | 10 |
| Google | Nano Banana 3 | standard, official | Thinking (high) | 14 | 262,144 | 10 |
| Google | Nano Banana 2.1 | standard, official | Thinking (high) | 14 | 262,144 | 10 |
| Google | Nano Banana 2 Lite | standard | none | 10 | 20,000 | 10 |
| ByteDance | Seedream 5.5 | standard | none | 10 | 32,000 | 10 |
| ByteDance | Seedream 5.0 Pro, Flash | standard | none | 10 | 32,000 | 10 |
| ByteDance | Seedream 5.0 Lite | standard | none | 14 | 4,000 | 10 |
| MiniMax | MiniMax H3, H3 Highspeed | standard | Prompt enhancement (on) | 16 | 32,000 | 10 |
| Alibaba | Qwen Image 3.0 Pro | standard | Prompt enhancement (off) | 3 | 20,000 | 6 |
| Alibaba | Qwen Image 3.0 | standard | Prompt enhancement (off) | 3 | 20,000 | 6 |
| Alibaba | Qwen Image 2.1 | standard | Prompt enhancement (on) | 10 | 5,000 | 10 |
| Alibaba | Qwen Image 2 | standard | none | 1 | 800 | 10 |
| Alibaba | Wan 2.7 Image Pro | standard | Thinking mode (on) | 9 | 5,000 | 4 |
| Alibaba | Wan 2.7 Image | standard | Thinking mode (on) | 9 | 5,000 | 4 |
| Alibaba | Z-Image Pro | standard | Prompt enhancement (off) | none | 32,000 | 10 |
| Alibaba | Z-Image | standard | none | none | 1,000 | 10 |
| Kuaishou | Kling Image 4 | standard | none | 10 | 21,000 | 9 |

- Channels: on GPT Image and Nano Banana, standard is a flat price per image; adobe is priced by quality level, official is billed by tokens. MiniMax is billed by tokens although its channel is named standard. Official at a high quality can cost much more; check the price before sending.
- Qwen Image 3.0, 3.0 Pro and Kling Image 4 charge 3 credits per reference.
- Sunburst is meant for details and consistency (references, start frames). Flare is fast and good at layouts.
- On a model change, settings the new model also has keep their value; the others take its defaults. If more references are chosen than the new model takes, or the prompt is too long, a note says so and Generate stays blocked. Nothing is removed or shortened automatically.
- Z-Image and Z-Image Pro take no reference images. The Library shows "This model takes no reference images." and adds no image to the row.
- The size goes to the model in one of three forms. The Atelier then scales the result to cover the target size and crops the centre.
  - Pixel size: GPT Image 2.6 and 2.5, Seedream 5.5, 5.0 Pro and 5.0 Flash, both MiniMax models, Qwen Image 3.0 and 3.0 Pro, both Wan 2.7 models and Z-Image Pro. For GPT Image the Atelier rounds both edges up to a multiple of 16 (1920×1088).
  - Aspect ratio and level: GPT Image 2, Nano Banana 3 and 2.1 (1k, 2k, 4k), Seedream 5.0 Lite (2K, 3K, 4K), Qwen Image 2.1 (1K, 2K) and Kling Image 4 (2k, 4k).
  - Aspect ratio only: Nano Banana 2 Lite, Qwen Image 2 and Z-Image. Z-Image gets 21:9 as 16:9; Qwen Image 2 does too when no reference is chosen.
- A size larger than the model delivers is marked "upscaled" in the size list. This applies to:
  - 4K UHD on Seedream 5.0 Pro and Flash (limit about 4.6 megapixels), Qwen Image 3.0, 3.0 Pro and 2.1, both Wan 2.7 models and Z-Image Pro
  - Nano Banana 2 Lite above about 1 megapixel (it delivers about 1376×768 at 16:9)
  - Qwen Image 2 above 2,073,600 pixels (1920×1080) and Z-Image above 921,600 pixels (1280×720)
- Wan 2.7 Image Pro delivers 4K UHD at full size when no reference is chosen; the size list marks it "upscaled" all the same.
- Seedream's smallest size is about 0.9 megapixels: XGA (1024×768) is asked for at 1120×832 and scaled down.
- GPT Image 2 standard and beta, Nano Banana, Seedream, Qwen Image 2.1 and 2 and both Z-Image models make one image per request; the Atelier sends one request per image, still as one job. The other models make all images of a job in one request.
- Nano Banana 3 and 2.1 take Thinking: minimal, medium or high.
- Wan 2.7 Image and Image Pro take Thinking mode: on or off. It acts only without reference images.
- Seedream 5.0 Lite takes JPEG and PNG references up to 36 megapixels; the Atelier hands WebP and larger images over as PNG that fits.
- Kling Image 4 takes JPEG and PNG references only; the Atelier hands WebP over as PNG. reAPI requires each side of a Kling reference to be at least 300 px and its aspect ratio to lie between 2:5 and 5:2.
- Seedream 5.0 Pro charges an image even when its content filter blocks it.
- MiniMax Prompt enhancement on: MiniMax first rewrites a short prompt into a detailed description. Off sends the prompt word for word; MiniMax allows that only without references, so with references the Atelier shows "Price unknown" and sends nothing.
- Prompt enhancement on Qwen Image 3.0, 3.0 Pro and 2.1 and Z-Image Pro: on lets the model expand the prompt. Off sends the prompt word for word, also with references.

## Versioning

- The version follows [Semantic Versioning](https://semver.org/): `MAJOR.MINOR.PATCH`. Before 1.0.0, every release may change behaviour.
- It is set in one place, `src/visuai_atelier/__init__.py`, and shown in the page footer and at `/healthz`.
- Every change is listed in [CHANGELOG.md](CHANGELOG.md). A test fails if the current version has no section there.

## Development

Requires Python 3.13.

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install -e '.[dev]'
```

```bash
timeout 600 .venv/bin/pytest
```

Run locally with a `.env` whose `BASE_DIR` and `DATA_DIR` point to local folders, with the marker file in `BASE_DIR` or `BASE_DIR_MARKER=` empty:

```bash
.venv/bin/uvicorn visuai_atelier.main:create_app --factory --reload
```
