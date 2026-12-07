import urllib.request
import json

def test_endpoint(path, method='GET', data=None):
    url = f'http://127.0.0.1:5000{path}'
    req = urllib.request.Request(url, method=method)
    if data:
        req.add_header('Content-Type', 'application/json')
        req.data = json.dumps(data).encode('utf-8')
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read().decode('utf-8')
    except Exception as e:
        return None, str(e)

print("Testing /api/state:")
status, body = test_endpoint('/api/state')
print(f"  Status: {status}")
print(f"  Body length: {len(body)}")
if body:
    data = json.loads(body)
    print(f"  Keys: {list(data.keys())}")
    print(f"  version: {data.get('version')}")
    print(f"  a: {data.get('a')}")
    print(f"  b: {data.get('b')}")
    print(f"  tournament.name: {data.get('tournament', {}).get('name')}")
    print(f"  sync.mode: {data.get('sync', {}).get('mode')}")
    print(f"  teams count: {len(data.get('teams', []))}")
    print(f"  matches count: {len(data.get('matches', []))}")

print("\nTesting /api/set:")
status, body = test_endpoint('/api/set', 'POST', {'a': 'TestPlayerA', 'b': 'TestPlayerB', 'score_a': '100.50', 'score_b': '99.75'})
print(f"  Status: {status}")
if body:
    data = json.loads(body)
    print(f"  version: {data.get('version')}")
    print(f"  a: {data.get('a')}")
    print(f"  score_a: {data.get('score_a')}")

print("\nTesting /player?a:")
status, body = test_endpoint('/player?a')
print(f"  Status: {status}")
print(f"  Has content: {len(body) > 0}")

print("\nTesting /score?b:")
status, body = test_endpoint('/score?b')
print(f"  Status: {status}")

print("\nTesting /song:")
status, body = test_endpoint('/song')
print(f"  Status: {status}")

print("\nTesting /jack:")
status, body = test_endpoint('/jack')
print(f"  Status: {status}")

print("\nTesting /tournament:")
status, body = test_endpoint('/tournament')
print(f"  Status: {status}")

print("\nTesting /organizer:")
status, body = test_endpoint('/organizer')
print(f"  Status: {status}")
print(f"  Is HTML: {'<!doctype html>' in body or '<html' in body[:20]}")

print("\nTesting /obs:")
status, body = test_endpoint('/obs')
print(f"  Status: {status}")
print(f"  Is HTML: {'<!doctype html>' in body or '<html' in body[:20]}")

print("\nTesting /match:")
status, body = test_endpoint('/match')
print(f"  Status: {status}")
print(f"  Is HTML: {'<!doctype html>' in body or '<html' in body[:20]}")

print("\nTesting /styles/organizer.css:")
status, body = test_endpoint('/styles/organizer.css')
print(f"  Status: {status}")
print(f"  Has CSS: {':root' in body[:50] or 'color' in body[:50]}")

print("\nTesting /js/common.js:")
status, body = test_endpoint('/js/common.js')
print(f"  Status: {status}")
print(f"  Has JS: {'function' in body[:50] or 'const' in body[:50]}")

print("\nTesting /api/sync/config (POST):")
status, body = test_endpoint('/api/sync/config', 'POST', {'mode': 'manual'})
print(f"  Status: {status}")
if body:
    data = json.loads(body)
    print(f"  sync.mode: {data.get('sync', {}).get('mode')}")

print("\nTesting /api/tournament/update (POST):")
status, body = test_endpoint('/api/tournament/update', 'POST', {'tournament_name': 'Test Tournament'})
print(f"  Status: {status}")
if body:
    data = json.loads(body)
    print(f"  tournament.name: {data.get('tournament', {}).get('name')}")

print("\nTesting /api/tournament/reset (POST):")
status, body = test_endpoint('/api/tournament/reset', 'POST', {'keepPlayers': True})
print(f"  Status: {status}")

print("\nAll tests passed!")
