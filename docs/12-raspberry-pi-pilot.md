# Raspberry Pi desk test

This is a first install of Shoestring OEE beside an existing Digital Shoestring ScrapMonitoring stack. It uses the same application as the default Compose file, with one extra file, `docker-compose.pi.yml`, so the trial has its own containers, network and database volume.

The target machine, as recorded, is a Raspberry Pi 5 with 2 GB of RAM, Debian 13 Trixie ARM64, Docker 29.10.1, Docker Compose v5.8.0, and about 43 GB free. These notes were not run on that Pi. Do not treat them as a hardware test. Do not add MQTT or Grafana. Use the fictional example site only.

ScrapMonitoring keeps running. Nothing in this guide stops, removes, or reconfigures its containers, volumes, or files. The commands name the project `shoestring-oee-pi`. Confirm that name in `docker compose ps` before you rely on a command. Do not run `docker compose` without that project name, and do not run `docker system prune`, `docker volume prune`, or `docker volume rm` against a volume you have not identified as `shoestring-oee-pi_pgdata`.

## Prerequisites

- The Pi already has Docker Engine 29.10.1 and the Docker Compose plugin v5.8.0 (`docker compose version` prints `v5.8.0`).
- Your user can run `docker`. The project is a git checkout of this repository, in its own directory, not inside the ScrapMonitoring directory.
- Ports already in use, which this install must not take: 80 (user input), 8086 (InfluxDB), 3000 (Grafana), 8001 (the reasons database), 1883 and 9001 (Mosquitto).
- About 43 GB free is enough for the images and a small database. Backups should not be the only copy on the SD card.

Check the recorded versions and the free space before installing:

```sh
docker --version
docker compose version
df -h /
docker ps --format 'table {{.Names}}\t{{.Ports}}\t{{.Status}}'
```

Leave every container that is already listed running.

## What the Pi profile changes

`docker-compose.yml` is unchanged as the default install. `docker-compose.pi.yml` is an optional second file. Together they set:

| Item | Desk test |
|---|---|
| Compose project | `shoestring-oee-pi` |
| Database volume | `shoestring-oee-pi_pgdata`, created for this project only |
| PostgreSQL | Not published. 384 MB limit, 64 MB shared memory, `shared_buffers=64MB`, `max_connections=20` |
| Django | Not published. 320 MB limit, `GUNICORN_WORKERS=1`, `GUNICORN_THREADS=2` |
| nginx | The only published port. 64 MB limit. Bound to `127.0.0.1` |
| Web port | `8088` for this test, so it stays off the ports listed above |
| One-shot setup | `db-init` 64 MB, `migrate` 256 MB. They exit when finished |
| Extra services | None. No MQTT broker and no Grafana |

The three long-running containers are capped at about 768 MB together, so Debian and ScrapMonitoring keep the rest of the 2 GB. A container that passes its limit is stopped by Docker. That is preferable to letting this trial push the Pi into swap. Do not raise the worker count on this machine.

HTTPS is unchanged and optional. Leave it off for the first test. The overlay is still `docker-compose.tls.yml`, added only after this localhost test works.

## Environment

From the repository directory:

```sh
scripts/generate-env.sh
```

If `.env` already exists, the script refuses to overwrite it. Do not point it at another project's `.env`.

Then set these values in `.env`. Leave the generated passwords as they are.

```sh
HTTP_BIND=127.0.0.1
HTTP_PORT=8088
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
DJANGO_CSRF_TRUSTED_ORIGINS=http://127.0.0.1:8088
GUNICORN_WORKERS=1
GUNICORN_THREADS=2
```

`HTTP_BIND=127.0.0.1` means a browser on another computer cannot open the site. That is the first test. Do not set `0.0.0.0` yet.

Put the project name and the file list in the same `.env` so backup, restore and the smoke test use this stack rather than the default name `shoestring-oee`:

```sh
COMPOSE_PROJECT_NAME=shoestring-oee-pi
COMPOSE_FILE=docker-compose.yml:docker-compose.pi.yml
```

`COMPOSE_FILE` must not include `docker-compose.tls.yml` until you choose HTTPS later.

## Install and start

Still in the repository directory:

```sh
docker compose -p shoestring-oee-pi config --quiet
docker compose -p shoestring-oee-pi up -d --build --wait
docker compose -p shoestring-oee-pi ps
```

`config --quiet` fails if the files do not merge. `ps` must show only names starting with `shoestring-oee-pi`. PostgreSQL and the API have no host port. nginx shows `127.0.0.1:8088->8080/tcp`.

If a name does not start with `shoestring-oee-pi`, stop and check `COMPOSE_PROJECT_NAME` before any further command.

## Browser access

On the Pi, open `http://127.0.0.1:8088`. The health checks are:

```sh
curl -fsS http://127.0.0.1:8088/healthz
curl -fsS http://127.0.0.1:8088/api/v1/health/
```

The second line includes `"database":"ok"`.

Create two people and load the fictional example site. The passwords are prompted; they are not written in the command.

```sh
docker compose -p shoestring-oee-pi exec backend python manage.py create_user desk-sup --role supervisor
docker compose -p shoestring-oee-pi exec backend python manage.py create_user desk-op --role operator
docker compose -p shoestring-oee-pi exec backend python manage.py load_example_site
```

`load_example_site` adds Example Site, cells, products, operations, and generic pause, scrap and rework reasons. It does not add a customer's factory.

1. Sign in at `http://127.0.0.1:8088/django-admin/` as `desk-sup`. Add one production job: number `PI-DESK-1`, product Widget A100, operation Final assembly, mode Batch, planned quantity 10, workstation Line A1 bench (ST-01). Sign out.
2. Sign in at `http://127.0.0.1:8088/operator` as `desk-sup`. Choose **Line A1 bench (ST-01)** if the screen asks. Sign out. The workstation is stored in that browser.
3. Sign in as `desk-op`. Find `PI-DESK-1`. Press **Start**, then **Record quantity**, enter 4, and save. The progress reads `4 of 10`.
4. Open **Quality**. Record first-pass accepted 3. Record scrap 1 with reason Damaged component and confirm it. Scrap does not change the processed total. Unclassified stays 0. Sign out.

Processed quantity is still 4. The quality record is not a correction, and it cannot be edited.

## Prove the data is still there

Restart only this project, then read the same job.

```sh
docker compose -p shoestring-oee-pi restart
docker compose -p shoestring-oee-pi up -d --wait
docker compose -p shoestring-oee-pi exec backend python manage.py shell -c \
  "from apps.jobs.models import ProductionJob; j=ProductionJob.objects.get(job_number='PI-DESK-1'); print(j.state.processed_total, j.state.status)"
```

The printed total is `4` and the status is `IN_PROGRESS`. Sign in again as `desk-op` and confirm `4 of 10` and scrap `1`.

`scripts/smoke-test.sh` checks health, sign-in and the front door through nginx. Run it only while `COMPOSE_PROJECT_NAME=shoestring-oee-pi` is set, so it does not talk to another project:

```sh
scripts/smoke-test.sh
```

## Backup

`scripts/backup.sh` uses whatever `docker compose` selects. With the two lines in `.env`, that is `shoestring-oee-pi`. Write the dump somewhere other than the SD card when a USB disk or a share is mounted. A folder on the Pi only proves you can make a dump; it does not survive a card failure.

```sh
scripts/backup.sh /mnt/usb/oee-backups --keep 2
scripts/verify-backup.sh /mnt/usb/oee-backups/shoestring-oee-YYYYMMDDTHHMMSSZ.dump
```

Use the file name the backup command printed. The dump is a consistent snapshot while the application is running.

Restore replaces this project's database. It does not touch another project's database. Run it only with the same `COMPOSE_PROJECT_NAME`:

```sh
scripts/restore.sh /mnt/usb/oee-backups/shoestring-oee-YYYYMMDDTHHMMSSZ.dump --yes
```

After a restore, sign in and check `PI-DESK-1` again. Events recorded after the backup are gone. That is what a restore does.

## Shutdown

Stop this trial and keep its database:

```sh
docker compose -p shoestring-oee-pi stop
```

Start it again later with:

```sh
docker compose -p shoestring-oee-pi up -d --wait
```

`docker compose -p shoestring-oee-pi down` removes this project's containers and network and leaves the volume `shoestring-oee-pi_pgdata` in place. The next `up` uses that volume.

## Troubleshooting

**The web port is taken.** `frontend` fails with an address already in use. Pick another free port that is not 80, 8086, 3000, 8001, 1883 or 9001. Change `HTTP_PORT` and `DJANGO_CSRF_TRUSTED_ORIGINS`, then `docker compose -p shoestring-oee-pi up -d`. Do not stop the program that already holds one of those ports.

**The Pi is short of memory.** `docker stats` shows a container near its limit, or the kernel log mentions an out-of-memory kill. Leave the limits in `docker-compose.pi.yml` as they are. Do not add workers, Mosquitto, Grafana, or InfluxDB to this project. Stop this trial with `docker compose -p shoestring-oee-pi stop` if the machine is unusable. Leave every other container running.

**Sign-in returns 403.** `DJANGO_CSRF_TRUSTED_ORIGINS` must be `http://127.0.0.1:8088` when the port is 8088, including `http://` and the port.

**`ps` shows a different project.** The command was not limited to `shoestring-oee-pi`. Stop. Do not run `down` until `docker compose -p shoestring-oee-pi ps` lists only this trial.

**Two sites.** `load_example_site` beside a site you already created makes the production API refuse commands until one site is removed. On a fresh trial database there is only Example Site.

## Rollback

Rollback removes this trial only.

```sh
docker compose -p shoestring-oee-pi down
```

The volume remains, so a later `up` brings the same database back. To delete this trial's data as well, and only that volume:

```sh
docker volume rm shoestring-oee-pi_pgdata
```

Run that only after `down`, and only if `docker volume ls` shows that exact name. Do not remove any other volume. ScrapMonitoring and any other Compose project stay as they were.

## HTTPS later

After the localhost test, tablets still need HTTPS before the site is opened on the network. Add the existing overlay. Do not publish port 80, and do not use the occupied ports. For example `HTTPS_PORT=8443` and `TLS_REDIRECT_PORT=:8443`, and keep `HTTP_PORT=8088`:

```sh
COMPOSE_FILE=docker-compose.yml:docker-compose.pi.yml:docker-compose.tls.yml
```

Certificate files and the rest of the steps are in [08 §2.4](08-admin-configuration-guide.md#24-setting-up-https-optional--implemented). Changing `HTTP_BIND` to `0.0.0.0` is a later decision, after HTTPS works. It is not part of this desk test.

## What was not checked

A physical Raspberry Pi was not used for the checks in this document. Docker Compose v5.8.0 was not the version on the machine that ran the repository checks. Target Learning and OEE were not started. There is still no way to correct a quality record. The site operator later reported a hardware desk test; that report is recorded in [15](15-remaining-development-roadmap.md) and is not a result of these steps or of CI. A physical barcode scanner remains not tested.

## Protecting the SD card

An SD card wears out with writes, so the Pi profile keeps routine writes down. Nothing
here turns off PostgreSQL durability: `fsync` and `synchronous_commit` stay on.

| Area | What the Pi profile does |
|---|---|
| Idle-gap alerts | The `alerts` loop updates an alert only when its values changed. A pass where nothing changed writes no rows. |
| Old alerts | Idle-gap alerts whose shift ended more than about 48 hours ago (gap day 4 or more days back) are closed once as stale and no longer rescanned. They leave the bell and the Home card, but the gap stays unexplained and visible in the supervisor queue. |
| Retention | Once a day the same loop deletes notifications that are read, resolved or stale and older than `NOTIFICATION_RETENTION_DAYS` (default 90, `0` keeps them). Unread alerts that are still open are kept. |
| Alerts log | The loop writes to stdout only when it created, resolved, closed or purged something, and the heartbeat file is in `/tmp`, which is tmpfs. |
| Container logs | Every service uses the `local` log driver, capped at 3 files of 5 MB. |
| PostgreSQL | `wal_compression=on`, `checkpoint_timeout=15min`, `checkpoint_completion_target=0.9`, `max_wal_size=1GB`, `min_wal_size=256MB`, no statement logging, `log_min_messages=warning`. |
| API access log | The backend runs `gunicorn-quiet`, so there is no per-request access log line. Errors still go to stderr. |
| Polling | Bell, Home card, operator live view, dashboards and Andon polling only read. Sessions are stored in the database but saved only when they change (`SESSION_SAVE_EVERY_REQUEST` is off), and there is no last-seen update per request. |

Still written on every request: the nginx access log, one line per request to stdout,
which Docker stores under its capped log. Turn it off only if you do not need it.

On the Pi host, these help as well:

- Mount the root filesystem with `noatime` (or `relatime`) in `/etc/fstab`, so reads do not write access times.
- Put `/var/log` in RAM with `log2ram`, or mount it as `tmpfs`. Logs are then lost on reboot, so keep anything you need for diagnosis elsewhere.
- Prefer a high-endurance (industrial) SD card, or boot from a USB SSD, which lasts much longer under database writes.
- Keep regular backups (`scripts/backup.sh`) on another device, whatever storage you use.

## Idle-gap alerts service

From the supervisor-alerts release the stack has one more long-running container, `alerts`. It uses the backend image and the same runtime database role, checks for unexplained idle gaps every 60 seconds, and writes in-app notifications. `docker-compose.pi.yml` caps it at 160 MB. No new `.env` value is needed; `IDLE_ALERT_INTERVAL_SECONDS` is optional (default 60). Update with `git pull && docker compose up -d --build`; check it with `docker compose ps alerts` (healthy) and `docker compose logs --tail 5 alerts`.
