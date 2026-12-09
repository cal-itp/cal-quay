# California Transit Stop Registry

*Agency data guide · AB 1599*

Caltrans is developing a statewide resource of transit stop locations and amenities. We are
asking agencies to contribute to the registry by selecting the submission approach that best
matches their existing stop inventory and GTFS capabilities. Caltrans will work with agencies
throughout the process and if needed provide a prefilled spreadsheet or assisted registry
entry when existing agency systems do not support a direct GTFS submission.

## Top preference · Way 1 — Add a new stop_amenities.txt file

The prefered method is for submission of the required data is for agencies to create a new
GTFS file named `stop_amenities.txt` and add it to their GTFS feed. The file will have the
following fields `stop_id`, `amenity_type`, and `amenity_status` populated with data for each
transit stop in their GTFS feed.

| Field name | Field type | Description |
|---|---|---|
| `stop_id` | Foreign ID referencing `stops.stop_id` | Identifies the stop associated with the amenity. For a station, the amenity applies to all child stops. |
| `amenity_type` | Enum | Identifies the amenity: `seating` or `shelter`. |
| `amenity_status` | Enum | Use 0 or leave empty when information is unavailable, 1 when present, 2 when absent or not visible within close proximity, and 3 when visible within close proximity but not part of the stop itself. |

## Secondary preference · Way 2 — Add amenity fields to the existing stops.txt file

Agencies may use this approach when they prefer to modify their existing `stops.txt` file.
Add the fields `amenity_type` and `amenity_status` and populate with the appropriate data for
each stop in the GTFS feed.

| Field name | Field type | Description |
|---|---|---|
| `amenity_type` | Enum | Identifies the amenity: `seating` or `shelter`. |
| `amenity_status` | Enum | Use 0 or leave empty when information is unavailable, 1 when present, 2 when absent or not visible within close proximity, and 3 when visible within close proximity but not part of the stop itself. |

## Alternative · Way 3 — Complete a Caltrans-prefilled spreadsheet

If an agency cannot provide stop registry or amenity data through a GTFS file, Caltrans will
provide a prefilled spreadsheet. Agency staff will review the supplied stop records and
complete the required stop and amenity fields. This option gives agencies the same structured
format without requiring changes to an existing GTFS feed.

## Special assistance · Way 4 — Participate in an assisted registry update

When agency inventory is managed outside the agency or is not readily accessible, Caltrans can
work with the agency and relevant inventory partners to establish an editable framework within
the registry. The exact process will be coordinated individually based on the agency's
inventory source and operational responsibilities.

---

The registry is planned as a dated, versioned, and bulk-downloadable resource, published
monthly at first. Agency identifiers will remain in the registry crosswalk.

*California Transit Stop Registry · Agency guidance · Caltrans*
