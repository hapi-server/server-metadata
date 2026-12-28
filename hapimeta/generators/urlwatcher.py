"""Run with python run.py urlwatcher.

Read generated abouts metadata and write missing test configs under
data/urlwatcher/. Use x_URLWatcher as the complete test array when present,
skip explicit nulls, and otherwise generate tests from urlwatcher.json and x_url.

Replace '/' with '-' in filenames and reject conflicting filename mappings.
Register original IDs in hapi.json without replacing existing entries or
test configs. For new IDs, production takes precedence over dev, then test.
"""

import json
import re
import sys
from pathlib import Path

import hapimeta


def read_feed(source):
  print(f"Reading {source}")
  abouts = json.loads(source.read_text(encoding="utf-8"))
  if not isinstance(abouts, list):
    raise ValueError(f"{source}: expected a JSON array")
  return abouts


def config_names(abouts, source):
  owners = {}
  configs = []
  for about in abouts:
    server_id = about.get("id") if isinstance(about, dict) else None
    if (not isinstance(server_id, str) or not server_id or
        server_id in (".", "..") or re.search(r'[\\<>:"|?*\x00-\x1f]', server_id)):
      print(f"Skipping unsupported server ID {json.dumps(server_id)} from {source}",
            file=sys.stderr)
      continue
    name = server_id.replace("/", "-")
    key = name.lower()
    owner = owners.setdefault(key, server_id)
    if owner != server_id:
      raise ValueError(
        f"Conflicting URLWatcher categories: {owner} and {server_id} both map to {key}"
      )
    configs.append((about, server_id, f"{name}.json"))
  return configs


def test_definitions(about, templates):
  if "x_URLWatcher" in about:
    tests = about["x_URLWatcher"]
    if not isinstance(tests, list):
      raise ValueError("x_URLWatcher must be an array of test definitions")
    return tests

  base = about.get("x_url")
  if not isinstance(base, str) or not re.match(r"https?://[^/]+", base, re.I):
    raise ValueError("has no valid HTTP(S) x_url")
  return [
    {**test, "url": base if test["testName"] == "landing"
     else f"{base.rstrip('/')}/{test['testName']}"}
    for test in templates
  ]


def generate_tests(root, source, directory, abouts, templates, entries):
  try:
    configs = config_names(abouts, source)
    (root / directory).mkdir(parents=True, exist_ok=True)
  except (OSError, ValueError) as error:
    print(f"{source}: {error}", file=sys.stderr)
    return False

  success = True
  for about, server_id, name in configs:
    config = root / directory / name
    config_path = f"{directory}/{name}"
    if "x_URLWatcher" in about and about["x_URLWatcher"] is None:
      print(f"Skipping {server_id}: x_URLWatcher is null in {source}")
      continue
    if config.exists():
      print(f"Keeping existing test config {config_path}")
    else:
      try:
        tests = test_definitions(about, templates)
        with config.open("x", encoding="utf-8") as output:
          output.write(json.dumps(tests, ensure_ascii=False, indent="\t") + "\n")
        print(f"Created {config}")
      except FileExistsError:
        print(f"Keeping existing test config {config_path}")
      except (OSError, ValueError) as error:
        print(f"{source}: {server_id}: {error}", file=sys.stderr)
        success = False
        continue

    if server_id not in entries:
      entries[server_id] = config_path
      print(f"Adding {json.dumps(server_id, ensure_ascii=False)} to hapi.json: {config_path}")
    elif entries[server_id] != config_path:
      print(f"Keeping hapi.json mapping for {json.dumps(server_id, ensure_ascii=False)}: "
            f"{entries[server_id]} (not {config_path})")
  return success


def run():
  args = hapimeta.cli()
  data_dir = Path(hapimeta.DATA_DIR)
  root = data_dir / "urlwatcher"
  manifest = root / "hapi.json"
  exists = manifest.exists()
  entries = json.loads(manifest.read_text(encoding="utf-8")) if exists else {}
  if not isinstance(entries, dict):
    raise ValueError(f"{manifest}: expected a JSON object")
  size = len(entries)
  templates = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
  feeds = []
  for suffix in ("", "-dev", "-test"):
    source = data_dir / f"abouts{suffix}.json"
    abouts = read_feed(source)
    if args.servers is not None:
      abouts = [about for about in abouts
                if isinstance(about, dict) and about.get("id") in args.servers]
    elif args.n_servers is not None:
      abouts = abouts[:args.n_servers]
    feeds.append((source, f"servers{suffix}", abouts))
  results = [
    generate_tests(root, source, directory, abouts, templates, entries)
    for source, directory, abouts in feeds
  ]
  if not all(results):
    raise RuntimeError(f"Did not write {manifest} because test generation reported errors")
  added = len(entries) - size
  if not exists or added:
    manifest.write_text(json.dumps(entries, ensure_ascii=False, indent=4) + "\n",
                        encoding="utf-8")
    print(f"Wrote {manifest}: {added} added, {size} kept, {len(entries)} total")
  else:
    print(f"Unchanged {manifest}: {size} entries, none added")


if __name__ == "__main__":
  run()
