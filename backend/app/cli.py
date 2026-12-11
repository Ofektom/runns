"""Operational commands.

python -m app.cli seed
python -m app.cli import-geo FILE.geojson   # zones and market geofences
python -m app.cli import-prices FILE.csv    # price index (name, aliases, unit, price_itam, price_akpan_andem)
python -m app.cli admin reset-totp --email someone@example.com
python -m app.cli backup                 # same code path as the nightly task
python -m app.cli cleanup                # same code path as daily maintenance
python -m app.cli r2 latest              # print the newest backup key
python -m app.cli r2 get KEY -           # stream an object to stdout (restore drills)
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from app.core.config import get_settings
from app.core.db import dispose_engine, get_sessionmaker
from app.core.logging import configure_logging


async def _seed_settings_only() -> int:
    """Insert settings missing from the table; never change a value (the container start, 4B 0.5)."""
    from app.catalog.seed import seed_missing_settings

    async with get_sessionmaker()() as session:
        added = await seed_missing_settings(session)
    print(f"Settings seed: {added} missing settings added.")
    return 0


async def _seed() -> int:
    from app.catalog.seed import run_seed

    settings = get_settings()
    async with get_sessionmaker()() as session:
        report = await run_seed(session, settings)
    print(
        f"Seed complete: {report.settings_added} settings, {report.fee_rules_added} fee rules, "
        f"{report.markets_added} markets, {report.zones_added} zones, "
        f"{report.sample_items_added} [SAMPLE] price-index items, {report.sample_agents_added} [SAMPLE] agents added."
    )
    for note in report.notes:
        print(note)
    if report.owner_created:
        print(f"\nOwner admin created: {report.owner_email}")
        print("Add this to an authenticator app now. It is shown only once.")
        print(f"  Enrolment URI: {report.otpauth_uri}")
        print(f"  Secret:        {report.totp_secret}")
        print("Two-step sign-in is switched on after the first successful code at /admin/sign-in.")
    elif report.owner_email:
        print(f"Owner admin {report.owner_email} already exists (unchanged).")
    return 0


async def _import_geo(path: str) -> int:
    import json
    from pathlib import Path

    from app.catalog.import_geo import GeoImportError, import_geojson

    try:
        doc = json.loads(Path(path).read_text())  # noqa: ASYNC240 (a one-off CLI read)
        async with get_sessionmaker()() as session:
            report = await import_geojson(session, doc)
    except (GeoImportError, OSError, ValueError) as exc:
        print(f"import-geo failed: {exc}", file=sys.stderr)
        return 1
    print(
        f"Geo import: {report.zones_added} zones added, {report.zones_updated} updated; "
        f"{report.markets_added} markets added, {report.markets_updated} updated; {report.unchanged} unchanged."
    )
    return 0


async def _osm_doc(file: str | None, query_for: str) -> object:
    """Overpass JSON from FILE (offline, tests) or fetched once for the active zones' box."""
    import json
    from pathlib import Path

    from sqlalchemy import text

    from app.catalog import osm

    if file:
        return json.loads(Path(file).read_text())  # noqa: ASYNC240 (a one-off CLI read)
    async with get_sessionmaker()() as session:
        box = (
            await session.execute(
                text(
                    "SELECT ST_YMin(e), ST_XMin(e), ST_YMax(e), ST_XMax(e) "
                    "FROM (SELECT ST_Extent(area) AS e FROM zones WHERE is_active) x"
                )
            )
        ).one()
    if box[0] is None:
        raise ValueError("no active zone: run make seed or make import-geo first")
    bbox = osm.Bbox(*(float(v) for v in box))
    settings = get_settings()
    if query_for == "markets":
        return await osm.fetch(settings.overpass_url, osm.markets_query(bbox), timeout_seconds=180.0)
    elements: list[object] = []
    for query in osm.places_queries(bbox):
        doc = await osm.fetch(settings.overpass_url, query, timeout_seconds=180.0)
        elements.extend(doc.get("elements", []))
    return {"elements": elements}


async def _import_markets(file: str | None) -> int:
    from app.catalog import osm
    from app.catalog.config_store import load_settings
    from app.catalog.registry import import_osm_markets

    try:
        doc = await _osm_doc(file, "markets")
        features = osm.parse_elements(doc)  # type: ignore[arg-type]
        async with get_sessionmaker()() as session:
            radius = (await load_settings(session)).get_int("markets.default_radius_m")
            report = await import_osm_markets(session, features, radius)
            await session.commit()
    except (OSError, ValueError) as exc:
        print(f"import-markets failed: {exc}", file=sys.stderr)
        return 1
    print(
        f"Markets import: {report.added} candidates added as pending, {report.skipped_known} already known, "
        f"{report.skipped_near} next to an existing market. Verify them in the admin Markets page."
    )
    return 0


async def _import_places(file: str | None) -> int:
    from app.catalog import osm
    from app.catalog.places import import_osm_places

    try:
        doc = await _osm_doc(file, "places")
        features = osm.parse_elements(doc)  # type: ignore[arg-type]
        async with get_sessionmaker()() as session:
            report = await import_osm_places(session, features)
            await session.commit()
    except (OSError, ValueError) as exc:
        print(f"import-places failed: {exc}", file=sys.stderr)
        return 1
    print(f"Places import: {report.added} added, {report.updated} refreshed, {report.unchanged} kept (admin-edited).")
    return 0


async def _import_prices(path: str) -> int:
    from pathlib import Path

    from app.catalog.price_import import PriceImportError, import_csv

    try:
        content = Path(path).read_bytes()  # noqa: ASYNC240 (a one-off CLI read)
        async with get_sessionmaker()() as session:
            report = await import_csv(session, content)
    except (PriceImportError, OSError, UnicodeDecodeError) as exc:
        print(f"import-prices failed: {exc}", file=sys.stderr)
        return 1
    print(
        f"Price import: {report.rows} rows; {report.items_added} items added, {report.items_updated} updated; "
        f"{report.observations_added} prices added."
    )
    return 0


async def _reset_totp(email: str) -> int:
    from app.admin import audit
    from app.auth import service

    async with get_sessionmaker()() as session:
        admin = await service.get_by_email(session, email)
        if admin is None:
            print(f"No admin with email {email}.", file=sys.stderr)
            return 1
        admin.totp_secret_enc = None
        admin.totp_enabled_at = None
        admin.totp_last_step = None
        admin.session_version += 1
        audit.record(
            session, "admin.totp_reset", actor_label="system:cli", entity_type="admin_user", entity_id=admin.id
        )
        await session.commit()
    print(f"Two-step sign-in reset for {email}. They enrol again at their next sign-in.")
    return 0


def _backup() -> int:
    from app.ops.backup import run_backup

    result = run_backup()
    print(f"Backup uploaded: {result.key} ({result.size_bytes} bytes in {result.seconds}s, pruned {result.pruned})")
    return 0


async def _cleanup() -> int:
    from app.jobs.app import job_app
    from app.ops import maintenance

    async with job_app.open_async():
        result = await maintenance.run()
    print(f"Maintenance done. Database size: {result.db_size_bytes / 1048576:.1f} MB")
    return 0


_MAP_TYPES = {".json": "application/json", ".pmtiles": "application/octet-stream", ".pbf": "application/x-protobuf",
              ".png": "image/png"}  # fmt: skip


def _map_upload(directory: str) -> int:
    """Upload map/<name>/ (tiles, style, fonts, sprites) to <name>/ in the public map bucket,
    never the backups bucket. Large tile files go up in parts (boto3 multipart)."""
    from pathlib import Path

    import boto3

    settings = get_settings()
    root = Path(directory)
    name = root.name
    if not (root / f"{name}.pmtiles").exists() or not (root / "style.json").exists():
        print("map-upload: run make map-tiles first", file=sys.stderr)
        return 1
    if settings.s3_bucket_map == settings.s3_bucket_backups:
        print("map-upload: S3_BUCKET_MAP must not be the backups bucket", file=sys.stderr)
        return 1
    from boto3.s3.transfer import TransferConfig
    from botocore.config import Config

    s3 = boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        region_name=settings.s3_region,
        aws_access_key_id=settings.s3_access_key_id.get_secret_value(),
        aws_secret_access_key=settings.s3_secret_access_key.get_secret_value(),
        # Home connections drop: retry each request, and send big files in small parts.
        config=Config(retries={"max_attempts": 10, "mode": "adaptive"}, connect_timeout=30, read_timeout=120),
    )
    transfer = TransferConfig(
        multipart_threshold=16 * 1024 * 1024, multipart_chunksize=16 * 1024 * 1024, max_concurrency=4
    )
    count = 0
    # The style goes last, so it never points at tiles that aren't fully uploaded yet.
    files = sorted((p for p in root.rglob("*") if p.is_file()), key=lambda p: (p.name == "style.json", str(p)))
    for path in files:
        key = f"{name}/" + path.relative_to(root).as_posix()
        extra = {
            "ContentType": _MAP_TYPES.get(path.suffix, "application/octet-stream"),
            "CacheControl": "public, max-age=86400",
        }
        for attempt in range(1, 4):
            try:
                s3.upload_file(str(path), settings.s3_bucket_map, key, ExtraArgs=extra, Config=transfer)
                break
            except Exception as exc:  # network drops after botocore's own retries
                if attempt == 3:
                    print(f"map-upload: {key} failed: {exc}", file=sys.stderr)
                    return 1
                print(f"map-upload: {key} failed, retrying ({attempt}/3)", file=sys.stderr)
        count += 1
    print(f"map-upload: {count} files to {settings.s3_bucket_map}/{name}/")
    return 0


def _r2(args: argparse.Namespace) -> int:
    from app.core.storage import s3_client
    from app.ops.backup import latest_backup_key

    settings = get_settings()
    if args.r2_command == "latest":
        key = latest_backup_key(settings)
        if key is None:
            print("No backups found.", file=sys.stderr)
            return 1
        print(key)
        return 0
    client = s3_client(settings)
    if args.dest == "-":
        client.download_fileobj(settings.s3_bucket_backups, args.key, sys.stdout.buffer)
        sys.stdout.buffer.flush()
    else:
        client.download_file(settings.s3_bucket_backups, args.key, args.dest)
    return 0


async def _with_engine(coro_fn: object) -> int:
    try:
        return await coro_fn  # type: ignore[misc, no-any-return]
    finally:
        await dispose_engine()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    seed = sub.add_parser("seed", help="load settings, fee rules, markets, zones and the owner admin")
    seed.add_argument("--settings-only", action="store_true", help="only add settings missing from the table")
    geo = sub.add_parser("import-geo", help="upsert zones and market geofences from GeoJSON")
    geo.add_argument("file")
    markets = sub.add_parser("import-markets", help="add OpenStreetMap marketplaces as pending candidates")
    markets.add_argument("--file", help="Overpass JSON to read instead of fetching")
    places = sub.add_parser("import-places", help="add OpenStreetMap roads, areas and landmarks for search")
    places.add_argument("--file", help="Overpass JSON to read instead of fetching")
    prices = sub.add_parser("import-prices", help="upsert the price index from CSV")
    prices.add_argument("file")
    admin = sub.add_parser("admin", help="admin account recovery")
    admin_sub = admin.add_subparsers(dest="admin_command", required=True)
    reset = admin_sub.add_parser("reset-totp", help="make an admin enrol TOTP again")
    reset.add_argument("--email", required=True)
    sub.add_parser("backup", help="stream a database backup to R2 now")
    sub.add_parser("cleanup", help="run daily maintenance now")
    mp = sub.add_parser("map-upload", help="upload the self-hosted Uyo map to the public map bucket")
    mp.add_argument("directory")
    r2 = sub.add_parser("r2", help="backup bucket helpers")
    r2_sub = r2.add_subparsers(dest="r2_command", required=True)
    r2_sub.add_parser("latest", help="print the newest backup key")
    get = r2_sub.add_parser("get", help="download an object ('-' streams to stdout)")
    get.add_argument("key")
    get.add_argument("dest")

    args = parser.parse_args(argv)
    settings = get_settings()
    # Logs go to stderr so `r2 get KEY -` can stream the object on stdout.
    configure_logging(settings.log_level, json=settings.app_env != "dev", stream=sys.stderr)

    if args.command == "seed":
        return asyncio.run(_with_engine(_seed_settings_only() if args.settings_only else _seed()))
    if args.command == "import-geo":
        return asyncio.run(_with_engine(_import_geo(args.file)))
    if args.command == "import-markets":
        return asyncio.run(_with_engine(_import_markets(args.file)))
    if args.command == "import-places":
        return asyncio.run(_with_engine(_import_places(args.file)))
    if args.command == "import-prices":
        return asyncio.run(_with_engine(_import_prices(args.file)))
    if args.command == "admin":
        return asyncio.run(_with_engine(_reset_totp(args.email)))
    if args.command == "backup":
        return _backup()
    if args.command == "cleanup":
        return asyncio.run(_with_engine(_cleanup()))
    if args.command == "map-upload":
        return _map_upload(args.directory)
    if args.command == "r2":
        return _r2(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
