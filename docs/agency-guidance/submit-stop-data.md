# California Transit Stop Registry — How to Submit Your Stop Data

*Agency data guide · AB 1599 · Draft for agency feedback*

> **Draft guidance — we're collecting feedback.** This page describes draft guidance for
> AB 1599 and may change before it is final. We're sharing it early so agencies can tell us
> what's unclear, what won't work with your systems, or what's missing. See
> [how to give feedback](#give-feedback) below.

Caltrans is building the **California Transit Stop Registry**, a statewide resource of
transit stop locations and amenities. AB 1599 directs us to establish it by **June 1,
2027**. We ask every transit operator to provide data about their existing stops.

Choose the submission method that works best with your current stop inventory and GTFS
setup. Caltrans can help you throughout the process. If you cannot submit through GTFS,
we can provide a prefilled spreadsheet or help you enter data in the registry.

---

## What we need for each stop

Caltrans will assign the statewide ID and provide it to you. You'll add it alongside your
agency's existing identifiers. Your existing identifiers do not change.

| Information | GTFS field | Where it lives | How to provide it |
|---|---|---|---|
| Statewide stop ID | `stop_ca_universal_id` *(provisional name)* | `stops.txt` | Caltrans will generate and assign this ID. You'll add it once Caltrans provides it — nothing to do yet. |
| Stop name | `stop_name` | `stops.txt` | Your existing stop name — no change needed. |
| Stop location | `stop_lat`, `stop_lon` | `stops.txt` |  |
| Seating | *(see the four ways below)* | `stops.txt` or `stop_amenities.txt` | Present, absent, or unknown. |
| Shelter | *(see the four ways below)* | `stops.txt` or `stop_amenities.txt` | Present, absent, or unknown. |

---

## Four ways to submit amenity data

Choose **one** of the following ways to provide seating and shelter data. Use the method
that is easiest for your agency. Use one method per amenity. Do not report the same
amenity in two places.

### Way 1 — Preferred: add a `stop_amenities.txt` file to your GTFS feed

Add a new GTFS file named **`stop_amenities.txt`** alongside your other GTFS files. This
separate file uses your existing `stop_id` to identify each stop. You do not need to edit
`stops.txt` to submit amenities this way. This format matches the open GTFS proposal
[google/transit#608](https://github.com/google/transit/issues/608). If the proposal is
adopted, your file will meet the specification or need only a simple conversion.

Use one row for each amenity at each stop. The primary key is `(stop_id, amenity_type)`.

| Field | Type | Description |
|---|---|---|
| `stop_id` | Foreign ID → `stops.stop_id` | The stop the amenity belongs to. A row on a station (`location_type = 1`) applies to all of its child stops. |
| `amenity_type` | Enum | What the amenity is: `seating` or `shelter`. |
| `amenity_status` | Enum | `0` or empty — unknown / no information · `1` — present · `2` — absent, or not visible within close proximity · `3` — visible within close proximity but not part of the stop itself. |

**Example `stop_amenities.txt`** (values are illustrative):

| stop_id | amenity_type | amenity_status |
|---|---|---|
| 1001 | seating | 1 |
| 1001 | shelter | 1 |
| 1002 | seating | 1 |
| 1002 | shelter | 2 |
| 1003 | seating | 0 |
| 1003 | shelter | 3 |

Stop 1001 has seating and shelter. Stop 1002 has seating but no shelter. Stop 1003's
seating is unknown, and a shelter is visible nearby but is not part of the stop.

### Way 2 — Secondary: add amenity columns to your existing `stops.txt`

If you prefer to modify `stops.txt`, add two columns: **`seating`** and **`shelter`**.
For every stop, fill each column with the status values listed above (`0`/empty, `1`, `2`,
`3`).

| Field | Type | Description |
|---|---|---|
| `seating` | Enum | Seating status at the stop: `0`/empty unknown · `1` present · `2` absent · `3` visible nearby, not part of the stop. |
| `shelter` | Enum | Shelter status at the stop, same values as above. |

**Example `stops.txt`** (same three stops; the two new columns are on the right; existing
columns are unchanged; values are illustrative):

| stop_id | stop_name | stop_lat | stop_lon | stop_ca_universal_id | seating | shelter |
|---|---|---|---|---|---|---|
| 1001 | Main St & 1st Ave | 34.0522 | -118.2437 | CA000482913 | 1 | 1 |
| 1002 | Main St & 5th Ave | 34.0540 | -118.2460 | CA000517044 | 1 | 2 |
| 1003 | Oak Blvd & Elm St | 34.0551 | -118.2500 | CA000390271 | 0 | 3 |

### Way 3 — Caltrans-prefilled spreadsheet

If you cannot submit through GTFS, request a spreadsheet from Caltrans. We prefill it
with your stop records. You review the records and complete the seating and shelter
fields. The spreadsheet provides the same structured data without changes to your feed.

### Way 4 — Assisted / in-registry editing

If your stop inventory is managed outside your agency or is difficult to access,
Caltrans sets up a way for you to edit data in the registry. For example, you could select
a stop on a map and update its seating and shelter status. We work with you to arrange
this based on your inventory source and who is responsible for it.

---

## Give feedback

This is draft guidance and we are actively collecting feedback. Tell us what's unclear, what
won't work with your systems, or what's missing — the earlier the better, so we can address
it before the guidance is final.

- **Email us:** [hello@calitp.org](mailto:hello@calitp.org)
- **Technical discussion:** the open GTFS amenity proposal is tracked at
  [google/transit#608](https://github.com/google/transit/issues/608); the registry work is in
  the [cal-itp/cal-quay](https://github.com/cal-itp/cal-quay) repository.

## Detailed notes

**One ID per entity.** The statewide ID is for stops (`location_type = 0`), where riders
board. Stations (`location_type = 1`) do not use this field. If a statewide station
identifier is needed, it will have a separate field. This follows MobilityData's review and
preserves GTFS relational integrity.

---

*This page does not include internal technical specifications, the full statutory text,
or campaign and outreach language. The law and technical reference can be published on
separate pages.*
