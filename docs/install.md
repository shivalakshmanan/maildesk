# Install

You need a small Linux server with Docker, [Traefik](https://traefik.io) in front of it, and a domain name. Replace
`desk.example.com` with your own address everywhere.

## 1. Point the address at the server

At your domain provider add an **A** record: name `desk`, value: your server's IPv4 address.

## 2. Get the code

```
git clone <this repository> /opt/maildesk && cd /opt/maildesk
cp config.example.yaml config.yaml
cp .env.example .env && chmod 600 .env
```

- `config.yaml`: your timezone, `site_url`, mailboxes, times, and the banks and services attackers would copy in your country.
- `.env`: passwords and keys. Use *app passwords* for the mailboxes and an AI key from a project **with billing**.
- `PROXY_NETWORK` and `CERT_RESOLVER` must match your Traefik. To find them:

```
docker inspect "$(docker ps -qf name=traefik | head -1)" --format '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}{{.Args}}'
```

## 3. Connect the messages

`NOTIFY_URL` receives `{"kind": "...", "text": "..."}` by POST and must answer `{"sent": true}` once the text is on its way.
Any tool can do that. In n8n: Webhook, then your WhatsApp node, then a final node that returns `sent: true`, with the webhook set to
respond when the last node finishes. Give the webhook a long random path and treat its address as a password.

`HEARTBEAT_URL` is optional: a monitor outside the server, such as healthchecks.io, that alarms if the calls stop. Without
it, nobody tells you when the whole server is down.

## 4. Build and test, before anything runs by itself

```
docker compose build
docker compose run --rm worker message      # a test message reaches your phone
docker compose run --rm worker drill        # scores the AI on invented attacks, costs a few cents
docker compose run --rm worker rehearse     # your last four weeks, sends nothing
```

## 5. Start

```
docker compose up -d
docker compose exec worker python -m maildesk code
```

Open `https://desk.example.com/setup`, enter the code, and keep the recovery codes somewhere safe. The emails that the rehearsal
flagged are waiting on the page: mark each one Safe or Block.

## 6. The weekly issue (optional)

Fill in `reading:` in `config.yaml` with `enabled: false`, then make one issue by hand. It should cost about ten cents and sends nothing:

```
docker compose up -d --build
docker compose exec worker python -m maildesk issue
```

Read it. If it was worth your time, set `enabled: true` for an issue every week and `announce: true` for a message with its link,
then `docker compose restart`. It stores the text of the newsletters you list in the database, so your backups hold them too.

## Later

- Update: `git pull && docker compose up -d --build`
- Logs: `docker compose logs --tail 50 worker`
- Pause: `docker compose stop worker`
- Add a device: run the `code` command again
- Back up: the database is the Docker volume `maildesk_data`
