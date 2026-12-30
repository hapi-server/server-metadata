import re
from pathlib import Path

from requests import RequestException
import utilrsw

import hapimeta

log = hapimeta.logger('abouts')
cfg = hapimeta.config('abouts')

SPASE_DEFAULTS = {
  'PersonID': 'spase://SMWG/Person/UNKNOWN',
  'RepositoryID': 'spase://SMWG/Repository/UNKNOWN',
}

def run():
  args = hapimeta.cli()
  servers = args.servers
  if servers is None and args.n_servers is not None:
    abouts_all = utilrsw.read(f'{cfg["repo_dir"]}/abouts.json')
    servers = [about['id'] for about in abouts_all[:args.n_servers]]
  log.info(f"Generating abouts for {servers}")
  abouts(servers)

def abouts(servers_only=None):

  publish = servers_only is None
  if publish:
    utilrsw.git.clone_or_pull(cfg['repo_dir'], cfg['repo_url'], logger=log)

  for file in cfg['files']:
    last = f'{cfg["repo_dir"]}/{file}'
    default = f'{cfg["repo_dir"]}/defaults/{file}'

    kwargs = {
      "timeout": cfg['timeout'],
      "retries": cfg['retries'],
      "simulate": cfg['simulate'],
    }
    updated = _update(servers_only, last, default, **kwargs)
    if updated is not None:
      _write(updated, last)

  if publish:
    _write_legacy()
    msg = "Update abouts.json, all.txt, all_.txt [skip ci]"
    utilrsw.git.push(cfg['repo_dir'], cfg['repo_url'], msg, logger=log)


def _dict_diff(old, new, ignore=None):
  import json
  import deepdiff

  old_filtered = old
  new_filtered = new
  if ignore is not None:
    old_filtered = {k: v for k, v in old.items() if k not in ignore}
    new_filtered = {k: v for k, v in new.items() if k not in ignore}

  diff = deepdiff.DeepDiff(old_filtered, new_filtered, ignore_order=True)
  diff = json.loads(diff.to_json())

  return diff


def _read_optional_records(filename):
  try:
    records = utilrsw.read(str(filename))
  except FileNotFoundError:
    return {}
  if not isinstance(records, dict) or not all(isinstance(record, dict) for record in records.values()):
    raise ValueError(f"{filename}: expected an object of records keyed by x_url")
  return records


def _valid_url(url):
  return isinstance(url, str) and re.match(r'https?://[^/\s]+', url, re.I) is not None


def _default_urlwatcher_tests(base, templates):
  return [
    {**test, 'url': base if test['testName'] == 'landing'
     else f"{base.rstrip('/')}/{test['testName']}"}
    for test in templates
  ]


def _update(servers, lasts_fname, defaults_fname,
            timeout=20, retries=3, simulate=False):
  import copy

  keys_added = ['x_LastUpdateAttempt',
                'x_LastUpdateError',
                'x_LastChange',
                'x_LastChangeDiff'
              ]

  log.info(f"Reading default abouts.json from {defaults_fname}")
  try:
    defaults = utilrsw.read(defaults_fname)
  except Exception as exc:
    log.error(f"Cannot continue. Error reading {defaults_fname}: {exc}")
    exit(1)

  if servers is not None:
    defaults = [about for about in defaults if about['id'] in servers]
    if not defaults:
      log.info(f"No selected servers in {defaults_fname}; leaving {lasts_fname} unchanged")
      return None

  log.info(f"Reading last abouts.json from {lasts_fname}")
  try:
    lasts = utilrsw.read(lasts_fname)
  except FileNotFoundError as exc:
    if servers is not None:
      raise RuntimeError(f"Cannot preserve unselected entries in {lasts_fname}: {exc}") from exc
    log.info(f"No previous records in {lasts_fname}")
    lasts = []
  last_indices = {about['id']: idx for idx, about in enumerate(lasts)}

  cache_file = Path(hapimeta.DATA_DIR) / 'tmp' / 'abouts-cache.json'
  cache = _read_optional_records(cache_file)
  cache_changed = False
  urlwatcher_templates = None

  abouts_updated = []
  if servers is not None:
    abouts_updated = copy.deepcopy(lasts)
  for default in defaults:
    log.info("")

    if 'x_url' not in default:
      log.error(f"Cannot continue. default about missing x_url: {default}")
      continue

    url = default['x_url']
    server_id = default['id']
    if not _valid_url(url):
      raise ValueError(f"{defaults_fname}: {server_id}: invalid x_url {url!r}")
    index = last_indices.get(server_id)
    last = lasts[index] if index is not None else {}
    x_LastUpdateError = None
    try:
      new = hapimeta.get(url + '/about', timeout=timeout, retries=retries, log=log)
      if not isinstance(new, dict):
        raise ValueError('expected a JSON object')
      code = utilrsw.get_path(new, ['status', 'code'])
      if code is not None and int(code) != 1200:
        raise ValueError(f"returned status {new['status']}")
      if 'x_url' in new and not _valid_url(new['x_url']):
        raise ValueError(f"returned invalid x_url {new['x_url']!r}")
    except (RequestException, ValueError, TypeError) as exc:
      x_LastUpdateError = str(exc)
      log.warning(f"{url}/about: {exc}")
    else:
      if new != cache.get(url):
        cache[url] = new
        cache_changed = True

    about_updated = {**default, **cache.get(url, {}), 'id': server_id, 'x_url': url}
    for key in keys_added:
      about_updated.pop(key, None)
    about_updated.setdefault('x_SPASE', SPASE_DEFAULTS.copy())
    if 'x_URLWatcher' not in about_updated:
      if urlwatcher_templates is None:
        template_path = Path(__file__).with_name('urlwatcher.json')
        urlwatcher_templates = utilrsw.read(str(template_path))
      about_updated['x_URLWatcher'] = _default_urlwatcher_tests(url, urlwatcher_templates)

    if simulate:
      import random
      about_updated['title'] = f"{last.get('title', '')}{random.random()}"
      if 'contact' in last:
        about_updated['contact'] = last['contact'] + 'x'

    about_updated['x_LastUpdateAttempt'] = utilrsw.time.utc_now()

    if x_LastUpdateError is not None:
      about_updated['x_LastUpdateError'] = x_LastUpdateError

    diff = _dict_diff(last, about_updated, ignore=keys_added)
    if diff:
      msg = "Change found between updated and last about for "
      msg += f"{about_updated['x_url']}: {diff}"
      log.info(msg)
      about_updated['x_LastChange'] = utilrsw.time.utc_now()
      about_updated['x_LastChangeDiff'] = diff

    if servers is not None and index is not None:
      abouts_updated[index] = about_updated
    else:
      abouts_updated.append(about_updated)

  if cache_changed:
    utilrsw.write(str(cache_file), cache, atomic=True)
  return abouts_updated


def _write_legacy():

  def to_string(abouts, style='simple'):
    lines = ""
    for about in abouts:

      for key in ['title', 'id', 'contact', 'contactID']:
        if key not in about:
          about[key] = ''

      if style == 'simple':
        lines += f"{about['x_url']}\n"
      else:
        lines += f"{about['x_url']}, {about['title']}, {about['id']}, "
        lines += f"{about['contact']}, {about['contactID']}\n"

    return lines

  base = utilrsw.read('servers/abouts.json')
  test = utilrsw.read('servers/abouts-test.json')

  abouts_all = base + test

  abouts_all_str = to_string(abouts_all, style='detailed')
  fname = 'servers/all_.txt'
  log.info(f"Writing {fname}")
  utilrsw.write(fname, abouts_all_str)

  abouts_all_str = to_string(abouts_all, style='simple')
  fname = 'servers/all.txt'
  log.info(f"Writing {fname}")
  utilrsw.write(fname, abouts_all_str)

  dev = utilrsw.read('servers/abouts-dev.json')

  abouts_all_str = to_string(dev + test, style='detailed')
  fname = 'servers/dev.txt'
  log.info(f"Writing {fname}")
  utilrsw.write(fname, abouts_all_str)


def _write(abouts, fname):

  import os

  log.info(f"Writing {fname}")
  utilrsw.write(fname, abouts)

  fname = os.path.basename(fname)
  fname = os.path.join(hapimeta.DATA_DIR, fname)
  log.info(f"Writing {fname}")
  utilrsw.write(fname, abouts)


if __name__ == '__main__':
  run()