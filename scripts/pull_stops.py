"""
Pull the full list of current California GTFS stops, minus stops we shouldn't
consider: the 511 regional aggregator's duplicate copies and rail-only stations.

Two sources, unioned:
  - mart_gtfs_rollup.fct_monthly_scheduled_stops — every stop that had
    scheduled service in the latest COMPLETE month (the in-progress month drops
    any feed with a processing hiccup — it silently lost NCTD in Sept 2026).
    These rows carry route_types and arrivals; served_in_month = True.
  - mart_gtfs_schedule_latest.dim_stops_latest — stops in the current extract
    that the rollup month lacks: unserved stops.txt entries, station records
    (location_type 1/2), and feeds missing from the rollup. served_in_month =
    False; no route_types/arrivals.

Each row also carries location_type / parent_station / wheelchair_boarding and
a customer_facing flag (from dim_provider_gtfs_data — the same scope the
"latest public facing gtfs stops" Metabase question filters on; we carry it as
a column instead of filtering, pending the registry-scope decision).

Exclusions:
  - feed "Bay Area 511 Regional Schedule": the aggregate feed re-publishing every
    Bay Area operator's stops; each operator also appears via its own
    per-operator 511 feed, so these rows are duplicates. (A handful of stops
    that only exist in the regional feed are dropped too — first-pass tradeoff.)
    Excluded by name, not by its Combined Regional Feed flag, because the other
    combined feed (VCTC GMV) is Ventura County's best source and must stay.
  - Regional Precursor Feeds: an operator's direct feed that MTC 511 (or VCTC)
    ingests and re-publishes — the same network twice, often with renamed stop
    ids (VTA 3022 -> 511's 63022), which the exact-duplicate filter can't
    catch. A precursor is kept when it's the operator's only feed in the pull
    (e.g. Santa Cruz METRO).
  - rail-only stops: route_types within {0 tram/light rail, 1 subway, 2 rail} —
    stations, not curbside stops. Stops also served by bus are kept.
  - non-boardable records: GTFS location_type 1 (station), 2 (entrance/exit),
    3 (generic node), 4 (boarding area). Structural nodes from the current
    extract (all unserved), not curbside stops; without this they leak into
    bus groups and get picked as canonical primaries (e.g. a BART station
    entrance). Rail station hierarchy is handled separately (issue C17).
  - exact duplicates: the same stop (identical stop_id + name + coordinates)
    published under two dataset names for one operator (e.g. a legacy feed and
    its vendor replacement, both without an analysis_name mapping). One row is
    kept, preferring the properly mapped agency label.

Two stages, so iterating on the cleaning logic never re-hits BigQuery:
  1. pull  — the raw query result is saved untouched to stops_raw_<YYYY_MM>.parquet
  2. process — exclusions/dedupe run on the raw file, writing stops_<YYYY_MM>.csv
     plus .gpkg (QGIS + ArcGIS Pro) and .fgb (FlatGeobuf)
If a raw parquet already exists, the script just reprocesses it; --refresh forces
a new BigQuery pull.

Requires `gcloud auth application-default login` (cal-itp-data-infra).

  uv run scripts/pull_stops.py             # pull only if no raw file, then process
  uv run scripts/pull_stops.py --refresh   # force a fresh pull
"""

import argparse
from pathlib import Path

import geopandas as gpd
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
# Official CDEGIS state boundary (gis.data.ca.gov), vendored from
# transit-amenity-atlas/stop_ids/ref_data. Used to screen out the out-of-state
# stops that national/cross-border carriers publish (FlixBus/Greyhound, Amtrak,
# Oregon POINT, NV-side Tahoe, AZ-side Yuma, ...).
CA_BOUNDARY = REPO_ROOT / "ref_data" / "California_State_Boundary.geojson"
# Keep stops within this distance of the boundary: border-town curbs, piers and
# ferry landings sit meters outside the land polygon but belong to CA service.
CA_CLIP_BUFFER_M = 500.0

TABLE = "cal-itp-data-infra.mart_gtfs_rollup.fct_monthly_scheduled_stops"
TABLE_DATASETS = "cal-itp-data-infra.mart_transit_database.dim_gtfs_datasets"
TABLE_PROVIDERS = "cal-itp-data-infra.mart_transit_database.dim_provider_gtfs_data"
TABLE_LATEST = "cal-itp-data-infra.mart_gtfs_schedule_latest.dim_stops_latest"

EXCLUDE_FEEDS = {"Bay Area 511 Regional Schedule"}
RAIL_ROUTE_TYPES = {"0", "1", "2"}

# Stopgap agency labels for the 41 datasets whose analysis_name is blank in the
# transit database (as of Sept 2026). Derived from the warehouse's own org links
# (dim_provider_gtfs_data.organization_name), and where the operator's OTHER
# feed already has an analysis_name, matched to that exact string so the labels
# merge. The smarter fix, in preference order:
#   (a) get analysis_name filled in the Airtable transit database for these
#       datasets — it flows to dim_gtfs_datasets automatically and this dict
#       can be deleted; or
#   (b) label by organization_name via dim_provider_gtfs_data
#       (schedule_gtfs_dataset_key join, _is_current). Reviewed Sept 2026: every
#       feed in the pull has a current org link, so this self-heals as new
#       feeds appear — but 11 feeds link to >1 org (consolidated feeds like
#       Humboldt/Sacramento/VCTC GMV/Flixbus) and need an analysis_name
#       fallback, and the precursor guard below must then key on org rather
#       than label (mixed org/analysis_name labels diverge for pairs like the
#       Sonoma precursor vs its 511 subfeed, letting duplicates back in).
# Separately, dim_organizations.public_currently_operating is a possible SCOPE
# filter, not a labeling fix: ~20 feeds in the pull belong to orgs marked not
# publicly operating (university shuttles — Stanford, UC*, CSULB, Pepperdine,
# USD — private TMAs, FlixBus/Greyhound, cruise/ferry operators). Whether those
# stops belong in the AB 1599 registry is an open question for Caltrans; if
# not, it's a one-line filter via the dim_provider_gtfs_data organization join.
ALIASES = {
    "AC Transit Schedule": "Alameda-Contra Costa Transit District",
    "Basin Transit GMV Schedule": "Basin Transit",
    "Bay Area 511 Emery Express Schedule": "Quarterra Living Inc",
    "Bulldog Express PassioGo Schedule": "Fresno State University",
    "CSULB Shuttle PassioGo Schedule": "California State University Long Beach",
    "Clovis PassioGo Schedule": "City of Clovis",
    "Commute.org Schedules": "Commute.org and Menlo Park Community Shuttles Schedule",
    "County Connection Schedule": "Central Contra Costa Transit Authority",
    "Dana Point Trolley PassioGo Schedule": "City of Dana Point",
    "Desert Roadrunner GMV Schedule": "Palo Verde Valley Transit Agency",
    "Emery Go-Round TripShot Schedule": "Emeryville Transportation Management Agency",
    "Gold Coast Schedule": "Ventura County (VCTC, Gold Coast, Cities of Camarillo, Moorpark, Ojai, Simi Valley, Thousand Oaks)",
    "Golden Gate Bridge Schedule": "Golden Gate Bridge, Highway and Transportation District",
    "LAX Shuttles Schedule": "Los Angeles World Airports",
    "Long Beach Transit Water Taxis GTFS Schedule": "Long Beach Transit",
    "MVGO Schedule": "Mountain View Transportation Management Association",
    "Merced GMV Schedule": "Transit Joint Powers Authority for Merced County",
    "Moorpark Schedule": "Ventura County (VCTC, Gold Coast, Cities of Camarillo, Moorpark, Ojai, Simi Valley, Thousand Oaks)",
    "Mountain Transit GMV Schedule": "Mountain Area Regional Transit Authority",
    "Mountain View Community Shuttle Schedule": "City of Mountain View",
    "Peppedine University Shuttles Schedule": "Pepperdine University",
    "Ridgecrest Schedule": "City of Ridgecrest",
    "SCVTA Schedule": "Santa Clara Valley Transportation Authority",
    "Santa Rosa CityBus GMV Schedule": "City of Santa Rosa",
    "Simi Valley Schedule": "Ventura County (VCTC, Gold Coast, Cities of Camarillo, Moorpark, Ojai, Simi Valley, Thousand Oaks)",
    "SolTrans Schedule": "Solano Transportation Authority",
    "Sonoma County Transit Schedule": "Sonoma County Transit Schedule",
    "Sonoma Schedule": "Sonoma County Transit Schedule",
    "South San Francisco Schedule": "City of South San Francisco",
    "SunLine GMV Schedule": "SunLine Transit Agency",
    "Tahoe Transportation District GMV Schedule": "Tahoe Transportation District",
    "Thousand Oaks Schedule": "Ventura County (VCTC, Gold Coast, Cities of Camarillo, Moorpark, Ojai, Simi Valley, Thousand Oaks)",
    "Tri-Valley Wheels Schedule": "Livermore-Amador Valley Transit Authority",
    "University of San Diego Tram Services Schedule": "University of San Diego",
    "VCTC Intercity Schedule": "Ventura County (VCTC, Gold Coast, Cities of Camarillo, Moorpark, Ojai, Simi Valley, Thousand Oaks)",
    "Vacaville Schedule": "City of Vacaville",
    "Victor Valley GMV Schedule": "Victor Valley Transit Authority",
    "Vine GMV Schedule": "Napa Valley Transportation Authority",
    "Vine Schedule": "Napa Valley Transportation Authority",
    "WestCAT Schedule": "Western Contra Costa Transit Authority",
    "Yuba-Sutter PassioGo Schedule": "Yuba-Sutter Transit Authority",
}

# shared lookup CTEs: dataset name -> curated labels + flags
_LOOKUPS = f"""
name_map AS (
  SELECT
    name,
    ANY_VALUE(analysis_name) AS analysis_name,
    ANY_VALUE(base64_url HAVING MAX _valid_from) AS base64_url,
    ANY_VALUE(regional_feed_type HAVING MAX _valid_from) AS regional_feed_type
  FROM `{TABLE_DATASETS}`
  WHERE name IS NOT NULL
  GROUP BY name
),
customer_map AS (
  SELECT d.name, LOGICAL_OR(p.gtfs_service_data_customer_facing) AS customer_facing
  FROM `{TABLE_PROVIDERS}` p
  JOIN `{TABLE_DATASETS}` d
    ON d.key = p.schedule_gtfs_dataset_key AND d._is_current
  WHERE p._is_current
  GROUP BY d.name
)"""

SQL_MONTHLY = f"""
WITH latest_complete_month AS (
  SELECT MAX(month_first_day) AS m FROM `{TABLE}`
  WHERE month_first_day < DATE_TRUNC(CURRENT_DATE('America/Los_Angeles'), MONTH)
),
{_LOOKUPS}
SELECT
  COALESCE(nm.analysis_name, ms.name) AS analysis_name,
  ms.name                             AS feed_name,
  nm.regional_feed_type,
  cm.customer_facing,
  nm.base64_url,
  ms.stop_id,
  ms.stop_name,
  ms.stop_code,
  ms.stop_key,
  ST_Y(ms.pt_geom)                    AS stop_lat,
  ST_X(ms.pt_geom)                    AS stop_lon,
  ST_GEOHASH(ms.pt_geom, 7)           AS geohash_id_7,
  ST_GEOHASH(ms.pt_geom, 8)           AS geohash_id_8,
  ST_GEOHASH(ms.pt_geom, 9)           AS geohash_id_9,
  ms.location_type,
  ms.parent_station,
  ms.wheelchair_boarding,
  ms.route_type_array,
  ms.route_id_array,
  ms.total_stop_arrivals,
  ms.day_type,
  ms.month_first_day
FROM `{TABLE}` ms
JOIN latest_complete_month lm ON ms.month_first_day = lm.m
LEFT JOIN name_map nm ON ms.name = nm.name
LEFT JOIN customer_map cm ON ms.name = cm.name
"""

# the current extract: supplies unserved stops.txt entries, station records,
# and feeds absent from the rollup month; deduped against the rollup locally
SQL_LATEST = f"""
WITH dataset_names AS (
  SELECT base64_url, ANY_VALUE(name) AS name
  FROM `{TABLE_DATASETS}`
  WHERE _is_current AND base64_url IS NOT NULL
  GROUP BY base64_url
),
{_LOOKUPS}
SELECT
  COALESCE(nm.analysis_name, dn.name)  AS analysis_name,
  dn.name                              AS feed_name,
  nm.regional_feed_type,
  cm.customer_facing,
  ls.base64_url,
  ls.stop_id,
  ls.stop_name,
  ls.stop_code,
  ls.key                               AS stop_key,
  ST_Y(ls.pt_geom)                     AS stop_lat,
  ST_X(ls.pt_geom)                     AS stop_lon,
  ST_GEOHASH(ls.pt_geom, 7)            AS geohash_id_7,
  ST_GEOHASH(ls.pt_geom, 8)            AS geohash_id_8,
  ST_GEOHASH(ls.pt_geom, 9)            AS geohash_id_9,
  ls.location_type,
  ls.parent_station,
  ls.wheelchair_boarding
FROM `{TABLE_LATEST}` ls
JOIN dataset_names dn ON ls.base64_url = dn.base64_url
LEFT JOIN name_map nm ON dn.name = nm.name
LEFT JOIN customer_map cm ON dn.name = cm.name
"""

TABLE_STOP_TIMES = "cal-itp-data-infra.mart_gtfs.dim_stop_times"
TABLE_TRIPS = "cal-itp-data-infra.mart_gtfs.dim_trips"
TABLE_ROUTES = "cal-itp-data-infra.mart_gtfs.dim_routes"

# per-stop {route_id|direction_id} sets, keyed on (base64_url, stop_id), for
# direction-aware grouping: two nearby stops serving the same route in opposite
# directions are an across-the-street inbound/outbound pair -> different stops.
#
# Version selection: the LATEST ACTIVE feed version per URL, from
# fct_daily_schedule_feeds (120 MB, which feed_key was in effect on each date).
# A recency window on _feed_valid_from is wrong here — it only matches versions
# *published* recently, silently dropping every stable feed whose current
# version is months old (that bug capped route_dirs coverage at ~56%). The
# active versions' exact _feed_valid_from days are injected as literal
# partition filters, so the scan stays bounded (one version per feed).
TABLE_DAILY_FEEDS = "cal-itp-data-infra.mart_gtfs.fct_daily_schedule_feeds"
# Per-URL latest version AS OF the stop cohort's date — two alignment rules both
# matter: (a) per-URL (not one global date), so feeds that stopped publishing
# still contribute their final version; (b) as-of the cohort month, because a
# stop in last month's rollup may be DROPPED in a newer feed version — "latest
# ever" loses its directions. Callers must also restrict to the cohort's URLs:
# unrestricted, the per-URL scan resurrects every historical feed (~3x the cost).
SQL_ACTIVE_FEEDS = f"""
SELECT feed_key, base64_url, _feed_valid_from
FROM (
  SELECT feed_key, base64_url, _feed_valid_from,
         ROW_NUMBER() OVER (PARTITION BY base64_url ORDER BY date DESC) AS rn
  FROM `{TABLE_DAILY_FEEDS}`
  WHERE date <= @as_of
)
WHERE rn = 1
"""


def sql_directions(active: pd.DataFrame) -> str:
    # callers must guard this; an empty frame would emit `feed_key IN ()` /
    # `_feed_valid_from IN ()` — a syntax error, not an empty result
    if active.empty:
        raise ValueError("sql_directions: no active feed versions (would emit IN ())")
    days = sorted({ts.strftime("%Y-%m-%d") for ts in active["_feed_valid_from"]})
    day_list = ", ".join(f"TIMESTAMP '{d}'" for d in days)
    key_list = ", ".join(f"'{k}'" for k in sorted(set(active["feed_key"])))
    return f"""
SELECT
  st.base64_url,
  st.stop_id,
  ARRAY_AGG(DISTINCT FORMAT('%s|%d', IFNULL(tr.route_id, ''), IFNULL(tr.direction_id, -1))
            IGNORE NULLS) AS route_dirs
FROM `{TABLE_STOP_TIMES}` st
JOIN `{TABLE_TRIPS}` tr
  ON st.feed_key = tr.feed_key AND st.trip_id = tr.trip_id
WHERE TIMESTAMP_TRUNC(st._feed_valid_from, DAY) IN ({day_list})
  AND TIMESTAMP_TRUNC(tr._feed_valid_from, DAY) IN ({day_list})
  AND st.feed_key IN ({key_list})
  AND tr.feed_key IN ({key_list})
GROUP BY 1, 2
"""


def _client():
    from google.cloud import bigquery

    return bigquery.Client(project="cal-itp-data-infra")


def active_feeds(client, urls=None, as_of=None) -> pd.DataFrame:
    """Latest feed version per URL as of `as_of` (tiny query, ~120 MB table).

    `urls`: restrict to the stop cohort's base64_urls (keeps the directions
    scan's partition-day list small). `as_of`: cohort date (default today)."""
    from google.cloud import bigquery

    jc = bigquery.QueryJobConfig(query_parameters=[
        bigquery.ScalarQueryParameter("as_of", "DATE", as_of or pd.Timestamp.today().date())])
    out = client.query(SQL_ACTIVE_FEEDS, job_config=jc).to_dataframe()
    if urls is not None:
        out = out[out["base64_url"].isin(set(urls))]
    return out


def _union_route_types(s: pd.Series) -> str:
    """Union the per-day_type route_type arrays into a sorted 'a,b,c' string."""
    vals = set()
    for arr in s.dropna():
        vals.update(int(x) for x in arr)
    return ",".join(str(v) for v in sorted(vals))


def _union_route_ids(s: pd.Series) -> str:
    """Union the per-day_type route_id arrays into a sorted ';'-joined string."""
    vals = set()
    for arr in s.dropna():
        vals.update(str(x) for x in arr)
    return ";".join(sorted(vals))


def _dirs_to_str(x) -> str:
    """route_dirs array (or NaN from an unmatched merge) -> ';'-joined 'route|dir'."""
    if x is None or isinstance(x, float):  # NaN
        return ""
    try:
        return ";".join(str(v) for v in x)
    except TypeError:
        return ""


def _rail_only(route_types: str) -> bool:
    types = set(route_types.split(",")) if route_types else set()
    return bool(types) and types <= RAIL_ROUTE_TYPES


def sql_route_types_for_unserved(active: pd.DataFrame) -> str:
    """Get route_types for stops missing them, via dim_routes joined on feed+stop_times.
    
    For unserved stops with no route_types (extract-only records), join through
    stop_times to find which routes serve that stop, then get route_type from dim_routes.
    Uses the same active feed versions as the directions query.
    """
    if active.empty:
        return None
    days = sorted({ts.strftime("%Y-%m-%d") for ts in active["_feed_valid_from"]})
    day_list = ", ".join(f"TIMESTAMP '{d}'" for d in days)
    key_list = ", ".join(f"'{k}'" for k in sorted(set(active["feed_key"])))
    return f"""
SELECT
  st.base64_url,
  st.stop_id,
  ARRAY_AGG(DISTINCT r.route_type IGNORE NULLS) AS route_type_array
FROM `{TABLE_STOP_TIMES}` st
JOIN `{TABLE_ROUTES}` r
  ON st.feed_key = r.feed_key AND st.route_id = r.route_id
WHERE TIMESTAMP_TRUNC(st._feed_valid_from, DAY) IN ({day_list})
  AND TIMESTAMP_TRUNC(r._feed_valid_from, DAY) IN ({day_list})
  AND st.feed_key IN ({key_list})
  AND r.feed_key IN ({key_list})
GROUP BY 1, 2
"""


def pull_raw(outdir: Path) -> Path:
    """Run both BigQuery pulls and save the combined result as parquet."""
    client = _client()
    print(f"Querying BigQuery: {TABLE} (latest complete month)...")
    monthly = client.query(SQL_MONTHLY).to_dataframe()
    print(f"Querying BigQuery: {TABLE_LATEST} (current extract)...")
    latest = client.query(SQL_LATEST).to_dataframe()
    monthly["source"] = "rollup"
    latest["source"] = "latest"
    df = pd.concat([monthly, latest], ignore_index=True)
    # version alignment: the cohort mixes last month's rollup with the current
    # extract, so take each cohort URL's version as of BOTH dates (deduped) —
    # month-end recovers stops dropped in newer versions; today covers new stops
    month_end = (pd.to_datetime(monthly["month_first_day"].iloc[0])
                 + pd.offsets.MonthEnd(0)).date()
    urls = set(df["base64_url"].dropna())
    active = pd.concat([active_feeds(client, urls, as_of=month_end),
                        active_feeds(client, urls)]).drop_duplicates("feed_key")
    if active.empty:
        # no feed versions resolved for the cohort (e.g. a fct_daily_schedule_feeds
        # gap) — skip the directions join rather than build `feed_key IN ()`. The
        # pull still yields stops, just without direction-aware splitting.
        print("  WARNING: no active feed versions for the cohort; route_dirs "
              "left empty (direction-aware splitting disabled)")
        df["route_dirs"] = pd.NA
    else:
        print(f"Querying BigQuery: dim_stop_times JOIN dim_trips "
              f"(per-stop route/direction, {len(active):,} cohort feed versions)...")
        directions = client.query(sql_directions(active)).to_dataframe()
        df = df.merge(directions, on=["base64_url", "stop_id"], how="left")
        print(f"  {len(directions):,} (feed, stop) direction records; "
              f"{df['route_dirs'].notna().sum():,}/{len(df):,} raw rows matched")
        
        # For extract-only stops with missing route_types, fill in via routes they serve.
        # This catches rail-only platforms that have no served trips in the rollup month.
        missing_routes_query = sql_route_types_for_unserved(active)
        if missing_routes_query:
            print(f"Querying BigQuery: dim_stop_times JOIN dim_routes "
                  f"(route_types for unserved stops, {len(active):,} cohort feed versions)...")
            route_types_unserved = client.query(missing_routes_query).to_dataframe()
            # Build a lookup key (base64_url, stop_id) for unserved stops missing route_types
            df["_missing_route_key"] = list(zip(df["base64_url"], df["stop_id"]))
            route_types_unserved["_missing_route_key"] = list(
                zip(route_types_unserved["base64_url"], route_types_unserved["stop_id"])
            )
            # Only update rows where route_type_array is currently empty/null and
            # the stop has routes in the unserved query result
            has_routes = set(route_types_unserved["_missing_route_key"])
            df["_missing_route_match"] = df["_missing_route_key"].isin(has_routes)
            df["_has_route_types"] = df["route_type_array"].notna() & (
                df["route_type_array"].map(lambda x: bool(x) if isinstance(x, list) else False)
            )
            needs_fill = df["_missing_route_match"] & ~df["_has_route_types"]
            if needs_fill.any():
                fill_routes = dict(
                    zip(route_types_unserved["_missing_route_key"],
                        route_types_unserved["route_type_array"])
                )
                df.loc[needs_fill, "route_type_array"] = df.loc[needs_fill, "_missing_route_key"].map(
                    fill_routes
                )
                print(f"  Filled route_type_array for {needs_fill.sum():,} unserved stops")
            df = df.drop(columns=["_missing_route_key", "_missing_route_match", "_has_route_types"])
    # plain datetime: the BigQuery client's 'dbdate' extension dtype doesn't
    # survive a parquet round-trip without db_dtypes imported at read time
    df["month_first_day"] = pd.to_datetime(df["month_first_day"])
    month = monthly["month_first_day"].iloc[0]
    raw_out = outdir / f"stops_raw_{pd.to_datetime(month):%Y_%m}.parquet"
    df.to_parquet(raw_out, index=False)
    print(f"  {len(monthly):,} rollup rows + {len(latest):,} latest-extract rows -> {raw_out}")
    return raw_out


def process(raw_path: Path, outdir: Path) -> None:
    """Dedupe and exclude from a saved raw parquet; write the cleaned outputs."""
    df = pd.read_parquet(raw_path)
    df["stop_lat"] = pd.to_numeric(df["stop_lat"], errors="coerce")
    df["stop_lon"] = pd.to_numeric(df["stop_lon"], errors="coerce")
    df = df.dropna(subset=["stop_lat", "stop_lon"]).reset_index(drop=True)

    month = pd.to_datetime(df["month_first_day"].dropna().iloc[0])
    stamp = f"{month:%Y_%m}"

    rollup = df[df["source"] == "rollup"]
    latest = df[df["source"] == "latest"]

    # one row per served stop: coords identical across day_types; union types, sum arrivals
    stops = (
        rollup.sort_values("total_stop_arrivals", ascending=False)
        .groupby("stop_key", as_index=False)
        .agg(
            analysis_name=("analysis_name", "first"),
            feed_name=("feed_name", "first"),
            base64_url=("base64_url", "first"),
            regional_feed_type=("regional_feed_type", "first"),
            customer_facing=("customer_facing", "first"),
            stop_id=("stop_id", "first"),
            stop_name=("stop_name", "first"),
            stop_code=("stop_code", "first"),
            stop_lat=("stop_lat", "first"),
            stop_lon=("stop_lon", "first"),
            geohash_id_7=("geohash_id_7", "first"),
            geohash_id_8=("geohash_id_8", "first"),
            geohash_id_9=("geohash_id_9", "first"),
            location_type=("location_type", "first"),
            parent_station=("parent_station", "first"),
            wheelchair_boarding=("wheelchair_boarding", "first"),
            total_stop_arrivals=("total_stop_arrivals", "sum"),
            route_types=("route_type_array", _union_route_types),
            route_ids=("route_id_array", _union_route_ids),
            route_dirs=("route_dirs", "first"),
        )
    )
    stops["served_in_month"] = True

    # supplement with current-extract rows the rollup month lacks: unserved
    # stops.txt entries, station records, and feeds absent from the rollup
    extra = latest.drop_duplicates(subset=["feed_name", "stop_id"]).copy()
    have = set(zip(stops["feed_name"], stops["stop_id"]))
    extra = extra[[k not in have for k in zip(extra["feed_name"], extra["stop_id"])]]
    # For extra stops, preserve any filled route_type_array; convert to route_types string
    extra["route_types"] = extra["route_type_array"].apply(
        lambda x: _union_route_types(pd.Series([x])) if isinstance(x, list) and x else ""
    )
    extra["route_ids"] = ""
    extra["served_in_month"] = False
    n_served = len(stops)
    stops = pd.concat([stops, extra[stops.columns]], ignore_index=True)
    stops["month"] = f"{month:%Y-%m}"
    # regional subfeeds carry customer_facing=False on their service rows, but
    # they ARE the public representation of their operator (cf. the Metabase
    # "public facing" scope) — count them as customer-facing
    stops["customer_facing"] = stops["customer_facing"].astype("boolean").fillna(False) | (
        stops["regional_feed_type"] == "Regional Subfeed"
    )
    stops["analysis_name"] = (
        stops["feed_name"].map(ALIASES).fillna(stops["analysis_name"])
    )
    n_all = len(stops)

    dup_511 = stops["feed_name"].isin(EXCLUDE_FEEDS)
    rail = stops["route_types"].map(_rail_only)
    # non-boardable records: GTFS location_type 1 station / 2 entrance-exit /
    # 3 generic node / 4 boarding area — structural nodes from the current
    # extract (all served_in_month=False), not curbside stops. Keep only
    # platforms/stops (location_type 0 or blank); without this, station
    # entrances leak into bus groups and get picked as canonical primaries
    # (e.g. BART "MONT_4" Montgomery entrance). Rail station hierarchy is a
    # separate track — see issue C17.
    non_boardable = pd.to_numeric(stops["location_type"], errors="coerce").isin([1, 2, 3, 4])
    # a precursor feed duplicates its 511/VCTC re-publication — drop it, unless
    # it's the operator's only SURVIVING feed in the pull (then it IS the source).
    # "has another feed" is judged among rows that survive the other exclusions,
    # else an operator whose other feed is all rail/511/non-boardable would lose
    # both copies (review finding; no-op on current data, fixed defensively)
    precursor = stops["regional_feed_type"] == "Regional Precursor Feed"
    survives_other = ~dup_511 & ~rail & ~non_boardable & ~precursor
    label_has_other = survives_other.groupby(stops["analysis_name"]).transform("any")
    dup_precursor = precursor & label_has_other
    stops = stops[~dup_511 & ~rail & ~dup_precursor & ~non_boardable]

    # same stop under two dataset names -> keep one, preferring a mapped agency
    # label over the raw "<feed> Schedule" fallback (fallback <=> names equal)
    stops["_fallback"] = stops["analysis_name"] == stops["feed_name"]
    stops = stops.sort_values("_fallback")
    dup_exact = stops.duplicated(subset=["stop_id", "stop_name", "stop_lat", "stop_lon"])
    stops = stops[~dup_exact].drop(columns="_fallback").reset_index(drop=True)
    stops["route_dirs"] = stops["route_dirs"].map(_dirs_to_str)

    # clip to California: a per-stop spatial screen, not a per-agency exclusion —
    # cross-border carriers keep their in-CA stops
    ca = gpd.read_file(CA_BOUNDARY).to_crs("EPSG:3310").union_all().buffer(CA_CLIP_BUFFER_M)
    pts = gpd.GeoSeries(
        gpd.points_from_xy(stops["stop_lon"], stops["stop_lat"]), crs="EPSG:4326"
    ).to_crs("EPSG:3310")
    in_ca = pts.within(ca).to_numpy()
    dropped = stops[~in_ca]
    if len(dropped):
        top = dropped.groupby("analysis_name").size().sort_values(ascending=False)
        detail = ", ".join(f"{a} {n}" for a, n in top.head(5).items())
        print(f"  clipped {len(dropped):,} non-California stops "
              f"(> {CA_CLIP_BUFFER_M:.0f} m outside the state boundary): {detail}, ...")
    stops = stops[in_ca].reset_index(drop=True)

    print(
        f"  {n_served:,} served stops (month {month:%Y-%m}) + {n_all - n_served:,} "
        f"latest-extract-only (unserved / stations / missing feeds); excluding "
        f"{dup_511.sum():,} 511-regional duplicates + "
        f"{dup_precursor.sum():,} precursor-feed duplicates + {rail.sum():,} rail-only + "
        f"{non_boardable.sum():,} non-boardable (entrance/station/node) + "
        f"{dup_exact.sum():,} exact cross-feed duplicates "
        f"-> {len(stops):,} stops across {stops['analysis_name'].nunique()} agencies"
    )

    csv_out = outdir / f"stops_{stamp}.csv"
    gpkg_out = outdir / f"stops_{stamp}.gpkg"
    fgb_out = outdir / f"stops_{stamp}.fgb"

    stops.to_csv(csv_out, index=False)
    gdf = gpd.GeoDataFrame(
        stops, geometry=gpd.points_from_xy(stops["stop_lon"], stops["stop_lat"]), crs="EPSG:4326"
    )
    gdf.to_file(gpkg_out, layer="stops", driver="GPKG")
    gdf.to_file(fgb_out, driver="FlatGeobuf")

    print(f"  CSV        -> {csv_out}  (feed to: cluster_stops.py)")
    print(f"  GeoPackage -> {gpkg_out}  (QGIS + ArcGIS)")
    print(f"  FlatGeobuf -> {fgb_out}  (QGIS; ArcGIS via Data Interop)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--refresh", action="store_true",
        help="pull fresh from BigQuery even if a raw parquet exists",
    )
    ap.add_argument("--outdir", type=Path, default=DATA_DIR, help="output directory")
    args = ap.parse_args()

    args.outdir.mkdir(exist_ok=True)
    # newest by mtime, not filename: the complete-month stamp can move backwards
    raws = sorted(args.outdir.glob("stops_raw_*.parquet"), key=lambda p: p.stat().st_mtime)
    if raws and not args.refresh:
        raw = raws[-1]
        print(f"Reprocessing {raw.name} (use --refresh for a fresh BigQuery pull)")
    else:
        raw = pull_raw(args.outdir)
    process(raw, args.outdir)


if __name__ == "__main__":
    main()
