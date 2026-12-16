# HAPI to SPASE mapping

This guide describes the mappings implemented by [spase.py](./spase.py).
The target SPASE version is configured in [run.json](../../run.json).
See [SPASE extensions](./spase.md) for proposals beyond the implemented mapping.

The [original HAPI 3.3.1 to SPASE 2.7.1 crosswalk](https://docs.google.com/spreadsheets/d/1GNCM-P8R0zA3t9NHGqUUx4cApQA0bJARcDpVfN9cGf8/edit?gid=0#gid=0) retains the field types, SKOS relationships, per-row attribution, and discussion notes.

## Direct mappings

SPASE paths below are relative to `NumericalData`. HAPI paths start with the endpoint that supplies the value.

| HAPI source | SPASE field |
| --- | --- |
| `catalog/id` | `ProviderResourceName` |
| `catalog/id` | `AccessInformation/AccessURL/ProductKey` |
| `catalog/title` | `ResourceHeader/ResourceName` |
| `info/parameters/name` | `Parameter/Name` and `Parameter/ParameterKey` |
| `info/parameters/units` | `Parameter/Units` |
| `info/parameters/description` | `Parameter/Description` |
| `info/startDate` | `TemporalDescription/TimeSpan/StartDate` (after normalization) |
| `info/stopDate` | `TemporalDescription/TimeSpan/StopDate` (after normalization) |
| `info/cadence` | `TemporalDescription/Cadence` |
| `info/warning` | `Caveats` (one entry per warning) |
| `info/licenseURL` | `AccessInformation/RightsList/Rights/RightsURI` |

## `x_` mappings

Additional information for the SPASE record can be provided in the `/about` and `/info` response using `x_` attributes. Any `x_` SPASE information takes precedence over the default HAPI to SPASE mapping. `x_` SPASE information in the `/info` response takes precedence over `x_` SPASE information in the `/about` response.

### `/about` response

```json
...
"x_SPASE": {
  "PersonID": "spase://SMWG/Person/Katherine.Cariglia",
  "RepositoryID": "spase://HamSCI/Repository/Madrigal"
}
...
```

is mapped to:

```xml
<NumericalData>
  ...
  <ResourceHeader>
    <Contact>
      <PersonID>spase://SMWG/Person/Katherine.Cariglia</PersonID>
       <Role>HostContact</Role>
    </Contact>
  </ResourceHeader>
  <AccessInformation>
     <RepositoryID>spase://HamSCI/Repository/Madrigal</RepositoryID>
  </AccessInformation>
  ...
</NumericalData>
```

### `/info` response

An `additionalMetadata` entry is applied only when its `schemaURL` starts with
`http://www.spase-group.org/data/schema/` and its inline `content` contains
`NumericalData`. If only one condition is satisfied, a warning is reported and
the entry is not applied. Entries satisfying neither condition are ignored.
The entry's `name` does not affect recognition; `contentURL` is not fetched.

Nested objects are merged with the generated values. Arrays replace existing
arrays, except `AccessInformation` and `Parameter`. When supplied,
`AccessInformation` must be an array of exactly
two objects, or an error is reported and the dataset is skipped. Its first object
overrides the generated service entry and its second overrides the Data Explorer
entry, retaining unspecified fields in each. Later matching `additionalMetadata`
entries override earlier entries.

```json
"additionalMetadata": {
  "name": "SPASE additions",
  "schemaURL": "http://www.spase-group.org/data/schema/spase-2.8.0.xsd",
  "content": {
    "NumericalData": {
      "ResourceHeader": {
        "Contact": {
          "PersonID": "spase://SMWG/Person/Katherine.Cariglia",
          "Role": "MetadataContact"
        }
      },
      "AccessInformation": [
        {
           "RepositoryID": "spase://HamSCI/Repository/Madrigal",
           "Acknowledgement": "Alternative to default"
        },
        {
           "RepositoryID": "spase://HamSCI/Repository/Madrigal",
           "Acknowledgement": "Alternative to default"
        }
      ],
      "InstrumentID": "spase://HamSCI/Instrument/Example"
    }
  }
}
```

For repeated elements, use arrays:

```json
"additionalMetadata": {
  "name": "SPASE additions",
  "schemaURL": "http://www.spase-group.org/data/schema/spase-2.8.0.xsd",
  "content": {
    "NumericalData": {
      "ResourceHeader": {
        "Contact": [
          {
            "PersonID": "spase://SMWG/Person/Katherine.Cariglia",
            "Role": "MetadataContact"
          },
          {
            "PersonID": "spase://SMWG/Person/Another.Person",
            "Role": "MetadataContact"
          }
        ]
      },
      "AccessInformation": [
        {
          "RepositoryID": "spase://HamSCI/Repository/Madrigal"
        },
        {
          "RepositoryID": "spase://HamSCI/Repository/Madrigal"
        }
      ],
      "InstrumentID": [
        "spase://HamSCI/Instrument/Example",
        "spase://HamSCI/Instrument/AnotherExample"
      ]
    }
  }
}
```

Parameter additions must be an array of objects. Each object must include a
`ParameterKey` matching a HAPI parameter's `name`. Additions are merged into that
parameter, preserving the HAPI parameter order and all unmentioned parameters.
Later matching additions override earlier additions.

`Name` cannot be supplied in parameter additions; it is generated from the HAPI
parameter name. `Units`, if supplied, must equal the HAPI units when those units
are non-null. Units may be added when HAPI supplies none. An unknown or missing
`ParameterKey`, a supplied `Name`, or conflicting `Units` reports an error and
skips the dataset. Other fields, such as `ValidMin` and `ValidMax`, are merged.
Supplying a quantity type such as `Field` replaces the generated quantity type
(`Support` or `Undefined`); only one quantity type may be supplied per addition.

For example, the conversion of the following HAPI `/info` response

```json
"parameters": [
  {
    "name": "Time",
    "units": "UTC",
    "type": "isotime",
    "fill": null,
    "description": "Time of the observation"
  },
  {
    "name": "parameterA",
    "units": "nT",
    "description": "Description of parameterA"
  }
],
"additionalMetadata": {
  "name": "SPASE additions",
  "schemaURL": "http://www.spase-group.org/data/schema/spase-2.8.0.xsd",
  "content": {
    "NumericalData": {
      "Parameter": [
        {
          "ParameterKey": "parameterA",
          "ValidMin": -65534.0,
          "ValidMax": 65534.0
        }
      ]
    }
  }
}
```

will result in

```xml
<NumericalData>
  ...
  <Parameter>
    <Name>Time</Name>
    <ParameterKey>Time</ParameterKey>
    <Description>Time of the observation</Description>
    <Units>UTC</Units>
    <Support>
      <SupportQuantity>Temporal</SupportQuantity>
    </Support>
  </Parameter>
  <Parameter>
    <Name>parameterA</Name>
    <ParameterKey>parameterA</ParameterKey>
    <Description>Description of parameterA</Description>
    <Units>nT</Units>
    <ValidMin>-65534.0</ValidMin>
    <ValidMax>65534.0</ValidMax>
    <Undefined>
      <UndefinedQuantity>NotProvided</UndefinedQuantity>
    </Undefined>
  </Parameter>
  ...
</NumericalData>
```

Adding `"Name": "Hello"` or `"Units": "mT"` to the `parameterA` additions above
would instead report an error.

## Conditional and generated fields

### `Rights`

`info/licenseURL` is mapped to `AccessInformation/RightsList/Rights/RightsURI`; If `licenseURL` is a SPDX URL `SchemeURI`, `RightsIdentifierScheme`, `RightsIdentifier` values are set.

### `ResourceID`

**`ResourceID`:** Use `info/resourceID` if it matches the expected `scheme://authority/path` pattern. Otherwise, use `spase://HAPI/{server}/{dataset}`.

## `StartDate` and `StopDate`

**`TemporalDescription/TimeSpan`:** Normalize `StartDate` and `StopDate` to second precision (e.g., `2016-12-31T00:00:00Z`). A date without a time is interpreted as midnight.

### `Parameter`

- **`Parameter` quantity:** If the units string is `UTC` (case-insensitive), set `Support/SupportQuantity = Temporal`. Otherwise, set `Undefined/UndefinedQuantity = NotProvided`.
- **`Parameter/Units`:** Copy the HAPI units value when it is not null.

### `MeasurementType`

**`MeasurementType`:** Use `NotProvided`.

### `SpatialCoverage`

In SPASE `SpatialCoverage` needs a `CoordinateSystem` containing both `CoordinateSystemName` and `CoordinateRepresentation`. If both are not available, a `SpatialCoverage` node is not created.

In HAPI, only `geoLocation` or `location` is allowed.

Otherwise, `location` is used if its `coordinateSystemName` is found in SPASE XSD and at least one of `altitude`, `latitude`, or `longitude` is present in `vectorComponents`

- `info/geoLocation`: `CoordinateSystemName=WGS84`, `CoordinateRepresentation=Spherical`; `CenterLongitude`, `CenterLatitude`, and optional `CenterElevation` taken from the first, second, and third values of `geoLocation`, respectively; Report degrees for longitude and latitude and meters for elevation in `Description`.

- `info/location`: Use `coordinateSystemName` for `CoordinateSystemName` if it is listed in the configured SPASE XSD (see `run.json`); set `CoordinateRepresentation` to `Spherical` if one of `longitude`, `latitude`, and `altitude` in `vectorComponents` is given (if not, `SpatialCoverage` node is not created). Report units in `Description`.

### Resource header

- **`ResourceHeader/ResourceName`:** Use the catalog title, or the dataset ID if the name is missing or empty.

- **`ResourceHeader/DOI`:** Check `info/datasetCitation`, then `info/resourceID`, then `info/citation`. Use the first value beginning with `https://doi.org/` or `doi:`, strip the prefix, and omit the field if neither prefix is found.

- **`ResourceHeader/Description`:** Start with `info/description` if supplied. Include the catalog title (or the dataset ID if there is no title), any non-DOI citation or identifier values encountered before the first DOI, and a note about automated generation.

- **`ResourceHeader/InformationURL`:** Always include the dataset's Data
  Explorer URL. Add `info/resourceURL` if it differs from that URL. For each
  `info/additionalMetadata` entry, use `name` (default: `Additional metadata`).
  Inline `content` links to the dataset's `/info` response, even when
  `contentURL` is also present; otherwise use `contentURL`. Skip entries with
  neither field. Include `aboutURL` and `schemaURL`, if supplied, in the
  description. Separate entries can have the same URL.

- **`ResourceHeader/ReleaseDate` and `ResourceHeader/RevisionHistory/RevisionEvent/ReleaseDate`:** When generating a record for the first time, set both dates to the generation time. The revision note explains that the initial event records automated creation.


### Access information

- **`AccessURL`:** Generate one entry for the HAPI server URL and one for the
  dataset's Data Explorer URL. Both use style `HAPI` and name
  `<about/id> HAPI Server`, or `HAPI Server` if `about/id` is absent.
- **`AccessURL/Description`:** The service entry starts with `about/title` or
  the configured description. Append `about/description`, `about/contact`,
  `about/contactID` if distinct from `contact`, then `about/note` and
  `about/warning`, when supplied. A `contactID` without a nonblank `contact`
  currently causes conversion to fail. The Data Explorer uses its configured
  description.
- **`Acknowledgement`:** Set this directly under each `AccessInformation`
  entry. Use `about/serverCitation`, or report that the server did not supply
  a citation. The current DOI lookup does not find the nested header DOI, so
  the acknowledgement does not include a DOI reference.
- **`Format`:** Map `csv`, `binary`, and `json` to their SPASE names and skip
  unrecognized values. Default to `CSV` when `capabilities/outputFormats` is
  absent, not when the supplied list is empty or unsupported. The Data
  Explorer entry also lists `PNG` and `PDF`.
- **`RightsList`:** Add one rights entry per `info/licenseURL` to both access
  entries. Recognized SPDX license URLs also populate `SchemeURI`,
  `RightsIdentifierScheme`, and `RightsIdentifier`.
- **`Availability` and `AccessRights`:** The configured values are `Online`
  and `Open`, respectively.

## Unmapped fields and open decisions

| Field or target | Status |
| --- | --- |
| `info/parameters/type` | No direct mapping |
| `info/timeStampLocation`, `info/sampleStartDate`, `info/sampleStopDate`, `info/maxRequestDuration` | Not mapped |
| `info/unitsSchema`, `info/coordinateSystemSchema` | Not mapped |
| `info/provenance`, `info/contact`, `info/note` | No mapping listed |
| `ObservedRegion` | Not generated |

## Differences from `spase.csv`

[spase.csv](./spase.csv) records the original draft mapping to SPASE 2.7.1.
The table below distinguishes those proposals from what
[spase.py](./spase.py) generates with the current [configuration](../../run.json).

| Area | Draft crosswalk | Current generator |
| --- | --- | --- |
| Dataset identifiers | Maps `catalog/id` to `AccessURL/ProductKey` and considers `info/resourceID` as a DOI source. | Also maps `catalog/id` to `ProviderResourceName` and uses `info/resourceID` for `ResourceID` if it matches the expected pattern; otherwise it generates a HAPI-specific ID. |
| Parameter quantity | Proposes `Support/SupportQuantity = Temporal` for time parameters and `Mixed/MixedQuantity = Other` for the rest. | Uses `Undefined/UndefinedQuantity = NotProvided` for the fallback. |
| Spatial coverage | Describes WGS84 for `geoLocation` and assumes spherical `GEO` for the positional rules for `location`; it does not settle precedence. | Uses `geoLocation` first. Otherwise, accepts a coordinate system listed in the SPASE XSD and maps components named `latitude`, `longitude`, and `altitude`. |
| Resource description | Lists the dataset title and ID as fallbacks when `info/description` is unavailable. | Includes the title or ID even when `info/description` is available, along with a generation note and any non-DOI citation values encountered before the first DOI. |
| Additional metadata links | The `contentURL` row says to skip the entry if that field is absent, while the `content` row calls for a link to `/info` in the description. | Accepts inline `content` without `contentURL` and puts the dataset's `/info` link in `InformationURL/URL`. That link takes precedence if both fields are present. |
| Repository and acknowledgement | Proposes a repository lookup by `about/id` and lists `Acknowledgement` under `AccessURL`. | Reads the repository ID from `about/x_SPASE/RepositoryID` and places `Acknowledgement` directly under `AccessInformation`. |
| Output formats | Proposes `CSV` when none of the advertised formats match. | Defaults to `CSV` only when `outputFormats` is absent. The Data Explorer entry also lists `PNG` and `PDF`. |
| License URLs | Maps license URLs to `RightsURI`. | Also populates structured license identifiers for recognized SPDX URLs. |
