"""Run with python run.py urlwatcher.

Read generated abouts metadata and write x_URLWatcher test arrays to configs
under data/urlwatcher/. Remove configs for explicit nulls.

Replace '/' with '-' in filenames and reject conflicting filename mappings.
Register original IDs in hapi.json without replacing existing entries.
For new IDs, production takes precedence over dev, then test.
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


def plan_configs(source, directory, abouts):
  writes = []
  removals = set()
  for about, server_id, name in config_names(abouts, source):
    config_path = f"{directory}/{name}"
    if "x_URLWatcher" not in about:
      raise ValueError(f"{source}: {server_id}: missing x_URLWatcher; refresh abouts metadata first")
    tests = about["x_URLWatcher"]
    if tests is None:
      removals.add(config_path)
      continue
    if not isinstance(tests, list):
      raise ValueError(f"{source}: {server_id}: x_URLWatcher must be an array of test definitions")
    content = json.dumps(tests, ensure_ascii=False, indent="\t") + "\n"
    writes.append((server_id, config_path, content))
  return writes, removals


def write_config(config, content):
  exists = config.exists()
  if exists and config.read_text(encoding="utf-8") == content:
    print(f"Unchanged {config}")
  else:
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(content, encoding="utf-8")
    print(f"{'Updated' if exists else 'Created'} {config}")


def run():
  args = hapimeta.cli()
  data_dir = Path(hapimeta.DATA_DIR)
  root = data_dir / "urlwatcher"
  manifest = root / "hapi.json"
  exists = manifest.exists()
  entries = json.loads(manifest.read_text(encoding="utf-8")) if exists else {}
  if not isinstance(entries, dict):
    raise ValueError(f"{manifest}: expected a JSON object")
  previous = entries.copy()
  removals = set()
  writes = []
  for suffix in ("", "-dev", "-test"):
    source = data_dir / f"abouts{suffix}.json"
    abouts = read_feed(source)
    if args.servers is not None:
      abouts = [about for about in abouts
                if isinstance(about, dict) and about.get("id") in args.servers]
    elif args.n_servers is not None:
      abouts = abouts[:args.n_servers]
    feed_writes, feed_removals = plan_configs(source, f"servers{suffix}", abouts)
    writes.extend(feed_writes)
    removals.update(feed_removals)

  entries = {key: value for key, value in entries.items()
             if not isinstance(value, str) or value not in removals}
  for server_id, config_path, content in writes:
    if config_path in removals:
      continue
    write_config(root / config_path, content)
    if server_id not in entries:
      entries[server_id] = config_path
      print(f"Registering {json.dumps(server_id, ensure_ascii=False)} in hapi.json: {config_path}")
    elif entries[server_id] != config_path:
      print(f"Keeping hapi.json mapping for {json.dumps(server_id, ensure_ascii=False)}: "
            f"{entries[server_id]} (not {config_path})")
  added = len(entries.keys() - previous.keys())
  removed = len(previous.keys() - entries.keys())
  kept = len(entries.keys() & previous.keys())
  if not exists or entries != previous:
    root.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps(entries, ensure_ascii=False, indent=4) + "\n",
                        encoding="utf-8")
    print(f"Wrote {manifest}: {added} added, {removed} removed, {kept} kept, {len(entries)} total")
  else:
    print(f"Unchanged {manifest}: {len(entries)} entries")

  for config_path in sorted(removals):
    config = root / config_path
    try:
      config.unlink()
    except FileNotFoundError:
      continue
    print(f"Removed {config}")


if __name__ == "__main__":
  run()
