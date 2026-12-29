import hapimeta


def commands():
  import pkgutil
  import hapimeta.generators

  command_names = []
  for module_info in pkgutil.iter_modules(hapimeta.generators.__path__):
    if module_info.name == '__init__':
      continue
    command_names.append(module_info.name)

  # About must be first, catalog second
  if 'abouts' in command_names:
    command_names.remove('abouts')
    command_names.insert(0, 'abouts')
  if 'catalogs' in command_names:
    command_names.remove('catalogs')
    command_names.insert(1, 'catalogs')

  return command_names


def cli():
  # Usage
  #    python run.py [generator] [--servers server1,server2,...]
  # where generator is one of abouts, catalogs, availabilities, table,

  import os
  import argparse
  import sys

  import utilrsw

  available_commands = tuple(commands())
  remote_catalog_commands = {'availabilities', 'relations', 'spase', 'summary', 'table'}

  servers_help = 'Comma-separated list of server IDs'
  catalogs_file = os.path.join(hapimeta.DATA_DIR, 'catalogs.pkl')
  try:
    server_ids = sorted(utilrsw.read(catalogs_file).keys())
    if server_ids:
      servers_help += f". Choices: {', '.join(server_ids)}"
  except Exception:
    pass

  DATA_DIR_REMOTE = hapimeta.config('common')['DATA_DIR_REMOTE']

  epilog = [
    'Publishing to the servers repository:',
    '  An unfiltered abouts run (including the default pipeline) writes output,',
    '  then runs git commit -a in servers/. This can include unrelated changes',
    '  to tracked files there. If there is nothing to commit, no push is attempted.',
    '  If the commit succeeds, the run pushes to the configured remote. A refreshed',
    '  update-attempt timestamp alone can cause a commit.',
    '  With --servers or --n-servers, abouts uses the existing checkout and',
    '  does not write generated files, commit, or push.',
    '',
    'Examples:',
    '  python run.py',
    '',
    '  python run.py abouts',
    '  python run.py abouts --servers CDAWeb',
    '  python run.py abouts --servers TestData2.0,TestData3.0',
    '  python run.py abouts --servers TestData2.0,TestData3.0 --n-datasets 1',
    '',
    '  python run.py spase',
    '  python run.py spase --servers TestData2.0,TestData3.0',
    '  python run.py spase --servers TestData2.0,TestData3.0 --n-datasets 1'
  ]
  command_list = ', '.join(available_commands)

  description = ('Process metadata for all servers or a comma-separated subset. '
                 'If no command is given, all commands are run in the order: '
                 f'{command_list}.')
  parser = argparse.ArgumentParser(
    usage='%(prog)s [command] [options]',
    description=description,
    epilog='\n'.join(epilog),
    formatter_class=argparse.RawDescriptionHelpFormatter,
  )
  parser.add_argument(
    'command',
    nargs='?',
    default=None,
    metavar='command',
    help=f'Task to run. Choices: {command_list}',
  )
  parser.add_argument(
    '--servers',
    default=None,
    help=servers_help,
  )
  parser.add_argument(
    '--n-servers',
    type=int,
    default=None,
    help='Process at most this many servers. Ignored when --servers is given.',
  )
  parser.add_argument(
    '--n-datasets',
    type=int,
    default=None,
    help='Process at most this many datasets per server.',
  )
  parser.add_argument(
    '--use-remote-catalog',
    action='store_true',
    help=(
      f'Use catalogs from {DATA_DIR_REMOTE} instead of {hapimeta.DATA_DIR} '
      f'(per-server catalog/{{server_id}}-all.json with --servers, combined catalog otherwise) '
      f'for commands that read prebuilt catalog data ('
      f"{', '.join(sorted(remote_catalog_commands))})"
    ),
  )
  parser.add_argument(
    '--use-info-files',
    action='store_true',
    help=('Read info from local info files instead of *-all.pkl. '
          'Use this for testing conversion of individual files. Only valid for spase conversion.'),
  )
  parser.add_argument(
    '--email-on-exception',
    dest='email_on_exception',
    action='store_true',
    help='Send an email when run.py catches an uncaught generator exception.',
  )
  parser.add_argument(
    '--exit-on-exception',
    action='store_true',
    help='Exit after run.py catches an uncaught generator exception.',
  )

  args, _ = parser.parse_known_args()

  if args.command is not None and args.command not in available_commands:
    parser.error(f'Unknown command: {args.command}')

  if args.n_servers is not None and args.n_servers < 0:
    parser.error('--n-servers must be >= 0')
  if args.n_datasets is not None and args.n_datasets < 0:
    parser.error('--n-datasets must be >= 0')
  if args.use_remote_catalog and args.command is not None and args.command not in remote_catalog_commands:
    parser.error(
      f"--use-remote-catalog is not used by '{args.command}'. "
      f"Supported commands: {', '.join(sorted(remote_catalog_commands))}"
    )
  if args.use_info_files and args.command != 'spase':
    parser.error('--use-info-files can only be used with the spase command')

  if args.servers is None:
    args.servers = None
    return args

  args.servers = [server.strip() for server in args.servers.split(',') if server.strip()]
  if args.n_servers is not None:
    print('Warning: --n-servers ignored because --servers was provided', file=sys.stderr)
    args.n_servers = None

  return args