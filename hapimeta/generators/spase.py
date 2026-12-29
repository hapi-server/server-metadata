from functools import lru_cache

import utilrsw
import hapimeta


cfg = hapimeta.config('spase')
log = hapimeta.logger('spase')

"""SPASE metadata generator for HAPI servers. See also spase.md.

This module reads HAPI server metadata from catalogs-all.pkl and generates
SPASE NumericalData XML files.

See spase.md for more information on the HAPI to SPASE mapping.

Test using
  python spase.py
"""

def run():

  log.info('Generating SPASE')
  args = hapimeta.cli()

  # Read in full metadata from catalogs-all.pkl
  all = hapimeta.all(log)

  schema = _read_schema()
  for server_id in all:
    log.info(f'{server_id}')
    spase(
      server_id,
      all[server_id],
      schema,
      max_datasets=args.n_datasets,
      exit_on_exception=args.exit_on_exception,
      use_info_files=args.use_info_files,
    )


def spase(server_id, server_meta, schema, max_datasets=None, exit_on_exception=False, *,
          use_info_files=False):
  import os

  Spase = _spase_stub()

  catalog = utilrsw.get_path(server_meta, 'catalog.catalog')
  if catalog is None:
    log.error(f"No catalog found for server '{server_id}' in catalogs-all.pkl. Skipping server.")
    return

  s = '' if len(catalog) == 1 else 's'
  log.info(f'  Found {len(catalog)} dataset{s}')

  if max_datasets is not None:
    catalog = catalog[:max_datasets]
    s = '' if len(catalog) == 1 else 's'
    log.info(f'  Processing only {len(catalog)} dataset{s} due to --n-datasets {max_datasets}')


  log.info(f'  Extracting about information for server {server_id} from catalogs-all.pkl')
  about = server_meta.get('about', None)
  log.info(f'  Extracting capabilities information for server {server_id} from catalogs-all.pkl')
  capabilities = server_meta.get('capabilities', None)

  out_path = os.path.join(hapimeta.DATA_DIR, 'spase')


  log.info('  Processing datasets.')
  for idx, dataset in enumerate(catalog):
    Spase = _spase_stub()

    dataset['server'] = server_id
    dataset['server_url'] = about['x_url']
    dataset['dataset'] = dataset['id']

    log.info(f"    {idx+1}. {dataset['id']}")

    if use_info_files:
      info_dir = os.path.join(hapimeta.DATA_DIR, cfg['info_path'], server_id)
      info_file = os.path.join(info_dir, f"{dataset['id']}.json")

      try:
        info_dict = utilrsw.read(info_file)
      except Exception:
        msg = f"       --use-info-files: unable to read {info_file} "
        msg += f"for server {server_id}, dataset {dataset['id']}. Skipping dataset."
        log.error(msg)
        continue
      dataset['info'] = info_dict
      log.info(f"       --use-info-files: using info from {info_file}.")

    try:
      _add_NumericalData(Spase, dataset, cfg['config']['hapi2spase']['dataset'])
      _add_ResourceHeader(Spase, dataset, about)
      _add_SpatialCoverage(Spase, dataset)
      _add_AccessInformation(Spase, dataset, about, capabilities,
                             cfg['config']['formatMap'],
                             cfg['config']['AccessInformation'])
      _add_Parameter(Spase, dataset, cfg['config']['hapi2spase']['parameter'])
      _add_provided_SPASE(Spase, dataset)

      _reorder(Spase)

      valid = _validate(Spase, schema, exit_on_exception)

      out_file = os.path.join(out_path, server_id, f"{dataset['id']}.xml")
      if valid:
        _write(Spase, out_file)
      else:
        log.error(f"Error validating dataset {dataset['id']} from server {server_id}. Skipping write.")
        if os.path.exists(out_file):
          log.error(f"Found existing file {out_file}. Removing.")
          os.remove(out_file)

    except Exception as e:
      log.error(f"Error processing dataset {dataset['id']} from server {server_id}: {e}")
      if exit_on_exception:
        msg = (f"        Exiting due to error processing dataset {dataset['id']} "
               f"from server {server_id} and --exit-on-exception command line argument.")
        log.error(msg)
        os._exit(1)
      continue

  return Spase


def _add_NumericalData(Spase, dataset, map):
  import re

  resource_id = utilrsw.get_path(dataset, 'info.resourceID', default='')
  if not isinstance(resource_id, str) or re.fullmatch(r'[^:]+://[^/]+/.+', resource_id) is None:
    # SPASE schema requires ResourceID to match [^:]+://[^/]+/.+
    resource_id = f"spase://HAPI/{dataset['server']}/{dataset['id']}"
  mapped = utilrsw.map_dict(dataset, map)
  NumericalData = {'ResourceID': resource_id}
  NumericalData.update(mapped)

  # Valid in 2.7.2+
  NumericalData['MeasurementType'] = 'NotProvided'

  # Normalize StartDate/StopDate to full datetime strings required by SPASE schema
  ts = utilrsw.get_path(NumericalData, 'TemporalDescription.TimeSpan')
  if isinstance(ts, dict):
    for key in ('StartDate', 'StopDate'):
      if key in ts:
        ts[key] = _normalize_datetime(ts[key])
  Spase['NumericalData'] = NumericalData


def _add_Parameter(Spase, dataset, map):
  parameters = utilrsw.get_path(dataset, 'info.parameters')
  if parameters is not None:
    Parameters = []
    for parameter in parameters:
      Parameter = utilrsw.map_dict(parameter, map)
      Parameters.append(Parameter)
      units = parameter.get('units', None)
      if units is not None:
        Parameter['Units'] = units
      if isinstance(units, str) and parameter['units'].lower() == 'utc':
        Parameter['Support'] = {'SupportQuantity': 'Temporal'}
      else:
        Parameter['Undefined'] = {'UndefinedQuantity': 'NotProvided'}

    Spase['NumericalData']['Parameter'] = Parameters


def _add_AccessInformation(Spase, dataset, about, capabilities, formatMap, template):
  import copy

  def script_info():
    languages = ['IDL', 'Javascript', 'MATLAB', 'Python', 'Autoplot', 'curl', 'wget']
    try:
      url = 'https://hapi-server.org/servers/?return=script-options'
      response = utilrsw.net.get_json(url)
      languages = {}
      for element in response['data']:
        language = element.get('label', '')
        language = language.split('/')[0]
        languages[language] = True
      languages = list(languages.keys())
    except Exception as e:
      log.warning(f'Unable to get script languages from {url}: {e}')

    languages = ', '.join(languages)
    language_formats = []
    for language in languages.split(', '):
      language_formats.append(f'x_Script.{language.strip()}')

    return languages, language_formats

  def formats(capabilities):
    outputFormats = utilrsw.get_path(capabilities, 'outputFormats', default=['csv'])

    Formats = []
    for fmt in outputFormats:
      if fmt not in formatMap:
        continue
      Formats.append(cfg['config']['formatMap'][fmt])
    return Formats

  def description(about, default_desc):

    def extra(type):
      desc = ''
      note = utilrsw.get_path(about, type)
      if note is not None:
        if isinstance(note, str):
          desc = f'{type}: {note}'
        if isinstance(note, list):
          notes = ''
          for i, n in enumerate(note):
            notes += f'{i+1}. {n}; '
          notes = notes.rstrip('; ')
          desc = f'HAPI /about {type}s: {notes}'
      return desc


    def get_and_strip(field):
      value = utilrsw.get_path(about, field)
      if value is not None:
        value = value.rstrip('.').strip()
        if value == '':
          value = None
      return value

    desc = default_desc
    about_title = get_and_strip('title')
    if about_title is not None:
      desc = f'HAPI /about title: "{about_title}"'

    about_description = get_and_strip('description')
    if about_description is not None:
      desc = f'{desc}. HAPI /about description: "{about_description}"'

    contact = get_and_strip('contact')
    if contact is not None:
      desc = f'{desc}. HAPI server contact: {contact}'

    contactID = get_and_strip('contactID')
    if contactID is not None and contactID != '' and contact.strip() != contactID.strip():
      desc = f'{desc}. HAPI server contactID: {contactID}'

    note = extra('note')
    if note:
      desc = f'{desc}. {note}'

    warning = extra('warning')
    if warning:
      desc = f'{desc}. {warning}'

    return desc.rstrip('.') + '.'

  def rights():
    licenseURL = utilrsw.get_path(dataset, 'info.licenseURL')
    if licenseURL is not None:
      if isinstance(licenseURL, str):
        licenseURL = [licenseURL]

      from urllib.parse import unquote, urlparse
      Rights = []
      for url in licenseURL:
        Right = {'RightsURI': url}
        parsed = urlparse(url)
        path_parts = parsed.path.rstrip('/').split('/')
        if parsed.hostname in ('spdx.org', 'www.spdx.org') and len(path_parts) >= 3 and path_parts[-2] == 'licenses':
          identifier = unquote(path_parts[-1])
          identifier = identifier.removesuffix('.html')
          if identifier:
            Right = {
              'SchemeURI': 'https://spdx.org/licenses/',
              'RightsIdentifierScheme': 'SPDX',
              'RightsIdentifier': identifier,
              'RightsURI': url
            }
        Rights.append(Right)

      return Rights

  data_formats = formats(capabilities)

  AccessInformation = copy.deepcopy(template)

  DOI = utilrsw.get_path(Spase, ['NumericalData.ResourceHeader.DOI'], None)
  if DOI is None:
    see = '.'
  else:
    see = f'. (See ResourceHeader/DOI: {DOI} for information on citing the dataset).'

  serverCitation = utilrsw.get_path(about, 'serverCitation')
  if serverCitation is not None and serverCitation.strip() != '':
    serverCitation = f'Repository (data provider) Citation: {serverCitation}{see}'
  else:
    serverCitation = f'No serverCitation provided in HAPI /about response for this server{see}'

  RepositoryID = about.get('x_SPASE', {}).get('RepositoryID', None)

  hapi_server_id = about.get('id', None)
  Name = "HAPI Server"
  for i in range(len(AccessInformation)):
    if RepositoryID is not None:
      AccessInformation[i]['RepositoryID'] = RepositoryID
    AccessInformation[i]['AccessURL']['Name'] = Name
    if hapi_server_id is not None:
      AccessInformation[i]['AccessURL']['Name'] = f"{hapi_server_id} {Name}"
    AccessInformation[i]['AccessURL']['ProductKey'] = dataset['id']
    AccessInformation[i]['Acknowledgement'] = serverCitation

  desc_default = AccessInformation[0]['AccessURL']['Description']
  desc = description(about, desc_default)
  if desc is not None:
    AccessInformation[0]['AccessURL']['Description'] = desc
  url = AccessInformation[0]['AccessURL']['URL'] = dataset['server_url']
  AccessInformation[0]['AccessURL']['URL'] = url
  AccessInformation[0]['Format'] = data_formats

  url = AccessInformation[1]['AccessURL']['URL']
  url = url.format(server=dataset['server'], dataset=dataset['id'])
  AccessInformation[1]['AccessURL']['URL'] = url
  AccessInformation[1]['Format'] = data_formats + AccessInformation[1]['Format']

  if False:
    languages, language_formats = script_info()

    desc = AccessInformation[2]['AccessURL']['Description'].format(languages=languages)
    AccessInformation[2]['AccessURL']['Description'] = desc
    url = AccessInformation[2]['AccessURL']['URL'].format(server=dataset['server'], dataset=dataset['id'])
    AccessInformation[2]['AccessURL']['URL'] = url
    AccessInformation[2]['Format'] = language_formats
  else:
    del AccessInformation[2]

  Rights = rights()
  if Rights is not None:
    for i in range(len(AccessInformation)):
      # RightsList occurs at most once, while Rights may occur multiple times.
      AccessInformation[i]['RightsList'] = {'Rights': copy.deepcopy(Rights)}

  Spase['NumericalData']['AccessInformation'] = AccessInformation


def _add_SpatialCoverage(Spase, dataset):
  """Populate SPASE SpatialCoverage in place from HAPI dataset info.

  Map ``geoLocation`` to CoordinateSystemName ``WGS84`` and
  ``CoordinateRepresentation`` ``Spherical`` coverage. Description notes
  that longitude and latitude are given in degrees, with optional elevation
  in meters. Note that SPASE does not have a way of specifying units for
  ``CenterLatitude``, ``CenterLongitude``, or ``CenterElevation``, so the units
  are conveyed only in the description.

  If ``location`` is present, verify that ``coordinateSystemName`` is in the
  SPASE XSD. Infer CoordinateRepresentation from ``vectorComponents``. A
  SpatialCoverage node is only created when one of the ``vectorComponents``
  is ``latitude``, ``longitude``, or ``altitude``.

  If three units are supplied, the description uses the units
  indexed by those three component names.
  """

  geoLocation = utilrsw.get_path(dataset, 'info.geoLocation')

  if geoLocation is not None:
    Spase['NumericalData']['SpatialCoverage'] = {
      'CoordinateSystem': {
        'CoordinateRepresentation': 'Spherical',
        'CoordinateSystemName': 'WGS84'
      },
      'CenterLatitude': geoLocation[1],
      'CenterLongitude': geoLocation[0]
    }
    if len(geoLocation) > 2:
      Spase['NumericalData']['SpatialCoverage']['CenterElevation'] = geoLocation[2]

    desc = "Longitude and Latitude are given in degrees. Elevation is given in meters."
    Spase['NumericalData']['SpatialCoverage']['Description'] = desc

    return

  # location given; no geoLocation.
  location = utilrsw.get_path(dataset, 'info.location')
  if location is None:
    return

  CoordinateSystemName = utilrsw.get_path(location, 'coordinateSystemName')
  CoordinateSystemNames = _spase_coordinate_systems()
  if CoordinateSystemName not in CoordinateSystemNames:
    log.warning(f"       CoordinateSystemName '{CoordinateSystemName}' not in "
                "SPASE XSD. Not adding SpatialCoverage/CoordinateSystem.")
    return

  if CoordinateSystemName is None:
    # SPASE requires both CoordinateSystemName and CoordinateRepresentation
    log.warning("       CoordinateSystemName is None. Not adding "
                "SpatialCoverage/CoordinateSystem.")
    return

  vectorComponents = utilrsw.get_path(location, 'vectorComponents')
  if vectorComponents is None:
    log.warning("       vectorComponents is None. Not adding SpatialCoverage.")
    return

  # If one of latitude, longitude, or altitude is present, set CoordinateRepresentation
  # to Spherical. If not, don't create SpatialCoverage because SPASE only supports
  # spherical positional information.
  if not set(vectorComponents) & {'latitude', 'longitude', 'altitude'}:
    # If intersection is empty, return without adding SpatialCoverage.
    return

  Spase['NumericalData']['SpatialCoverage'] = {
    'CoordinateSystem': {
      'CoordinateRepresentation': 'Spherical',
      'CoordinateSystemName': CoordinateSystemName
    }
  }

  SpatialCoverage = Spase['NumericalData']['SpatialCoverage']
  center_fields = {
    'latitude': 'CenterLatitude',
    'longitude': 'CenterLongitude',
    'altitude': 'CenterElevation'
  }
  point = utilrsw.get_path(location, 'point')
  for component, field in center_fields.items():
    if component in vectorComponents:
      # Map the component value to the corresponding SPASE center field.
      SpatialCoverage[field] = point[vectorComponents.index(component)]

  units = utilrsw.get_path(location, 'units')
  if units is None:
    return

  if isinstance(units, str):
    units = [units]

  if len(units) == 1:
    units = units * len(vectorComponents)

  desc = []
  for idx, component in enumerate(vectorComponents):
    if component in center_fields and idx < len(units):
      desc.append(f"{center_fields[component]} units: {units[idx]}")
  SpatialCoverage['Description'] = ', '.join(desc)


def _add_SpatialCoverage_test():
  Spase = {'NumericalData': {}}

  CoordinateSystem = {
    'CoordinateRepresentation': 'Spherical',
    'CoordinateSystemName': 'GSE'
  }

  # No spherical components: don't add SpatialCoverage.
  test = {
    'location': {
      'coordinateSystemName': CoordinateSystem['CoordinateSystemName'],
      'vectorComponents': ['x', 'y', 'z'],
      'point': [1, 2, 3],
      'units': ['m', 'm', 'km']
    },
    'SpatialCoverage': None
  }

  _add_SpatialCoverage(Spase, {'info': {'location': test['location']}})
  assert 'SpatialCoverage' not in Spase['NumericalData']


  # One component maps to CenterElevation.
  test = {
    'location': {
      'coordinateSystemName': CoordinateSystem['CoordinateSystemName'],
      'vectorComponents': ['x', 'y', 'altitude'],
      'point': [1, 2, 3],
      'units': ['m', 'm', 'km']
    },
    'SpatialCoverage': {
      'CoordinateSystem': CoordinateSystem,
      'CenterElevation': 3,
      'Description': 'CenterElevation units: km'
    }
  }

  _add_SpatialCoverage(Spase, {'info': {'location': test['location']}})
  assert Spase['NumericalData']['SpatialCoverage'] == test['SpatialCoverage']


  # Same as above, but string units.
  test = {
    'location': {
      'coordinateSystemName': CoordinateSystem['CoordinateSystemName'],
      'vectorComponents': ['x', 'y', 'altitude'],
      'point': [1, 2, 3],
      'units': 'km'
    },
    'SpatialCoverage': {
      'CoordinateSystem': CoordinateSystem,
      'CenterElevation': 3,
      'Description': 'CenterElevation units: km'
    }
  }

  _add_SpatialCoverage(Spase, {'info': {'location': test['location']}})
  assert Spase['NumericalData']['SpatialCoverage'] == test['SpatialCoverage']


  # Map all three spherical components and report their individual units.
  test = {
    'location': {
      'coordinateSystemName': CoordinateSystem['CoordinateSystemName'],
      'vectorComponents': ['latitude', 'longitude', 'altitude'],
      'point': [1, 2, 3],
      'units': ['deg', 'deg', 'km']
    },
    'SpatialCoverage': {
      'CoordinateSystem': CoordinateSystem,
      'CenterLatitude': 1,
      'CenterLongitude': 2,
      'CenterElevation': 3,
      'Description': ('CenterLatitude units: deg, '
                      'CenterLongitude units: deg, '
                      'CenterElevation units: km')
    }
  }

  _add_SpatialCoverage(Spase, {'info': {'location': test['location']}})
  assert Spase['NumericalData']['SpatialCoverage'] == test['SpatialCoverage']


  # A latitude/longitude pair omits CenterElevation.
  test = {
    'location': {
      'coordinateSystemName': CoordinateSystem['CoordinateSystemName'],
      'vectorComponents': ['latitude', 'longitude'],
      'point': [1, 2],
      'units': ['deg', 'deg']
    },
    'SpatialCoverage': {
      'CoordinateSystem': CoordinateSystem,
      'CenterLatitude': 1,
      'CenterLongitude': 2,
      'Description': ('CenterLatitude units: deg, '
                      'CenterLongitude units: deg')
    }
  }

  _add_SpatialCoverage(Spase, {'info': {'location': test['location']}})
  assert Spase['NumericalData']['SpatialCoverage'] == test['SpatialCoverage']


  # A single unit string applies to both latitude and longitude.
  test = {
    'location': {
      'coordinateSystemName': CoordinateSystem['CoordinateSystemName'],
      'vectorComponents': ['latitude', 'longitude'],
      'point': [1, 2],
      'units': 'deg'
    },
    'SpatialCoverage': {
      'CoordinateSystem': CoordinateSystem,
      'CenterLatitude': 1,
      'CenterLongitude': 2,
      'Description': ('CenterLatitude units: deg, '
                      'CenterLongitude units: deg')
    }
  }
  _add_SpatialCoverage(Spase, {'info': {'location': test['location']}})
  assert Spase['NumericalData']['SpatialCoverage'] == test['SpatialCoverage']


  # A latitude-only location produces just CenterLatitude and its unit.
  test = {
    'location': {
      'coordinateSystemName': CoordinateSystem['CoordinateSystemName'],
      'vectorComponents': ['latitude'],
      'point': [1],
      'units': 'deg'
    },
    'SpatialCoverage': {
      'CoordinateSystem': CoordinateSystem,
      'CenterLatitude': 1,
      'Description': 'CenterLatitude units: deg'
    }
  }
  _add_SpatialCoverage(Spase, {'info': {'location': test['location']}})
  assert Spase['NumericalData']['SpatialCoverage'] == test['SpatialCoverage']


  # An altitude-only location produces just CenterElevation and its unit.
  test = {
    'location': {
      'coordinateSystemName': CoordinateSystem['CoordinateSystemName'],
      'vectorComponents': ['altitude'],
      'point': [1],
      'units': 'km'
    },
    'SpatialCoverage': {
      'CoordinateSystem': CoordinateSystem,
      'CenterElevation': 1,
      'Description': 'CenterElevation units: km'
    }
  }
  _add_SpatialCoverage(Spase, {'info': {'location': test['location']}})
  assert Spase['NumericalData']['SpatialCoverage'] == test['SpatialCoverage']


  # Coordinate values and units follow vectorComponents, not SPASE field order.
  Spase = {'NumericalData': {}}
  test = {
    'location': {
      'coordinateSystemName': CoordinateSystem['CoordinateSystemName'],
      'vectorComponents': ['altitude', 'latitude', 'longitude'],
      'point': [3, 1, 2],
      'units': ['km', 'deg', 'deg']
    },
    'SpatialCoverage': {
      'CoordinateSystem': CoordinateSystem,
      'CenterLatitude': 1,
      'CenterLongitude': 2,
      'CenterElevation': 3,
      'Description': ('CenterElevation units: km, '
                      'CenterLatitude units: deg, '
                      'CenterLongitude units: deg')
    }
  }
  _add_SpatialCoverage(Spase, {'info': {'location': test['location']}})
  assert Spase['NumericalData']['SpatialCoverage'] == test['SpatialCoverage']


  # A longitude-only location without units omits the description.
  Spase = {'NumericalData': {}}
  test = {
    'location': {
      'coordinateSystemName': CoordinateSystem['CoordinateSystemName'],
      'vectorComponents': ['longitude'],
      'point': [2]
    },
    'SpatialCoverage': {
      'CoordinateSystem': CoordinateSystem,
      'CenterLongitude': 2
    }
  }
  _add_SpatialCoverage(Spase, {'info': {'location': test['location']}})
  assert Spase['NumericalData']['SpatialCoverage'] == test['SpatialCoverage']


  # geoLocation maps longitude, latitude, and elevation to WGS84 coverage.
  Spase = {'NumericalData': {}}
  test = {
    'geoLocation': [2, 1, 3],
    'SpatialCoverage': {
      'CoordinateSystem': {
        'CoordinateRepresentation': 'Spherical',
        'CoordinateSystemName': 'WGS84'
      },
      'CenterLatitude': 1,
      'CenterLongitude': 2,
      'CenterElevation': 3,
      'Description': ('Longitude and Latitude are given in degrees. '
                      'Elevation is given in meters.')
    }
  }
  _add_SpatialCoverage(Spase, {'info': {'geoLocation': test['geoLocation']}})
  assert Spase['NumericalData']['SpatialCoverage'] == test['SpatialCoverage']


  # An unsupported location leaves the geoLocation coverage intact.
  Spase = {'NumericalData': {}}
  test = {
    'geoLocation': [2, 1],
    'location': {
      'coordinateSystemName': 'UnknownCoordinateSystem',
      'vectorComponents': ['latitude', 'longitude'],
      'point': [4, 5]
    },
    'SpatialCoverage': {
      'CoordinateSystem': {
        'CoordinateRepresentation': 'Spherical',
        'CoordinateSystemName': 'WGS84'
      },
      'CenterLatitude': 1,
      'CenterLongitude': 2,
      'Description': ('Longitude and Latitude are given in degrees. '
                      'Elevation is given in meters.')
    }
  }
  _add_SpatialCoverage(Spase, {'info': {
    'geoLocation': test['geoLocation'],
    'location': test['location']
  }})
  assert Spase['NumericalData']['SpatialCoverage'] == test['SpatialCoverage']


def _add_ResourceHeader(Spase, dataset, about):
  import datetime

  def extract_doi(doi_string):
    DOI = None
    if doi_string.startswith('https://doi.org/'):
      return DOI
      #DOI = doi_string[len('https://doi.org/'):]
    if doi_string.startswith('doi:'):
      return DOI
      #DOI = doi_string[len('doi:'):]
    return DOI

  def informationURLs(dataset):
    url_template = 'https://hapi-server.org/servers/#server={server}&dataset={dataset}'
    url = url_template.format(server=dataset['server'], dataset=dataset['id'])
    InformationURLs = [{
      'Name': 'hapi-server.org',
      'URL': url,
      'Description': 'hapi-server.org Data Explorer page for dataset'
    }]

    resourceURL = utilrsw.get_path(dataset, 'info.resourceURL')
    if resourceURL is not None and resourceURL != url:
      InformationURLs.append({
        'Name': 'Resource URL from HAPI metadata',
        'URL': resourceURL,
        'Description': ('The URL in the resourceURL field in the HAPI /info response '
                        'for this dataset.')
      })

    additionalMetadata = utilrsw.get_path(dataset, 'info.additionalMetadata')
    if additionalMetadata is not None:
      if isinstance(additionalMetadata, dict):
        additionalMetadata = [additionalMetadata]

      for additional in additionalMetadata:
        InformationURL = {'Name': '', 'URL': ''}
        desc = []

        if 'contentURL' not in additional and 'content' not in additional:
          msg = f"{dataset['id']}: additionalMetadata entry missing one of 'contentURL' or 'content'"
          log.error(msg)
          continue

        if 'contentURL' in additional:
          InformationURL['URL'] = additional['contentURL']

        if 'content' in additional:
          url = f"{dataset['server_url']}/info?dataset={dataset['id']}"
          msg = ('Additional metadata content is available in the '
                 'additionalMetadata/content node in the given URL')
          desc.append(msg)
          InformationURL['URL'] = url

        if 'name' in additional:
          InformationURL['Name'] = additional['name']
        else:
          InformationURL['Name'] = 'Additional metadata'

        if 'aboutURL' in additional:
          desc.append(f"Metadata description: {additional['aboutURL']}")

        if 'schemaURL' in additional:
          desc.append(f"Metadata schema: {additional['schemaURL']}")


        note = ('The information in this InformationURL node is derived from '
                'an additionalMetadata node in HAPI /info response')

        if desc:
          InformationURL['Description'] = f'{" ".join(desc)}. {note}'
        else:
          InformationURL['Description'] = note

        InformationURLs.append(InformationURL)

    return InformationURLs

  if 'ResourceHeader' not in Spase['NumericalData']:
    Spase['NumericalData']['ResourceHeader'] = {}

  resource_header = Spase['NumericalData']['ResourceHeader']
  if not resource_header.get('ResourceName'):
    title = dataset.get('title')
    if title is not None and title.strip() == '':
      title = None
    resource_header['ResourceName'] = title or dataset['id']

  Spase['NumericalData']['ResourceHeader']['InformationURL'] = informationURLs(dataset)

  now = datetime.datetime.now(datetime.UTC).strftime('%Y-%m-%dT%H:%M:%SZ')
  Spase['NumericalData']['ResourceHeader']['ReleaseDate'] = now

  x_SPASE = about.get('x_SPASE', {})
  PersonID = x_SPASE.get('PersonID', 'spase://SMWG/Person/UNKNOWN')
  Contacts = [{'PersonID': PersonID, 'Role': 'HostContact'}]

  # Need to add from dataset/info/contact
  #Contacts.append({'PersonID': 'UNKNOWN', 'Role': 'GeneralContact'})

  Spase['NumericalData']['ResourceHeader']['Contact'] = Contacts

  extra = ""
  title = utilrsw.get_path(dataset, 'title')
  if title is not None:
    title = title.rstrip().rstrip('.')
  if title is None:
    dataset_id = utilrsw.get_path(dataset, 'id')
    if dataset_id is not None:
      extra += f'HAPI dataset id: "{dataset_id}". '
  else:
    extra += f'HAPI dataset title: "{title}". '

  for field in ['datasetCitation', 'resourceID', 'citation']:
    value = utilrsw.get_path(dataset, f'info.{field}')
    if value is not None:
      DOI = extract_doi(value)
      if DOI is not None:
        Spase['NumericalData']['ResourceHeader']['DOI'] = DOI
        break

      # This is not in mapping spreadsheet.
      extra += f'HAPI dataset {field}: "{value}". '

  extra = extra.strip()

  # info/description was mapped to
  #   Spase['NumericalData']['ResourceHeader']['Description']
  # already based on mapping in run.json.
  desc = Spase['NumericalData']['ResourceHeader'].get('Description', '')
  desc = desc.rstrip('.')
  if desc == '':
    desc = extra
  else:
    if extra == '':
      desc = f'{desc}.'
    else:
      desc = f'{desc}. {extra}'

  coda = ('The ReleaseDate is the date that this SPASE record was generated by '
          'an automated process. Changes are not tracked so the ReleaseDate may '
          'change when no changes have occured.')
  if desc != '':
    desc = desc.rstrip('.')
    desc = f'{desc}. {coda}'
  else:
    desc = coda

  Spase['NumericalData']['ResourceHeader']['Description'] = desc

  Note = ("This release date is the date the initial SPASE record was created "
          "by an automated process that does not track changes or update the "
          "revision history if changes occur. See ResourceHeader/Description "
          "for additional information.")

  Spase['NumericalData']['ResourceHeader']['RevisionHistory'] = {
    'RevisionEvent': {
      'ReleaseDate': now,
      'Note': Note
    }
  }


def _add_provided_SPASE(Spase, dataset):
  import copy

  def merge(base, override):
    for key, value in override.items():
      if isinstance(value, dict) and isinstance(base.get(key), dict):
        merge(base[key], value)
      else:
        base[key] = copy.deepcopy(value)

  additionalMetadata = utilrsw.get_path(dataset, 'info.additionalMetadata')
  if additionalMetadata is None:
    return
  if isinstance(additionalMetadata, dict):
    additionalMetadata = [additionalMetadata]

  NumericalData = copy.deepcopy(Spase['NumericalData'])
  for idx, additional in enumerate(additionalMetadata):
    source = f"{dataset['id']}: additionalMetadata[{idx}]"
    schema_url = additional.get('schemaURL')
    spase_schema = isinstance(schema_url, str) and schema_url.startswith(
      'http://www.spase-group.org/data/schema/'
    )
    content = additional.get('content')
    numerical_data = isinstance(content, dict) and 'NumericalData' in content
    if spase_schema != numerical_data:
      missing = 'content.NumericalData' if spase_schema else 'a SPASE schemaURL'
      log.warning(f"{source}: missing {missing}. Not applying SPASE additions.")
    if not (spase_schema and numerical_data):
      continue

    additions = content['NumericalData']
    if not isinstance(additions, dict):
      raise ValueError(f"{source}: content.NumericalData must be an object.")
    if 'AccessInformation' in additions:
      access = additions['AccessInformation']
      if not isinstance(access, list) or len(access) != 2:
        raise ValueError(f"{source}: AccessInformation must be an array of exactly two elements.")
      if not all(isinstance(entry, dict) for entry in access):
        raise ValueError(f"{source}: AccessInformation elements must be objects.")
      for i, entry in enumerate(access):
        merge(NumericalData['AccessInformation'][i], entry)

    if 'Parameter' in additions:
      parameter_additions = additions['Parameter']
      if not isinstance(parameter_additions, list):
        raise ValueError(f"{source}: Parameter must be an array.")
      parameters = {parameter['ParameterKey']: parameter
                    for parameter in NumericalData.get('Parameter', [])}
      original_units = {parameter['ParameterKey']: parameter.get('Units')
                        for parameter in Spase['NumericalData'].get('Parameter', [])}
      quantity_fields = ('Field', 'Particle', 'Wave', 'Mixed', 'Support', 'Undefined')
      for parameter in parameter_additions:
        if not isinstance(parameter, dict):
          raise ValueError(f"{source}: Parameter elements must be objects.")
        key = parameter.get('ParameterKey')
        if not isinstance(key, str) or key not in parameters:
          raise ValueError(f"{source}: ParameterKey {key!r} does not match a HAPI parameter.")
        if 'Name' in parameter:
          raise ValueError(f"{source}: Parameter {key!r}: Name cannot be supplied in SPASE additions.")
        units = original_units[key]
        if 'Units' in parameter and units is not None and parameter['Units'] != units:
          raise ValueError(f"{source}: Parameter {key!r}: Units conflict with HAPI units {units!r}.")
        quantities = [field for field in quantity_fields if field in parameter]
        if len(quantities) > 1:
          raise ValueError(f"{source}: Parameter {key!r}: only one quantity type may be supplied.")
        if quantities:
          for field in quantity_fields:
            if field != quantities[0]:
              parameters[key].pop(field, None)
        merge(parameters[key], parameter)

    merge(NumericalData, {key: value for key, value in additions.items()
                          if key not in ('AccessInformation', 'Parameter')})

  Spase['NumericalData'] = NumericalData


def _add_provided_SPASE_test():
  import copy
  from unittest.mock import patch

  schema_url = 'http://www.spase-group.org/data/schema/spase-2.8.0.xsd'

  default_spase1 = {
    'NumericalData': {
      'ResourceHeader': {
        'ResourceName': 'Default name',
        'Contact': [{'PersonID': 'spase://SMWG/Person/UNKNOWN', 'Role': 'HostContact'}]
      },
      'AccessInformation': [
        {'RepositoryID': 'spase://SMWG/Repository/UNKNOWN1',
         'AccessURL': {'URL': 'https://example.org/hapi'},
         'Format': ['CSV']
        },
        {'RepositoryID': 'spase://SMWG/Repository/UNKNOWN2',
         'AccessURL': {'URL': 'https://example.org/explorer'},
         'Format': ['PNG']
        }
      ]
    }
  }

  additionalMetadata1 = {
    'schemaURL': schema_url,
    'content': {
      'NumericalData': {
        'ResourceHeader': {
          'Contact': [
            {
              'PersonID': 'spase://SMWG/Person/UNKNOWN',
              'Role': 'MetadataContact'
          }
          ]
        },
        'AccessInformation': [
          {
            'RepositoryID': 'spase://SMWG/Repository/Info',
            'Format': ['JSON']
          },
          {
            'Acknowledgement': 'Dataset citation',
            'AccessURL': {'Name': 'Explorer'}
          }
        ],
        'InstrumentID': ['spase://SMWG/Instrument/UNKNOWN']
      }
    }
  }

  dataset = {
    'id': 'test',
    'info': {
      'additionalMetadata': additionalMetadata1
    }
  }

  original = copy.deepcopy(dataset)
  Spase = copy.deepcopy(default_spase1)
  _add_provided_SPASE(Spase, dataset)
  assert dataset == original

  data = Spase['NumericalData']
  assert data['ResourceHeader']['ResourceName'] == default_spase1['NumericalData']['ResourceHeader']['ResourceName']
  assert data['ResourceHeader']['Contact'] == additionalMetadata1['content']['NumericalData']['ResourceHeader']['Contact']
  assert data['AccessInformation'][0]['RepositoryID'] == additionalMetadata1['content']['NumericalData']['AccessInformation'][0]['RepositoryID']
  assert data['AccessInformation'][0]['Format'] == additionalMetadata1['content']['NumericalData']['AccessInformation'][0]['Format']
  assert data['AccessInformation'][1]['RepositoryID'] == default_spase1['NumericalData']['AccessInformation'][1]['RepositoryID']
  assert data['AccessInformation'][1]['Acknowledgement'] == additionalMetadata1['content']['NumericalData']['AccessInformation'][1]['Acknowledgement']
  for i in range(2):
    url = default_spase1['NumericalData']['AccessInformation'][i]['AccessURL']['URL']
    assert data['AccessInformation'][i]['AccessURL']['URL'] == url
  assert data['AccessInformation'][1]['AccessURL']['Name'] == additionalMetadata1['content']['NumericalData']['AccessInformation'][1].get('AccessURL', {}).get('Name', '')
  assert data['InstrumentID'] == additionalMetadata1['content']['NumericalData']['InstrumentID']

  # Check that modifying the Spase data does not affect the original dataset
  data['InstrumentID'].append('spase://SMWG/Instrument/Another')
  assert dataset == original


  contacts = [
    {'PersonID': 'spase://SMWG/Person/First', 'Role': 'MetadataContact'},
    {'PersonID': 'spase://SMWG/Person/Second', 'Role': 'MetadataContact'}
  ]
  additionalMetadata2 = {
    'schemaURL': schema_url,
    'content': {
      'NumericalData': {
        'ResourceHeader': {
          'Contact': contacts, 'ResourceName': 'Override name'
        }
      }
    }
  }
  dataset = {
    'id': 'test',
    'info': {
      'additionalMetadata': [additionalMetadata1, additionalMetadata2]
    }
  }
  Spase = copy.deepcopy(default_spase1)
  _add_provided_SPASE(Spase, dataset)
  assert Spase['NumericalData']['ResourceHeader']['Contact'] == contacts
  assert Spase['NumericalData']['ResourceHeader']['ResourceName'] == additionalMetadata2['content']['NumericalData']['ResourceHeader']['ResourceName']
  assert Spase['NumericalData']['InstrumentID'] == additionalMetadata1['content']['NumericalData']['InstrumentID']


  warning_tests = [
    ({'schemaURL': schema_url}, 1),
    (
      {'content':
        {
          'NumericalData': additionalMetadata1['content']['NumericalData']}
        },
      1
    ),
    (
      {
        'schemaURL': 'https://example.org/schema',
        'content': {
          'NumericalData': additionalMetadata1['content']['NumericalData']}
      },
      1
    ),
    (
      {
        'schemaURL': 'https://example.org/schema',
        'content':
          {'Other':
            {}}
          },
      0
    ),
    (
      {
        'contentURL': 'https://example.org/metadata'
      },
      0
    )
  ]
  for metadata, warning_count in warning_tests:
    Spase = copy.deepcopy(default_spase1)
    with patch(__name__ + '.log') as logger:
      _add_provided_SPASE(Spase, {'id': 'test', 'info': {'additionalMetadata': metadata}})
      assert logger.warning.call_count == warning_count
    assert Spase == default_spase1

  for AccessInformation in ({}, [], [{}], [{}, {}, {}], None, 'xx', [None, {}]):
    invalid = {
      'schemaURL': schema_url,
      'content': {
        'NumericalData': {
          'AccessInformation': AccessInformation
        }
      }
    }
    dataset = {
      'id': 'test',
      'info': {
        'additionalMetadata': [additionalMetadata1, invalid]
      }
    }
    Spase = copy.deepcopy(default_spase1)
    try:
      _add_provided_SPASE(Spase, dataset)
    except ValueError as error:
      assert 'AccessInformation' in str(error)
    else:
      raise AssertionError(f'Invalid AccessInformation accepted: {AccessInformation!r}')
    assert Spase == default_spase1


def _add_provided_SPASE_Parameter_test():
  import copy

  dataset = {
    'id': 'test',
    'info': {
      'parameters': [
        {
          'name': 'Time',
          'units': 'UTC',
          'description': 'Time of the observation'
        },
        {
          'name': 'parameterA',
          'units': 'nT',
          'description': 'Description of parameterA'
        }
      ],
      'additionalMetadata': {
        'schemaURL': 'http://www.spase-group.org/data/schema/spase-2.8.0.xsd',
        'content': {
          'NumericalData': {
            'Parameter': [
              {
                'ParameterKey': 'parameterA',
                'ValidMin': -65534.0,
                'ValidMax': 65534.0,
                'Units': 'nT'
              }
            ]
          }
        }
      }
    }
  }
  default_spase = {
    'NumericalData': {}
  }
  _add_Parameter(default_spase, dataset, cfg['config']['hapi2spase']['parameter'])
  original = copy.deepcopy(dataset)
  Spase = copy.deepcopy(default_spase)
  _add_provided_SPASE(Spase, dataset)

  parameters = Spase['NumericalData']['Parameter']
  assert [parameter['ParameterKey'] for parameter in parameters] == ['Time', 'parameterA']
  assert parameters[0] == default_spase['NumericalData']['Parameter'][0]
  assert parameters[1]['Name'] == 'parameterA'
  assert parameters[1]['Description'] == 'Description of parameterA'
  assert parameters[1]['Units'] == 'nT'
  assert parameters[1]['ValidMin'] == -65534.0
  assert parameters[1]['ValidMax'] == 65534.0
  assert dataset == original

  additionalMetadata2 = copy.deepcopy(dataset['info']['additionalMetadata'])
  additionalMetadata2['content']['NumericalData']['Parameter'] = [
    {
      'ParameterKey': 'parameterA',
      'ValidMin': -100.0,
      'Field': {
        'FieldQuantity': 'Magnetic'
      }
    },
    {
      'ParameterKey': 'Time',
      'Description': 'Updated time description'
    }
  ]
  dataset['info']['additionalMetadata'] = [
    original['info']['additionalMetadata'],
    additionalMetadata2
  ]
  Spase = copy.deepcopy(default_spase)
  _add_provided_SPASE(Spase, dataset)
  parameters = Spase['NumericalData']['Parameter']
  assert parameters[0]['Description'] == 'Updated time description'
  assert parameters[1]['ValidMin'] == -100.0
  assert parameters[1]['ValidMax'] == 65534.0
  assert parameters[1]['Field']['FieldQuantity'] == 'Magnetic'
  assert 'Undefined' not in parameters[1]

  error_tests = [
    ({}, 'Parameter must be an array'),
    ([None], 'Parameter elements must be objects'),
    (
      [
        {
          'ValidMin': -1.0
        }
      ],
      'does not match a HAPI parameter'
    ),
    (
      [
        {
          'ParameterKey': 'unknown'
        }
      ],
      'does not match a HAPI parameter'
    ),
    (
      [
        {
          'ParameterKey': 'parameterA',
          'Name': 'Hello'
        }
      ],
      'Name cannot be supplied'
    ),
    (
      [
        {
          'ParameterKey': 'parameterA',
          'Units': 'mT'
        }
      ],
      'Units conflict'
    ),
    (
      [
        {
          'ParameterKey': 'parameterA',
          'Field': {},
          'Support': {}
        }
      ],
      'only one quantity type'
    )
  ]
  for parameter_additions, message in error_tests:
    dataset = copy.deepcopy(original)
    dataset['info']['additionalMetadata']['content']['NumericalData']['Parameter'] = parameter_additions
    Spase = copy.deepcopy(default_spase)
    try:
      _add_provided_SPASE(Spase, dataset)
    except ValueError as error:
      assert message in str(error)
    else:
      raise AssertionError(f'Invalid Parameter additions accepted: {parameter_additions!r}')
    assert Spase == default_spase

  dataset = copy.deepcopy(original)
  del dataset['info']['parameters'][1]['units']
  Spase = {
    'NumericalData': {}
  }
  _add_Parameter(Spase, dataset, cfg['config']['hapi2spase']['parameter'])
  _add_provided_SPASE(Spase, dataset)
  assert Spase['NumericalData']['Parameter'][1]['Units'] == 'nT'


def _reorder(Spase):
  # TODO: These should be obtained from the SPASE schema, not hardcoded here.
  key_order = ['ResourceID', 'NamingAuthority', 'ResourceType', 'ResourceHeader',
               'AccessInformation', 'ProcessingLevel', 'ProviderName',
               'ProviderResourceName', 'ProviderProcessingLevel', 'ProviderVersion',
               'InstrumentID', 'MeasurementType', 'TemporalDescription',
               'SpectralRange', 'ObservedRegion', 'SpatialCoverage', 'Caveats',
               'Keyword', 'InputResourceID', 'Parameter', 'Extension']
  rh_key_order = ['ResourceName', 'AlternateName', 'DOI', 'ReleaseDate', 'RevisionHistory',
                   'Description', 'Acknowledgement', 'PublicationInfo', 'Contact',
                   'InformationURL', 'Association', 'PriorID']
  access_info_key_order = ['RepositoryID', 'Availability', 'AccessRights',
                           'RightsList', 'AccessURL', 'Format',
                           'Acknowledgement']
  access_url_key_order = ['Name', 'URL', 'Style', 'ProductKey', 'Description',
                          'Language']
  parameter_key_order = ['Name', 'Set', 'ParameterKey', 'Description', 'UCD',
                          'Caveats', 'Cadence', 'CadenceMin', 'CadenceMax', 'Units',
                          'UnitsConversion', 'StandardUnits', 'CoordinateSystem',
                          'RenderingHints', 'Structure', 'ValidMin', 'ValidMax',
                          'FillValue', 'Field', 'Particle', 'Wave', 'Mixed',
                          'Support', 'Undefined', 'SpatialCoverage']

  NumericalData = Spase['NumericalData']
  NumericalData['ResourceHeader'] = utilrsw.reorder_dict(
    NumericalData['ResourceHeader'], rh_key_order
  )
  AccessInformation = NumericalData['AccessInformation']
  for i in range(len(AccessInformation)):
    AccessInformation[i]['AccessURL'] = utilrsw.reorder_dict(
      AccessInformation[i]['AccessURL'], access_url_key_order
    )
    AccessInformation[i] = utilrsw.reorder_dict(AccessInformation[i], access_info_key_order)
  Parameters = NumericalData.get('Parameter', [])
  for i in range(len(Parameters)):
    Parameters[i] = utilrsw.reorder_dict(Parameters[i], parameter_key_order)
  Spase['NumericalData'] = utilrsw.reorder_dict(NumericalData, key_order)


def _xml_content(Spase):
  import xmltodict

  attr_keys = ('xmlns', 'xmlns:xsi', 'xsi:schemaLocation')
  xml_root = {(f'@{k}' if k in attr_keys else k): v for k, v in Spase.items()}
  return xmltodict.unparse({'Spase': xml_root}, pretty=True, indent='  ')


def _read(outfile):
  import xmltodict
  with open(outfile, 'r', encoding='utf-8') as f:
    content = f.read()
  return xmltodict.parse(content)


def _write(Spase, out_file):
  import os

  # If out_file exists, read it and find ReleaseDate. Modify ReleaseDate in Spase
  if os.path.exists(out_file):
    try:
      log.info(f"       Reading previous SPASE file {out_file}")
      Spase_previous = _read(out_file)['Spase']
    except Exception as e:
      log.error(f"       Error reading previous SPASE file {out_file}: {e}")
      return

    p = 'NumericalData.ResourceHeader.RevisionHistory.RevisionEvent.ReleaseDate'
    release_date_previous = utilrsw.get_path(Spase_previous, p)
    if release_date_previous:
      msg = f"       Using previous RevisionEvent.ReleaseDate of {release_date_previous}."
      log.info(msg)
      Spase = utilrsw.set_path(Spase, release_date_previous, p)

  xml_content = _xml_content(Spase)
  log.info(f'       Writing {out_file}')
  utilrsw.write(out_file, xml_content)

  if False:
    json_file = out_file.replace('.xml', '.json')
    log.info(f'       Writing {json_file}')
    utilrsw.write(json_file, Spase)


@lru_cache(maxsize=1)
def _read_schema():
  import os

  config = cfg['config']['Spase']
  schema_url = _schema_xsd_url(config['SchemaURL'], config['Version'])
  file = os.path.join(hapimeta.DATA_DIR, 'tmp', schema_url.split('/')[-1])
  os.makedirs(os.path.dirname(file), exist_ok=True)
  if not os.path.exists(file):
    log.info(f"Downloading {schema_url} to {file}")
  else:
    log.info(f"Reading {file}")
  response = utilrsw.net.get_conditional(schema_url, file=file, stream=False, progress=False)
  return response['data']


def _validate(Spase, schema, exit_on_exception=False):
  """Validate the in-memory record before writing; return whether it is valid."""
  from lxml import etree

  schema_url = _schema_xsd_url(Spase['xmlns'], Spase['Version'])
  resource_id = Spase['NumericalData'].get('ResourceID', '<unknown ResourceID>')

  try:
    schema = etree.XMLSchema(etree.fromstring(schema))
    log.info(f'       Validating against {schema_url.split("/")[-1]}')
    doc = etree.fromstring(_xml_content(Spase).encode('utf-8'))
    if not schema.validate(doc):
      for error in schema.error_log:
        log.error(f'        {error}')
      if exit_on_exception:
        raise ValueError(f"SPASE validation failed for {resource_id}")
      return False
    log.info('       Valid')
    return True
  except (etree.LxmlError, ValueError, TypeError) as e:
    log.error(f'       Validation error: {e}')
    if exit_on_exception:
      raise
    return False


def _schema_xsd_url(schema_url, version):
  return f'{schema_url}/spase-{version}.xsd'


def _spase_stub():
  config = cfg['config']['Spase']
  SchemaURL = config.get('SchemaURL', None)
  Version = config.get('Version')
  Spase = {
    'xmlns': SchemaURL,
    'xmlns:xsi': 'http://www.w3.org/2001/XMLSchema-instance',
    'xsi:schemaLocation': f'{SchemaURL} {_schema_xsd_url(SchemaURL, Version)}',
    'Version': Version,
    'NumericalData': {
      'AccessInformation': [],
      'Parameter': []
    }
  }
  return Spase


def _normalize_datetime(value):
  """Ensure a date/datetime string has a time component for SPASE schema compliance.

  E.g. '2016-12-31Z' -> '2016-12-31T00:00:00Z'
       '2016-12-31'  -> '2016-12-31T00:00:00Z'
  """
  from hapiclient import hapitime2datetime
  value_dt = hapitime2datetime(value, allow_missing_Z=True)[0]
  return value_dt.strftime('%Y-%m-%dT%H:%M:%SZ')


def _spase_coordinate_systems():
  """Return the CoordinateSystemName values in the configured SPASE XSD."""
  from lxml import etree

  schema = etree.fromstring(_read_schema())
  namespaces = {'xs': 'http://www.w3.org/2001/XMLSchema'}
  path = "./xs:simpleType[@name='CoordinateSystemName']/xs:restriction/xs:enumeration"
  values = schema.findall(path, namespaces=namespaces)
  if not values:
    raise ValueError('No CoordinateSystemName values found in the SPASE XSD.')
  return [value.attrib['value'] for value in values]


if __name__ == '__main__':
  _add_SpatialCoverage_test()
  _add_provided_SPASE_test()
  _add_provided_SPASE_Parameter_test()
