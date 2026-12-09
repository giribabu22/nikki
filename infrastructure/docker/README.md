# Nikki's isolated browser (optional)

This runs Nikki's agent browser inside a Linux container instead of on Windows. Use it for research
on sites you don't trust. It is off by default: Docker Desktop's WSL2 VM plus this container need
about 2 GB more RAM, which an 8 GB PC can't spare next to Ollama.

## Start and stop

```powershell
docker compose -f infrastructure/docker/docker-compose.yml up -d
docker compose -f infrastructure/docker/docker-compose.yml down
```

The first start downloads the Playwright image, about 2 GB.

## Point Nikki at it

In Hub › Tasks › Web search, set **Where my browser runs** to **Isolated (Docker)**. Or set these in `.env`:

```
NIKKI_AGENT_BROWSER=docker
NIKKI_AGENT_BROWSER_WS=ws://127.0.0.1:3100/
```

Nikki only connects to a `ws://` address on this PC. If the container isn't running, a task stops
and tells you how to start it. Nikki never quietly falls back to the browser on Windows.

## What changes in isolated mode

- **Storage:** a fresh, empty browser each time it starts. It keeps no cookies or logins, and none of
  Nikki's Windows browser profile.
- **Visibility:** it runs headless, so you can't watch it or take over. A page that needs a login or a
  "are you a person?" check fails instead of handing over to you. A search API (Hub › Tasks › Web
  search) avoids most of those checks.
- **Downloads:** still land in NikkiDownloads on Windows, with the same rules as before.
- **Address checks:** Nikki checks every request's address and host name before the container may
  fetch it. Private, local and cloud-metadata addresses are blocked, as on Windows. The check runs per
  request in Nikki, not at the network socket. A page that resolves a name differently inside the
  container could get past it, so treat the container as one extra layer, not a sandbox you can rely on.

## Version

The image tag and the `playwright@` version in the command must match the Python `playwright` package
(1.49.0 in `requirements.txt`). Upgrade all three together.

## Security notes

- **Port:** 3100 is published on `127.0.0.1` only. Playwright's server has no password, so never publish
  it on `0.0.0.0` or forward it.
- **Container:** the browser runs as `pwuser`, with every Linux capability dropped, `no-new-privileges`
  set, and limits on memory, CPU and process count.
