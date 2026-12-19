# Changelog

All notable changes to Visu.AI Atelier are listed here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/).
Before 1.0.0, any release may change behaviour or configuration; the notes say when `.env` needs attention.

## [0.12.3] - 2026-12-19

The Library shows every folder of the project, or the folders chosen on the Settings page. No changes to `.env` or `docker-compose.yml` are needed.

### Added

- Settings: Library on Generate lists the folders of all projects. The ticked folders appear in the Library, in the order of the list; a folder moves by dragging or with ↑ and ↓. None ticked: all folders.

### Changed

- Generate: with no folder ticked there, the Library lists the images of every folder that the gallery shows, also folders made outside the Atelier, for example on the share. `References/` comes first, then `Images/`, then the other folders by name. `Inbox/` stays under Recent only. Before, the Library read only `References/` and `Images/`.
- The Folder template accepts paths in any folder of the project, for example `Assets/Characters`; only `Inbox/` is refused.
- The image count of a project on the Projects page counts every folder but `Inbox/`, whatever the Library shows.

### Fixed

- A folder name with a superscript digit after a number, for example "Take 2²", gave error 500 in the gallery.

## [0.12.2] - 2026-12-19

Smaller tiles, an adjustable width on Generate and fixes. No changes to `.env` or `docker-compose.yml` are needed.

### Added

- Generate: from 1100 px window width the line between the job card and the Library can be dragged. The card stays at least 600 px wide, the Library at least two columns. The browser keeps the width. A double click restores the default; ← and → move the line by 2 %, with Shift by 10 %.

### Changed

- Library and Gallery tiles show the image in a 16:9 frame instead of 4:3. The name stands in 11 px without its extension; the extension stands next to the folder (Library) or at the end of the line (Gallery). In a 1920 px window the Library shows five tiles per row instead of four.
- A delete or rename in the Large view loads the shown Gallery page again: images of the next page move up, counts and pages follow.
- After an upload the Library shows page 1.
- Rename names the limit for a long name, for example "at most 60 characters" for a PNG, and in the Large view an image that is gone. The rename field of the Gallery stops at this limit. Renaming to the same name reports nothing.
- A refused Rename, Delete, Move or Upload in the Gallery keeps the shown folder, the filter and the page.
- Keep: the Folder field is announced as a list with its active entry; its label no longer contains the list.
- Pager buttons are 40 px high on touch screens.
- The Library reads each folder once per request and stores Sort and Per page only when they change.

### Fixed

- Numbers of more than 4300 digits in the address or a form gave error 500, as did a credit estimate such as "²".
- Undo in the Large view after a refused action in the Gallery gave error 405.
- After the Library loaded again, the counter and arrows of an open Large view pointed to the old tiles.
- Two quick Enters in the rename field of the Large view sent two requests.

## [0.12.1] - 2026-12-19

Wide screens, pages and sorting in the Library and the Gallery. No changes to `.env` or `docker-compose.yml` are needed.

### Added

- Library: **Sort** (Newest first, Oldest first, Name A–Z, Name Z–A) and **Per page** (25, 50, 100). Pages below the tiles with "1–50 of 120". Sort is kept as `ui.library_sort`. Recent stays newest first and hides Sort.
- Gallery: **Per page** next to View, and pages below the images. A section names its total on every page; Select all ticks the images of the page.
- **Per page** is one setting for the Library and the Gallery (`ui.page_size`, default 50).
- Route `GET /projects/{name}/library` with `view`, `folder`, `q`, `sort`, `page`, `size`.
- Large view: Rename (pencil next to the name) for images in the gallery folders, the Library and on a job page. A chosen reference keeps its place in the row under the new name.
- Inbox, Keep: a click into Folder lists all folders; typing narrows the list, ↑ ↓ and Enter choose one.

### Changed

- Pages use up to 2560 px of width instead of 1400 px. Settings stay at 1400 px.
- Generate from 1100 px: the job card takes 45 % of the width (at least 600 px), the prompt at least 40 % of the window height. Chosen references are 96 px instead of 56 px.
- Library tiles are at least 190 px wide instead of 138 px. Names in the Library and the Gallery stand on one line and end in "…"; the full name shows on hover.
- Images in Library and Gallery tiles sit in a 4:3 frame instead of a square one.
- Filter, Folder and the pages of the Library, and the Gallery filter, are answered by the server: only one page of tiles is sent.
- The Gallery filter is part of the address (`q`). Rename, Delete, Move and Undo return to the same filter and page.
- Settings: two columns, each a stack of cards. Left: reAPI, Account, Folder template. Right: Server, Test public link. Recent public access below, full width.

## [0.12.0] - 2026-12-18

Nine models from Alibaba and Kuaishou. No changes to `.env` or `docker-compose.yml` are needed. The steps from 0.8.0 to this version are in `README.md`, [Upgrading from 0.8](README.md#upgrading-from-08).

### Added

- Provider Alibaba: Qwen Image 3.0 Pro, Qwen Image 3.0, Qwen Image 2.1, Qwen Image 2, Wan 2.7 Image Pro, Wan 2.7 Image, Z-Image Pro and Z-Image, one channel each. Limits per model are in `README.md` (Models), values and test jobs in `docs/concept.md` §7.
- Provider Kuaishou: Kling Image 4, one channel. WebP references are handed over as PNG.
- Setting Thinking mode (on, off) for Wan 2.7 Image and Image Pro. Setting Prompt enhancement for Qwen Image 3.0, 3.0 Pro and 2.1 and Z-Image Pro.
- Z-Image and Z-Image Pro take no reference images. The Library and the reference row show "This model takes no reference images."; chosen references block Generate until they are removed.

### Changed

- The note under a setting belongs to the setting: Prompt enhancement on MiniMax keeps "only without reference images", on the other models it reads "“off” keeps your prompt word for word.", and Thinking mode reads "Only without reference images."

## [0.11.0] - 2026-12-18

Projects, gallery and inbox redesigned. No changes to `.env` or `docker-compose.yml` are needed. The database is migrated to version 5 at the first start.

### Added

- **Projects** are cards with a mosaic of the four newest images, "{n} images · {m} in inbox", the last activity and a badge on the current project. A click opens **Generate** of that project. The numbers are cached for 60 seconds.
- **New project** has the option **Create folder template** (checked by default) with the list of folders.
- Settings card **Folder template**: one path per line, checked like folder creation, starting with the References or Images folder (`FOLDER_REFERENCES`, `FOLDER_IMAGES`). Stored in the database (`ui.folder_template`).
- **Gallery**: folder tree with image counts and links to **Inbox** and **Trash**, breadcrumbs, subfolder chips, search by name, **Sort** and **View** (large/small, stored as `ui.gallery_density`), **Upload**, **New folder**.
- A click on a gallery tile opens the lightbox; the checkbox and the tools appear on hover. The selection bar offers **Move to**, **Use as reference** and **Delete**.
- Dragging tiles onto a folder in the tree moves them. A drop on **Inbox** or on the same folder is refused.
- **Undo** in the notice after deleting in the gallery and in the lightbox.
- **Inbox**: results grouped per job; **Keep** opens a small form; **Discard** for one or several selected images; in the lightbox **Keep** and **Discard** sit in the details panel and the next image opens.
- **Jobs**: status chip per row; the list reloads every 3 seconds while a job runs. **Costs**: cards for today, 30 days and all time.
- Job page: settings chips, references, **Copy** for the prompt and **Repeat with these settings**.
- **Trash** tiles show the original folder, the deletion date and the days left, with **Restore** and **Delete for good** (confirmed).
- The lightbox opens from every image tile. Its actions depend on the page; the details show **File** as `W × H · FORMAT · size`. In the trash the details are read-only.
- New routes: `POST /settings/folder-template`, `POST /projects/{name}/trash/restore` (several ids), `POST /projects/{name}/inbox/discard`, `GET /projects/{name}/jobs?part=list`, parameter `from=` on `GET /projects/{name}/details`.
- Migration 5: ids in the trash are never reused.
- A request that fails (no connection, a server error) shows an error message, also on **Generate**.
- Every answer carries `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff` and `Referrer-Policy: same-origin`.

### Changed

- Choosing another project in the top bar keeps the kind of page. `POST /projects/{name}/select` accepts `next`.
- `POST /results/{id}/discard` moves the image into the trash; its JSON answer carries `undo`.
- `POST /projects/{name}/images/delete` answers with JSON `{"undo": [...]}`.
- **Use as reference** is not offered for trash images.
- A request from a script without a valid session gets `401` with a JSON error instead of a redirect to the login.
- The reAPI address must not point to `100.64.0.0/10` (carrier-grade NAT, Tailscale) either.
- Texts: the cost card reads **Today (UTC)**, the hint in the reference row names the **Library**, and Turkish says "Prompt iyileştirme" like its other prompt labels.
- `README.md` rewritten, with screenshots of the pages in `docs/screenshots/`.

### Fixed

- After the session had ended, **Delete** and **Undo** in the lightbox reported success although nothing was changed.
- JPEG photos with a second embedded picture (MPO, common from phones) are accepted on upload and as references; the details show them as JPEG.
- **Keep** offered a folder named like the Inbox in another letter case (e.g. `inbox`) as target; such folders are now left out.
- Gallery on phones, view **Small**: the tile tools covered the checkbox. They now sit at the bottom right of the image.

## [0.10.0] - 2026-12-18

New Generate page. No changes to `.env` or `docker-compose.yml` are needed.

### Added

- **Generate** is one card: model row (chips for provider · model · channel and the model's settings), prompt, numbered reference row, and an image row with aspect ratio, size, number of images, price and **Generate**. Ctrl/⌘+Enter sends.
- **Library** on the right with the tabs **References** and **Recent**, a filter, a folder chip and **Upload**. A click on an image adds it to the reference row; the row is reordered by dragging.
- Files dragged from the file manager onto the card or the library are uploaded into `References/` and appended to the row. All or nothing: a file that is not an image, or an upload larger than `UPLOAD_MAX_MB` in total, uploads nothing and is reported.
- A reference that was moved or deleted shows "missing" and blocks **Generate** until it is removed. The server answers such a job with `error.reference_missing`.
- Draft per project in the browser: prompt, references, chip values and library folder. **Clear prompt and references** empties prompt and references.
- After sending, the page stays open and shows a line with the last job.
- **Repeat with these settings** on the job page opens **Generate** filled from that job (`?from=<job id>`), with an undo. `?ref=<path>` adds references to the row.
- **Lightbox** (⤢ on library images and the images of a job page): ←/→ step through the images, Esc closes it. It shows size, date, model, channel and prompt, and has **Use as reference**, a download button and a delete button at the top right. Delete moves a project image into the project's trash and discards an inbox result; it is not offered for inbox images under **Recent**.
- New endpoints: `GET /projects/{name}/details` (image details), `POST /projects/{name}/images/delete` (delete into the trash). `POST /projects/{name}/references` answers `Accept: application/json` with JSON.

### Changed

- `POST /results/{id}/discard` answers `204` to `Accept: application/json`.
- Sending from the Generate page answers HTMX with `204` and an `HX-Trigger` instead of redirecting to the job page. Without JavaScript the form still opens the job page.

### Removed

- `GET /projects/{name}/sizes` (unused) and `static/references.js` (replaced by `generate.js`).

## [0.9.0] - 2026-12-18

New look, own login, reAPI settings in the app. `.env` needs attention: `REAPI_API_KEY`, `REAPI_BASE_URL` and `REAPI_MCP_URL` are taken over into the app at the first start. Delete them from `.env` afterwards; the app no longer reads them. `docker-compose.yml`: the comment at the port changed, nothing to carry over.

### Added

- **Sign-in.** The first start logs a setup code (`docker compose logs atelier`); `/setup` takes it and creates the user. Passwords have at least 10 characters. Sessions last 30 days from last use. **Sign out everywhere** is on the settings page. After 10 failed attempts from one IP within 15 minutes, that IP is refused until the oldest failure leaves the window. Each failure logs `login failed ip=… user="…"`.
- `python -m visuai_atelier.users reset-password <name>` sets a new password and ends all sessions.
- **Settings → reAPI**: key, base and MCP address, **Test connection**, **Remove key**. Removing the key is refused while a job runs.
- Logo and favicons.
- Fonts (Bricolage Grotesque, Plus Jakarta Sans, JetBrains Mono) are served by the app; the browser loads nothing from other servers.

### Changed

- New look: colours, hover and short transitions, a top bar with project and language chips, a tab bar on phones, and a **Jobs | Costs** switch.
- `python -m visuai_atelier.reapi.mcp` reads the key and addresses from the database.

## [0.8.0] - 2026-12-18

Start page and gallery. No changes to `.env` or `docker-compose.yml` are needed.

### Changed

- The app opens on the **Generate** page of the last chosen project. Without one, it shows the project list, which is now at `/projects` (menu **Projects**). A new project opens its Generate page.
- The **gallery** shows every image below the open folder, in one foldable section per folder (path and number of images). `Inbox` and hidden folders stay out. Ticking, **Move** and **Delete selected** work across sections; **Select all** works per section.

### Added

- **Sort** in the gallery: newest first, oldest first, name A–Z, name Z–A (`F2` before `F10`). The choice is kept.

## [0.7.2] - 2026-12-18

Fix. No changes to `.env` or `docker-compose.yml` are needed.

### Fixed

- Seedream 5.0 Lite takes references up to 36 megapixels. A larger photo is now handed over as a PNG scaled to fit, instead of being sent unchanged and refused by reAPI.

## [0.7.1] - 2026-12-18

Fixes. No changes to `.env` or `docker-compose.yml` are needed.

### Fixed

- After an update, a caching proxy such as NPMplus could keep serving the old stylesheet, so the icons from 0.6.3 sat under the images instead of over them. The app now puts its version into the addresses of its own files (`/static/app.css?v=0.7.1`), so every update brings new addresses and the proxy fetches the new files. Nothing to do on your side.
- On the job page, "1 of 3 images failed" now appears in the chosen language, followed by reAPI's reason. Older jobs too.

## [0.7.0] - 2026-12-18

Two new providers in the model choice: ByteDance and MiniMax. No changes to `.env` or `docker-compose.yml` are needed.

### Added

- **ByteDance:** Seedream 5.5, 5.0 Pro, 5.0 Flash and 5.0 Lite.
  - 5.5, Pro and Flash are asked for the exact pixel size.
  - Lite works in levels (2K, 3K, 4K); the Atelier picks the smallest that covers the size.
  - Up to 10 references; Lite takes 14, but only 4,000 characters of prompt.
  - Several images are sent as one request each, still as one job.
- **MiniMax:** H3 and H3 Highspeed, at the exact pixel size, up to 16 references, all images in one request.
- **Prompt enhancement** for MiniMax (on or off, default on).
  - With **on**, MiniMax rewrites the prompt into a detailed description first.
  - With **off**, the prompt goes to the model word for word. MiniMax allows this only without reference images. With references, the Atelier shows no price, says why when you click Generate, and sends nothing. A hint under the setting says so too.
- Reference images in WebP are handed over as PNG to a model that does not take WebP (Seedream 5.0 Lite).

### Notes

- Sizes below Seedream's minimum (XGA, 1024×768) are asked for larger (1120×832) and scaled down. Nothing is upscaled.
- 4K UHD is above the limit of Seedream 5.0 Pro and Flash and is marked **upscaled** in the size field.
- Seedream 5.0 Pro charges an image even when its content filter blocks it; the costs count it.
- MiniMax bills by tokens. The price before sending is reAPI's estimate; in the test jobs it was higher than the actual charge. **Costs** shows what was charged.

## [0.6.3] - 2026-12-18

Delete in the gallery, with a trash like Kriterion's, and icons over the images. No changes to `.env` or `docker-compose.yml` are needed; two new settings are optional (below). The database gets a new table at the first start; nothing to do.

### Added

- **Delete** in the gallery: a trash icon over every image and **Delete selected** next to **Move**. A question comes first, in a dialog with the focus on **Cancel**.
- **Trash** page per project, linked in the gallery with the number of images: where each image came from, when it was deleted, the days left; **Restore** puts it back where it was (folder made again if missing, never overwriting), **Delete for good** removes it at once. Deleted images are removed by themselves after 30 days (hourly housekeeping and at start).
- On the NAS the trash is the hidden folder `_trash` in the project, one folder per day (`_trash/2026-12-18/Images/F1.png`). A generated image takes its JSON along and disappears from its job page; restored, it counts as saved again. `_original/` keeps the raw file.
- Optional `.env` settings: `FOLDER_TRASH` (default `_trash`, must start with `_` or `.`) and `TRASH_DAYS` (default `30`).

### Changed

- **Download** is now an icon (↓) over the image, in the gallery, the inbox and on the job page. With a mouse the icons appear when you point at the image; on a phone they are always there.

## [0.6.2] - 2026-12-17

Download button. No changes to `.env` or `docker-compose.yml` are needed.

### Added

- **Download** under every image: on the job page right after generating, in the **Inbox** and in the **Gallery**. It saves the file under its own name (e.g. `F1_v1.png`) instead of opening it in a new tab, also in the installed app on a phone. In the inbox it is the PNG at the exact target size.

## [0.6.1] - 2026-12-17

The compose file is yours now, like `.env`. **One step is needed when you update to this version** (below); `.env` stays as it is.

### Changed

- The repository ships `docker-compose.example.yml` instead of `docker-compose.yml`. Copy it once to `docker-compose.yml` and adjust the copy. Git ignores that copy, so `git pull` never changes it and never stops because of it. When the example changes, the changelog says what to carry over.

### Updating from an earlier version

The update removes the repository's `docker-compose.yml`. Keep yours, in the app's folder:

1. `cp docker-compose.yml /tmp/docker-compose.yml.mine`
2. `git checkout -- docker-compose.yml`
3. `git pull`
4. `mv /tmp/docker-compose.yml.mine docker-compose.yml`

`git status` then shows no change for `docker-compose.yml`; nothing needs restarting.

## [0.6.0] - 2026-12-17

New name: **Visu.AI Atelier** (before: Visu.AI.l Atelier). **Read the steps below before updating**: the container, the image and the marker file are renamed.

### Changed

- The project is called Visu.AI Atelier; technically `visuai-atelier` (repository, Docker image and container) and `visuai_atelier` (Python package).
- The container is now `visuai-atelier`. In NPMplus, set the proxy host's Forward Hostname to `visuai-atelier`.
- The default marker file is `.visuai-atelier` (`BASE_DIR_MARKER`). A `.env` that still names `.visuail-atelier` keeps working; to switch, rename the file on the share and the value in `.env` together.
- Database, jobs, images and settings stay as they are.

### Updating from 0.5

1. In the app's folder, stop it first: `docker compose down`. Compose names the stack after the folder, so renaming the folder first would leave the old container running on port 3060.
2. `git pull`
3. Optional: rename the folder, e.g. `/opt/visuail-atelier` to `/opt/visuai-atelier`. Relative paths in `.env` count from it, so keep it at the same level.
4. Rename the marker file on the share, `.visuail-atelier` to `.visuai-atelier`, and set `BASE_DIR_MARKER=.visuai-atelier` in `.env`.
5. `docker compose up -d --build`, then change the Forward Hostname in NPMplus.
6. Optional: `docker image rm visuail-atelier` removes the old image.
7. Once the GitHub repository is renamed: `git remote set-url origin https://github.com/fardem/visuai-atelier.git`.

## [0.5.1] - 2026-12-17

File permissions like Samba's. No changes to `.env` are needed; add `UMASK=002` if you want them.

### Added

- Optional setting `UMASK` in `.env`: the permission mask for every new file and folder the app writes, octal like the shell's umask. `002` lets the group write too (files 664, folders 775), as Samba usually does. Empty keeps the container's default `022`. An invalid value stops the start with a message.
- `.env.example` and the README show how to read `PUID` and `PGID` from a folder: `stat -c 'PUID=%u PGID=%g' <folder>`.

## [0.5.0] - 2026-12-17

Google models. No changes to `.env` are needed.

### Added

- Provider **Google** with Nano Banana 3 (standard, official), Nano Banana 2.1 (standard, official) and Nano Banana 2 Lite (standard). Nano Banana 3 and 2.1 take up to 14 references and a thinking level (minimal, medium, high; default high); 2 Lite takes up to 10 references and prompts up to 20,000 characters.
- Sizes larger than the chosen model delivers are marked "upscaled" in the size field (German "hochgerechnet"). They stay selectable; the Atelier scales the image up to the exact size. GPT Image models are never marked.

### Changed

- When some images of a job fail and others arrive, the job keeps the delivered images and is marked done, with a note how many failed and why (e.g. "1 of 3 images failed: …").
- The size field is two columns wide, so the mark stays readable.
- The Nano Banana models deliver JPEG: the untouched image in `_original/` keeps `.jpg`, the inbox copy is PNG at the exact size as before.

## [0.4.0] - 2026-12-17

Choosing the model: provider → model → channel. No changes to `.env` are needed.

### Added

- On **Generate**, choose the provider, then its model, then the channel. The channel field appears only when a model has more than one.
- Models: GPT Image 2.5 Sunburst and Flare (standard, adobe, official) and GPT Image 2 (standard, adobe, official, beta), next to GPT Image 2.6.
- A line under the choice shows the model's limits: references, images per job, prompt length.
- More references or a longer prompt than the model takes are marked, with a note; **Generate** stays blocked until they fit. Nothing is removed or shortened.
- GPT Image 2 standard and beta make one image per request: several images are sent as one request each, in one job, with the prices added up.

### Changed

- The fields follow the model: settings it does not have disappear (e.g. complexity on 2.5, quality on GPT Image 2 standard). Values the new model also knows stay; the others take its defaults. The price is asked again after each change.
- The last choice remembers provider, model and channel. A choice saved by 0.3 opens with the default model, GPT Image 2.6 Sunburst.
- **Generate** and the price sit on the right, directly under the prompt.
- The server checks each job against the chosen model before anything is sent; an unknown model, channel or setting is refused.
- Line breaks in the prompt count as one character, as in the browser.

## [0.3.2] - 2026-12-17

Pages fit on phones. No changes to `.env` are needed.

### Fixed

- On phones no page is wider than the screen any more, so the browser no longer zooms out. The header takes three rows there: name and credits, the menu, project and language.
- Medium-width windows: the header wraps instead of making the page wider.
- On phones, wide tables (jobs, costs, settings) scroll sideways on their own, the inbox shows the image above its details, and upload and folder forms wrap.

## [0.3.1] - 2026-12-17

Reordering the references by dragging only. No changes to `.env` are needed.

### Changed

- Reorder by holding a reference and dragging it, with the mouse or on a touch screen: on a phone or tablet, hold it for a moment, then drag; a quick swipe still scrolls the page. A copy of the reference follows the pointer, and its place in the row shows where it will land.
- With the keyboard, a selected reference moves with the left and right arrow keys.
- ✕ sits in the corner of each reference.

### Removed

- The ◀ and ▶ buttons.

## [0.3.0] - 2026-12-17

Order of the references and a larger prompt field. No changes to `.env` are needed.

### Added

- Generate: the chosen references line up under the prompt in the order they were clicked, numbered as image 1, image 2, …, the order in which the model receives them. A hint explains how to refer to them in the prompt.
- Change the order by dragging or by tapping a number (that reference becomes image 1); ✕ removes one. The ◀ and ▶ buttons of this release were removed in 0.3.1.
- The list of available references keeps its order and shows each chosen reference's number.
- At 16 references the others are greyed out with a note until one is removed.
- The prompt field grows with the text up to twice its height. A size set by dragging its corner becomes the new starting size and is kept in the browser.

### Changed

- The order of the references survives a refused submit (e.g. an empty prompt).
- Choosing references needs JavaScript.

## [0.2.1] - 2026-12-17

Follow-ups to the file management. No changes to `.env` are needed.

### Fixed

- Moving or renaming no longer leaves an empty file with the image name behind when the file system refuses the change.
- If the JSON file or the result entry of a generated image cannot be updated, the move or rename is undone: the image goes back, the JSON and the database stay as they were.
- Typing the extension when renaming (`F1.png`) no longer gives `F1.png.png`.
- A refused change (e.g. no write permission on a folder created over SMB) shows a message in the chosen language instead of a bare error page, in the gallery and when saving from the Inbox.
- An upload without size information (HTTP 411) gets its own message instead of "larger than … MB".

### Changed

- A generated image moved back into the project where it was made counts as saved there again and shows up on its job status page.
- The list of target folders reads folder types from the directory listing, without an extra file check per image.

## [0.2.0] - 2026-12-17

File management in the gallery. No changes to `.env` are needed.

### Added

- Gallery: create a folder in the open folder, also on the top level of a project.
- Gallery: upload images into the open folder, several at once, with the file picker or by dropping them anywhere on the page. Same rules as the reference upload: size checked first (`UPLOAD_MAX_MB`), PNG, JPEG or WebP by content, all or nothing, never overwrites (`-2`, `-3`, …).
- Gallery: move selected images into another folder or another project. A name that already exists in the target folder (in any letter case) is skipped and reported; files that disappeared meanwhile are reported as not found.
- Gallery: rename an image; the extension stays. Changing only the letter case works.
- Generated images keep their JSON file: inside a project, `saved_path` and the file name follow the image. Into another project, the JSON is copied there with `moved_from`, the old one gets `moved_to`; costs, history and `_original/` stay with the project where the image was made.
- The `Inbox` folder stays view-only in the gallery; results are saved on the Inbox page.

### Changed

- The job status page no longer shows results that were moved to another project (like discarded ones).

## [0.1.0] - 2026-12-17

First version: build phases 1 and 2 of [docs/concept.md](docs/concept.md).

### Added

- Projects in `BASE_DIR`: create new ones or use existing folders; missing standard subfolders are added.
- Gallery with cached thumbnails.
- User interface in English, German and Turkish.
- Public hand-over folder `webtemp` for reference images: random 256-bit tokens, expiry, automatic cleanup, access log, test link on the settings page.
- Docker image and docker-compose file. Docker chooses the app's network; the access log still shows real client IPs (`FORWARDED_ALLOW_IPS`, default the private ranges). The app listens on port 3060.
- Port `3060:3060` and, ready to enter, the NPMplus network `npm_external-net` are set in `docker-compose.yml`; NPMplus then forwards to `visuail-atelier:3060`.
- `HOST_BASE_DIR` and `HOST_DATA_DIR` may be relative to the folder with `docker-compose.yml` (default `./data`) or absolute.
- Standard project folders `Inbox`, `References`, `Images`, `_original`, `_meta` (names can be changed with `FOLDER_*`).
- Generating with GPT Image 2.6 (Sunburst and Flare; channels standard, adobe and official): up to 16 references, exact output sizes from the size table, quality, complexity and number of images.
- Price estimate before sending and credit balance in the header (both through reAPI's free MCP tools).
- Job status page; one job per form, never sent twice; unclear outcomes are marked "unknown" and never resent.
- Results: exact size in `Inbox/`, the untouched reAPI image in `_original/`, a JSON file per image in `_meta/` with the actual credits.
- Inbox: name results by asset ID (`F1_v1.png`, `F1-K1_v2.png`, …), save them into the project or discard them.
- Costs per month, model and channel; jobs with unknown cost are counted separately.
- Job list per project, and "Check again" for failed or unknown jobs: asks reAPI again and fetches finished images, never resends.
- Result downloads are retried on connection and gateway errors; a rejected key while polling ends the job as "unknown" at once.
- Error messages of the generate and upload pages in all three languages.
- Reference picker includes subfolders of `References/` and `Images/`.
- Housekeeping at start and hourly: access log and unused thumbnails are pruned (`ACCESS_LOG_DAYS`, `THUMB_CACHE_DAYS`); at most `THUMBNAIL_WORKERS` thumbnails render at once.
- Marker file `.visuail-atelier` in `BASE_DIR` (`BASE_DIR_MARKER`): the app does not start without it, so an unmounted NAS share is noticed. **Create it once on the share** (see README).
- `UPLOAD_MAX_MB` limits reference uploads before they are read; uploads never overwrite a file, even when two arrive at once.
- The projects page names folders whose names are invalid on Windows/SMB instead of hiding them.
- `FOLDER_*` names are validated at start.
- Version in the page footer and in `/healthz`.

### Security

- Requests that change something are refused when they come from another site (Origin / Sec-Fetch-Site check).
