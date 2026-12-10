# Nikki's Docker services (optional)

Nikki herself runs on Windows, because she needs your screen, microphone, camera and apps. This
folder holds two optional helpers that run in Docker on this PC:

| Service | What it does | Address |
|---|---|---|
| `nikki-browser` | Nikki's agent browser in a Linux container, for research on sites you don't trust | `ws://127.0.0.1:3100/` |
| `nikki-search` | [SearXNG](https://docs.searxng.org) metasearch: web search with no API key | `http://localhost:8080` |

Both are off until you start them. Docker's WSL2 VM plus a container needs RAM: the browser is capped at
1.5 GB and search at 512 MB. On an 8 GB PC, start only what you use.

## Start and stop

The easiest way is Hub › Tasks › Docker services: **Check**, then **Start** or **Stop** next to each
service. From a terminal:

```powershell
docker compose -f infrastructure/docker/docker-compose.yml up -d nikki-browser
docker compose -f infrastructure/docker/docker-compose.yml up -d nikki-search
docker compose -f infrastructure/docker/docker-compose.yml stop nikki-search
docker compose -f infrastructure/docker/docker-compose.yml down
```

The first start downloads each image: about 2 GB for the browser and 250 MB for search.

## Use the isolated browser

In Hub › Tasks › Web search, set **Where my browser runs** to **Isolated in Docker**. Or set these in
`.env`:

```
NIKKI_AGENT_BROWSER=docker
NIKKI_AGENT_BROWSER_WS=ws://127.0.0.1:3100/
```

Nikki only connects to a `ws://` address on this PC. If the container isn't running, a task stops
and tells you how to start it. Nikki never quietly falls back to the browser on Windows.

What changes in isolated mode:

- **Storage:** a fresh, empty browser each time it starts. It keeps no cookies or logins, and none of
  Nikki's Windows browser profile.
- **Visibility:** it runs headless, so you can't watch it or take over. A page that needs a login or a
  "are you a person?" check fails instead of handing over to you. A search API avoids most of those
  checks.
- **Downloads:** still land in NikkiDownloads on Windows, with the same rules as before.
- **Address checks:** Nikki checks every request's address and host name before the container may
  fetch it. Private, local and cloud-metadata addresses are blocked, as on Windows. The check runs per
  request in Nikki, not at the network socket. A page that resolves a name differently inside the
  container could get past it, so treat the container as one extra layer, not a sandbox you can rely on.

## Use local search

Start `nikki-search`, then press **Search with my local SearXNG** in Hub › Tasks › Docker services. That
sets Web search to SearXNG at `http://localhost:8080`. Research then gets results without opening a
search page in the browser.

The settings live inline in `docker-compose.yml`:

- JSON results are on, so Nikki can read them.
- The rate limiter and image proxy are off; this instance is for one person on one PC.
- Startpage and Mojeek are added to the default engines.
- Engines wait up to 6 s, because some search sites answer slowly on this network.

The secret key is random and new at each start, so none is stored in this repo.

Wikipedia, Wikidata and OpenStreetMap stay off. Wikimedia asks every SearXNG operator for a contact
address, and that would be yours. To turn them on, add
`SEARXNG_CONTACT_URL: mailto:you@example.com` under `environment:` for `nikki-search`, with your own
address.

When an engine shows a "are you a person?" check, SearXNG skips it for a while and uses the others.
Neither SearXNG nor Nikki tries to get around those checks.

## Versions

The browser image tag and the `playwright@` version in its command must match the Python `playwright`
package (1.65.2 in `requirements.txt`). Upgrade all three together. If they differ, a task says which
versions don't match.

SearXNG is pinned to a dated image tag (`2026.12.6-410179429`). To update it, change the tag and run
**Start** again.

## Security notes

- **Ports:** 3100 and 8080 are published on `127.0.0.1` only. Playwright's server has no password, so
  never publish it on `0.0.0.0` or forward it.
- **Containers:** the browser runs as `pwuser` and SearXNG as `searxng` (uid 977), never as root. Every
  Linux capability is dropped, `no-new-privileges` is set, and memory, CPU and process count are
  limited.

## Linux test image (for development)

`tests.Dockerfile` runs Nikki's test suite on Linux, to catch code that only works on Windows by
accident. It has no part in running Nikki. Build and run it from the repo root:

```bash
docker build -f infrastructure/docker/tests.Dockerfile -t nikki-tests .
docker run --rm nikki-tests
```

- It copies only the files a fresh clone has (code, tests, scripts, docs and the example files; the
  list is in `tests.Dockerfile.dockerignore`), never `data/`, `.env` or browser profiles.
- Tests run as a normal user, under a virtual display (Xvfb), with Playwright's Chromium for the
  browser tests.
- Test files that only make sense on Windows (UI Automation, the Windows voice, the microphone and
  camera stack) are listed in `tests/windows_only.txt`, which Linux skips. Single tests that pretend to
  be on Windows are marked in their own file.
