"""Battle-scoped frame pacing for the verified 3.0.946 loopback client.

The visual speed of spell effects, hit feedback and floating damage numbers is
driven by the engine frame cadence. Raise the frame rate to 60 only while a
battle is in progress and keep the native 40 everywhere else, so walking and
UI animation speed never change.

Battle state is read from the client's own log, which reliably emits
``c_war_start`` on entry and ``c_force_war_end`` / ``c_war_end`` on exit.
No game memory address is guessed: the only memory writes are the already
verified frame-budget fields used by native946_render_motion.py.
"""
import argparse
import json
from pathlib import Path
import struct
import time

from native946_test_client import TestClient
from native946_client_ui import connected_ports
import native946_render_motion as rm

ROOT = Path(__file__).resolve().parent
LOG = ROOT / 'client-946' / 'log' / 'log.txt'
RECEIPT = ROOT / 'logs' / 'native-battle-fps.json'
IDLE_FPS = 40
BATTLE_FPS = 80
# 连接时客户端可能停在任一档（守护进程崩溃在战斗里会留在 80）；只要落在
# 引擎见过的档位区间就接受，随后立即拉回 IDLE_FPS，不做硬失败。
KNOWN_FPS = (40, 60, 80, 100, 120)


def ensure_infra(client):
    """Install the verified 1 ms timer and precise idle branch once."""
    setter = bytes.fromhex('558bec568b750889b1ec01000085')
    if client.read(client.base + 0xA75F0, len(setter)) != setter:
        raise ValueError('The native FPS setter differs from revision 946')
    rm.request_precise_timer(client)
    sleep_at = client.base + rm.SLEEP_RVA
    idle = client.read(sleep_at, 4)
    if idle == rm.SLEEP_BEFORE:
        rm.write_code(client, sleep_at, rm.SLEEP_BEFORE[:2], rm.SLEEP_AFTER[:2])
    elif idle != rm.SLEEP_AFTER:
        raise ValueError('The frame limiter was modified by another tool')


def app_ptr(client):
    return client.integer(client.base + 0xDF0CF0)


def read_fps(client, app):
    return struct.unpack('<II', client.read(app + 0x1EC, 8))


def set_fps(client, fps):
    """Set fps and its 100us frame budget; return True when changed."""
    if fps not in (IDLE_FPS, BATTLE_FPS):
        raise ValueError('Unsupported frame rate')
    app = app_ptr(client)
    current, budget = read_fps(client, app)
    if current not in KNOWN_FPS:
        raise ValueError('Unexpected native frame rate: %s' % current)
    if current == fps:
        return False
    expected = 10000 // fps
    if budget != expected:
        client.write_integer(app + 0x1F0, budget, expected)
    client.write_integer(app + 0x1EC, current, fps)
    return True


def connect():
    for port in connected_ports():
        client = None
        try:
            client = TestClient(port)
            ensure_infra(client)
            app = app_ptr(client)
            fps, _ = read_fps(client, app)
            set_fps(client, IDLE_FPS)
            return client, port
        except (ValueError, OSError):
            if client is not None:
                client.close()
    return None, None


def log_events(path, offset):
    """Return (new_offset, in_battle, out_battle) from the log tail."""
    if not path.exists():
        return offset, False, False
    size = path.stat().st_size
    if size < offset:            # log rotated or truncated
        offset = 0
    if size == offset:
        return offset, False, False
    with path.open('rb') as handle:
        handle.seek(offset)
        tail = handle.read(size - offset)
    text = tail.decode('gb18030', 'replace')
    enter = text.count('c_war_start (') or text.count('c_war_start(')
    leave = text.count('c_force_war_end') + text.count('c_war_end')
    return size, enter > 0, leave > 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--timeout', type=float, default=3600,
                        help='stop after this many seconds (0 = forever)')
    parser.add_argument('--poll', type=float, default=0.25)
    args = parser.parse_args()

    started = time.monotonic()
    client, port = None, None
    in_battle = False
    offset = LOG.stat().st_size if LOG.exists() else 0
    receipt = dict(idle_fps=IDLE_FPS, battle_fps=BATTLE_FPS, transitions=[])

    while True:
        if args.timeout and time.monotonic() - started >= args.timeout:
            break
        if client is None:
            client, port = connect()
            if client is not None:
                offset = LOG.stat().st_size if LOG.exists() else 0
                in_battle = False
                receipt['client_pid'] = client.pid
                receipt['client_port'] = port
                _write_receipt(receipt, in_battle)
            time.sleep(args.poll)
            continue
        try:
            offset, entered, left = log_events(LOG, offset)
            changed = False
            if entered and not in_battle:
                in_battle = True
                changed = set_fps(client, BATTLE_FPS)
            elif left and in_battle:
                in_battle = False
                changed = set_fps(client, IDLE_FPS)
            if changed:
                receipt['transitions'].append([round(time.monotonic() - started, 2),
                                               'battle' if in_battle else 'idle'])
                receipt['transitions'] = receipt['transitions'][-40:]
                _write_receipt(receipt, in_battle)
        except (ValueError, OSError):
            client.close()
            client, port = None, None
        time.sleep(args.poll)

    if client is not None:
        client.close()


def _write_receipt(receipt, in_battle):
    receipt['current_state'] = 'battle' if in_battle else 'idle'
    receipt['updated'] = time.strftime('%Y-%m-%d %H:%M:%S')
    RECEIPT.parent.mkdir(exist_ok=True)
    RECEIPT.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + '\n', 'utf8')


if __name__ == '__main__':
    main()
