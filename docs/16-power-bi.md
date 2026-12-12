# 16 – Reporting extract and Power BI

**Implemented.** The supported extract is the versioned API. OEE arithmetic stays in `engines/oee` (definition `OEE_V1`). Home, the trend export, and this guide all read that definition. There is no `reporting` schema of views.

Power BI uses the exported fraction. A blank numerator stays blank. A Power BI measure that multiplies Availability, Performance, and Quality, or that rebuilds those figures from raw minutes and counts, is outside this contract.

The application works with the reporting database role unused. Leave `DB_REPORTING_PASSWORD` empty. The Compose file does not publish port 5432. This guide does not ask you to open it.

Sign-in is the same as Home. A supervisor or an administrator can download. An operator cannot. A call with no session returns 401.

Examples below use Example Site. They are synthetic. They are not a factory's records.

## What you can take out

| Read | HTTP | Grain | OEE |
|---|---|---|---|
| Home | `GET /api/v1/export/home/` | One row per group, then `row_role=total` | Copied from Home. The total row is the total on the screen for the same `period`, `department`, and `area` |
| Trends | `GET /api/v1/export/charts/` | One row per time slice | Copied from the trend. Recorded downtime and scrap stay on the screen and are not added into these rows |
| Events | `GET /api/v1/export/events/` | One recorded event | None. Upsert by `id`. This file is not an OEE total |
| Stations | `GET /api/v1/export/stations/` | One workstation | Lookup for `station_id` on events |
| Products | `GET /api/v1/export/products/` | One catalogue item | Lookup for `product_id` on events |
| Reasons | `GET /api/v1/export/reasons/` | One reason code | Lookup for `reason_id` on events |
| Jobs | `GET /api/v1/export/jobs/` | One production job | Lookup for `job_id` on events |

`format=json` is the default. `format=csv` is the same read as a spreadsheet. JSON and CSV for one filter carry the same `definition` value, `OEE_V1`.

Filters match Home: `period` is `today` (the default), `current_shift`, or `last_7_days`. `department` and `area` take the same ids as the screen, including `none` for a workstation with no department or no assembly area. Trends also take `workstation`.

On Home, **Download CSV** uses the period and the drill-down already on the screen. On Dashboard → Trends and losses, **Download CSV** uses that period and workstation. The units / % / cost switch changes the screen only. The file contains the counts, the OEE fraction, and the cost amounts together, each taken from the same Home payload.

A missing figure is an empty cell. It is not 0.

```csv
contract,definition,period,row_role,name,output,oee_available,oee_numerator,oee_denominator,oee_reason
versioned_api,OEE_V1,today,total,Example Site,10,true,4,5,
```

That row is an illustration of the columns for Example Site, Bench 1, on a day the engine could score. The numbers are the engine's numerator and denominator for that illustration. Power BI shows `oee_numerator` and `oee_denominator`. When `oee_available` is `true`, a visual may divide those two exported numbers to place a percentage on a chart. When it is `false`, the visual stays blank and can show `oee_reason`.

Use the `total` row for the filtered total. The group rows are the lines above that total. Adding the group rows to the total row counts the same work twice.

## Incremental events

Event extraction uses the watermark in `apps/reporting/watermark.py`. A transaction that commits late waits for the next extract. It is not skipped. The batch is ordered by recording `sequence` only inside that closed window.

```sh
docker compose exec backend python manage.py export --dataset events --format json
```

The JSON body has `watermark` and `upsert_key` (`id`). Store the watermark and pass it next time:

```sh
docker compose exec backend python manage.py export --dataset events --format json --since "<watermark>"
```

CSV writes the same rows to stdout and the next token on stderr as `watermark <token>`. The HTTP response also sends `X-Export-Watermark`. An empty batch still returns the next token, so keep the token from JSON or from that header when the file has no rows.

After a restore, `scripts/restore.sh` rotates the watermark generation. The next call with an old token returns 409 `watermark_epoch_changed` (the command exits with an error that says to reload). Drop the previous copy and run the extract again with no `--since`. Upsert by `id` so the reload replaces rows the restored database no longer holds.

Event columns are the recorded event: id, type, time, sequence, txid, site, workstation, job, product, operation, assembly area, quantity, quantity category, reason, supersedes, and source. They do not include an OEE figure. Do not add event quantities to the Home total. Home already counted processed output once.

## Power BI Desktop

1. Sign in to Shoestring as a supervisor. On Home, set the period and drill down, then press **Download CSV**.
2. In Power BI Desktop, choose **Get data → Text/CSV** and open that file.
3. Build the visual from `oee_numerator`, `oee_denominator`, and `oee_available` on the row whose `row_role` is `total`.
4. For a fresh copy later, download again or run the command and replace the file. Home is a full read of the filter, not an incremental watermark.

```sh
docker compose exec backend python manage.py export \
  --dataset home --format csv --period today > example-site-home.csv
```

The command calls the same function as the download. `--department` and `--area` take the same values as the screen.

Power BI Service scheduled refresh needs a copy of the file that the gateway PC can read (a USB stick or a folder you already share). It does not need a connection to PostgreSQL. The reporting role can read production tables and cannot insert, update, or delete. Pointing Power BI at those tables would invite a second OEE formula, so this install does not use that path.

## A script that already has a session

## Direct scheduled refresh with a read-only API token

Power BI Service can refresh on a schedule when the on-premises data gateway calls the same versioned export URLs over HTTPS. Set a long random token in the environment, restart the backend, and pass it on every request. The token grants read-only access to `GET /api/v1/export/*` only. It does not sign you into Django admin or the rest of the API.

```sh
# In .env on the server (generate once: openssl rand -hex 32)
EXPORT_API_TOKEN=<your-hex-token>

docker compose up -d --force-recreate backend
```

Use `Web.Contents` with a header. Replace the base URL with the HTTPS address your gateway reaches (the same origin operators use).

```powerquery
let
    Base = "https://oee.example.internal:8443/api/v1/export/",
    Token = "<your-hex-token>",
    Events = Json.Document(
        Web.Contents(
            Base & "events/?format=json",
            [Headers = [#"Authorization" = "Bearer " & Token]]
        )
    ),
    Stations = Json.Document(
        Web.Contents(
            Base & "stations/?format=json",
            [Headers = [#"X-Export-Token" = Token]]
        )
    )
in
    Events
```

Dimension lookups for a star schema:

| Fact | Dimension | Relationship |
|---|---|---|
| `events[station_id]` | `stations[id]` | many-to-one |
| `events[product_id]` | `products[id]` | many-to-one |
| `events[reason_id]` | `reasons[id]` | many-to-one |
| `events[job_id]` | `jobs[id]` | many-to-one |

Load `stations`, `products`, `reasons`, and `jobs` the same way (JSON or CSV). Relate them in Power BI **Model** view on those id columns. OEE totals still come from `home` or `charts`, not from events.

Incremental events work as before: read `watermark` from JSON (or `X-Export-Watermark`) and call `events/?since=<watermark>&format=json`.

## A script that already has a session

The HTTP reads require the Home login unless a valid export token is set. Anonymous calls without that token return 401. A script that has already signed in as a supervisor can request:

`GET /api/v1/export/home/?format=json&period=today`

`GET /api/v1/export/charts/?format=csv&period=last_7_days`

`GET /api/v1/export/events/?format=json&since=<watermark>`

The OpenAPI document at `/api/v1/docs/` lists the parameters. Log in first.
