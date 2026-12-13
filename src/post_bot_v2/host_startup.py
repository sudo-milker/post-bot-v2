"""Stdlib-only host lifecycle: order the private bind after the existing tailnet address."""
import argparse
import ipaddress
import json
import subprocess
import sys
import time
from pathlib import Path


def private_bind(env_file):
    values = {}
    for line in Path(env_file).read_text().splitlines():
        if line.strip() and not line.lstrip().startswith('#'):
            key, value = line.split('=', 1)
            values[key.strip()] = value.strip()
    address = ipaddress.ip_address(values['POST_BOT_V2_BIND_IP'])
    if address.version != 4 or address not in ipaddress.ip_network('100.64.0.0/10'):
        raise ValueError('production_requires_tailnet_bind')
    return str(address)


def address_present(address):
    interfaces = json.loads(subprocess.check_output(['ip', '-j', 'address'], text=True))
    return any(value.get('local') == address for item in interfaces for value in item.get('addr_info', []))


def compose_command(directory, env_file, stop=False):
    directory = Path(directory).resolve(strict=True)
    command = ['docker', 'compose', '--project-name', 'post-bot-v2', '--env-file', str(env_file)]
    for file in ['compose.yaml', 'compose.facebook.yaml', 'compose.production.yaml']:
        if not (directory / file).is_file():
            raise ValueError('release_compose_missing')
        command.extend(['-f', str(directory / file)])
    return command + (['stop', '--timeout', '25', 'api'] if stop else
                      ['up', '-d', '--no-build', '--wait', '--wait-timeout', '60', 'api'])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path, required=True)
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--stop', action='store_true')
    args = parser.parse_args(argv)
    try:
        command = compose_command(args.directory, args.env_file, args.stop)
        if not args.stop:
            address = private_bind(args.env_file)
            deadline = time.monotonic() + 60
            while not address_present(address):
                if time.monotonic() >= deadline:
                    raise ValueError('tailnet_address_not_ready')
                time.sleep(1)
        return subprocess.run(command, check=False).returncode
    except Exception:
        print('Post Bot V2 private startup failed; inspect protected configuration.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
