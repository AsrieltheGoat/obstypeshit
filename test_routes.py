import urllib.request
import json

base = 'http://127.0.0.1:5000'

# Test /api/state
print('=== /api/state ===')
with urllib.request.urlopen(f'{base}/api/state') as r:
    data = json.loads(r.read().decode())
    print(f'Status: {r.status}')
    print(f'Keys: {list(data.keys())}')
    print(f'Version: {data.get("version")}')
    print(f'Has teams: {"teams" in data}')
    print(f'Has matches: {"matches" in data}')
    print(f'Has tournament: {"tournament" in data}')
    print()

# Test /
print('=== / ===')
with urllib.request.urlopen(f'{base}/') as r:
    print(f'Status: {r.status}')
    print(f'Length: {len(r.read().decode())}')
    print()

# Test /organizer
print('=== /organizer ===')
with urllib.request.urlopen(f'{base}/organizer') as r:
    print(f'Status: {r.status}')
    print(f'Length: {len(r.read().decode())}')
    print()

# Test /obs
print('=== /obs ===')
with urllib.request.urlopen(f'{base}/obs') as r:
    print(f'Status: {r.status}')
    print(f'Length: {len(r.read().decode())}')
    print()

# Test /match
print('=== /match ===')
with urllib.request.urlopen(f'{base}/match') as r:
    print(f'Status: {r.status}')
    print(f'Length: {len(r.read().decode())}')
    print()

# Test /player?a
print('=== /player?a ===')
with urllib.request.urlopen(f'{base}/player?a') as r:
    print(f'Status: {r.status}')
    print(f'Length: {len(r.read().decode())}')
    print()

# Test /score?a
print('=== /score?a ===')
with urllib.request.urlopen(f'{base}/score?a') as r:
    print(f'Status: {r.status}')
    print(f'Length: {len(r.read().decode())}')
    print()

# Test /song
print('=== /song ===')
with urllib.request.urlopen(f'{base}/song') as r:
    print(f'Status: {r.status}')
    print(f'Length: {len(r.read().decode())}')
    print()

# Test /jack
print('=== /jack ===')
with urllib.request.urlopen(f'{base}/jack') as r:
    print(f'Status: {r.status}')
    print(f'Length: {len(r.read().decode())}')
    print()

# Test /tournament
print('=== /tournament ===')
with urllib.request.urlopen(f'{base}/tournament') as r:
    print(f'Status: {r.status}')
    print(f'Length: {len(r.read().decode())}')
    print()