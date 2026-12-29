# About

This repository contains code that requests all metadata from all HAPI servers daily and creates additional metadata and plots. 

* `python run.py abouts` updates [abouts.json](https://github.com/hapi-server/servers/blob/master/abouts.json), which contains the master list of HAPI servers; see also the [README](https://github.com/hapi-server/servers/) of its repository.

  With `--servers server_id`, only the selected servers are updated. The written
  files retain the full existing lists, with unselected entries and their order
  unchanged. Selected new servers are appended. Updates are committed and pushed
  to the servers repository, including when `--servers` is specified.

* `python run.py catalogs` reads `/catalog` responses (which contain a list of datasets) from each server in `abouts.json`. The `/info` response for each dataset from each server is then requested. The catalog response for each server is stored in a subdirectory of [hapi-server.org/meta/catalogs](https://hapi-server.org/meta/catalogs). The `/info` responses for each dataset are stored in a subdirectory of [hapi-server.org/meta/infos](https://hapi-server.org/meta/infos). The file [catalogs-all.json](https://hapi-server.org/meta/catalogs-all.json) contains all `/catalog` and `/info` responses in a single file.

* `python run.py availabilities` creates dataset availability plots based on the `{start,stop}Date` found in the dataset `/info` responses. Plots are stored at [hapi-server.org/meta/availabilities/](https://hapi-server.org/meta/availabilities/), and they are visible at [hapi-server.org/servers](https://hapi-server.org/servers) when selecting a server and clicking "View SERVER Time Range Coverage."

* `python run.py spase` creates partial SPASE records for all datasets of all servers. It uses `spase.json` for configuration information. The output is stored in [https://hapi-server.org/meta/spase/](hapi-server.org/meta/spase/).

Commands that read prebuilt catalogs use `data/catalog/{server_id}-all.json`
when `--servers` is specified. With `--use-remote-catalog`, they download
`catalog/{server_id}-all.json` from `common.DATA_DIR_REMOTE` in `run.json`,
caching the files under `data/tmp/catalog/`. These files
contain each server's about, capabilities, and catalog metadata, including
dataset `/info` responses. Regenerate older catalog-only files with
`python run.py catalogs --servers server_id`. Without `--servers`, the
combined catalog is used; `--use-remote-catalog` downloads `common.ALL_FILE`
from `common.DATA_DIR_REMOTE` and caches it under `data/tmp/`.

SPASE uses dataset info from the catalog by default. To test conversion of
edited local info files without rebuilding the catalog, run:

```bash
python run.py spase --servers TestData2.0 --use-info-files
```

# Development

Run `python run.py urlwatcher` to generate URLWatcher configs and a manifest
under `data/urlwatcher/` from the generated `abouts*.json` files in `data/`.
Use `--servers` to select server IDs, or `--n-servers` to limit each feed.
Existing configs and manifest entries are preserved.

See `etc/crontab.py` for commands that are executed nightly.

For testing changes to the table configuration using the nightly generated metadata, use

```bash
rsync -avz weigel@rweigel.dynu.net:git/hapi/server-metadata/data .
pip install -e .

cd ..; pip install git+https://github.com/rweigel/table-ui
cd server-metadata

python ../table-ui/serve.py --config table/tableui.json --port 8052
```

To regenerate table metadata, use

```bash
python run.py table [server]
```

# Installation

```bash
conda create -y -n hapimeta-python-3.11.9 python=3.11.9 && conda activate hapimeta-python-3.11.9
git clone https://github.com/hapi-server/server-metadata && cd server-metadata
pip install -e .
python run.py spase --servers TestData2.0 --use-remote-catalog
python run.py spase --servers TestData2.0,TestData2.1,TestData3.0,TestData3.1,TestData3.2,TestData3.3 --use-remote-catalog
```
