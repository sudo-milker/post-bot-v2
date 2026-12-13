from pathlib import Path
from types import SimpleNamespace

import pytest

from post_bot_v2 import host_startup


def test_start_waits_for_private_address_then_targets_only_backend(tmp_path, monkeypatch):
    env = tmp_path / 'runtime.env'
    env.write_text('POST_BOT_V2_BIND_IP=100.64.0.10\n')
    for name in ['compose.yaml', 'compose.facebook.yaml', 'compose.production.yaml']:
        (tmp_path / name).write_text('services: {}')
    ready = iter([False, True])
    monkeypatch.setattr(host_startup, 'address_present', lambda ip: next(ready))
    pauses, calls = [], []
    monkeypatch.setattr(host_startup.time, 'sleep', pauses.append)
    monkeypatch.setattr(host_startup.subprocess, 'run',
                        lambda command, check: calls.append(command) or SimpleNamespace(returncode=0))
    assert host_startup.main(['--directory', str(tmp_path), '--env-file', str(env)]) == 0
    assert pauses == [1]
    assert len(calls) == 1 and calls[0][-1] == 'api' and '--no-build' in calls[0]
    assert calls[0].count('-f') == 3


def test_stop_does_not_require_network_or_touch_other_projects(tmp_path):
    for name in ['compose.yaml', 'compose.facebook.yaml', 'compose.production.yaml']:
        (tmp_path / name).write_text('services: {}')
    command = host_startup.compose_command(tmp_path, Path('/private/runtime.env'), stop=True)
    assert command[-4:] == ['stop', '--timeout', '25', 'api']
    assert command[command.index('--project-name')+1] == 'post-bot-v2'


@pytest.mark.parametrize('address', ['0.0.0.0', '127.0.0.1', '192.0.2.1', '::1'])
def test_boot_rejects_non_tailnet_bind(tmp_path, address):
    env = tmp_path / 'env'
    env.write_text('POST_BOT_V2_BIND_IP='+address)
    with pytest.raises(ValueError):
        host_startup.private_bind(env)
